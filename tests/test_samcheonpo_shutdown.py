import json

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from clicomap.assistant.policy_effect_validation_question import try_respond
from clicomap.data_access import boryeong_shutdown, samcheonpo_shutdown
from clicomap.reporting.policy_effect_validation import validate_result
from scripts.research.build_boryeong_shutdown import estimate
from scripts.research.audit_samcheonpo_dispatch import scores


def test_daily_accounts_reserve_zero_for_observations_and_keep_holdout_out_of_fit():
    spec, fact, result, days, _ = samcheonpo_shutdown.load()
    assert fact['period_emission_reduction_tonnes']['pm25_equivalent'] == 474
    monthly = result['operation']['monthly'][2:6]
    assert len(monthly) == 4 and all(row['unit_1_mwh'] == row['unit_2_mwh'] == 0 < row['units_3_to_6_mwh']
                                     for row in monthly)
    assert all(row[key]['record_count'] == 0 for row in result['operation']['operator_availability']
               for key in ('generation', 'emissions'))
    assert sum(row['scheduled_shutdown'] == 'True' for row in days) == 122
    assert all(row['unit_1_daily_generation_mwh'] == row['daily_stack_nox_kg'] == '' for row in days)

    source = pd.read_csv(samcheonpo_shutdown.BUNDLE / 'inputs.csv', parse_dates=['date'], index_col='date')
    before, initial = estimate(source, spec)
    source.loc['2018-05-01':'2018-06-30', 'observed'] += 20
    after, modified = estimate(source, spec)
    pd.testing.assert_frame_equal(initial[['without', 'applied']], modified[['without', 'applied']])
    assert before['applied_shift'] == pytest.approx(result['daily']['fixed_shift'])
    assert before['applied_shift'] == after['applied_shift']


def test_audited_pair_sample_and_both_sites_have_no_heldout_accuracy_gain():
    _, _, samcheonpo, _, _ = samcheonpo_shutdown.load()
    _, boryeong, _, _ = boryeong_shutdown.load_wind()
    case = samcheonpo['daily']['holdout']
    assert case['days'] == 58 and boryeong['daily']['holdout']['days'] == 54
    assert case['mae']['without'] == case['mae']['wind_adjusted'] < case['mae']['fixed']
    sampled = samcheonpo['pairs']['isd']['target_downwind']
    assert sampled['early_days'] == 5 and sampled['holdout']['matched_days'] == 3
    assert sampled['holdout']['mae']['adjusted'] is None
    aligned = samcheonpo['pairs']['era5']['target_downwind']['holdout']
    assert aligned['matched_days'] == 14 and aligned['mae']['without'] == aligned['mae']['adjusted']


def test_proxy_coverage_changes_the_evaluation_sample_but_preserves_the_conclusion():
    report, days = samcheonpo_shutdown.load_dispatch_audit()
    assert report['screening_months'] == ['2018-02', '2018-03', '2018-04']
    assert report['reserved_months'] == ['2018-05', '2018-06', '2018-07']
    assert report['classification'].startswith('inferred_')
    assert report['unverified_daily_stack_mass']
    assert [unit['code'] for unit in report['units']] == ['IJ191', 'IJ192']
    complete = [day for day, row in days.items()
                if all(int(row[f'unit_{unit}_slots']) == report['slots_per_day'] for unit in (1, 2))]
    assert len(complete) == report['complete_policy_days'] == 101
    assert all(float(row[f'unit_{unit}_maximum_mw']) == 0 for row in days.values() for unit in (1, 2))

    bundle = samcheonpo_shutdown.BUNDLE
    held = scores(pd.read_csv(bundle / 'daily.csv'), pd.read_csv(bundle / 'pairs.csv'), complete)
    assert held == report['holdout']
    assert held['daily_days'] == 45 and held['era5_downwind_days'] == 10
    assert held['daily_mae']['without'] == held['daily_mae']['wind_adjusted']
    assert held['era5_downwind_mae']['without'] == held['era5_downwind_mae']['adjusted']


