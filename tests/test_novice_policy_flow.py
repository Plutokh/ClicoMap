from copy import deepcopy

import pytest
from streamlit.testing.v1 import AppTest

from clicomap.assistant.conversation import respond, exports
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.stack_mass_question import CONFIRMED
from portfolio_support import resources


def ask(question, previous=None):
    from clicomap.dashboard.conversation_workspace import _resources

    return respond(previous, question, _resources()[0], today='2026-11-12')


def test_named_policy_candidates_stay_visible_and_unranked():
    first = ask('서울 금천구에서 내년 대기질 사업비가 7억 원이에요. 공사장 먼지, 노후 트럭, 세탁소 중에 뭘 먼저 검토할까요?')
    assert first['result'] is None
    assert first['scope_guidance']['topics'] == ['공사장·도로 먼지', '차량·장비', 'VOC·유기용제']
    assert first['fields']['region'] == '11545'
    assert first['fields']['budget_million'] == 700
    next_state = ask('3년 전체가 아니라 내년 한 해 예산만 말한 거예요.', first)
    assert next_state['result'] is None
    assert next_state['fields']['region'] == '11545'
    assert next_state['fields']['years'] == 1
    assert next_state['fields']['budget_million'] == 700
    assert next_state['scope_guidance']['topics'] == first['scope_guidance']['topics']
    assert '예산 기간 1년' in next_state['messages'][-1]['content']
    selected = ask('지자체 실제 지출을 기준으로 비교하고 싶어요.', next_state)
    assert selected['scope_guidance']['chosen_priority'] == '예산·실행 가능성'
    assert selected['result'] is None


def test_pyeongtaek_plant_question_does_not_trigger_taxi_intake():
    state = ask('평택시에서 LNG 발전소 탈질설비 개선에 20억이 들면 전기 생산량이 적은 달에도 효과가 있나요?')
    assert 'vehicle_scope' not in state['fields'].get('unmodeled_conditions', '')
    assert '발전·에너지' in state['scope_guidance']['topics']


@pytest.mark.parametrize('region,code',[('광주 광산구입니다.','29200'),('경기도 광주시입니다.','41610')])
def test_clarifying_an_ambiguous_region_keeps_the_original_policy(region,code):
    first=ask('광주에서 공장 미세먼지를 줄이는 사업을 보고 싶어요.')
    assert '어느 지역' in first['clarification']['prompt'] and 'region' not in first['fields']
    assert first['scope_guidance']['topics']==['사업장·산업공정']
    confirmed=ask(region,first)
    assert confirmed['fields']['region']==code
    assert confirmed['scope_guidance']['topics']==first['scope_guidance']['topics']
    replacement=ask('새 질문이에요. 광산구 공영주차장 요금 인상과 환승주차를 비교해줘.',confirmed)
    assert '사업장·산업공정' not in replacement.get('scope_guidance',{}).get('topics',[])


def test_reserved_boiler_funds_and_a_later_total_remain_distinct(monkeypatch):
    first=ask('부산 사하구 학교 주변 차량 제한과 저소득 가구 보일러 지원을 같이 검토합니다. '
              '저소득 지원에 최소 2억원을 예약하면 차량 조치는 얼마나 줄어요?')
    assert first['fields']['boiler_reserve_krw']==200_000_000 and 'budget_million' not in first['fields']
    assert '전체 예산' in first['clarification']['prompt']
    def unexpected_model_call(*args,**kwargs):
        raise AssertionError('금액 한 개를 묻는 답변을 새 정책 질문으로 다시 해석하지 않습니다.')
    monkeypatch.setattr('clicomap.assistant.provider.request_json',unexpected_model_call)
    from clicomap.dashboard.conversation_workspace import _resources
    total=respond(first,'7억이요.',_resources()[0],today='2026-11-12',use_llm=True,config=object())
    assert total['fields']['region']=='26380' and total['fields']['budget_million']==700
    assert total['fields']['boiler_reserve_krw']==200_000_000
    assert '500,000,000원' in total['messages'][-1]['content']
    held=ask('실제 지출은 필요 없고 따로 남겨 둘 금액이에요.',total)
    assert held['fields']['funding_reservation_kind']=='holdback' and held['result'] is None
    assert '전용할 수 없는 유보액' in held['messages'][-1]['content']
    assert '실제로 지출해야 하는 최소액인지' not in held['messages'][-1]['content']


