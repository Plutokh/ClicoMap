"""Daily replay must preserve scope, gaps, quality and wind conventions."""
from copy import deepcopy
import json
import numpy as np
import pandas as pd
import geopandas as gpd
from shapely.geometry import box
import pytest

from clicomap.data_access.event_replay import prepare_event_replay, wind_direction, nearby_regions
from clicomap.dashboard.history_playback import playback_html


@pytest.fixture
def inputs():
    geo=gpd.GeoDataFrame(dict(sgg_code=['11110','11140','26110'],sido_name=['서울','서울','부산'],
        sgg_short_name=['종로구','중구','중구']),geometry=[box(126.98,37.57,127.,37.59),
        box(126.98,37.54,127.,37.56),box(129.02,35.10,129.04,35.12)],crs=4326)
    day=pd.Timestamp('2025-01-22')
    dates=pd.date_range(day-pd.Timedelta(days=7),day+pd.Timedelta(days=7))
    obs=pd.DataFrame([dict(sgg_code=code,date=date,pm25=float(i),quality_flag='observed',
        is_real=True,is_interpolated=False,timezone='Asia/Seoul') for code in geo.sgg_code for i,date in enumerate(dates)])
    weather=obs.drop(columns=['pm25','is_real']).assign(quality_flag='reanalysis',valid_hours=24,
        wind_speed_mean_ms=2.,pblh_m=100.,precipitation_mm=0.,temperature_2m_c=-5.,u10_ms=2.,v10_ms=0.,source='test ERA5')
    event=dict(id='test',date='2025-01-22',title='test event',sido_prefixes=['11'],source_url='https://example.com/notice')
    return geo,obs,weather,event


def test_fixed_neighbors_daily_gaps_zero_and_complete_baselines(inputs):
    geo,obs,weather,event=inputs
    original=obs.copy(deep=True)
    obs=obs.drop(obs[(obs.sgg_code=='11140') & (obs.date=='2025-01-22')].index)
    obs.loc[(obs.sgg_code=='11110') & (obs.date=='2025-01-20'),'is_interpolated']=True
    weather.loc[(weather.sgg_code=='11110') & (weather.date=='2025-01-22'),'valid_hours']=23
    p,daily=prepare_event_replay(obs,weather,geo,'11110',event)
    assert len(p['frames'])==15 and len(p['regions'])==2
    assert [r['code'] for r in p['regions']]==['11110','11140']
    assert p['frames'][0]['values']['11110']['pm25']==0
    assert p['frames'][7]['neighbor_pm25'] is None and p['frames'][7]['neighbor_valid']==0
    assert p['baseline']['11110']['pm25']==dict(valid_days=2,mean=None)
    assert p['frames'][7]['values']['11110']['wind_speed_mean_ms'] is None
    assert p['frames'][7]['values']['11110']['wind_from_deg'] is None
    assert p['color_max']>=75 and p['interpretation']=='observed_context_not_causal_policy_effect'
    assert len(daily)==30 and original.pm25.notna().all()


def test_real_inputs_not_mutated_missing_weather_not_invented_and_other_notice_labeled(inputs):
    geo,obs,weather,event=inputs
    before_obs,before_met=obs.copy(deep=True),weather.copy(deep=True)
    other=dict(id='other',date='2025-01-21',sido_prefixes=['11'],title='additional record',evidence_stage='official_report_search_index')
    p,_=prepare_event_replay(obs,weather,geo,'11110',event,[other])
    assert p['frames'][6]['other_announcements'][0]['stage']=='official_report_search_index'
    assert p['frames'][7]['values']['11110']['precipitation_mm']==0
    assert p['frames'][7]['values']['11110']['temperature_2m_c']==-5
    pd.testing.assert_frame_equal(obs,before_obs);pd.testing.assert_frame_equal(weather,before_met)
    p,_=prepare_event_replay(obs,pd.DataFrame(),geo,'11110',event)
    assert all(f['values']['11110']['pblh_m'] is None for f in p['frames'])
    assert p['quality']['weather_valid_days']==0
    with pytest.raises(ValueError,match='중복'):
        prepare_event_replay(pd.concat([obs,obs.iloc[:1]]),weather,geo,'11110',event)


def test_wind_from_direction_and_vector_cancellation_are_not_confused():
    assert wind_direction(1,0)==270
    assert wind_direction(0,1)==180
    assert wind_direction(-1,0)==90
    assert wind_direction(0,-1)==0
    assert wind_direction(0,0) is None and wind_direction(.01,.01) is None
    assert wind_direction(None,1) is None


def test_copollutant_replay_join_preserves_date_zero_gaps_and_strict_means(inputs):
    geo,obs,weather,event=inputs
    gases=obs[['sgg_code','date']].assign(no2_ppb=40.,co_ppm=.75,o3_ppb=20.)
    gases.loc[(gases.sgg_code=='11110') & (gases.date=='2025-01-20'),'no2_ppb']=np.nan
    gases.loc[gases.date=='2025-01-22','co_ppm']=0.
    p,daily=prepare_event_replay(obs,weather,geo,'11110',event,copollutants=gases)
    assert p['frames'][7]['values']['11110']['co_ppm']==0.
    assert p['baseline']['11110']['no2_ppb']==dict(valid_days=2,mean=None)
    assert p['baseline']['11110']['o3_ppb']==dict(valid_days=3,mean=20.)
    assert next(f for f in p['fields'] if f['key']=='co_ppm')['digits']==2
    assert all(c in daily for c in ['no2_ppb','co_ppm','o3_ppb'])
    missing,_=prepare_event_replay(obs,weather,geo,'11110',event)
    assert all(f['values']['11110']['no2_ppb'] is None for f in missing['frames'])


def test_html_is_self_contained_and_source_text_cannot_end_script(inputs):
    geo,obs,weather,event=inputs
    p,_=prepare_event_replay(obs,weather,geo,'11110',event)
    p['regions'][0]['name']='</script><img onerror="bad()">'
    html=playback_html(p)
    assert '</script><img' not in html and '\\u003c/script\\u003e' in html
    payload=html.split('type="application/json">')[1].split('</script>')[0]
    assert json.loads(payload)['regions'][0]['name']==p['regions'][0]['name']
    assert '<script src=' not in html and '__PAYLOAD__' not in html
    assert 'setInterval' in html and 'document.hidden' in html
    assert '값을 보간하지 않습니다' in html