def test_chronology_excludes_evaluation_and_later_observations_from_calibration():
    spec, _, samcheonpo, _, _ = samcheonpo_shutdown.load()
    _, boryeong, _, _ = boryeong_shutdown.load_wind()
    chronology = samcheonpo_shutdown.load_chronology(samcheonpo, boryeong, spec)
    for key, count in (('boryeong', 54), ('samcheonpo', 58)):
        row = chronology['cases'][key]
        assert row['holdout']['days'] == row['outside_baseline_range_days'] == count
        mae = row['holdout']['mae']
        assert mae['fixed'] < mae['wind_adjusted'] < mae['without']
    assert chronology['cases']['samcheonpo']['downwind']['isd']['mae']['adjusted'] is None

    raw = pd.read_csv(samcheonpo_shutdown.BUNDLE / 'inputs.csv', index_col='date', parse_dates=['date'])
    january_february = {**spec, 'baseline_fit': chronology['baseline_fit']}
    statistics, prediction = estimate(raw, january_february)
    raw.loc['2018-05-01':, 'observed'] += 100
    changed, repeated = estimate(raw, january_february)
    assert changed['coefficients'] == statistics['coefficients']
    assert changed['applied_shift'] == statistics['applied_shift']
    pd.testing.assert_series_equal(repeated['without'], prediction['without'])


def test_questions_route_both_sites_to_the_same_validation_and_keep_other_years_separate():
    samcheonpo = try_respond(None, '2018년 삼천포 가동중단 효과와 풍향을 검증해줘')
    validate_result(samcheonpo['result'])
    combined = try_respond(None, samcheonpo_shutdown.QUESTION)
    assert combined['fields']['validation_case'] == samcheonpo_shutdown.CASE_ID
    boryeong = try_respond(None, boryeong_shutdown.QUESTION)
    assert try_respond(boryeong, '삼천포랑 비교해줘')['fields']['validation_case'] == samcheonpo_shutdown.CASE_ID
    assert try_respond(None, '2019년 삼천포 가동중단 효과를 검증해줘') is None
    assert try_respond(None, '삼천포화력 가동중단을 내년에 하면 효과가 얼마나 돼?') is None
    ledger_question = ('월별 발전량이 0으로 확인된 삼천포 2018년 3~6월 사례를 검증해줘. '
                       '일별 가동·굴뚝 배출과 상풍·하풍 관측을 연결하고 보령과 비교해줘.')
    request = try_respond(None, ledger_question)
    assert request['fields']['validation_case'] == samcheonpo_shutdown.CASE_ID
    validate_result(request['result'])
    assert try_respond(None, '삼천포 화력의 2019년 일별 가동과 굴뚝 배출을 검증해줘') is None