def test_suseong_parking_follows_travel_demand_and_keeps_the_number_of_sites():
    state = ask('대구 수성구입니다. 공영주차장 요금 인상과 무료 환승주차 확대의 비교 기준을 잡아주세요.')
    assert state['scope_guidance']['topics'] == ['주차·환승 수요']
    assert '입차 대수' in state['clarification']['prompt']
    state = ask('공영주차장 2곳만 대상입니다.', state)
    assert '공영주차장 2곳' in state['messages'][-1]['content']
    assert state['clarification']['prompt'].endswith('입차 대수를 알고 계신가요?')


def test_saved_project_comparison_survives_the_view_transition():
    state = ask('보일러 지원을 지난번과 이번에 각각 계산해 저장했습니다. 두 저장 분석의 입력과 감축량이 어떻게 바뀌었는지 나란히 보고 싶어요.')
    assert state.pop('view_request') == '기록 비교'
    assert state['history_compare']['kind'] == 'general'
    updated = ask('첫 계산이 기준이고 최근 계산이 대안이에요.', state)
    assert updated['view_request'] == '기록 비교' and updated['result'] is None
    assert '최근 계산을 대안으로' in updated['messages'][-1]['content']


def test_farm_open_burning_does_not_use_city_incinerator_records():
    state = ask('청주시 농촌에서 영농 부산물 파쇄기 대여와 불법 소각 단속 중 미세먼지에 뭐가 더 효과적이에요?')
    assert state['result'] is None
    assert state['scope_guidance']['topics'] == ['농축산·야외 소각']
    assert '피한 노천소각량' in state['messages'][-1]['content']
    actual = ask('청주시 농촌 인근 광역소각장의 2024년 처리량과 연간 유지비를 톤당으로 보면 얼마예요?')
    assert actual['result']['kind'] == 'incinerator_reference'


def test_prediction_dates_allow_region_between_year_and_month():
    state = ask('2025년 서울 강남구 2월의 관측값과 전날 예측값을 같은 날짜별로 보여줘요.')
    assert state['route'] == 'forecast'
    assert state['result']['kind'] == 'forecast_review'
    assert state['forecast_context']['review_window'] == ['2025-02-01', '2025-02-28']
    assert state['result']['document']['focus']['view'] == 'series'


def test_consecutive_high_days_require_matching_question_and_scope():
    from clicomap.assistant.forecast_review_intake import REVIEW_DAYS

    state = ask('2025년 2월 서울 강남구에서 이틀 연속 고농도를 하루 전에 얼마나 맞혔는지 실측과 비교해 주세요.')
    assert state['result'] is None
    assert state['clarification']['choices'] == [REVIEW_DAYS]
    next_state = ask('부산 강서구도 같은 날짜로 확인하고 싶어요.', state)
    assert next_state['result'] is None
    assert next_state['forecast_context']['review_window'] == ['2025-02-01', '2025-02-28']
    assert next_state['forecast_context']['region'] == '26440'
    answer = ask(REVIEW_DAYS, next_state)
    assert answer['result']['kind'] == 'forecast_review'


def test_episode_location_change_is_confirmed_and_daily_reply_preserves_the_scope(monkeypatch):
    from clicomap.assistant import provider
    from clicomap.assistant.conversation import respond
    from clicomap.reporting.calculation_record import build as columns
    from scripts.research.audit_question_flows import resources

    def confirm(_,payload,__,**kwargs):
        return {'input_ids':[row['id'] for row in payload['source_inputs']]}

    monkeypatch.setattr(provider,'request_json',confirm)
    verify = dict(use_llm=True,config=object(),today='2026-12-01')
    material=resources()
    state = respond(None,'2025년 2월 서울 강남구에서 이틀 연속 고농도를 하루 전에 얼마나 맞혔는지 실측과 비교해 주세요.',material,**verify)
    state = respond(state,'부산 강서구도 같은 날짜로 확인하고 싶어요.',material,**verify)
    assert state['extraction']['applied_fields']=={'region':'26440'}
    assert '부산광역시 강서구 · 2025-02-01 ~ 2025-02-28' in state['clarification']['prompt']
    invalid=respond(state,'2025년 2월 30일로 바꾸고 싶어요.',material,**verify)
    held=respond(invalid,'그럼 날짜별로 비교해줘.',material,**verify)
    assert held['result'] is None and '달력에 없는 날짜' in held['clarification']['prompt']
    done = respond(state,'그럼 날짜별로 비교해줘.',material,**verify)
    doc=done['result']['document']
    assert (doc['region'],doc['start'],doc['end'])==('26440','2025-02-01','2025-02-28')
    assert doc['focus']['subset']=='absolute' and not done['forecast_context'].get('episode_review')
    assert doc['display_intent']=='decision' and doc['decision']['rule']=='point'
    assert doc['decision_selected']['tp']+doc['decision_selected']['fn']==2
    inputs,equations,outputs=columns(done['result'])
    assert inputs[0].expression=='부산 강서구 · 2025-02-01 ~ 2025-02-28'
    assert '점예측 · 28 지역·일' in inputs[-1].expression
    assert equations[0].expression=='2 − 0 = 2일' and outputs[0].expression=='2 지역·일'


