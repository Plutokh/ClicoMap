import numpy as np
import pandas as pd
import pytest
from clicomap.research_validation.pm_error_diagnostics import conditional_lags,error_contrasts,diagnostic_signals
from clicomap.research_validation.input_dynamics import conditional_pm_coefficients


def test_expanded_conditional_matches_frozen_hac_method_on_original_fields():
    rng=np.random.default_rng(92);dates=pd.date_range('2020-01-01',periods=800)
    values=pd.DataFrame(dict(pm25=rng.normal(20,5,800),wind_speed_mean_ms=rng.uniform(1,5,800),
        pblh_m=rng.uniform(100,1200,800),precipitation_mm=rng.uniform(0,4,800),temperature_2m_c=rng.normal(15,8,800)),index=dates)
    old=conditional_pm_coefficients(values,fit_end='2023-12-31',hac_days=14)
    new,status=conditional_lags(values)
    assert status['status']=='estimated'
    np.testing.assert_allclose(new[['coefficient','low_95','high_95']],old[['coefficient','low_95','high_95']],atol=1e-8,rtol=1e-8)
    duplicate=values.assign(late_pm25=values.pm25)
    no_coeff,quality=conditional_lags(duplicate)
    assert no_coeff.empty and quality['status']=='nonidentified_design'
    no_coeff,quality=conditional_lags(values.iloc[:100])
    assert no_coeff.empty and quality['status']=='insufficient_complete_days'


def test_large_error_overlap_uses_only_past_thresholds_and_keeps_missing_denominators():
    dates=pd.date_range('2022-01-01','2025-01-03')
    signals=pd.DataFrame(dict(sgg_code='11110',date=dates,observed=10.,late_daily_gap_abs=1.,
        neighbor_daily_gap_abs=1.,daily_pm_change_abs=1.,realized_wind_change_abs=1.,realized_pblh_change_abs=1.))
    signals.loc[signals.date.eq('2025-01-01'),'late_daily_gap_abs']=100.
    signals.loc[signals.date.eq('2025-01-02'),'late_daily_gap_abs']=np.nan
    predictions=pd.DataFrame(dict(sgg_code='11110',date=pd.date_range('2025-01-01',periods=3),
        observed=10.,baseline=[0.,10.,10.],revision=[5.,10.,10.],old_radius=3.,test_year=2025))
    table,thresholds=error_contrasts(predictions,signals)
    assert thresholds.loc[thresholds.signal.eq('late_daily_gap_abs'),'threshold_p90'].iloc[0]==1.
    selected=table.loc[table.signal.eq('late_daily_gap_abs')]
    assert selected.loc[selected.old_large_error,'flag_rate'].iloc[0]==1.
    assert selected.loc[~selected.old_large_error,'valid_region_days'].iloc[0]==1
