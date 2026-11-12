from copy import deepcopy

import pytest
from streamlit.testing.v1 import AppTest

from clicomap.assistant.conversation import exports, respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.planning.road_treatment import compare
from portfolio_support import resources


QUESTION = ('광주 북구입니다. 대기오염 민원도로 12km 중 일부만 먼지저감제를 뿌릴 수 있습니다. '
            '4km를 세 번 처리하는 안과 12km를 한 번 처리하는 안을 비교해주세요.')
PERIOD = '약제는 처음 2일만 효과가 있다고 가정해주세요.'
SCHEDULE = 'A안 일정: 1일차, 2일차, 3일차, A안은 같은 구간. B안 일정: 1일차.'
COST = 'km당 살포비 4만 원, 회당 별도 출동비 10만 원으로 계산해줘.'
EFFECT = 'PM10 기준 배출량 2kg/km/일, PM10 저감률을 30%, PM2.5 기준 배출량 0.4kg/km/일, PM2.5 저감률 25%로 가정해줘.'


def catalog():
    return {**resources(), 'regions': [dict(code='29170', name='광주광역시 북구'), dict(code='26440', name='부산광역시 강서구')]}


def ask(question, previous=None):
    return respond(previous, question, catalog(), today='2026-11-12')


def test_distance_and_coverage_are_separate_until_actual_treatment_dates():
    initial = ask(QUESTION)
    assert initial['route'] == 'road_treatment'
    assert initial['fields']['region'] == '29170'
    assert [row['value'] for row in initial['result']['metrics']] == [12, 12]
    assert '며칠 지속' in initial['result']['summary']
    bounded = ask(PERIOD, initial)
    assert [row['유효 거리·일(km·일)'] for row in bounded['result']['tables']['대안별 작업과 효과']] == ['8~24', '24']
    assert '기준 배출량과 약제 저감률' in bounded['result']['summary']
    assert bounded['result']['tables']['일차별 살포·유효 거리'] == []
    exact = ask(SCHEDULE, bounded)
    assert exact['fields']['region'] == '29170'
    assert [row['유효 거리·일(km·일)'] for row in exact['result']['tables']['대안별 작업과 효과']] == ['16', '24']
    rows = exact['result']['tables']['일차별 살포·유효 거리']
    assert [r['유효 거리 하한(km)'] for r in rows if r['대안'] == 'A안'] == [4,4,4,4]
    assert [r['유효 거리 상한(km)'] for r in rows if r['대안'] == 'B안'] == [12,12,0,0]


def test_same_length_wording_preserves_segment_relation_without_reasking():
    initial = ask(QUESTION.replace('4km를', '같은 4km를'))
    assert initial['fields']['A']['segment_relation'] == 'same'
    dated = ask('A안 일정: 1일차, 2일차 및 3일차. B안 일정: 1일차.', ask(PERIOD, initial))
    assert dated['result']['tables']['대안별 작업과 효과'][0]['유효 거리·일(km·일)'] == '16'


def test_cost_and_two_species_replay_and_remove_unverified_effects_on_request():
    state = None
    for question in (QUESTION, PERIOD, SCHEDULE, COST, EFFECT):
        state = ask(question, state)
        assert state['result'] is not None, state['messages'][-1]['content']
    result = state['result']
    validate_result(result)
    a, b = result['tables']['대안별 작업과 효과']
    assert a['입력 비용 합계(원)'] == 780_000 and b['입력 비용 합계(원)'] == 580_000
    assert [row['PM10 조건부 감축(kg)'] for row in (a, b)] == ['9.6', '14.4']
    assert [row['PM2.5 조건부 감축(kg)'] for row in (a, b)] == ['1.6', '2.4']
    assert all('실제 지급 미검증' in row['basis'] for row in result['inputs'] if row['unit'] in ('원/km','원/회'))
    assert '일차별 살포·유효 거리' in exports(result)['html']
    changed = deepcopy(result)
    changed['tables']['일차별 살포·유효 거리'][0]['유효 거리 하한(km)'] = 40
    with pytest.raises(ValueError, match='일치하지 않습니다'):
        validate_result(changed)
    observed = ask('약제 효과는 실측 자료만 사용해줘.', state)
    assert 'PM10 조건부 감축(kg)' not in observed['result']['tables']['대안별 작업과 효과'][0]
    assert '실측 효과 자료' in observed['result']['summary']
    assert 'duration' not in observed['fields']


