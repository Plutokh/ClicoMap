import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from clicomap.dashboard.adopted_high_events_view import load_evidence
from clicomap.data_access.paths import DataPaths
from clicomap.data_access.pm_outlook import load_outlook
from clicomap.reporting.outlook_events import busiest, event_days, group_events, outside_seoul
from clicomap.reporting.outlook_validation import holdout_rows


def test_high_episodes_count_distinct_paired_regions_and_use_strict_exceedance():
    rows = pd.DataFrame([('2026-01-01', '11680', 100, 25, 25, 10, 30),
                         ('2026-01-01', '41115', 40, 25, 25, 10, 40),
                         ('2026-01-01', '47130', 45, 25, 25, 10, 30),
                         ('2026-01-02', '41115', 45, 25, 25, 10, 30),
                         ('2026-01-02', '47130', None, 20, 35, 20, 70),
                         ('2026-01-02', '50110', 35, 30, 40, 20, 30)],
                        columns=['date', 'region', 'observed', 'previous', 'center', 'hybrid_lower', 'hybrid_upper'])
    rows['date'] = pd.to_datetime(rows.date)
    audit = outside_seoul(rows)
    assert '11680' not in audit.region.tolist()
    assert audit.loc[audit.observed.isna(), 'high'].isna().all()
    days = event_days(audit, '1~2월')
    assert days.paired.tolist() == [2, 2]
    assert days.high.tolist() == [2, 1]
    assert days.high_inside.tolist() == [1, 0]
    assert days.high_above.tolist() == [1, 1]
    assert days.point_high.tolist() == [0, 0]
    assert busiest(days) == pd.Timestamp('2026-01-01')


def test_event_sources_and_model_contributions_reconcile_to_the_frozen_forecast():
    forecasts, _, evaluation = load_outlook(DataPaths.from_environment())
    holdout = holdout_rows(forecasts, evaluation['protocol'])
    rows = outside_seoul(holdout)
    notices, traces = load_evidence(evaluation['files']['forecast_days.parquet'])
    assert len(traces) == 64
    for period, expected_date, province, high, misses, province_misses in (
        ('1~2월', '2026-01-15', '41', 141, 122, 30), ('3~4월', '2026-03-24', '47', 145, 77, 21),
    ):
        days = event_days(rows, period)
        date = busiest(days)
        assert date == pd.Timestamp(expected_date)
        assert (days.loc[date, 'high'], days.loc[date, 'high_above']) == (high, misses)
        provinces = group_events(rows.loc[rows.date.eq(date)], 'province')
        assert busiest(provinces) == province and provinces.loc[province, 'high_above'] == province_misses
        assert notices[expected_date]['province'] == province
        local = rows.loc[rows.date.eq(date) & rows.province.eq(province) & rows.paired]
        for row in local.itertuples():
            trace = traces[(expected_date, row.region)]
            terms = ('intercept', 'prior_pm', 'calendar', 'weather', 'floor')
            assert sum(trace[field] for field in terms) == pytest.approx(row.center)
            assert trace['center']+trace['upper_increment'] == pytest.approx(row.hybrid_upper)
            assert trace['intercept']+sum(trace['contributions'].values())+trace['floor'] == pytest.approx(row.center)
    with pytest.raises(ValueError, match='forecast ledger'):
        load_evidence('other')


def test_adopted_validation_shows_separate_winter_and_spring_misses():
    app = AppTest.from_string('from clicomap.dashboard.adopted_model_view import render_overview\nrender_overview()',
                              default_timeout=20).run()
    app.get('button_group')[0].set_value('고농도 이탈 사례').run()
    assert not app.exception
    assert any('상한 초과 **122곳**' in item.value for item in app.markdown)
    assert any('경기 중부권' in item.value and '78 µg/m³' in item.value for item in app.caption)
    assert any('직전 96일 농도' in item.value for item in app.markdown)
    app.get('button_group')[1].set_value('3~4월').run()
    assert not app.exception
    assert any('상한 초과 **77곳**' in item.value for item in app.markdown)
    assert any('경북 동남권' in item.value and '81 µg/m³' in item.value for item in app.caption)