def test_voc_natural_language_pair_reaches_the_existing_material_balance():
    result = ask('인천 남동구에서 도료 1,000L를 450g/L에서 180g/L로 바꾸면 VOC가 얼마나 달라져요?')['result']
    assert result['kind'] == 'voc'
    assert [metric['value'] for metric in result['metrics']] == [450, 180, None]
    validate_result(result)


def test_stack_mass_waits_for_comparable_values_and_replays_signed_change():
    state = ask('공장 집진기 교체 전후 먼지가 18에서 7mg/㎥가 됐어요. 가동시간이 다르면 연간 감축량은 어떻게 구하죠?')
    assert state['route'] == 'stack_mass' and state['result'] is None
    state = ask('전후 가동시간은 4천 시간, 5천 시간이고 가스량도 달라요.', state)
    assert '교체 전 가동시간 4,000시간 · 교체 후 가동시간 5,000시간' in state['messages'][-1]['content']
    assert '교체 전·교체 후 유량' in state['clarification']['prompt']
    state = ask('교체 전 유량은 20,000m³/h, 교체 후 유량은 24,000m³/h', state)
    assert state['clarification']['choices'] == [CONFIRMED]
    result_state = ask(CONFIRMED, state)
    result = result_state['result']
    assert [metric['value'] for metric in result['metrics']] == [1440, 840, 600]
    assert '600kg 감소' in result['summary']
    validate_result(result)
    assert '계산식에 사용한 전후 값' in exports(result)['html']
    tampered = deepcopy(result)
    tampered['metrics'][0]['value'] = 12
    with pytest.raises(ValueError, match='일치하지 않습니다'):
        validate_result(tampered)
    revised = ask('교체 후 가동시간은 8,000시간으로 바꿔줘', result_state)
    assert revised['result']['metrics'][2]['value'] == 96


STACK_CASE = ('울산 울주군입니다. 같은 굴뚝에서 교체 전 먼지 18mg/㎥와 교체 후 7mg/㎥를 관측했습니다.')
STACK_OPERATING_INPUTS = '전 유량 20,000㎥/h, 후 유량 24,000㎥/h, 전후 가동시간 4,000시간과 5,000시간'


def test_stack_mass_kg_question_requires_only_a_basis_confirmation(monkeypatch):
    from clicomap.assistant import provider
    from clicomap.assistant.grounded_reply import applied_ai_inputs
    from clicomap.reporting.calculation_record import build

    def select_all(_,payload,schema,**kwargs):
        source = payload['source_inputs']
        assert len(source) in (1,6) and all(item['quote'] in payload['question'] for item in source)
        return {'input_ids':[item['id'] for item in source]}

    monkeypatch.setattr(provider,'request_json',select_all)
    state = respond(None,f'{STACK_CASE} {STACK_OPERATING_INPUTS}이면 각각 몇 kg인가요?',{'regions':[]},config=object(),use_llm=True)
    assert state['route']=='stack_mass' and state['clarification']['choices']==[CONFIRMED]
    assert applied_ai_inputs(state)==6
    confirmed = respond(state,CONFIRMED+'.',{'regions':[]},config=object(),use_llm=True)
    assert applied_ai_inputs(confirmed)==1
    result = confirmed['result']
    validate_result(result)
    assert [row['value'] for row in result['metrics']]==[1440,840,600]
    assert build(result)[1][-1].expression=='1,440 − 840 = 600 kg'


