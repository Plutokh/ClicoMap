import json

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from clicomap.assistant.policy_effect_validation_question import try_respond
from clicomap.data_access.boryeong_shutdown import BUNDLE, CASE_ID, QUESTION, load, load_wind
from clicomap.reporting.calculation_record import build as calculation_columns
from clicomap.reporting.policy_effect_validation import build, validate_result
from scripts.research.build_boryeong_shutdown import estimate
from scripts.research.build_boryeong_wind import sectors


def test_fixed_station_inputs_reproduce_holdout_and_placebo_without_target_leakage():
    protocol, published, recorded = load()
    data = pd.read_csv(BUNDLE / 'inputs.csv', index_col='date', parse_dates=['date'])
    rebuilt, baseline = estimate(data, protocol)
    assert recorded['evaluation'] == rebuilt['evaluation']
    assert rebuilt['effect']['observed_minus_without'] == pytest.approx(recorded['effect']['observed_minus_without'])
    assert rebuilt['effect']['placebo_sensitivity'] == pytest.approx(recorded['effect']['placebo_sensitivity'])
    assert recorded['effect']['placebo_sensitivity'][0] < 0 < recorded['effect']['placebo_sensitivity'][1]
    assert recorded['evaluation']['applied']['days'] == 54
    assert recorded['placebo']['false_positive_windows'] == 9 and len(recorded['placebo']['windows']) == 13
    assert published['daily_generation_mwh'] is None and published['daily_stack_mass_tonnes'] is None

    data.loc['2018-05-01':'2018-06-30', 'observed'] += 20
    data.loc['2018-10-01':'2018-12-31', 'observed'] += 10
    heldout_changed, refit = estimate(data, protocol)
    pd.testing.assert_frame_equal(baseline[['without', 'applied']], refit[['without', 'applied']])
    assert heldout_changed['effect']['observed_minus_without'] == pytest.approx(recorded['effect']['observed_minus_without'] + 20)


def test_boryeong_query_keeps_other_years_and_future_planning_out_of_historical_route():
    state = try_respond(None, '2018년 보령 석탄화력 가동 중단 효과 알려줘')
    result = state['result']
    validate_result(result)
    assert state['view_request'] == '결과' and result['document']['selected'] == CASE_ID
    assert '순효과를 분리하기 어렵습니다' in result['summary']
    assert try_respond(None, '2019년 보령화력 가동중단을 검증해줘') is None
    assert try_respond(None, '보령화력 가동중단을 내년에 하면 얼마나 줄어?') is None
    assert any('관측 − 미시행' in col.label for col in calculation_columns(result)[1])


def test_first_result_shows_three_dated_series_and_detail_keeps_the_placebo_separate():
    app = AppTest.from_string(
        'from clicomap.dashboard.policy_effect_validation import render\n'
        'from clicomap.data_access.boryeong_shutdown import CASE_ID, QUESTION\n'
        'from clicomap.reporting.policy_effect_validation import build\nrender(build(QUESTION, CASE_ID))',
        default_timeout=25,
    ).run()
    assert not app.exception
    assert any('순효과 판단 보류' in item.value and '13주 중 9주' in item.value for item in app.markdown)
    graph = next(node for node in app.get('plotly_chart') if node.key == 'cw_boryeong_shut_chart')
    observed, without, applied = json.loads(graph.proto.spec)['data']
    assert observed['x'] == without['x'] == applied['x']
    assert len(without['x']) == 122
    assert all(value is None for value in applied['y'][:61]) and applied['y'][61] is not None
    case = build(QUESTION, CASE_ID)['document']['cases'][CASE_ID]
    assert without['y'][61] == case['rows'][61]['without']
    app.button(key='cw_boryeong_shut_open').click().run()
    assert not app.exception and any('유효 시간' in node.value for node in app.code)
    assert any(node.key == 'cw_boryeong_shut_placebos' for node in app.get('plotly_chart'))
    assert any('풍향 보정 **4.56' in caption.value for caption in app.caption)
    app.button(key='cw_boryeong_shut_wind_open').click().run()
    assert not app.exception
    assert '3–4월 -3.27, 5월 -0.81, 6월 +1.72' in next(
        item.value for item in app.markdown if '3–4월 -3.27' in item.value)
    assert '풍향 보정 = max(0' in next(item.value for item in app.code if '풍향 보정' in item.value)
    observed_pairs_chart = next(node for node in app.get('plotly_chart') if node.key == 'cw_boryeong_wind_pair_chart')
    assert len(json.loads(observed_pairs_chart.proto.spec)['data'][0]['x']) == 2
    app.radio(key='cw_boryeong_wind_pair_source').set_value('ERA5 재분석').run()
    era_chart = next(node for node in app.get('plotly_chart') if node.key == 'cw_boryeong_wind_pair_chart')
    assert [len(item['x']) for item in json.loads(era_chart.proto.spec)['data']] == [20, 17]
    app.button(key='cw_docked_panel_close').click().run()
    assert not app.exception and not any(node.key == 'cw_boryeong_wind_pair_chart' for node in app.get('plotly_chart'))


def test_wind_comes_from_direction_and_compares_only_simultaneous_opposite_exposure():
    spec, result, daily, pairs = load_wind()
    wind = pd.DataFrame({'from_deg': [300, 130, 225, 300, None], 'speed_ms': [3, 2, 2, 0.2, 4]})
    classified = sectors(wind, result['geometry'], spec)
    assert classified['target_downwind'].tolist() == [True, False, False, False, False]
    assert classified['target_upwind'].tolist() == [False, True, False, False, False]
    assert classified['usable'].tolist() == [True, True, True, True, False]

    held = result['daily']['holdout']
    assert held['days'] == 54
    assert held['mae']['without'] < held['mae']['wind_adjusted'] < held['mae']['fixed']
    assert result['daily']['holdout_improvement_interval'][0] < 0 < result['daily']['holdout_improvement_interval'][1]
    assert all(float(row['fraction']) == pytest.approx(int(row['aligned_hours']) / int(row['wind_hours']))
               for row in daily if row['fraction'])
    match = [row for row in pairs if row['wind_source'] == 'isd' and '2018-05-01' <= row['date'] <= '2018-06-30']
    assert len(match) == 2 and sum(map(lambda row: int(row['slots']), match)) == 4