def test_comparison_renders_both_sites_and_distinguishes_monthly_values_from_daily_gaps():
    app = AppTest.from_string(
        'from clicomap.dashboard.policy_effect_validation import render\n'
        'from clicomap.data_access.boryeong_shutdown import CASE_ID, QUESTION\n'
        'from clicomap.reporting.policy_effect_validation import build\nrender(build(QUESTION, CASE_ID))',
        default_timeout=35,
    ).run()
    app.button(key='cw_boryeong_shut_compare').click().run()
    assert not app.exception
    table = next(item.value for item in app.dataframe if '발전소' in item.value.columns)
    assert table['발전소'].tolist() == ['보령', '삼천포']
    assert table['검증일'].tolist() == [54, 58]
    assert any('삼천포의 풍향 보정선과 미시행 추정선은 겹칩니다' in item.value for item in app.caption)
    assert any('삼천포의 하풍 동시 관측에서는 오차가 그대로였습니다' in item.value for item in app.caption)
    assert any('1–4호기·5–6호기' in item.value for item in app.caption)
    chart = next(item for item in app.get('plotly_chart') if item.key == 'cw_shutdown_comparison_chart')
    series = json.loads(chart.proto.spec)['data']
    assert len(series) == 8 and series[0]['x'] == series[4]['x'] and len(series[0]['x']) == 61
    assert series[1]['name'] == '고정 보정 추정'
    app.segmented_control(key='cw_shutdown_date_sample').set_value('두 지점 공통일').run()
    assert not app.exception
    assert app.dataframe[0].value['검증일'].tolist() == [51, 51]
    app.segmented_control(key='cw_shutdown_date_sample').set_value('공통일 중 삼천포 5분 출력 완전').run()
    assert not app.exception
    restricted = app.dataframe[0].value
    assert restricted['검증일'].tolist() == [40, 40]
    assert restricted['보정 전'].tolist() == pytest.approx([4.306009, 3.089813])
    assert restricted['풍향 보정'].tolist() == pytest.approx([4.398887, 3.089813])
    chart = next(item for item in app.get('plotly_chart') if item.key == 'cw_shutdown_comparison_chart')
    series = json.loads(chart.proto.spec)['data']
    plotted_dates = [{date for date, value in zip(line['x'], line['y'], strict=True) if value is not None}
                     for line in series]
    assert len(plotted_dates[0]) == 40 and all(dates == plotted_dates[0] for dates in plotted_dates)
    app.segmented_control(key='cw_shutdown_baseline').set_value('시행 전 1–2월 기준').run()
    assert not app.exception
    early = app.dataframe[0].value
    assert early['검증일'].tolist() == [40, 40]
    assert (early['풍향 보정'] < early['보정 전']).all()
    assert (early['고정 보정'] < early['풍향 보정']).all()
    replay_chart = next(item for item in app.get('plotly_chart') if item.key == 'cw_shutdown_comparison_chart')
    replay_series = json.loads(replay_chart.proto.spec)['data']
    for old, new in zip(series[3::4], replay_series[3::4], strict=True):
        observed_dates = [index for index, value in enumerate(old['y']) if value is not None]
        assert observed_dates == [index for index, value in enumerate(new['y']) if value is not None]
        assert [old['y'][index] for index in observed_dates] == pytest.approx(
            [new['y'][index] for index in observed_dates], abs=1e-8)
    assert series[4]['y'] != replay_series[4]['y']
    assert any('학습 범위를 벗어난' in item.value for item in app.caption)
    app.segmented_control(key='cw_shutdown_baseline').set_value('1–2월·7–9월 기준').run()
    app.button(key='cw_shutdown_compare_open').click().run()
    assert not app.exception and any('일일 발전량과 굴뚝 질량은 미확보' in block.value for block in app.caption)
    assert any('45일의' in block.value and '3.23' in block.value for block in app.caption)
    chronology = next(item.value for item in app.dataframe if '기준 적합일' in item.value.columns)
    assert chronology['발전소'].tolist() == ['보령', '삼천포']
    assert chronology.iloc[1]['풍향 보정'] == pytest.approx(10.949348)
    assert any('관측 농도차' in table.value.columns for table in app.dataframe)
    app.selectbox(key='cw_shutdown_compare_day').set_value('2018-06-05').run()
    assert not app.exception and any('2018-06-05 가동중단 기간에 포함' in entry.value for entry in app.markdown)
    assert any('호기 추정 연결' in block.value and 'IJ191 최대 0 MW' in block.value for block in app.caption)
    app.segmented_control(key='cw_shutdown_day_wind').set_value('ERA5 지상풍 재분석').run()
    pairs_chart = next(item for item in app.get('plotly_chart') if item.key == 'cw_shutdown_day_pairs_chart')
    pairs_spec = json.loads(pairs_chart.proto.spec)
    assert [len(trace['x']) for trace in pairs_spec['data']] == [14, 17]
    assert pairs_spec['layout']['shapes'][0]['x0'] == '2018-06-05'
    app.segmented_control(key='cw_shutdown_day_period').set_value('3–4월 보정').run()
    assert not app.exception
    March_and_April = app.selectbox(key='cw_shutdown_compare_day')
    assert len(March_and_April.options) == 61 and March_and_April.options[-1] == '2018-04-30'
    March_and_April.set_value('2018-04-30').run()
    assert not app.exception and any('2018-04-30 가동중단 기간에 포함' in entry.value for entry in app.markdown)
    monthly = next(item.value for item in app.dataframe if '호기 묶음' in item.value.columns)
    assert monthly['호기 묶음'].tolist() == ['1~4호기', '5~6호기']
    assert monthly['NOₓ (ppm)'].tolist() == [56.8, 67.1]
    assert any('일일 발전량과 굴뚝 질량은 미확보' in entry.value for entry in app.caption)
    assert any('AWS 907' in entry.value and '첫 10개 시각' in entry.value for entry in app.caption)
    assert app.dataframe[0].value['검증일'].tolist() == [40, 40]
    app.segmented_control(key='cw_shutdown_baseline').set_value('시행 전 1–2월 기준').run()
    assert not app.exception
    assert any('농도 대입식 · 시행 전 1–2월 기준' in entry.value for entry in app.caption)
    assert any('(-3.320)' in entry.value for entry in app.code)
    app.button(key='cw_shutdown_back').click().run()
    assert not app.exception and any(item.key == 'cw_boryeong_shut_chart' for item in app.get('plotly_chart'))
