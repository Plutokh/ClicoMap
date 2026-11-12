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
    selected = ask('지자체 실제 지출을 기준으로 비교하고 싶어요.', next_state)
    assert selected['scope_guidance']['chosen_priority'] == '예산·실행 가능성'
    assert selected['result'] is None


def test_pyeongtaek_plant_question_does_not_trigger_taxi_intake():
    state = ask('평택시에서 LNG 발전소 탈질설비 개선에 20억이 들면 전기 생산량이 적은 달에도 효과가 있나요?')
    assert 'vehicle_scope' not in state['fields'].get('unmodeled_conditions', '')
    assert '발전·에너지' in state['scope_guidance']['topics']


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


def test_voc_natural_language_pair_reaches_the_existing_material_balance():
    result = ask('인천 남동구에서 도료 1,000L를 450g/L에서 180g/L로 바꾸면 VOC가 얼마나 달라져요?')['result']
    assert result['kind'] == 'voc'
    assert [metric['value'] for metric in result['metrics']] == [450, 180, None]
    validate_result(result)


def test_stack_mass_waits_for_comparable_values_and_replays_signed_change():
    state = ask('공장 집진기 교체 전후 먼지가 18에서 7mg/㎥가 됐어요. 가동시간이 다르면 연간 감축량은 어떻게 구하죠?')
    assert state['route'] == 'stack_mass' and state['result'] is None
    state = ask('전후 가동시간은 4천 시간, 5천 시간이고 가스량도 달라요.', state)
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


def test_short_incinerator_followups_preserve_facility_and_year():
    state = ask('양평군 소각장 2024년 처리량과 유지관리비가 실제 결산과 어느 정도 맞나요?')
    result = ask('공사비 말고 지급된 운영비만 보고 싶어요.', state)['result']
    assert result['adapter_request']['fields'] == dict(sites=['양평'], years=[2024], focus='operating')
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
    assert any('검토 조건부터 판정까지' in element.proto.body for element in app.get('html'))
    seal = app.session_state['cw_state']['result']['seal']
    assert all(app.button(key='cw_sector_open_'+key) for key in ('result','evidence','health','outlook','validation'))
    assert not any(group.key == 'cw_view' for group in app.get('button_group'))
    app.button(key='cw_sector_open_evidence').click().run()
    assert app.session_state['cw_view'] == '조건·근거' and app.tabs[0].label == '입력값'
    app.button(key='cw_nav_analysis').click().run()
    assert app.session_state['cw_view'] == '결과'
    app.button(key='cw_sector_open_result').click().run()
    assert app.session_state['cw_view'] == '결과 상세' and not app.exception
    app.button(key='cw_nav_analysis').click().run()
    assert app.session_state['cw_state']['result']['seal'] == seal
