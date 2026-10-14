"""Observation-day alignment, pollutant units and frozen-source integrity."""
import json
import pandas as pd
import numpy as np
import pytest
from clicomap.data_access.replay_copollutants import observation_days, load_copollutants, digest


def ledger():
    return pd.DataFrame(dict(sgg_code=['11110']*4,date=pd.date_range('2025-01-01',periods=4),
        state_no2_day_lag1=[.020,0.,-1.,np.inf],state_co_day_lag1=[.7,.75,np.nan,-2.],
        state_o3_day_lag1=[.03,.031,.032,.033]))


def test_restore_actual_kst_day_and_units_without_filling_gaps_or_mutating():
    frame=ledger(); original=frame.copy(deep=True)
    out=observation_days(frame)
    assert out.date.iloc[0]==pd.Timestamp('2024-12-31')
    assert out.no2_ppb.iloc[:2].tolist()==[20.,0.]
    assert out.no2_ppb.iloc[2:].isna().all()
    assert out.co_ppm.iloc[:2].tolist()==[.7,.75]
    assert out.co_ppm.iloc[2:].isna().all()
    assert out.o3_ppb.tolist()==[30.,31.,32.,33.]
    pd.testing.assert_frame_equal(frame,original)
    with pytest.raises(ValueError,match='중복'):
        observation_days(pd.concat([frame,frame.iloc[:1]]))


def test_filtered_source_days_and_source_hash_fail_closed(tmp_path):
    daily=tmp_path/'ledger.parquet'; ledger().to_parquet(daily,index=False)
    quality=tmp_path/'quality.json'; quality.write_text(json.dumps(dict(units={'NO2_CO_O3':'ppm as published by AirKorea'},
        convention='Prior KST day only; PM day >=18 hours; each 6-hour segment >=4 hours')),encoding='utf-8')
    manifest=tmp_path/'manifest.json'; manifest.write_text(json.dumps({'inputs':{
        'daily':{'path':daily.name,'sha256':digest(daily)},'quality':{'path':quality.name,'sha256':digest(quality)}}}),encoding='utf-8')
    out,source=load_copollutants(tmp_path,['11110'],'2025-01-01','2025-01-02',manifest)
    assert out.date.tolist()==[pd.Timestamp('2025-01-01'),pd.Timestamp('2025-01-02')]
    assert out.no2_ppb.iloc[0]==0. and pd.isna(out.no2_ppb.iloc[1])
    assert source['forecast_availability_verified'] is False
    quality.write_text('{}',encoding='utf-8')
    with pytest.raises(ValueError,match='출처 기록'):
        load_copollutants(tmp_path,['11110'],'2025-01-01','2025-01-02',manifest)
