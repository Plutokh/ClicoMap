"""Recover prior-evening pollutant state from original hourly AirKorea files.

Keeps the urban network, the existing fixed-region mapper and >=18-hour PM-day
rule. A six-hour segment requires >=4 valid hours. Never uses today's pollutants.
"""
import io
import json
from pathlib import Path
import zipfile

import numpy as np
import pandas as pd

from .common import PROCESSED, ROOT, RegionMapper, fingerprint, validate_keys, write_frame, write_json
from .improvement_features import IMPROVED, RAW_NEW

COLS = ['지역','망','측정소코드','측정일시','PM25','주소','NO2','CO','O3']
VALUES = ['pm_late6','pm_early6','pm_max_hour','no2_day','co_day','o3_day']


def normalize_hourly_state(raw, mapper):
    if not set(COLS) <= set(raw):
        raise ValueError('Missing hourly pollutant/state columns')
    raw = raw.loc[raw['망'].eq('도시대기')].copy()
    raw['station_code'] = raw['측정소코드'].astype(str).str.removesuffix('.0')
    stamp = raw['측정일시'].astype(str).str.removesuffix('.0')
    if not stamp.str.fullmatch(r'\d{10}').all():
        raise ValueError('Invalid hourly timestamp')
    raw['date'] = pd.to_datetime(stamp.str[:8],format='%Y%m%d')
    raw['hour'] = stamp.str[-2:].astype(int)
    if not raw.hour.between(1,24).all():
        raise ValueError('AirKorea hours must be 01..24 KST')
    validate_keys(raw,('station_code','date','hour'))
    locs = raw[['지역','주소','station_code']].drop_duplicates()
    mapping = {(a,b,c):mapper.resolve(a,b,c) for a,b,c in locs.itertuples(index=False,name=None)}
    raw['sgg_code'] = [mapping[(a,b,c)] for a,b,c in raw[['지역','주소','station_code']].itertuples(index=False,name=None)]
    unmatched = locs[[mapping[tuple(row)] is None for row in locs.itertuples(index=False,name=None)]]
    raw = raw.loc[raw.sgg_code.notna()].copy()
    changed = raw.groupby(['station_code','date']).sgg_code.transform('nunique').gt(1)
    raw = raw.loc[~changed].copy()
    for col in ['PM25','NO2','CO','O3']:
        raw[col] = pd.to_numeric(raw[col],errors='coerce')
        raw.loc[~np.isfinite(raw[col]) | raw[col].lt(0),col] = np.nan
    keys = ['sgg_code','station_code','date']
    pm_day_count = raw.groupby(keys).PM25.count()
    segments = []
    for name, mask in [('pm_late6',raw.hour.ge(19)),('pm_early6',raw.hour.le(6))]:
        agg = raw.loc[mask].groupby(keys).PM25.agg(['mean','count'])
        result = agg['mean'].where(agg['count'].ge(4) & pm_day_count.reindex(agg.index).ge(18))
        segments.append(result.rename(name))
    maximum = raw.groupby(keys).PM25.max().where(pm_day_count.ge(18)).rename('pm_max_hour')
    segments.append(maximum)
    for col,name in [('NO2','no2_day'),('CO','co_day'),('O3','o3_day')]:
        g = raw.groupby(keys)[col].agg(['mean','count'])
        segments.append(g['mean'].where(g['count'].ge(18)).rename(name))
    station = pd.concat(segments,axis=1).reset_index()
    region = station.groupby(['sgg_code','date'])[VALUES].mean().reset_index()
    validate_keys(region)
    # Raw time H=24 belongs to the printed prior KST day, never shifted to next day.
    region['date'] += pd.Timedelta(days=1)
    region = region.rename(columns={c:'state_' + c + '_lag1' for c in VALUES})
    region['state_pm_late_minus_early_lag1'] = region.state_pm_late6_lag1 - region.state_pm_early6_lag1
    return region, unmatched


def build_historic():
    from .observations import boundaries_path
    sources, reports, pieces = [], [], []
    crosswalk = PROCESSED / 'station_boundary_crosswalk.parquet'
    mapper = RegionMapper(station_crosswalk=pd.read_parquet(crosswalk))
    version = {'code':fingerprint(Path(__file__)),'crosswalk':fingerprint(crosswalk),
               'boundary':fingerprint(boundaries_path())}
    files = sorted(p for p in (ROOT / 'airkorea').glob('*/*.xlsx') if p.parent.name.isdigit() and 2018 <= int(p.parent.name) <= 2025)
    if len(files) != 96:
        raise ValueError('Require the original 96 historical workbooks')
    for i,p in enumerate(files):
        source = fingerprint(p)
        cache = IMPROVED / 'intraday_partitions' / f'{p.parent.name}_{p.stem}.parquet'
        meta = cache.with_suffix('.json')
        saved = json.loads(meta.read_text(encoding='utf-8')) if meta.exists() else {}
        if cache.exists() and saved.get('source') == source and saved.get('version') == version:
            daily = pd.read_parquet(cache)
        else:
            raw = pd.read_excel(p,engine='calamine',usecols=COLS)
            daily, unmatched = normalize_hourly_state(raw,mapper)
            saved = {'source':source,'version':version,'raw_rows':len(raw),
                     'unmatched_locations':unmatched.to_dict('records')}
            write_frame(cache,daily)
            write_json(meta,saved)
        pieces.append(daily)
        sources.append(source)
        reports.append(saved)
        print(f'Hourly state {i+1}/96: {p.name}',flush=True)
    out = pd.concat(pieces,ignore_index=True)
    validate_keys(out)
    write_frame(IMPROVED / 'intraday_historic_lagged.parquet',out)
    write_json(IMPROVED / 'intraday_quality.json',{'sources':sources,'version':version,
        'rows':len(out),'missing_by_column':{k:int(v) for k,v in out.isna().sum().items()},
        'unmatched_by_file':[{'file':r['source']['source_file'],'locations':r['unmatched_locations']} for r in reports if r['unmatched_locations']],
        'units':{'pm':'ug/m3','NO2_CO_O3':'ppm as published by AirKorea'},
        'convention':'Prior KST day only; PM day >=18 hours; each 6-hour segment >=4 hours',
        'limitations':['Station means for different segments may have different contributing stations',
                      'Gas variables are retrospective finalized/provisional observations, not verified real-time inputs',
                      'Past pollutants summarize initial state, not causal emissions or policy response']})
    return out


def build_fresh():
    """Call only AFTER the fresh-test first-access marker has been recorded."""
    if not any((p / 'fresh_evaluation_started.json').exists() for p in (PROCESSED.parent / 'models').glob('improvement_v*')):
        raise ValueError('Freeze and mark fresh evaluation before parsing fresh pollutants')
    mapper = RegionMapper(station_crosswalk=pd.read_parquet(PROCESSED / 'station_boundary_crosswalk.parquet'))
    parts = []
    with zipfile.ZipFile(RAW_NEW / 'airkorea_2026.zip') as z:
        for name in z.namelist():
            if name.endswith('.xlsx'):
                raw = pd.read_excel(io.BytesIO(z.read(name)),engine='calamine',usecols=COLS)
                daily,_ = normalize_hourly_state(raw,mapper)
                parts.append(daily)
    out = pd.concat(parts,ignore_index=True)
    validate_keys(out)
    write_frame(IMPROVED / 'intraday_fresh_lagged.parquet',out)
    return out


if __name__ == '__main__':
    build_historic()
