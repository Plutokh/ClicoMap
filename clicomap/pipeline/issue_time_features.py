"""Reconstruct source-day 01..20 KST features without post-cutoff QC leakage.

Finalized XLSX inputs do not prove historical real-time availability. This output
is explicitly a reconstruction and cannot pass the strict forecast snapshot gate.
"""
from __future__ import annotations

import argparse
from pathlib import Path
import json
import re

import numpy as np
import pandas as pd

from .common import PROCESSED, ROOT, RegionMapper, fingerprint, validate_keys, write_frame, write_json
from .intraday_features import COLS

OUT = PROCESSED / 'forecast_readiness_v1'


def cutoff_state(raw, mapper):
    if not set(COLS) <= set(raw):
        raise ValueError('Missing hourly source columns')
    raw = raw.loc[raw['망'].eq('도시대기')].copy()
    stamp = raw['측정일시'].astype(str).str.removesuffix('.0')
    if not stamp.str.fullmatch(r'\d{10}').all():
        raise ValueError('Invalid AirKorea hour stamp')
    raw['source_date'] = pd.to_datetime(stamp.str[:8], format='%Y%m%d')
    raw['hour'] = stamp.str[-2:].astype(int)
    if not raw.hour.between(1, 24).all():
        raise ValueError('Hours must be 01..24')
    # Filter BEFORE mapping, eligibility, aggregation and any data-derived QC.
    raw = raw.loc[raw.hour.le(20)].copy()
    raw['station_code'] = raw['측정소코드'].astype(str).str.removesuffix('.0')
    validate_keys(raw, ('station_code', 'source_date', 'hour'))
    locs = raw[['지역', '주소', 'station_code']].drop_duplicates()
    mapping = {tuple(r): mapper.resolve(*r) for r in locs.itertuples(index=False, name=None)}
    if any(v is None for v in mapping.values()):
        raise ValueError('Unmapped pre-cutoff station; investigate before reconstruction')
    raw['sgg_code'] = [mapping[tuple(r)] for r in raw[['지역', '주소', 'station_code']].itertuples(index=False, name=None)]
    if raw.groupby(['station_code', 'source_date']).sgg_code.nunique().gt(1).any():
        raise ValueError('Station changed district within the available day')
    for col in ['PM25', 'NO2', 'CO', 'O3']:
        raw[col] = pd.to_numeric(raw[col], errors='coerce')
        raw.loc[~np.isfinite(raw[col]) | raw[col].lt(0), col] = np.nan
    keys = ['sgg_code', 'station_code', 'source_date']
    values = []
    for col, name in [('PM25', 'pm'), ('NO2', 'no2'), ('CO', 'co'), ('O3', 'o3')]:
        agg = raw.groupby(keys)[col].agg(['mean', 'count'])
        # A prespecified 75% completeness rule for the 20-hour available window.
        values.append(agg['mean'].where(agg['count'].ge(15)).rename(name + '_mean_01_20'))
        if col == 'PM25':
            values.append(agg['count'].rename('pm_valid_hours_01_20'))
            values.append(raw.groupby(keys)[col].max().where(agg['count'].ge(15)).rename('pm_max_01_20'))
    for name, mask in [('pm_mean_01_06', raw.hour.le(6)), ('pm_mean_15_20', raw.hour.ge(15))]:
        agg = raw.loc[mask].groupby(keys).PM25.agg(['mean', 'count'])
        # Segment validity depends only on that segment, never later full-day QC.
        values.append(agg['mean'].where(agg['count'].ge(4)).rename(name))
    station = pd.concat(values, axis=1).reset_index()
    cols = [v.name for v in values]
    out = station.groupby(['sgg_code', 'source_date'])[cols].mean().reset_index()
    count = station.groupby(['sgg_code', 'source_date']).pm_mean_01_20.count().rename('pm_contributing_stations')
    out = out.merge(count.reset_index(), on=['sgg_code', 'source_date'], validate='one_to_one')
    out['pm_late_minus_early'] = out.pm_mean_15_20 - out.pm_mean_01_06
    out['date'] = out.source_date + pd.Timedelta(days=1)
    out['issue_at'] = out.source_date.dt.tz_localize('Asia/Seoul') + pd.Timedelta(hours=21)
    out['observation_window_end'] = out.source_date.dt.tz_localize('Asia/Seoul') + pd.Timedelta(hours=20)
    out['availability_verified'] = False
    out['source_status'] = 'finalized_observation_cutoff_reconstruction'
    validate_keys(out)
    return out


def reconstruct(year, month):
    if not 2018 <= year <= 2025 or not 1 <= month <= 12:
        raise ValueError('Only already-inspected historical years 2018..2025')
    files = [p for p in (ROOT / 'airkorea' / str(year)).glob('*.xlsx')
             if re.search(rf'\s0?{month}월\.xlsx$', p.name)]
    if len(files) != 1:
        raise ValueError('Expected one historical monthly workbook')
    source = files[0]
    path = OUT / 'cutoff_partitions' / f'{year}-{month:02d}.parquet'
    if path.exists() or path.with_suffix('.json').exists():
        raise FileExistsError('Keep existing reconstruction artifacts')
    crosswalk = PROCESSED / 'station_boundary_crosswalk.parquet'
    raw = pd.read_excel(source, engine='calamine', usecols=COLS)
    out = cutoff_state(raw, RegionMapper(station_crosswalk=pd.read_parquet(crosswalk)))
    write_frame(path, out)
    report = {'source': fingerprint(source), 'code': fingerprint(__file__),
              'crosswalk': fingerprint(crosswalk), 'output': fingerprint(path),
              'raw_rows': len(raw), 'district_day_rows': len(out),
              'target_start': str(out.date.min().date()), 'target_end': str(out.date.max().date()),
              'missing_by_column': {c: int(n) for c, n in out.isna().sum().items()},
              'scope': 'Cutoff reconstruction only; exact issue-time versions and receipt times unavailable',
              'post_cutoff_hours_used': 0, 'availability_verified': False,
              'model_trained': False, 'operational_forecast_validated': False,
              'units': {'pm': 'ug/m3', 'NO2_CO_O3': 'ppm'},
              'quality': '20-hour mean requires 15 valid hours; 6-hour segment requires 4; station means may use different stations'}
    write_json(path.with_suffix('.json'), report)
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(__doc__)
    parser.add_argument('--year', type=int, required=True)
    parser.add_argument('--month', type=int, required=True)
    args = parser.parse_args()
    report = reconstruct(args.year, args.month)
    print(json.dumps(report, ensure_ascii=True))