def test_scheduled_unknown_overlap_is_bounded_by_total_road_length():
    fields = dict(total_km=12, duration=2, A=dict(km=5, visits=3, days=[1,1,2]), B=dict(km=12,visits=1,days=[1]))
    result = compare(fields)
    assert [row['coverage_km'] for row in result['A']['daily']] == [[5,10],[5,12],[5,5]]
    assert result['A']['coverage_km_days'] == [15,27]
    fields['A']['segment_relation'] = 'disjoint'
    with pytest.raises(ValueError, match='도로 전체 길이'):
        compare(fields)


@pytest.mark.parametrize('correction', ('A안 일정: 1일차, 2일차.', '약제 유효 기간은 -2일입니다.',
                                         '약제 유효 기간은 2일에서 1일로 바꿔줘.', 'A안 km당 살포비 4만 원'))
def test_unclear_or_invalid_changes_do_not_publish_old_results_as_new(correction):
    base = ask(PERIOD, ask(QUESTION))
    updated = ask(correction, base)
    assert updated['clarification'] and updated['result'] is None
    assert updated['fields'] == base['fields']


def test_observation_siting_and_pavement_transfer_return_source_bound_explanations():
    sensor = ask('학교 측정기와 현장 측정기 높이가 달라서 비교 가능한지 알고 싶어요.')
    assert sensor['explanation']['card'] == 'paired_sensor_comparability'
    assert 'guide-siting-and-installing-air-sensors' in sensor['messages'][-1]['content']
    treatment = ask('먼지저감제 시험 구간 자료를 다른 포장 종류에도 적용할 수 있나요?')
    assert treatment['explanation']['card'] == 'road_treatment_transfer'
    assert 'keco.or.kr' in treatment['messages'][-1]['content']


def test_application_keeps_road_table_and_download_visible_across_followup(monkeypatch):
    from clicomap.dashboard import conversation_workspace as ui

    monkeypatch.setattr(ui, '_resources', lambda: (catalog(), []))
    monkeypatch.setattr(ui, '_settings', lambda: (None, False))
    monkeypatch.setattr(ui, 'browser_profile', lambda: None)
    app = AppTest.from_string('from clicomap.dashboard.conversation_workspace import render\nrender()', default_timeout=30).run()
    for question in (QUESTION, PERIOD, SCHEDULE):
        app.chat_input(key='cw_message').set_value(question).run()
        assert not app.exception
        assert app.session_state['cw_view'] == '결과'
    assert [tab.label for tab in app.tabs] == ['대안 비교', '일차별 계산', '공개 관측', '근거와 가정']
    assert any('16' in data.value.to_string() for data in app.dataframe)
    assert len(app.get('download_button')) == 3

    from clicomap.data_access.road_dust_observations import by_segment

    segment = next(key for key in by_segment('29170') if key[0] == '우치로')
    before = app.session_state['cw_state']['result']['seal']
    app.selectbox(key='cw_road_observed_29170').select(segment).run()
    assert not app.exception
    assert any('2026-02-04' in data.value.to_string() and '75.0' in data.value.to_string() for data in app.dataframe)
    assert app.session_state['cw_state']['result']['seal'] == before


def test_keco_raw_archive_reproduces_and_groups_only_matching_directions():
    from clicomap.data_access.road_dust_observations import BUNDLE, by_segment
    from scripts.research.build_road_observations import build, encode

    assert encode(build(BUNDLE/'public-pages.zip')) == (BUNDLE/'observations.json').read_bytes()
    gwangju, seoul = (by_segment(region) for region in ('29170', '11680'))
    assert sum(map(len, gwangju.values())) == 43
    assert sum(map(len, seoul.values())) == 182
    assert sorted(len(rows) for key, rows in seoul.items() if key[0] == '영동대로') == [1,9]
    uchiro, = (rows for key, rows in gwangju.items() if key[0] == '우치로')
    assert [row['pm10_ug_m3'] for row in uchiro] == [68,11,7,4,19,75,4,5,2]
