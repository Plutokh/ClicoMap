"""Exercise period changes, fuel provenance, and service constraints in the public chat path."""

import pytest

from clicomap.assistant.conversation import respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.structured_retry import checklist, to_question
from clicomap.planning.pump_replacement import ELIGIBLE, FRESH, SAME_DUTY, assess
from clicomap.reporting.pump_replacement import columns


REGIONS = [{'code':'48170','name':'경상남도 진주시'}]
INTRO = '경남 진주시입니다. 공공 하수 시설의 고정식 엔진과 이동식 펌프를 저공해 장비로 바꾸려 합니다. '
PRIORITY = INTRO+'평소에는 거의 안 쓰는 이동 펌프와 매일 도는 고정 장비 중 우선순위를 비교해주세요.'
MONSOON = INTRO+'장마 45일 동안 이동 펌프를 집중적으로 쓰면 결론이 달라질까요?'
FUEL = INTRO+'연료 구입 기록만 있을 때 장비별 운영량을 검증하려면 무엇이 더 필요한가요?'
EMERGENCY = INTRO+'비상시에도 가동을 유지할 수 있는 조건과 배출을 한 화면에 보여주세요.'
BASE = '비교 기간은 2025년입니다. 고정식 실사용량 1000L, 이동식 실사용량 200L. PM10. '+SAME_DUTY+'.'
REFERENCE = ('고정식 후처리 없는 산업용 경유 엔진에 AP-42 §3.3 적용, 고정식 정격 120hp, '
             '이동식 후처리 없는 산업용 경유 엔진에 AP-42 §3.3 적용, 이동식 정격 55hp.')
ELECTRIC = '고정식 현장 연소 없는 전동식으로 교체, 이동식 현장 연소 없는 전동식으로 교체.'
RESERVE = '정전이 나도 최소 한 대는 가동해야 해요.'
COUNTS = '고정식 교체안 정전 중 가동 확인 0대, 이동식 교체안 정전 중 가동 확인 1대.'
DAILY = '고정식 하루 평균 6 L/일, 이동식 하루 평균 7 L/일. '+SAME_DUTY+'.'
STOCK = '고정식 기초 재고 30L, 고정식 실제 입고 150L, 고정식 기말 재고 25L, 고정식 비운전 반출 5L.'
POWER = INTRO+'전력량을 계산해줘. 설계 유량 300m³/h, 전양정 12m, 종합효율 68%, 펌프 운전시간 90h.'


def ask(*turns, state=None, **settings):
    for turn in turns:
        state = respond(state,turn,{'regions':REGIONS},today='2026-11-22',**settings)
        assert state['route']=='pump_replacement', (turn,state['route'])
    return state


def work(state):
    return state['result']['document']['work']


def test_monsoon_is_a_new_period_and_can_switch_the_replacement_ranking():
    state = ask(PRIORITY,BASE,REFERENCE,ELECTRIC)
    assert work(state)['winners']==['fixed']
    assert work(state)['rows']['fixed']['saved']==pytest.approx(5.0378331900)
    state = ask(MONSOON,state=state)
    assert state['fields']['period']=='장마 45일'
    assert {'fixed_used','mobile_used','same_duty'}.isdisjoint(state['fields'])
    assert work(state)['winners']==[]
    state = ask(DAILY,state=state)
    assert work(state)['winners']==['mobile']
    assert work(state)['rows']['mobile']['used']['value']==315
    result = validate_result(state['result'])
    _,equations,outputs = columns(result)
    assert '1.586917 kg' in [item.expression for item in outputs]
    assert equations[1].expression.startswith('((45 × 7) × (0.31')
    flags = {field.key:status for field,_value,status in checklist(state,REGIONS)}
    assert 'AP-42' in flags['mobile_factor']
    assert result['tables']['기간별 우선순위 대조'][0]['감축 우선 대안']=='고정식'
    assert not work(ask('같은 배수 서비스를 유지하지 못합니다.',state=state))['rank_ready']


def test_qualified_emergency_counts_gate_ranking_and_first_screen():
    state = ask(EMERGENCY)
    assert state['pending_recheck']['keys']==['reserve']
    form = to_question(checklist(state,REGIONS), {'reserve':1})
    assert ask(form,state=state)['fields']['reserve']==1
    state = ask(RESERVE,state=state)
    assert all(columns(state['result']))
    assert columns(state['result'])[1][0].label=='수치 계산 보류'
    state = ask(COUNTS,BASE,REFERENCE,ELECTRIC,state=state)
    assert work(state)['winners']==[]
    assert state['pending_recheck']['keys']==['criteria_met']
    state = ask(ELIGIBLE,state=state)
    result = validate_result(state['result'])
    assert work(state)['winners']==['mobile']
    assert [row['value'] for row in result['metrics']][::2]==[-1,0]
    _,equations,outputs = columns(result)
    assert equations[0].expression=='0 − 1 = -1 대'
    assert outputs[2].expression=='0 대'
    assert '고정식 교체안 미달' in result['summary']
    state = ask('정전 가동 대수는 아직 검증하지 않았어요.',state=state)
    assert not work(state)['rank_ready']


