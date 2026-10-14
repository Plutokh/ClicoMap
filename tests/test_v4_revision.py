import numpy as np
import pandas as pd
import pytest
from clicomap.research_validation.v4_revision import shifted,add_inputs,rolling_ranges,range_metrics,choose,STATE,WEATHER


def test_exact_calendar_offsets_and_already_shifted_state():
    dates=pd.to_datetime(['2024-01-01','2024-01-02','2024-01-04'])
    frame=pd.DataFrame(dict(sgg_code='11110',date=dates,pm_lag1=[10.,20.,40.],pm_neighbor_lag1=[10.,20.,40.],pm_upwind_lag1=[10.,20.,40.]))
    for key in (*STATE,*WEATHER):frame[key]=[1.,2.,4.]
    result,columns=add_inputs(frame)
    assert result['extra_state_no2_day_lag1@2'].iloc[1]==1.
    assert pd.isna(result['extra_state_no2_day_lag1@2'].iloc[2])
    assert result['extra_temperature_2m_c@2'].iloc[2]==2.
    assert result['extra_pm_lag1@3_4'].iloc[2]==15.
    assert pd.isna(result['extra_pm_lag1@5_7'].iloc[2])
    altered=frame.copy();altered.loc[2,list(STATE)+list(WEATHER)]=999.
    pd.testing.assert_frame_equal(add_inputs(altered)[0].iloc[:2],result.iloc[:2])
    with pytest.raises(ValueError):shifted(frame,'pm_lag1',-1)
    with pytest.raises(ValueError):add_inputs(pd.concat([frame,frame.iloc[:1]]))


def _range_data():
    dates=pd.date_range('2023-01-01',periods=365)
    previous=pd.DataFrame(dict(sgg_code='11110',date=dates,pm25=20+np.sin(np.arange(365))*8,
        v4=20.,revision=21.,state_pm_late6_lag1=22.,pm_lag1=20.,train_end=pd.Timestamp('2022-12-31')))
    test=pd.DataFrame(dict(sgg_code=['11110','11140']*2,date=np.repeat(pd.date_range('2024-01-01',periods=2),2),
        pm25=[25.,30.,22.,26.],v4=20.,revision=21.,state_pm_late6_lag1=22.,pm_lag1=20.,train_end=pd.Timestamp('2023-12-31')))
    return previous,test


def test_ranges_use_all_regions_past_days_only_and_reject_in_sample_scores():
    previous,test=_range_data()
    original=rolling_ranges(previous,test,'revision')
    changed=test.copy();changed.loc[changed.date.eq('2024-01-01'),'pm25']=1000.
    altered=rolling_ranges(previous,changed,'revision')
    keys=['static_lower','static_upper','context_lower','context_upper','calibration_end']
    pd.testing.assert_frame_equal(original.loc[original.date.eq('2024-01-01'),keys],altered.loc[altered.date.eq('2024-01-01'),keys])
    assert original.calibration_end.lt(original.date).all()
    assert original.iloc[0].calibration_end==pd.Timestamp('2023-12-31')
    previous.loc[0,'train_end']=previous.loc[0,'date']
    with pytest.raises(ValueError,match='In-sample'):rolling_ranges(previous,test,'revision')
    previous,test=_range_data();previous.loc[0,'date']=pd.Timestamp('2024-01-01')
    with pytest.raises(ValueError,match='precede'):rolling_ranges(previous,test,'revision')


def test_interval_score_penalizes_misses_and_unnecessary_width():
    frame=pd.DataFrame(dict(pm25=[10.,20.],prediction=[10.,15.],low=[8.,12.],high=[12.,18.]))
    result=range_metrics(frame,'prediction','low','high')
    assert result['coverage']==.5 and result['mean_width']==5.
    assert result['interval_score']==25.
    frame['low']=0.;frame['high']=100.
    assert range_metrics(frame,'prediction','low','high')['interval_score']==100.


def test_development_guardrail_retains_baseline_without_using_evaluation_year():
    dates=pd.to_datetime(['2023-01-01','2023-01-02','2024-01-01','2024-01-02'])
    frame=pd.DataFrame(dict(sgg_code='11110',date=dates,test_year=dates.year,pm25=[40.,50.,40.,50.],
        pm_lag1=20.,training_p80=35.,v4=[39.,49.,39.,49.],v4_lags=[38.,48.,38.,48.],v4_lags_peak=[39.5,49.5,39.5,49.5]))
    assert choose(frame)[0]=='v4_lags_peak'
    frame['v4_lags_peak']=frame.v4_lags
    assert choose(frame)[0]=='v4'
    frame.loc[0,'test_year']=2025
    with pytest.raises(ValueError,match='declared'):choose(frame)
