from copy import deepcopy

import pytest
from streamlit.testing.v1 import AppTest

from clicomap.assistant.conversation import exports, respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.data_access import road_cleaning_alerts
from clicomap.reporting.road_observation import MEASUREMENTS, REGISTRATIONS, SUMMARY, _registered_pairs
from portfolio_support import resources


ROAD = '서울 강남구 밤고개로21길 2025년 도로 재비산 PM10 관측과 청소 완료 등록을 보여줘'


def catalogue():
    return {**resources(), 'regions': [dict(code='11680', name='서울특별시 강남구'), dict(code='29170', name='광주광역시 북구'),
                                     dict(code='27230', name='대구광역시 북구'), dict(code='26440', name='부산광역시 강서구')]}


def ask(text, previous=None):
    return respond(previous, text, catalogue(), today='2026-11-12')


def test_direct_question_preserves_actual_registration_and_subsequent_observation():
    result = ask(ROAD)['result']
    validate_result(result)
    assert [row['value'] for row in result['metrics']] == [9,1,1]
    row, = result['tables'][REGISTRATIONS]
    assert (row['기준초과 측정'], row['기준초과 PM10 (µg/m³)']) == ('2025-03-24 13:06', 278)
    assert row['알림 등록'] == '2025-03-24 13:11'
    assert row['청소 완료 등록'] == '2025-03-24 21:00'
    assert (row['첫 후속 관측'], row['후속 PM10 (µg/m³)']) == ('2025-05-28 13:55', 10)
    assert row['완료 등록 후 경과(일)'] == 64.70
    assert row['원문 위치'] == '2025-Q1 5쪽 172번'
    assert '감축 효과는 산출할 수 없습니다' in result['summary']
    bundle = exports(result)
    assert '64.7' in bundle['html'] and 'flag=board' in bundle['html']
    altered = deepcopy(result)
    altered['tables'][REGISTRATIONS][0]['후속 PM10 (µg/m³)'] = 0
    with pytest.raises(ValueError, match='일치하지 않습니다'):
        validate_result(altered)


def test_followups_limit_date_and_keep_pollutant_scope():
    state = ask(ROAD)
    march = ask('3월만 보여주세요.', state)
    assert march['fields']['road'] == '밤고개로21길'
    row, = march['result']['tables'][REGISTRATIONS]
    assert row['첫 후속 관측'] is None
    assert len(march['result']['tables'][MEASUREMENTS]) == 1
    wrong = ask('PM2.5로 보여주세요.', march)
    assert wrong['result'] is None
    assert ask('2025년', wrong)['result'] is None
    confirmed = ask('PM10으로 조회해줘', wrong)
    assert len(confirmed['result']['tables'][MEASUREMENTS]) == 1
    recent = ask('2026년 관측만 보여줘', state)
    assert recent['result'] is None
    assert '확보한 자료에서 찾지 못했습니다' in recent['messages'][-1]['content']
    invalid = ask('2025년 2월 31일로 보여줘', state)
    assert invalid['result'] is None and ask('PM10으로 조회해줘', invalid)['result'] is None
    both = ask('PM10과 PM2.5 관측을 같이 보여줘', state)['result']
    assert 'PM2.5 관측은 별도 자료' in both['summary']


def test_lookup_retains_named_road_on_region_reply_and_keeps_directions_separate():
    pending = ask('우치로 2025~2026년 재비산 PM10 관측을 보여줘')
    assert pending['result'] is None and pending['fields']['road'] == '우치로'
    found = ask('광주 북구입니다.', pending)['result']
    assert [row['관측 건수'] for row in found['tables'][SUMMARY]] == [4,5]
    assert found['tables'][REGISTRATIONS] == []
    result = ask('서울 강남구 2025년 영동대로 관측 보여줘')['result']
    assert sorted(row['관측 건수'] for row in result['tables'][SUMMARY]) == [1,9]
    assert '측정 범위는' not in result['summary']


def test_unsupported_road_and_region_do_not_use_another_sites_readings():
    for text in ('대구 북구 2025년 우치로 도로 재비산 PM10 관측', '서울 강남구 가상대로 2025년 재비산 PM10 관측'):
        state = ask(text)
        assert state['route'] == 'road_observation' and state['result'] is None
    prior = ask(ROAD)
    other = ask('서울 강남구 경유버스 교체에 예산 20억원을 쓰면 얼마나 지원할 수 있어요?', prior)
    assert other['route'] != 'road_observation'
    assert ask('청주시에서 도로청소에 2억을 추가했는데 청소한 길이와 농도 변화를 연도별로 볼 수 있나요?')['route'] != 'road_observation'
    assert ask('봄철 황사와 도로 먼지 관측을 어떤 자료에서 확인하죠?')['route'] != 'road_observation'


def test_duplicate_matches_and_wrong_direction_do_not_create_a_followup_pair():
    before = dict(road='도로', origin='1', destination='2', date='2025-03-24', time='10:00', pm10_ug_m3=278)
    opposite = dict(before, origin='2', destination='1', date='2025-03-25', pm10_ug_m3=9)
    event = dict(road='도로', measured_on='2025-03-24', pm10_ug_m3=278, notice_at='2025-03-24 11:00',
                 planned_at=None, completed_at='2025-03-24 12:00', source='https://example.invalid', quarter='2025-Q1', page=1, row=1)
    segments = {('도로','1','2'):[before], ('도로','2','1'):[opposite]}
    joined, = _registered_pairs(segments, [event])
    assert joined['첫 후속 관측'] is None
    segments[('도로','2','1')].insert(0,dict(before, origin='2', destination='1'))
    assert list(_registered_pairs(segments, [event])) == []


def test_verified_alert_table_has_original_references_for_all_selected_quarters():
    data = road_cleaning_alerts._load(road_cleaning_alerts.BUNDLE/'registered-actions.json')
    assert len(data['alerts']) == 336
    assert all(len(source['sha256']) == 64 and source['url'].startswith('https://www.cleanroad.or.kr/') for source in data['sources'])
    assert [source['rows'] for source in data['sources']] == [180,8,12,13,88,30,5]


def test_direct_observation_screen_has_chart_action_table_and_reports(monkeypatch):
    from clicomap.dashboard import conversation_workspace as ui

    monkeypatch.setattr(ui, '_resources', lambda: (catalogue(), []))
    monkeypatch.setattr(ui, '_settings', lambda: (None, False))
    monkeypatch.setattr(ui, 'browser_profile', lambda: None)
    app = AppTest.from_string('from clicomap.dashboard.conversation_workspace import render\nrender()', default_timeout=30).run()
    app.chat_input(key='cw_message').set_value(ROAD).run()
    assert not app.exception
    assert app.session_state['cw_view'] == '결과'
    assert [tab.label for tab in app.tabs] == ['관측 시계열', '알림·조치', '출처·비교 범위']
    assert any('2025-03-24 21:00' in table.value.to_string() for table in app.dataframe)
    assert len(app.get('download_button')) == 3