def test_facility_purchases_never_become_asset_usage_and_mass_balance_requires_all_terms():
    state = ask(FUEL,'시설 전체 연료 구매량 2000L. 비교 기간은 2025년입니다.')
    assert state['fields']['purchased']==2000
    assert work(state)['rows']['fixed']['used'] is None
    assert state['result']['tables']['진주처리시설 전체 운영 · 공개 실적'][1]['값']==153174
    state = ask(STOCK,'이동식 실제 사용량 18L.',state=state)
    assert [row['used']['value'] for row in work(state)['rows'].values()]==[150,18]
    assert columns(state['result'])[1][0].expression=='30 + 150 − 25 − 5 = 150 L'
    assert work(ask('고정식 실사용량 145L.',state=state))['rows']['fixed']['used']['value']==145
    with pytest.raises(ValueError):
        assess(dict(fixed_start=30,fixed_in=2,fixed_end=25,fixed_out=20))


def test_density_efficiency_and_operating_time_are_separate_from_outage_readiness():
    state = ask(POWER)
    assert state['pending_recheck']['keys']==['density','fresh_water']
    state = ask(FRESH,state=state)
    power = work(state)['power']
    assert power['fluid']==pytest.approx(9.80665)
    assert power['electrical']==pytest.approx(14.4215441176)
    assert power['energy']==pytest.approx(1297.938970588)
    assert '전동기 입력전력' in state['result']['summary']
    assert not work(state)['rank_ready']


def test_short_power_edits_and_analysis_show_the_same_energy_as_the_record():
    from streamlit.testing.v1 import AppTest
    from clicomap.reporting.model_implementation import method_for

    current = ask(POWER,FRESH)
    changed = ask('시간만 100시간으로 바꿔줘.',state=current)
    assert changed['fields'] == {**current['fields'],'hours':100}
    efficiency = ask('효율이 72%라면 전기 사용량은?',state=changed)
    assert efficiency['fields'] == {**changed['fields'],'eff':72}
    state = ask('유량 350m³/h, 운전시간 120시간이면 전력이 얼마나 필요해?',state=efficiency)
    result = validate_result(state['result'])
    assert method_for(result)=='pump_power'
    assert state['fields'] == {**efficiency['fields'],'flow':350,'hours':120}
    inputs,equations,outputs = columns(result)
    assert [row.label for row in inputs] == [row.label for row in equations] == [row.label for row in outputs]
    assert '물 참고값' in inputs[0].expression
    assert '120 h' in inputs[-1].expression
    expected = 1000 * 9.80665 * 350 * 12 / 3_600_000 / .72 * 120
    assert work(state)['power']['energy'] == pytest.approx(expected)
    assert equations[-1].expression.endswith(outputs[-1].expression)
    app = AppTest.from_string('import streamlit as st\nfrom clicomap.dashboard.worked_assessment import render\n'
                              'render(st.session_state["result"])',default_timeout=25)
    app.session_state['result'] = result
    app.run()
    assert not app.exception
    assert app.metric[0].label == outputs[-1].label and app.metric[0].value == outputs[-1].expression
    assert app.tabs[0].label == '시간별 누적 소비전력량'
    record = AppTest.from_string('import streamlit as st\nfrom clicomap.dashboard.model_implementation import render\n'
                                 'render(st.session_state["state"])',default_timeout=25)
    record.session_state['state'] = state
    record.run()
    assert not record.exception and record.selectbox[0].value=='현재 계산 기록'
    assert any('하수 펌프 소비전력량 · 계산 기록' in node.value for node in record.caption)
    assert any('종합효율과 운전시간' in node.value for node in record.caption)
    summary = next(node.proto.body for node in record.get('html') if 'cw-calculation-record' in node.proto.body)
    assert 'data-aligned' in summary and outputs[-1].expression in summary


def test_provider_rejection_does_not_change_verified_inputs(monkeypatch):
    def accept(_prompt,data,_schema,**_):
        assert all(row['quote'] in data['question'] for row in data['source_inputs'])
        return {'input_ids':[row['id'] for row in data['source_inputs']]}
    monkeypatch.setattr('clicomap.assistant.provider.request_json',accept)
    config = object()
    state = ask(PRIORITY,BASE,REFERENCE,ELECTRIC,use_llm=True,config=config)
    assert state['interpreter']=='compatible_llm'
    monkeypatch.setattr('clicomap.assistant.provider.request_json',lambda *args,**kwargs: {'input_ids':[]})
    revised = ask('이동식 실사용량 1200L.',state=state,use_llm=True,config=config)
    assert revised['fields']==state['fields']
    assert revised['result']==state['result']
    assert revised['extraction']['interpreter']=='llm_rejected'
