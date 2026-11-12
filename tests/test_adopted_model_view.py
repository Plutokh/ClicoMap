import csv
from io import StringIO

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from clicomap.dashboard.adopted_model_view import monthly_scores, regional_figure
from clicomap.data_access.paths import DataPaths
from clicomap.data_access.pm_outlook import load_outlook
from clicomap.reporting.outlook_validation import (
    holdout_rows, monthly_csv, national_range_summary, regional_daily, regional_range_summary, threshold_summary,
)


def test_adopted_summary_reconciles_with_the_actual_outlook_ledger():
    forecasts, _, evaluation = load_outlook(DataPaths.from_environment())
    protocol = evaluation['protocol']
    holdout = forecasts.loc[forecasts.date.between(protocol['evaluation_start'], protocol['evaluation_end'])
                            & forecasts.observed.notna()].copy()
    holdout['error'] = (holdout.observed - holdout.center).abs()
    holdout['inside'] = holdout.observed.between(holdout.hybrid_lower, holdout.hybrid_upper)
    slices = {'all': holdout, **dict(list(holdout.groupby(holdout.date.dt.strftime('%Y-%m'))))}
    for month, rows in slices.items():
        actual = evaluation['by_period'][month]['hybrid']
        high = rows.loc[rows.observed.gt(rows.training_p80)]
        assert (len(rows), len(high), rows.region.nunique()) == (actual['n'], actual['high_n'], actual['regions'])
        assert rows.groupby('region').error.mean().mean() == pytest.approx(actual['mae'])
        assert rows.groupby('region').inside.mean().median() == pytest.approx(actual['coverage'])
        assert high.groupby('region').inside.mean().median() == pytest.approx(actual['high_coverage'])
    scores = list(csv.DictReader(StringIO(monthly_csv(monthly_scores(evaluation)).decode('utf-8-sig'))))
    assert [row['period'] for row in scores] == ['2026-01', '2026-02', '2026-03', '2026-04']
    assert sum(int(row['n']) for row in scores) == 29471


def test_default_summary_exposes_measured_coverage_and_not_candidate_rankings():
    app = AppTest.from_string(
        'from clicomap.dashboard.adopted_model_view import render_overview\nrender_overview()',
        default_timeout=20,
    ).run()
    assert not app.exception
    assert [metric.value for metric in app.metric] == ['6.81 µg/m³', '85.3%', '92.0%']
    assert not app.dataframe and len(app.get('plotly_chart')) == 1
    assert any('목표보다 4.7%p 낮았습니다' in item.value for item in app.caption)
    assert any('29.90' in item.value and '39.37' in item.value for item in app.markdown)
    assert any('32/250개' in item.value and '691건' in item.value and '3,801건' in item.value for item in app.caption)
    assert any('4,186건' in item.value and '3,585건 (85.6%)' in item.value
               and '1,895건 (45.3%)' in item.value for item in app.markdown)
    assert any('809건' in item.value and '에어코리아 예보 등급' in item.value for item in app.markdown)


def test_regional_misses_are_traceable_to_the_adopted_holdout_days():
    forecasts, _, evaluation = load_outlook(DataPaths.from_environment())
    protocol = evaluation['protocol']
    holdout = holdout_rows(forecasts, protocol)
    assert national_range_summary(holdout) == dict(regions_at_target=32, regions=250, above=691, below=3801)
    daily = regional_daily(holdout, protocol, '11680')
    assert len(daily) == 120 and daily.date.iloc[-1] == pd.Timestamp('2026-04-30')
    counts = regional_range_summary(daily)
    assert counts == dict(observed=120, forecasts=120, within=106, below=13, above=1, high=38,
                          high_within=37, high_above=1, mae=pytest.approx(8.44, abs=.005),
                          high_bias=pytest.approx(-9.93, abs=.005))
    figure = regional_figure(daily)
    actual_miss = daily.loc[daily.above_upper].iloc[0]
    assert figure.data[-2].name == '상한 초과'
    assert list(figure.data[-2].x) == [actual_miss.date]
    assert list(figure.data[-2].y) == [actual_miss.observed]


def test_region_can_be_changed_without_loading_a_different_model():
    app = AppTest.from_string(
        "from clicomap.dashboard.adopted_model_view import render_overview\n"
        "render_overview([{'code':'11680','name':'서울 강남구'}, {'code':'31140','name':'울산 남구'}])",
        default_timeout=20,
    ).run()
    app.get('button_group')[0].set_value('지역별 관측 대조').run()
    assert not app.exception
    assert any('106/120일 (88.3%)' in item.value for item in app.markdown)
    app.selectbox(key='adopted_validation_region').set_value('31140').run()
    assert not app.exception
    assert any('99/120일 (82.5%)' in item.value for item in app.markdown)
    assert any('22/26일 (84.6%)' in item.value and '상한 초과 4일' in item.value for item in app.caption)
    assert len(app.get('plotly_chart')) == len(app.get('download_button')) == 1


def test_later_period_exposes_failures_and_does_not_score_absent_high_days():
    app = AppTest.from_string(
        'from clicomap.dashboard.adopted_model_view import render_overview\nrender_overview()',
        default_timeout=20,
    ).run()
    app.get('button_group')[0].set_value('다른 기간 검증').run()
    assert not app.exception
    table = app.dataframe[0].value.set_index('지역')
    assert table.loc['서울 25개 구'].to_dict() == {
        '예측·관측 짝': '2,297건', '평균 절대오차 (µg/m³)': '4.76', '전체 범위 포함': '88.7%',
        '짝 중 35 초과 관측': '25건 · 1일', '35 초과 범위 포함': '0/25건', '35 초과 중심 포착': '0/25건',
    }
    assert table.loc['수원 팔달구', '35 초과 범위 포함'] == '0/1건'
    assert table.loc['경주', '35 초과 범위 포함'] == '해당 관측 없음'
    assert len(app.get('download_button')) == 1


def test_missing_labels_stay_unscored_and_equal_bounds_are_included():
    protocol = dict(evaluation_start='2026-01-01', evaluation_end='2026-01-04')
    forecasts = pd.DataFrame(dict(region='x', date=pd.to_datetime(['2026-01-01', '2026-01-02', '2026-01-04']),
                                  center=20., observed=[10., None, 30.], training_p80=30.,
                                  hybrid_lower=10., hybrid_upper=30.))
    daily = regional_daily(holdout_rows(forecasts, protocol), protocol, 'x')
    assert daily.within_range.isna().tolist() == [False, True, True, False]
    assert daily.center.isna().tolist() == [False, False, True, False]
    counts = regional_range_summary(daily)
    assert (counts['forecasts'], counts['observed'], counts['within'], counts['high']) == (3, 2, 2, 0)
    assert pd.isna(counts['high_bias'])


def test_threshold_reconciles_bounds_and_point_exceedances_without_rounding():
    rows = pd.DataFrame(dict(date=pd.to_datetime(['2026-05-02']*5),
                             observed=[35., 35.01, 50., None, 60.], center=[36., 30., 40., 50., None],
                             hybrid_lower=20., hybrid_upper=[40., 35.01, 45., 60., 70.]))
    assert threshold_summary(rows) == {
        'observed': 3, 'within': 2, 'mae': pytest.approx(16.01/3), 'high': 2, 'high_dates': 1,
        'high_within': 1, 'high_above': 1, 'high_point': 1, 'false_high_point': 1,
    }