def test_grow_threshold_needs_a_flow_assumption_and_uses_the_new_hours():
    from clicomap.assistant.stack_mass_question import SAME_FLOW
    from clicomap.reporting.calculation_record import build
    from clicomap.reporting.model_implementation import method_for

    state=ask(f'{STACK_CASE} 가동시간만 바뀌고 농도와 유량은 그대로일 때 어느 조건에서 총배출이 늘어요?')
    assert state['clarification']['choices']==[SAME_FLOW] and state['result'] is None
    state=ask(CONFIRMED,ask(SAME_FLOW,state))
    assert state['result']['metrics'][0]['value']==pytest.approx(18/7)
    assert method_for(state['result'])=='stack_hours_boundary'
    state=ask('교체 전 가동시간은 3,000시간이에요.',state)
    result=state['result']
    validate_result(result)
    assert [row['value'] for row in result['metrics']]==pytest.approx([18/7,3000*18/7])
    inputs, equations, outputs=build(result)
    assert any('동일한 양수' in row.expression for row in inputs)
    assert [row.expression for row in equations]==['18 ÷ 7','3,000 × 2.571429']
    assert any('7,714.28571' in row.expression for row in outputs)
    app=AppTest.from_string('import streamlit as st\nfrom clicomap.dashboard.model_implementation import render\n'
                            'render(st.session_state["case"])',default_timeout=30)
    app.session_state['case']=state
    app.run()
    assert not app.exception
    record=next(node.proto.body for node in app.get('html') if 'cw-calculation-record' in node.proto.body)
    assert all(needle in record for needle in ('실제 적용값','숫자를 대입한 식','분석 화면 결과','7,714.28571'))


def test_concentration_only_rate_and_mass_use_separate_calculations():
    from clicomap.reporting.calculation_record import build

    pending=ask(f'{STACK_CASE} 농도만 단순 비교한 감축률과 질량으로 계산한 결과를 같이 보여주세요.')
    assert pending['route']=='stack_mass' and '유량' in pending['clarification']['prompt']
    result=ask(CONFIRMED,ask(STACK_OPERATING_INPUTS,pending))['result']
    validate_result(result)
    assert [row['value'] for row in result['metrics']]==pytest.approx([1440,840,600,100*11/18])
    assert build(result)[1][-1].expression=='(18 − 7) ÷ 18 × 100'
    mixed=ask(f'{STACK_CASE} 농도가 건조 기준인데 유량이 습윤 기준이면 뭘 확인해야 하나요?')
    assert mixed['route']=='stack_mass' and mixed['result'] is None
    assert '수분 자료' in mixed['clarification']['prompt']


def test_short_incinerator_followups_preserve_facility_and_year():
    state = ask('양평군 소각장 2024년 처리량과 유지관리비가 실제 결산과 어느 정도 맞나요?')
    result = ask('공사비 말고 지급된 운영비만 보고 싶어요.', state)['result']
    assert result['adapter_request']['fields'] == dict(sites=['양평'], years=[2024], finance={'scope':'operating','places':0})
    assert '1,993,273,650원' in result['summary']
    assert ask('영월군 소각장 공사 계약금과 실제 지급액은 얼마였나요?')['result']['summary'].startswith('교체 사업 확인 계약금 248,998,000원')


def test_example_stays_editable_until_submission_and_opens_result(monkeypatch):
    from clicomap.dashboard import conversation_workspace as ui

    monkeypatch.setattr(ui, '_settings', lambda: (None, False))
    monkeypatch.setattr(ui, '_resources', lambda: (resources(), []))
    monkeypatch.setattr(ui, 'browser_profile', lambda: None)
    app = AppTest.from_string('from clicomap.dashboard.conversation_workspace import render\nrender()', default_timeout=30).run()
    app.button(key='cw_example_0').click().run()
    assert not app.exception
    assert app.session_state['cw_state']['messages'] == []
    app.chat_input(key='cw_message').set_value('양평군 소각장 2024년 지급된 운영비만 보여줘').run()
    assert not app.exception
    assert app.session_state['cw_view'] == '결과'
    seal = app.session_state['cw_state']['result']['seal']
    assert app.button(key='cw_to_conditions').label=='결산·공표 출처'
    assert all(app.button(key='cw_browse_'+key) for key in ('health','outlook','validation'))
    assert not any(group.key == 'cw_view' for group in app.get('button_group'))
    app.button(key='cw_to_conditions').click().run()
    assert app.session_state['cw_view'] == '조건·근거' and app.tabs[0].label == '입력값'
    app.button(key='cw_nav_analysis').click().run()
    assert app.session_state['cw_view'] == '결과'
    assert app.session_state['cw_state']['result']['seal'] == seal
