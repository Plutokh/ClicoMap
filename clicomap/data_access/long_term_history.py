"""Annual implementation evidence and quality-qualified local context."""
import hashlib
import json
from pathlib import Path
import numpy as np
import pandas as pd
from .paths import REPOSITORY
from .policy_history import quality_checked_observations
from .event_replay import quality_checked_weather

ROOT=REPOSITORY/'data/long_term_history/2026-10-15'
CONTEXT_FIELDS={'pm25':('실측 연평균 PM2.5','µg/m³'), 'wind_speed_mean_ms':('연평균 풍속','m/s'),
    'pblh_m':('연평균 혼합 높이','m'),'temperature_2m_c':('연평균 기온','°C')}


def load_bundle(root=ROOT):
    receipt=json.loads((Path(root)/'manifest.json').read_text(encoding='utf-8'))
    for name,expected in receipt['outputs'].items():
        if Path(name).name!=name or hashlib.sha256((Path(root)/name).read_bytes()).hexdigest()!=expected:
            raise ValueError('장기 시행 근거가 검토 기록과 다릅니다.')
    data=json.loads((Path(root)/'reviewed.json').read_text(encoding='utf-8'))
    if data['version']!=1 or data['policy_effect_validated'] is not False:raise ValueError('장기 근거의 해석 범위를 확인하세요.')
    rows=pd.DataFrame(data['records'])
    if rows.duplicated(['case_id','year','field','status']).any() or not np.isfinite(rows.value).all():raise ValueError('장기 근거에 중복·결측이 있습니다.')
    if not set(rows.source_id)<=set(data['sources']) or not set(rows.field)<=set(data['fields']):raise ValueError('장기 근거의 출처가 없습니다.')
    return data


def cases_for_region(bundle,region):
    """Regional evidence first; unsupported scopes are explicit reference cases."""
    return sorted(bundle['cases'],key=lambda row:(not case_matches_region(row,region),row['id']))


def case_matches_region(case,region):
    return str(region) in case.get('region_codes',[]) or str(region)[:2] in case['region_prefixes']


def annual_context(observed,weather,region,years):
    """No annual value unless at least 75% of calendar days are qualified.

    The gate is a declared display completeness rule, not an AirKorea official
    annual-statistics certification. Local context stays at the selected SGG grain.
    """
    obs=observed.loc[observed.sgg_code.astype(str).eq(str(region))].copy()
    met=weather.loc[weather.sgg_code.astype(str).eq(str(region))].copy()
    for frame in (obs,met):
        frame['date']=pd.to_datetime(frame.date)
        if frame.duplicated('date').any():raise ValueError('연간 맥락 자료의 날짜가 중복되었습니다.')
    obs=quality_checked_observations(obs);met=quality_checked_weather(met)
    obs['pm25']=pd.to_numeric(obs.pm25,errors='coerce').where(lambda v:np.isfinite(v)&v.ge(0))
    rows=[]
    for year in years:
        expected=366 if pd.Timestamp(year=year,month=12,day=31).is_leap_year else 365
        for field in CONTEXT_FIELDS:
            frame=obs if field=='pm25' else met
            values=frame.loc[frame.date.dt.year.eq(year),field].replace([np.inf,-np.inf],np.nan).dropna()
            rows.append(dict(year=int(year),field=field,value=float(values.mean()) if len(values)/expected>=.75 else None,
                valid_days=len(values),expected_days=expected,scope=str(region),status='observed_context' if field=='pm25' else 'reanalysis_context'))
    return pd.DataFrame(rows)
