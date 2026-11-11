import csv
from io import StringIO

import pytest
from streamlit.testing.v1 import AppTest

from clicomap.dashboard.adopted_model_view import monthly_csv, monthly_scores
from clicomap.data_access.paths import DataPaths
from clicomap.data_access.pm_outlook import load_outlook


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
        'from clicomap.dashboard.adopted_model_view import render_overview\nrender_overview()').run()
    assert not app.exception
    assert [metric.value for metric in app.metric] == ['6.81 µg/m³', '85.3%', '92.0%']
    assert not app.dataframe and len(app.get('plotly_chart')) == 1
    assert any('목표보다 4.7%p 낮았습니다' in item.value for item in app.caption)
    assert any('29.90' in item.value and '39.37' in item.value for item in app.markdown)
