import json

import pytest

from clicomap.assistant import provider
from clicomap.assistant.conversation import respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.grounded_reply import applied_ai_inputs
from clicomap.assistant.structured_retry import checklist, to_question
from clicomap.reporting.burner_priority import summary_columns
from clicomap.reporting.calculation_record import build as record


REGIONS = [{'code':'31710','name':'울산광역시 울주군'}]
OPEN = '울산 울주군입니다. 석유화학 공장 세 곳의 저녹스 버너 교체를 검토 중입니다. 시비 4억원으로 가동률이 높은 곳부터 바꾸면 몇 기까지 가능할까요?'
CHANGE = '첫 공장은 12월에만 가동이 줄어요.'
ROWS = ('2027년 기준. 첫 공장은 버너 2기, 기당 시비 1억5천만원, 평소 가동률 95%. '
        '둘째 공장은 버너 4기, 기당 시비 9천만원, 평소 가동률 92%. '
        '셋째 공장은 버너 3기, 기당 시비 5천만원, 평소 가동률 70%.')
DELAY = '울산 울주군입니다. 석유화학 공장 세 곳의 저녹스 버너 교체를 검토 중입니다. 버너 교체가 한 달씩 지연되면 겨울철 NOx 감축량이 얼마나 밀려요?'
WINTER = '평가기간 2026년 12월부터 2027년 2월까지입니다.'
SCHEDULE_ROWS = ('첫 공장 교체 2기, 예정 효과 시작일 2026-12-15, 변경 효과 시작일 2027-01-15, '
                 '평소 가동률 80%, 12월에만 40%, 정격 NOx 배출률 차이 0.25kg/h. '
                 '둘째 공장 교체 1기, 예정 효과 시작일 2027-01-31, 변경 효과 시작일 2027-03-01, '
                 '평소 가동률 75%, 정격 NOx 배출률 차이 0.15kg/h. 셋째 공장 교체 0기.')


def ask(*turns,state=None,**options):
    for turn in turns:
        state = respond(state,turn,{'regions':REGIONS},today='2026-12-02',**options)
    return state


def test_month_without_rate_asks_only_for_that_rate_then_ranks_by_calendar_days(monkeypatch):
    def grounded(_,payload,__,**kwargs):
        assert all(row['quote'] in payload['question'] for row in payload['source_inputs'])
        return {'input_ids':[row['id'] for row in payload['source_inputs']]}

    monkeypatch.setattr(provider,'request_json',grounded)
    options = dict(use_llm=True,config=object())
    initial = ask(OPEN,**options)
    assert (initial['route'],initial['fields']['site_count'],initial['fields']['budget'])==('burner_priority',3,400_000_000)
    pending = ask(CHANGE,state=initial,**options)
    assert pending['pending_recheck']['keys']==['site_1_m12']
    assert '1번 공장의 12월 최종 가동률' in pending['clarification']['prompt']
    assert applied_ai_inputs(pending)==1
    final = ask('그달은 40%예요.',ROWS,state=pending,**options)
    assert not final['clarification']
    saved = validate_result(json.loads(json.dumps(final['result'])))
    data = saved['document']['work']
    assert [row['site'] for row in data['allocation']['rows']]==[2,1,3]
    assert data['allocation']['count']==4 and data['allocation']['remaining']==40_000_000
    assert data['sites'][0]['score']==pytest.approx((334*95+31*40)/365)
    inp,equations,out = summary_columns(saved,record(saved))
    assert [row.label for row in inp]==[row.label for row in equations]==[row.label for row in out]
    assert any('(334 × 95% + 31 × 40%) ÷ 365' in row.expression for row in equations)
    assert any('⌊400,000,000 ÷ 90,000,000⌋' in row.expression for row in equations)
    assert any('4 × 90,000,000 = 360,000,000 원' in row.expression for row in equations)
    alternative = ask('가동률에 상관없이 교체 수량을 최대화해줘.',state=final,**options)
    assert alternative['result']['document']['work']['allocation']['count']==5
    assert alternative['fields']['site_1_m12']==40
    edited = to_question(checklist(final,REGIONS),{'site_1_m12':95})
    restored = ask(edited,state=final,**options)
    assert restored['result']['document']['work']['allocation']['rows'][0]['site']==1


def test_effect_requests_use_the_selected_burners_and_preserve_signed_copollutants():
    final = ask(OPEN,CHANGE,'그때는 40%예요.',ROWS)
    scope = ask('NOx와 CO 배출 변화도 계산해줘.',state=final)
    assert scope['pending_recheck']['keys']==['site_2_rate_NOx']
    values = ask('둘째 공장 정격 NOx 배출률 차이 0.2kg/h, 정격 CO 배출률 차이 -0.01kg/h.',state=scope)
    effects = validate_result(values['result'])['document']['work']['effects']
    assert effects['NOx']['kg']==pytest.approx(6447.36)
    assert effects['CO']['kg']==pytest.approx(-322.368)
    assert values['fields']['site_1_m12']==40 and not values['clarification']


