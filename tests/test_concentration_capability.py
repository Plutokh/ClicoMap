import numpy as np
import pandas as pd
import pytest

from clicomap.pipeline.common import WEATHER_COLUMNS
from clicomap.scenarios.regional import POLLUTANTS
from clicomap.research_validation.concentration_capability import (
    annual_context, forecast_input_audit, policy_mass_coverage)


def source_frames():
    pm = pd.DataFrame({'sgg_code': ['11110'] * 3,
        'date': pd.to_datetime(['2024-01-01', '2024-01-02', '2025-01-01']),
        'pm25': [10., 100., 20.], 'quality_flag': ['observed', 'insufficient_hours', 'observed']})
    met = pm[['sgg_code', 'date']].assign(**{c: 1. for c in WEATHER_COLUMNS})
    capss = pd.DataFrame([dict(sgg_code='11110', year=2024, sector=s,
                              **{c: value for c in POLLUTANTS.values()})
                          for s, value in [('one', 0.), ('two', 10.)]])
    return pm, met, capss


def test_annual_join_retains_leap_coverage_absent_years_and_unobserved_regions():
    pm, met, capss = source_frames()
    original = pm.copy(deep=True)
    annual, excluded = annual_context(pm, met, capss, ['11110', '11140'])
    rows = annual.set_index(['sgg_code', 'year'])
    first = rows.loc[('11110', 2024)]
    assert first.observed_pm25_ug_m3 == 10
    assert first.pm_valid_days == 1 and first.pm_present_days == 2
    assert first.expected_days == 366
    assert first.pm_coverage == pytest.approx(1/366)
    assert not first.pm_coverage_at_least_75pct
    assert first.nox_reported_tpy == 10 and first.capss_reported_sectors == 2
    assert first.has_joint_context
    assert pd.isna(rows.loc[('11110', 2025)].nox_reported_tpy)
    assert not rows.loc[('11110', 2025)].has_reported_capss
    assert pd.isna(rows.loc[('11140', 2024)].observed_pm25_ug_m3)
    assert not rows.policy_effect_validated.any()
    assert excluded.empty
    pd.testing.assert_frame_equal(pm, original)


def test_incomplete_emissions_do_not_become_partial_total_or_zero():
    pm, met, capss = source_frames()
    capss.loc[1, 'nox_tpy'] = np.nan
    capss = pd.concat([capss, capss.iloc[[0]].assign(sgg_code='unmapped_sea')], ignore_index=True)
    annual, excluded = annual_context(pm, met, capss, ['11110'])
    row = annual.loc[annual.year.eq(2024)].iloc[0]
    assert pd.isna(row.nox_reported_tpy)
    assert row.sox_reported_tpy == 10
    assert row.capss_missing_value_cells == 1
    assert len(excluded) == 1 and excluded.sgg_code.iloc[0] == 'unmapped_sea'


def test_policy_coverage_is_specific_to_sector_and_pollutant():
    _, _, capss = source_frames()
    capss['sector'] = ['도로이동오염원', '생산공정']
    capss.loc[1, 'nox_tpy'] = np.nan
    coverage = policy_mass_coverage(capss, ['11110', '11140'])
    rows = coverage.set_index(['sgg_code', 'policy_type', 'pollutant'])
    road = rows.loc[('11110', 'ev_transition', 'NOx')]
    assert road.engine_accepts_policy_mass and road.selected_mass_tpy == 0
    assert not rows.loc[('11140', 'ev_transition', 'NOx')].engine_accepts_policy_mass
    industry = rows.loc[('11110', 'industrial_control', 'NOx')]
    assert not industry.engine_accepts_policy_mass
    assert pd.isna(industry.selected_mass_tpy) and industry.missing_mass_values == 1
    assert rows.loc[('11110', 'industrial_control', 'SOx')].engine_accepts_policy_mass
    assert not rows.loc[('11110', 'industrial_control', 'SOx')].all_catalog_sectors_present
    capss.loc[0, 'nox_tpy'] = -1
    with pytest.raises(ValueError, match='nonnegative'):
        policy_mass_coverage(capss, ['11110'])


def test_weather_alignment_counts_joint_days_instead_of_joining_by_row_order():
    pm, met, capss = source_frames()
    met.loc[0, 'pblh_m'] = np.nan
    met = met.iloc[::-1].copy()
    annual, _ = annual_context(pm, met, capss, ['11110'])
    row = annual.loc[annual.year.eq(2024)].iloc[0]
    assert row.weather_valid_days == 1 and row.joint_valid_days == 0
    assert not row.has_joint_context


@pytest.mark.parametrize('source', ['pm', 'weather', 'capss'])
def test_duplicate_source_keys_are_rejected(source):
    frames = list(source_frames())
    index = {'pm': 0, 'weather': 1, 'capss': 2}[source]
    frames[index] = pd.concat([frames[index], frames[index].iloc[[0]]])
    with pytest.raises(ValueError, match='[Dd]uplicate'):
        annual_context(*frames, ['11110'])


@pytest.mark.parametrize('mutation', ['subdaily', 'timezone', 'unknown_region', 'negative_mass'])
def test_ambiguous_alignment_or_invalid_mass_is_rejected(mutation):
    pm, met, capss = source_frames()
    if mutation == 'subdaily':
        pm.loc[0, 'date'] += pd.Timedelta(hours=1)
    elif mutation == 'timezone':
        pm['date'] = pm.date.dt.tz_localize('Asia/Seoul')
    elif mutation == 'unknown_region':
        pm.loc[0, 'sgg_code'] = '99999'
    else:
        capss.loc[0, 'nox_tpy'] = -1
    with pytest.raises(ValueError):
        annual_context(pm, met, capss, ['11110'])


def test_ignored_emissions_are_not_reported_as_zero_policy_effect():
    inputs = pd.DataFrame({'sgg_code': ['11110'], 'date': pd.to_datetime(['2025-01-01']),
                           'cams_pm25_forecast': [20.]})
    def predict(frame):
        return frame[['sgg_code', 'date']].assign(prediction=frame.cams_pm25_forecast * .5)
    result, rows = forecast_input_audit(predict, inputs)
    assert result['extra_columns_leave_baseline_unchanged']
    assert result['max_output_difference_ug_m3'] == 0
    assert result['positive_control_max_difference_ug_m3'] == .5
    assert result['policy_delta_pm25'] is None
    assert not result['policy_effect_validated']
    assert rows.original_prediction.iloc[0] == 10
    with pytest.raises(ValueError, match='target-free'):
        forecast_input_audit(predict, inputs.assign(pm25=10.))


def test_forecast_probe_rejects_changed_row_identity():
    inputs = pd.DataFrame({'sgg_code': ['11110'], 'date': pd.to_datetime(['2025-01-01']),
                           'cams_pm25_forecast': [20.]})
    def predict(frame):
        return frame[['sgg_code', 'date']].assign(sgg_code='11140', prediction=10.)
    with pytest.raises(ValueError, match='Forecast rows changed'):
        forecast_input_audit(predict, inputs)
