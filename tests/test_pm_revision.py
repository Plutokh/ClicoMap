"""Calendar lag, source-day, no-future selection and paired metric contracts."""
import numpy as np
import pandas as pd
import geopandas as gpd
import pytest
from shapely.geometry import box

from clicomap.research_validation.pm_revision import (
    expanded_inputs,time_masks,select_before_test,paired_summary,date_block_interval)


def sample():
    dates=pd.date_range('2025-01-01',periods=20)
    panel=pd.DataFrame([dict(sgg_code=code,date=day,pm25=float(i+offset),
        wind_speed_mean_ms=2.,pblh_m=100.,precipitation_mm=0.,temperature_2m_c=5.,
        dewpoint_temperature_2m_c=1.,u10_ms=2.,v10_ms=0.)
        for code,offset in [('11110',0),('11140',100)] for i,day in enumerate(dates)])
    intraday=panel[['sgg_code','date','pm25']].copy()
    intraday['date']+=pd.Timedelta(days=1)
    for name in ['state_pm_late6_lag1','state_pm_early6_lag1','state_pm_max_hour_lag1']:
        intraday[name]=intraday.pm25+1
    intraday['state_pm_late_minus_early_lag1']=0.
    intraday=intraday.drop(columns='pm25').assign(state_no2_day_lag1=.02,state_co_day_lag1=.5,state_o3_day_lag1=.03)
    geo=gpd.GeoDataFrame(dict(sgg_code=['11110','11140']),geometry=[box(126.98,37.57,127.,37.59),box(126.98,37.54,127.,37.56)],crs=4326)
    return panel,intraday,geo


def test_intraday_is_already_lagged_and_other_lags_follow_real_calendar():
    panel,intraday,geo=sample()
    original=intraday.copy(deep=True)
    design,context,groups,peers=expanded_inputs(panel,intraday,geo)
    local=design.loc[design.sgg_code.eq('11110')].set_index('date')
    assert local.loc['2025-01-10','state_pm_late6_lag1']==9.
    assert local.loc['2025-01-10','pm_lag_1']==8.
    assert local.loc['2025-01-10','neighbor_pm25@1']==108.
    assert local.loc['2025-01-10','neighbor_pm25@3_4']==105.5
    assert local.loc['2025-01-10','no2_ppb@1']==20.
    assert context.loc[context.sgg_code.eq('11110'),'no2_ppb'].iloc[0]==20.
    assert peers['11110']==['11140'] and '11110' not in peers['11110']
    assert set(groups['daily'])<set(groups['momentum'])<set(groups['extended'])
    assert not {'date','observed','sgg_code'}&set(groups['extended'])
    pd.testing.assert_frame_equal(intraday,original)


def test_changing_target_day_and_future_measurements_cannot_change_today_features():
    panel,intraday,geo=sample()
    before,*_=expanded_inputs(panel,intraday,geo)
    target=pd.Timestamp('2025-01-10')
    modified=panel.copy()
    modified.loc[modified.date.ge(target),['pm25','wind_speed_mean_ms','temperature_2m_c']]=999.
    changed=intraday.copy()
    # An actual target-day gas observation is recorded with target+1.
    changed.loc[changed.date.gt(target),'state_no2_day_lag1']=999.
    after,*_=expanded_inputs(modified,changed,geo)
    columns=[c for c in before if c not in ['observed']]
    pd.testing.assert_frame_equal(before.loc[before.date.eq(target),columns],after.loc[after.date.eq(target),columns])


def test_missing_neighbor_calendar_day_is_not_compressed_or_zero_filled():
    panel,intraday,geo=sample()
    panel=panel.loc[~(panel.sgg_code.eq('11140')&panel.date.eq('2025-01-06'))]
    design,*_=expanded_inputs(panel,intraday,geo)
    local=design.loc[design.sgg_code.eq('11110')].set_index('date')
    assert pd.isna(local.loc['2025-01-07','neighbor_pm25@1'])
    assert local.loc['2025-01-08','neighbor_pm25@1']==106.
    assert pd.isna(local.loc['2025-01-10','neighbor_pm25@3_4'])
    assert local.loc['2025-01-01','precipitation_mm_lag_1']!=0.
    assert local.loc['2025-01-02','precipitation_mm_lag_1']==0.


def test_temporal_masks_selection_and_tie_keep_baseline():
    frame=pd.DataFrame(dict(date=pd.to_datetime(['2023-12-31','2024-01-01','2024-06-30','2024-07-01','2025-01-01']),
                            observed=1.,pm_lag_1=1.))
    masks=time_masks(frame,2025)
    assert masks['fit'].tolist()==[True,False,False,False,False]
    assert masks['select'].tolist()==[False,True,True,False,False]
    assert masks['calibrate'].tolist()==[False,False,False,True,False]
    assert masks['test'].tolist()==[False,False,False,False,True]
    validation=pd.DataFrame(dict(observed=np.arange(90),baseline=np.arange(90)+1.,candidate=np.arange(90)+1.))
    assert select_before_test(validation,['candidate','baseline'])[0]=='baseline'
    validation['candidate']=validation.observed
    assert select_before_test(validation,['baseline','candidate'])[0]=='candidate'
    with pytest.raises(ValueError,match='90'):
        select_before_test(validation.iloc[:89],['baseline','candidate'])


def test_equal_region_paired_scores_and_whole_date_gain_reconcile():
    frame=pd.DataFrame(dict(sgg_code=['a']*3+['b']*2,date=pd.to_datetime(['2025-01-01','2025-01-02','2025-01-03','2025-01-01','2025-01-02']),
        observed=[0.,1.,2.,10.,11.],baseline=[2.,3.,4.,14.,15.],revision=[1.,2.,3.,12.,13.]))
    result,regional=paired_summary(frame)
    assert result['paired_days']==5 and result['old_mae']==3 and result['new_mae']==1.5
    interval=date_block_interval(frame,block=2,repeats=200)
    assert interval['point_gain']==pytest.approx(result['old_mae']-result['new_mae'])
    assert interval['low_95']<=interval['point_gain']<=interval['high_95']