def test_analysis_shows_a_partial_user_input_record_without_public_sources():
    from streamlit.testing.v1 import AppTest

    result = ask(OPEN,CHANGE)['result']
    app = AppTest.from_string('import streamlit as st\n'
                              'from clicomap.dashboard.conversation_workspace import _result\n'
                              '_result(st.session_state["fixture"],None)')
    app.session_state['fixture'] = result
    assert not app.run().exception
    assert any('버너 교체' in heading.value for heading in app.subheader)


def test_failed_ai_input_keeps_previous_calculation(monkeypatch):
    state = ask(OPEN,CHANGE,'그달은 40%예요.',ROWS)

    def reject(*args,**kwargs):
        raise provider.ProviderError('output_format')

    monkeypatch.setattr(provider,'request_json',reject)
    held = ask('첫 공장 12월 가동률 55%.',state=state,use_llm=True,config=object())
    assert held['fields']==state['fields'] and held['result']==state['result']
    assert held['extraction']['interpreter']=='llm_rejected'


def test_delay_keeps_budget_allocation_and_changes_only_dates_on_the_same_window():
    from clicomap.reporting.model_implementation import method_for

    prior = ask(OPEN,CHANGE,'그달은 40%예요.',ROWS,'NOx 배출 변화도 계산해줘.',
                '둘째 공장 정격 NOx 배출률 차이 0.2kg/h.')
    state = ask('버너 설치가 모든 공장에 1개월 지연되면 겨울 NOx 감축은 얼마나 줄어요?',WINTER,state=prior)
    assert state['pending_recheck']['keys']==['site_2_planned']
    final = ask('2026-12-01입니다.',state=state)
    result = validate_result(json.loads(json.dumps(final['result'])))
    assert method_for(result)=='burner_schedule' and not final['clarification']
    work = result['document']['work']
    assert work['allocation']==prior['result']['document']['work']['allocation']
    site = work['schedule']['sites'][0]
    assert site['units']==4 and site['delay_basis']=='공통 1개월 지연'
    assert site['planned']=='2026-12-01' and site['delayed']=='2027-01-01'
    assert [row['planned_days'] for row in site['months']]==[31,31,28]
    assert [row['delayed_days'] for row in site['months']]==[0,31,28]
    assert [row['value'] for row in result['metrics']]==pytest.approx([1589.76,1042.176,547.584])
    first = summary_columns(result,record(result))
    assert all(len(column)==3 for column in first)
    assert '1,589.76 − 1,042.176 ≈ 547.584 kg' in [row.expression for row in first[1]]
    edit = to_question(checklist(final,REGIONS),{'schedule_delay_months':2})
    later = ask(edit,state=final)
    assert later['result']['document']['work']['schedule']['sites'][0]['delayed']=='2027-02-01'
    assert later['result']['metrics'][2]['value']==pytest.approx(1095.168)
    revised_load = ask('첫 공장 12월 가동률 95%.',state=later)
    assert revised_load['result']['document']['work']['schedule']['sites'][0]['site']==2
    assert revised_load['result']['metrics'][2]['value']==pytest.approx(1095.168)


def test_delay_can_start_without_budget_and_use_site_specific_dates():
    from clicomap.planning.burner_schedule import INDIVIDUAL, UNIFORM

    state = ask(DELAY,WINTER)
    assert state['clarification']['choices']==[UNIFORM,INDIVIDUAL]
    state = ask(INDIVIDUAL,state=state)
    assert state['pending_recheck']['keys']==['site_1_scheduled']
    assert 'schedule_delay_months' not in state['fields']
    state = ask(SCHEDULE_ROWS,state=state)
    assert not state['clarification'] and 'budget' not in state['fields']
    result = validate_result(state['result'])
    site1,site2 = result['document']['work']['schedule']['sites']
    assert (site1['planned_hours'],site1['delayed_hours'])==(1296,864)
    assert (site2['planned_hours'],site2['delayed_hours'])==(522,0)
    assert [row['value'] for row in result['metrics']]==pytest.approx([726.3,432,294.3])
    invalid = ask('둘째 공장 변경 효과 시작일 2027-01-01.',state=state)
    assert invalid['result']==result and '예정일보다 빠릅니다' in invalid['clarification']['prompt']
    insufficient = ask('지연 기간을 2개월로 바꿔줘.',state=state)
    assert insufficient['result']==result and '공장별 변경일을 고치거나' in insufficient['clarification']['prompt']
    new_rule = ask('모든 공장에 동일하게 2개월 지연해줘.',state=state)
    assert new_rule['fields']['schedule_delay_rule']=='uniform' and 'site_1_delayed' not in new_rule['fields']
    assert new_rule['result']['document']['work']['schedule']['sites'][0]['delayed']=='2027-02-15'
