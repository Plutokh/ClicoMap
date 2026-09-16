import numpy as np
import pandas as pd
import pytest
from scripts.regional_period_accuracy import aggregate


def days(start,end):
    dates=pd.date_range(start,end)
    return pd.DataFrame({'sgg_code':'11110','date':dates,'pm25':10.,'prediction':10.})


def test_averaging_error_is_distinct_from_daily_accuracy():
    x=days('2025-01-06','2025-01-12')
    x['prediction']=[4.,16.,4.,16.,4.,16.,10.]
    r=aggregate(x,'week').iloc[0]
    assert r.eligible and r.absolute_error==0
    np.testing.assert_allclose(r.daily_mae,36/7)


def test_missing_outcome_excludes_same_forecast_from_both_means():
    x=days('2025-01-06','2025-01-12')
    x.loc[0,'pm25']=np.nan;x.loc[0,'prediction']=1000.
    r=aggregate(x,'week').iloc[0]
    assert r.observed_days==6 and r.eligible
    assert r.prediction_mean==10 and r.absolute_error==0
    x.loc[1,'pm25']=np.nan
    assert not aggregate(x,'week').iloc[0].eligible


def test_cross_year_partial_week_not_treated_as_a_full_week():
    r=aggregate(days('2025-01-01','2025-01-05'),'week').iloc[0]
    assert r.requested_days==5 and r.period_days==7
    assert r.status=='year_boundary_partial' and not r.eligible


def test_leap_year_and_annual_signed_error():
    x=days('2024-01-01','2024-12-31');x['prediction']=12.
    r=aggregate(x,'year').iloc[0]
    assert r.period_days==366 and r.observed_days==366 and r.eligible
    assert r.error==2 and r.absolute_error==2


def test_missing_forecast_is_not_silently_removed():
    x=days('2025-01-06','2025-01-12');x.loc[0,'prediction']=np.nan
    with pytest.raises(ValueError,match='forecast'):aggregate(x,'week')
