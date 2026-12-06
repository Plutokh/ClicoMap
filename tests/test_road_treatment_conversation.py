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
MATERIAL_QUESTION = ('광주 북구입니다. 대기오염 민원도로 12km 중 일부만 먼지저감제를 뿌릴 수 있습니다. '
                     '도로 면적, 약품 단가, 반복 살포 간격이 비용에 들어가는 순서를 알고 싶어요.')
MATERIAL_INPUT = '두 안의 실제 살포 폭은 6m, 살포량은 0.2L/m², 약품 단가 200원/L로 가정해줘.'


def catalog():
    return {**resources(), 'regions': [dict(code='29170', name='광주광역시 북구'), dict(code='26440', name='부산광역시 강서구')]}


def ask(question, previous=None, **kwargs):
    return respond(previous, question, catalog(), today='2026-11-12', **kwargs)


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


def test_combined_road_schedule_is_confirmed_by_ai_and_tied_to_first_record(monkeypatch):
    from clicomap.assistant import provider
    from clicomap.assistant.grounded_reply import applied_ai_inputs
    from clicomap.reporting.calculation_record import build

    calls = []

    def choose(_, payload, schema, **kwargs):
        calls.append(payload)
        ids = [row['id'] for row in payload['source_inputs']]
        return {'input_ids': ids[1:] if len(calls) == 1 else ids}

    monkeypatch.setattr(provider, 'request_json', choose)
    initial = ask(QUESTION)
    question = '약제 유효 기간은 2일. A안 같은 구간에서 1일차, 3일차, 5일차, B안 1일차에 살포해줘'
    state = ask(question, initial, use_llm=True, config=object())
    assert '누락된 ID' in calls[1]['validation_feedback']
    assert applied_ai_inputs(state) == 4
    assert state['fields']['A']['days'] == [1,3,5]
    assert state['fields']['B']['days'] == [1]
    state = ask(COST, state)
    state = ask(EFFECT, state)
    options = state['result']['tables']['대안별 작업과 효과']
    assert [(row['유효 거리·일(km·일)'], row['PM10 조건부 감축(kg)'], row['PM2.5 조건부 감축(kg)'])
            for row in options] == [('24', '14.4', '2.4')]*2
    applied, equations, results = build(state['result'])
    assert '1, 3, 5일차 · 같은 구간' in applied[1].expression
    assert 'A안 4×6 = 24 · B안 12×2 = 24 km·일' in [row.expression for row in equations]
    assert next(row.expression for row in results if row.label == '입력 비용 합계') == 'A안 780,000 · B안 580,000 원'
    assert next(row.expression for row in results if row.label == 'PM2.5 조건부 감축') == 'A안 2.4 · B안 2.4 kg'


def test_road_incomplete_ai_edit_is_not_run_with_local_defaults(monkeypatch):
    from clicomap.assistant import provider
    from clicomap.assistant.grounded_reply import applied_ai_inputs

    monkeypatch.setattr(provider, 'request_json', lambda *args, **kwargs: {'input_ids': []})
    prior = ask(PERIOD, ask(QUESTION))
    state = ask(SCHEDULE, prior, use_llm=True, config=object())
    assert state['result'] is None and state['fields'] == prior['fields']
    assert state['extraction']['interpreter'] == 'llm_rejected' and applied_ai_inputs(state) == 0


def test_road_cost_correction_uses_the_replacement_and_rejects_a_range():
    state = ask(COST, ask(QUESTION))
    updated = ask('회당 별도 출동비 10만 원에서 12만 원으로 바꿔줘.', state)
    assert updated['fields']['per_visit_krw'] == 120_000
    assert updated['result']['tables']['대안별 작업과 효과'][0]['입력 비용 합계(원)'] == 840_000
    pending = ask('회당 출동비는 10만원에서 12만원 사이야.', updated)
    assert pending['result'] is None and pending['fields'] == updated['fields']


