import numpy as np
import pandas as pd
import pytest
from clicomap.research_validation.forecast_covariates import MEANS,STATION,ssod_observations,ssod_for_kst_days,seoul_gas_observations,past_covariate_windows,verify_collection


def observed():
    rows=[]
    for d in pd.date_range('2026-04-27','2026-05-02'):
        row=dict(STATION=STATION,DATE=str(d.date()),Station_name='SEOUL CITY',LATITUDE=37.5667,LONGITUDE=126.9667,ELEVATION=87.,total_precipitation=-9999.9,total_precipitation_Measurement_Code='I')
        for source,value in zip(MEANS,[-7.5,-18.9,1026.7,0.]):row[source]=value;row[source+'_Measurement_Code']=24
        rows.append(row)
    return pd.DataFrame(rows)


def test_ssod_native_si_negative_temperature_calm_wind_and_unknown_rain_are_preserved():
    data=observed();out=ssod_observations(data)
    assert out.temperature_c.iloc[0]==-7.5 and out.wind_speed_ms.iloc[0]==0
    assert out.precipitation_mm.isna().all()
    data.loc[0,'mean_temperature_Measurement_Code']=3;data.loc[1,'mean_wind_speed']=-9999.9
    out=ssod_observations(data);assert pd.isna(out.temperature_c.iloc[0]) and pd.isna(out.wind_speed_ms.iloc[1])
    with pytest.raises(ValueError,match='legacy GSOD'):ssod_observations(pd.DataFrame({'TEMP':[32]}))


def test_kst_alignment_excludes_later_utc_hours_and_delay_is_explicit():
    data=ssod_observations(observed());days=pd.DatetimeIndex(['2026-05-01'])
    now=ssod_for_kst_days(data,days,0);delayed=ssod_for_kst_days(data,days,48)
    assert now.source_date_utc.iloc[0]==pd.Timestamp('2026-04-30')
    assert delayed.source_date_utc.iloc[0]==pd.Timestamp('2026-04-28')
    assert now.source_end_utc.iloc[0]==pd.Timestamp('2026-05-01',tz='UTC')
    assert now.input_cutoff_utc.iloc[0]==pd.Timestamp('2026-05-01 15:00',tz='UTC')
    assert now.available_at_assumed_utc.iloc[0]<=now.input_cutoff_utc.iloc[0]
    assert not now.publication_time_verified.any()


def test_missing_expected_day_is_not_replaced_by_older_weather_and_future_changes_do_not_leak():
    data=observed();before=ssod_for_kst_days(ssod_observations(data),pd.DatetimeIndex(['2026-05-01']))
    data.loc[data.DATE.ge('2026-05-01'),'mean_temperature']=50
    after=ssod_for_kst_days(ssod_observations(data),pd.DatetimeIndex(['2026-05-01']));pd.testing.assert_frame_equal(before,after)
    data=data.loc[data.DATE.ne('2026-04-30')]
    assert ssod_for_kst_days(ssod_observations(data),pd.DatetimeIndex(['2026-05-01'])).temperature_c.isna().all()


def test_partial_rain_and_trace_are_not_full_day_zero():
    data=observed();data.loc[:,'total_precipitation']=0;data.loc[0,'total_precipitation_Measurement_Code']='H';data.loc[1,'total_precipitation_Measurement_Code']='D'
    out=ssod_observations(data);assert pd.isna(out.precipitation_mm.iloc[0]) and out.precipitation_mm.iloc[1]==0


def test_gas_ppm_to_ppb_keeps_zeros_and_missing_and_never_becomes_pm25():
    values={'msradm':'111121','msrstename':'종로','msrdate':'2026-02','day1':'0.030','day2':0,'day3':None}
    mean=dict(values,msradm='서울시 평균');out=seoul_gas_observations({'list':[values,mean]},2026,2,{'111121':'11140'},'no2')
    assert out.value.iloc[0]==30 and out.value.iloc[1]==0 and np.isnan(out.value.iloc[2])
    assert 'pm25' not in out and out.unit.eq('ppb').all() and out.source_value_ppm.iloc[0]==.03
    assert values['day1']=='0.030' and out.source_representation.iloc[0]=='decimal_string'
    with pytest.raises(ValueError,match='published gas decimal'):
        seoul_gas_observations({'list':[dict(values,day1='0.03ppm'),mean]},2026,2,{'111121':'11140'},'no2')


def test_all_covariate_channels_exclude_target_and_future_and_keep_missing_day():
    frame=pd.DataFrame({'gas':np.arange(140,dtype=float),'weather':-np.arange(140,dtype=float)},index=pd.date_range('2026-01-01',periods=140))
    frame=frame.drop(frame.index[50]);day=pd.Timestamp('2026-04-11')
    before=past_covariate_windows(frame,[day],['gas','weather'])
    frame.loc[day:]=99999;after=past_covariate_windows(frame,[day],['gas','weather'])
    np.testing.assert_array_equal(before,after)
    assert before.shape==(1,2,96) and before[0,0,-1]==99 and np.isnan(before[0,0,46])
    with pytest.raises(ValueError):past_covariate_windows(frame,[frame.index[10]],['gas'])


def test_actual_collected_sources_replay_native_units_and_clock():
    from clicomap.data_access.paths import REPOSITORY
    result=verify_collection(REPOSITORY/'data/forecast_covariates/2026-11-04')
    assert result['weather_rows']==3220 and result['weather_stations']==1
    assert result['gas_rows']==22800 and result['raw_numeric_replay'] and not result['publication_times_verified']


def test_rehashing_a_future_weather_value_does_not_make_it_admissible(tmp_path):
    import shutil,json
    from hashlib import sha256
    from clicomap.data_access.paths import REPOSITORY
    source=REPOSITORY/'data/forecast_covariates/2026-11-04';target=tmp_path/'covariates';shutil.copytree(source,target)
    path=target/'ssod_kst_context_delay0h.parquet';frame=pd.read_parquet(path);frame.loc[100,'source_date_utc']+=pd.Timedelta(days=1);frame.to_parquet(path,index=False)
    receipt=json.loads((target/'collection.json').read_text(encoding='utf-8'));receipt['files'][path.name]=sha256(path.read_bytes()).hexdigest();(target/'collection.json').write_text(json.dumps(receipt),encoding='utf-8')
    with pytest.raises(ValueError,match='availability replay'):verify_collection(target)
