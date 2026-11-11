import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from clicomap.dashboard.adopted_season_view import high_event_days
from clicomap.data_access import pm_outlook_seasonal
from clicomap.data_access.paths import DataPaths
from clicomap.data_access.pm_outlook import load_outlook
from clicomap.reporting.outlook_validation import holdout_rows, monthly_seoul_scores


def test_may_data_is_bound_to_the_same_model_and_corroborated_weather():
    paths = DataPaths.from_environment()
    forecasts, _, parent = load_outlook(paths)
    ledger, study, trace = pm_outlook_seasonal.load_may(parent, paths)
    april_issue = forecasts.loc[forecasts.date.eq(pd.Timestamp('2026-05-01'))].set_index('region')
    first = ledger.loc[ledger.date.eq(pd.Timestamp('2026-05-01'))].set_index('region')
    assert len(first) == len(first.index.intersection(april_issue.index)) == 24
    for column in ('center', 'hybrid_lower', 'hybrid_upper', 'training_p80'):
        assert first[column].to_numpy() == pytest.approx(april_issue.loc[first.index, column].to_numpy(), abs=3e-5)
    valid = ledger.loc[ledger.observed.notna()]
    assert len(valid) == 772 and valid.region.nunique() == 25 and valid.date.nunique() == 31
    assert not ledger.duplicated(['region', 'date']).any()
    hits = valid.observed.between(valid.hybrid_lower, valid.hybrid_upper)
    expected = study['pooled']['hybrid']
    assert hits.mean() == pytest.approx(expected['coverage'])
    assert valid.center.sub(valid.observed).abs().mean() == pytest.approx(expected['mae'])
    days = high_event_days(ledger)
    assert len(days) == 4 and days.total.sum() == 45 and days.hits.sum() == 19
    severe = days.loc[days.date.eq(pd.Timestamp('2026-05-02'))].iloc[0]
    assert (severe.total, severe.above, severe.hits) == (25, 25, 0)
    assert severe.observed == pytest.approx(45.84)
    assert severe.center == pytest.approx(17.926312, abs=1e-6)
    assert trace[list(pm_outlook_seasonal.TRACE_TERMS)].sum(axis=1).mean() == pytest.approx(severe.center)
    assert trace.weather.mean() == pytest.approx(-2.1308613)


def test_loader_rejects_a_different_archive_or_drifted_observations(monkeypatch, tmp_path):
    paths = DataPaths.from_environment()
    _, _, parent = load_outlook(paths)
    with pytest.raises(ValueError, match='연결'):
        pm_outlook_seasonal.load_may({**parent, 'files': {}}, paths)
    bundle = pm_outlook_seasonal.BUNDLE
    for file in ('evaluation.json', 'weather-parity.json', 'may02-point-trace.csv'):
        text = (bundle/file).read_bytes().replace(b'\r\n', b'\n')
        (tmp_path/file).write_bytes(text.replace(b'\n', b'\r\n'))
    (tmp_path/'forecast-ledger.parquet').write_bytes((bundle/'forecast-ledger.parquet').read_bytes())
    monkeypatch.setattr(pm_outlook_seasonal, 'BUNDLE', tmp_path)
    assert len(pm_outlook_seasonal.load_may(parent, paths)[0]) == 773
    (tmp_path/'forecast-ledger.parquet').write_bytes(b'drift')
    with pytest.raises(ValueError, match='변경'):
        pm_outlook_seasonal.load_may(parent, paths)


def test_adopted_view_exposes_the_seasonal_miss_with_its_daily_evidence():
    app = AppTest.from_string(
        'from clicomap.dashboard.adopted_model_view import render_overview\nrender_overview()',
        default_timeout=20,
    ).run()
    assert not app.exception
    assert any('날짜는 총 1일' in item.value and '관측 25건' in item.value and '든 것은 0건' in item.value
               for item in app.caption)
    app.get('button_group')[0].set_value('서울 5월 검증').run()
    assert not app.exception
    assert [m.value for m in app.metric] == ['6.19 µg/m³', '77.7%', '19/45건']
    assert any('05월 02일' in m.value and '25개 구가 예상 상한' in m.value and '45.8' in m.value for m in app.markdown)
    assert any('과거 농도 -1.42' in item.value and '전날 기상 -2.13' in item.value for item in app.markdown)
    assert any('35 µg/m³ 초과 관측' in item.value and '0/25건' in item.value for item in app.markdown)
    monthly = app.dataframe[0].value
    assert monthly['35 초과 범위 포함'].tolist() == ['34/69건', '170/187건', '317/319건', '74/74건', '0/25건']
    assert len(app.get('plotly_chart')) == 1 and len(app.get('download_button')) == 3


def test_seoul_monthly_comparison_uses_the_same_region_set_and_no_overlapping_days():
    paths = DataPaths.from_environment()
    forecasts, _, evaluation = load_outlook(paths)
    may, _, _ = pm_outlook_seasonal.load_may(evaluation, paths)
    months = monthly_seoul_scores(holdout_rows(forecasts, evaluation['protocol']), may)
    assert [month['period'] for month in months] == [f'2026-0{i}' for i in range(1, 6)]
    assert [month['observed'] for month in months] == [744, 693, 770, 740, 772]
    assert [month['high_point'] for month in months][-1] == 0
    assert [month['high_dates'] for month in months] == [3, 10, 19, 6, 1]
    assert [month['mae'] for month in months][-1] < min(month['mae'] for month in months[:-1])