def test_material_question_preserves_context_and_compares_repeated_area_and_schedule(monkeypatch):
    from clicomap.assistant import provider
    from clicomap.assistant.grounded_reply import applied_ai_inputs
    from clicomap.reporting.calculation_record import build

    def choose(_, payload, schema, **kwargs):
        assert all(row['quote'] in payload['question'] for row in payload['source_inputs'])
        return {'input_ids': [row['id'] for row in payload['source_inputs']]}

    monkeypatch.setattr(provider, 'request_json', choose)
    settings = dict(use_llm=True, config=object())
    state = ask(MATERIAL_QUESTION, **settings)
    assert state['route'] == 'road_treatment' and state['fields']['total_km'] == 12
    assert '실제 살포 폭(m)' in state['clarification']['prompt'] and '리터당 단가' in state['clarification']['prompt']
    assert applied_ai_inputs(state) == 1
    state = ask('A안 4km 3회, B안 12km 1회', state, **settings)
    state = ask(PERIOD, state, **settings)
    state = ask('A안은 같은 구간 1일차 시작, 2일 간격. B안은 1일차.', state, **settings)
    assert applied_ai_inputs(state) == 3
    assert state['fields']['A']['schedule_rule'] == {'start_day': 1, 'interval_days': 2}
    state = ask(MATERIAL_INPUT, state, **settings)
    assert applied_ai_inputs(state) == 3
    validate_result(state['result'])
    saved = state['result']['tables']['대안별 작업과 효과']
    assert [(row['반복 포함 살포 면적(m²)'], row['약품 사용량(L)'], row['약품비(원)']) for row in saved] == [(72_000, 14_400, 2_880_000)]*2
    daily = state['result']['tables']['일차별 살포·유효 거리']
    assert [row['일차'] for row in daily if row['대안'] == 'A안' and row['약품 사용량(L)']] == [1, 3, 5]
    assert sum(row['약품비(원)'] for row in daily if row['대안'] == 'A안') == 2_880_000
    prior = state
    state = ask('A안만 1일 간격으로 바꿔줘.', state, **settings)
    assert state['result']['tables']['대안별 작업과 효과'][0]['유효 거리·일(km·일)'] == '16'
    assert prior['result']['tables']['대안별 작업과 효과'][0]['유효 거리·일(km·일)'] == '24'
    assert state['result']['tables']['대안별 작업과 효과'][0]['약품비(원)'] == 2_880_000
    inputs, equations, results = build(state['result'])
    assert any('1, 2, 3일차' in entry.expression for entry in inputs)
    assert any('14,400×200 = 2,880,000' in entry.expression for entry in equations)
    assert any('2,880,000' in entry.expression for entry in results)


def test_material_and_work_cost_totals_wait_for_scope_and_avoid_double_counting():
    state = ask(COST, ask(MATERIAL_INPUT, ask(QUESTION)))
    assert '포함되는지 확인' in state['result']['summary']
    for row in state['result']['tables']['대안별 작업과 효과']:
        assert row['약품비(원)'] == 2_880_000 and '입력 비용 합계(원)' not in row
    conflict = ask('km당 작업비에는 약품비가 포함입니다.', state)
    assert '거리 작업비보다 큽니다' in conflict['result']['summary']
    assert all('비용 확인' in row and '입력 비용 합계(원)' not in row for row in conflict['result']['tables']['대안별 작업과 효과'])
    included = ask('km당 작업비를 30만원으로 바꿔줘.', conflict)
    assert [row['입력 비용 합계(원)'] for row in included['result']['tables']['대안별 작업과 효과']] == [3_900_000, 3_700_000]
    separate = ask('km당 작업비는 약품비를 제외합니다.', included)
    assert [row['입력 비용 합계(원)'] for row in separate['result']['tables']['대안별 작업과 효과']] == [6_780_000, 6_580_000]
    validate_result(included['result'])
    validate_result(separate['result'])


def test_incomplete_material_edits_and_unknown_first_day_remain_explicit():
    state = ask(QUESTION)
    width = ask('실제 살포 폭은 6m로 볼게요.', state)
    row = width['result']['tables']['대안별 작업과 효과'][0]
    assert row['반복 포함 살포 면적(m²)'] == 72_000 and '약품 사용량(L)' not in row
    loaded = ask('m²당 0.2L로 볼게요.', width)
    assert loaded['result']['tables']['대안별 작업과 효과'][0]['약품 사용량(L)'] == 14_400
    missing_start = ask('A안 2일 간격, B안 1일차', loaded)
    assert missing_start['result'] is None and 'A안의 첫 살포 일차' in missing_start['clarification']['prompt']
    assert missing_start['fields'] == loaded['fields']


def test_measured_per_pass_areas_can_differ_and_partial_totals_stay_unpublished():
    from clicomap.reporting.calculation_record import build

    initial = ask(COST, ask(QUESTION))
    partial = ask('A안 회당 살포 면적은 25,000.5㎡, 살포량은 0.2L/m², 약품 단가 200원/L. '
                  'km당 작업비는 약품비를 제외합니다.', initial)
    a, b = partial['result']['tables']['대안별 작업과 효과']
    assert a['반복 포함 살포 면적(m²)'] == 75_001.5
    assert '약품비(원)' not in b and '입력 비용 합계(원)' not in a
    assert any('면적 확인 필요' in row.expression for row in build(partial['result'])[2])
    complete = ask('B안 회당 살포 면적은 60,000㎡입니다.', partial)
    a, b = complete['result']['tables']['대안별 작업과 효과']
    assert a['약품비(원)'] == pytest.approx(3_000_060) and b['약품비(원)'] == 2_400_000
    assert [a['입력 비용 합계(원)'], b['입력 비용 합계(원)']] == pytest.approx([3_780_060, 2_980_000])
    assert '입력 면적 60,000 m²/회' in build(complete['result'])[0][2].expression
    bad = ask('살포량은 0.2kg/m², 약품 단가 300원/L로 바꿔줘.', complete)
    assert bad['result'] is None and bad['fields'] == complete['fields']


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


def test_cacl2_reference_fills_duration_and_dose_without_inventing_local_emissions_or_cost():
    from clicomap.reporting.calculation_record import build

    initial=ask('실제 살포 폭은 6m입니다.',ask(SCHEDULE,ask(QUESTION)))
    state=ask('염화칼슘 국내 실증 참고값으로 비교해줘.',initial)
    result=state['result']
    validate_result(result)
    assert 'duration' not in state['fields']
    assert state['fields']['region'] == initial['fields']['region']
    assert result['document']['treatment_reference']['used_for_duration'] is True
    rows=result['tables']['대안별 작업과 효과']
    assert [row['염화칼슘 필요량(kg)'] for row in rows]==[1440,1440]
    assert all('PM10 조건부 감축(kg)' not in row and '약품 사용량(L)' not in row and '약품비(원)' not in row for row in rows)
    assert [row['유효 거리·일(km·일)'] for row in result['tables']['공개 참고 약효 민감도']]==['12','12','16','24']
    inputs,equations,outputs=build(result)
    assert any('20 g/m² · 국내 도로 실증' in row.expression for row in inputs)
    assert any('72,000 × 20 ÷ 1,000 = 1,440' in row.expression for row in equations)
    assert any('A안 16 · B안 24' in row.expression for row in outputs)
    override=ask('약제 유효 기간은 3일로 해줘.',state)
    assert not override['result']['document']['treatment_reference']['used_for_duration']
    assert '공개 참고 약효 민감도' not in override['result']['tables']
    observed=ask('실측 자료만 써줘.',state)
    assert 'treatment_reference' not in observed['fields'] and '유효 기간 필요' in observed['result']['tables']['대안별 작업과 효과'][0]['유효 거리·일(km·일)']


def test_public_goods_payment_can_estimate_material_only_and_respects_observed_and_user_inputs():
    from clicomap.planning.road_treatment_reference import COST_COLUMN
    from clicomap.reporting.calculation_record import build

    initial = ask(SCHEDULE, ask(QUESTION))
    need_choice = ask('약품비도 공개 조달 단가로 비교해줘.', initial)
    assert need_choice['clarification'] and need_choice['fields'] == initial['fields']
    base = ask('실제 살포 폭은 6m입니다.', initial)
    base = ask('염화칼슘 국내 실증 참고값으로 비교해줘.', base)
    state = ask('약품비는 구리시 납품 단가를 적용해줘.', base)
    result = state['result']
    validate_result(result)
    expected = 1440 * 44_842_980 / 215_000
    rows = result['tables']['대안별 작업과 효과']
    assert [row[COST_COLUMN] for row in rows] == pytest.approx([expected]*2)
    assert all('입력 비용 합계(원)' not in row and 'PM10 조건부 감축(kg)' not in row for row in rows)
    daily = result['tables']['일차별 살포·유효 거리']
    assert sum(row[COST_COLUMN] for row in daily if row['대안'] == 'A안') == pytest.approx(expected)
    inputs, equations, outputs = build(result)
    assert '44,842,980원 / 215,000kg' in inputs[1].expression
    assert '1,440 × (44,842,980 ÷ 215,000)' in equations[1].expression
    assert '300,343.68' in outputs[1].expression
    assert '구리시 · 제설용 염화칼슘' in exports(result)['html']
    observed = ask('실측 자료만 써줘.', state)
    assert 'treatment_price_reference' not in observed['fields']
    assert COST_COLUMN not in observed['result']['tables']['대안별 작업과 효과'][0]
    override = ask(MATERIAL_INPUT, state)
    assert 'treatment_price_reference' not in override['fields']
    assert override['result']['tables']['대안별 작업과 효과'][0]['약품비(원)'] == 2_880_000


def test_scheduled_unknown_overlap_is_bounded_by_total_road_length():
    fields = dict(total_km=12, duration=2, A=dict(km=5, visits=3, days=[1,1,2]), B=dict(km=12,visits=1,days=[1]))
    result = compare(fields)
    assert [row['coverage_km'] for row in result['A']['daily']] == [[5,10],[5,12],[5,5]]
    assert result['A']['coverage_km_days'] == [15,27]
    fields['A']['segment_relation'] = 'disjoint'
    with pytest.raises(ValueError, match='도로 전체 길이'):
        compare(fields)


@pytest.mark.parametrize('correction', ('A안 일정: 1일차, 2일차.', '약제 유효 기간은 -2일입니다.',
                                         '약제 유효 기간은 2일에서 1일로 바꿔줘.', 'A안 km당 살포비 4만 원',
                                         'A안 1일차부터 3일차까지. B안 1일차.', '살포일은 1일차로 해줘'))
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
