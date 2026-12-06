"""Build and fingerprint the Seosan daily case from archived exports and AirKorea originals."""

import argparse
import csv
import hashlib
import json
from pathlib import Path
import sys

import numpy as np
import pandas as pd
import rdata
from shapely.geometry import Point, shape

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from clicomap.data_access.paired_daily_pm25 import CASE_ID, FIELDS, MIN_HOURS, MONTHS, STATION_CODE, YEAR, case_dates


DATA = ROOT / 'clicomap/data'
RAW = DATA / 'raw/lassocmaq_pilot_v1'
PROCESSED = DATA / 'processed/lassocmaq_pilot_v2'
MODEL_PAPER = 'https://doi.org/10.1371/journal.pone.0347073'
MODEL_CODE = ('https://github.com/HUKang-2000/LassoCMAQ/blob/'
              'f47c171816280676cb6c5258283ba884ba43f39a/LassoCMAQ_Source/app.R')
MODEL_ARCHIVE = 'https://doi.org/10.5281/zenodo.21459740'
AIRKOREA = 'https://www.airkorea.or.kr/web/last_amb_hour_data?pMENU_NO=125'
OBS_EXPORT = 'https://www.airkorea.or.kr/web/lastAmbHourDataExcel_'
YEARBOOK = 'https://www.airkorea.or.kr/jfile/readDownloadFile.do?fileId=167cf76a50b11&fileSeq=1'
YEARBOOK_SHA256 = '0f39d23590ab9f4d718d6e85535f05f725b3b632e1dfe44c8b6e65c1fdf18529'
LONGITUDE, LATITUDE = 126.4561, 36.7799


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def containing_grid():
    path = PROCESSED / 'source_grid.geojson'
    features = json.loads(path.read_text(encoding='utf-8'))['features']
    station = Point(LONGITUDE, LATITUDE)
    matches = [f['properties'] for f in features if shape(f['geometry']).covers(station)]
    if len(matches) != 1 or matches[0]['source_region_label'] != 'Chungnam':
        raise ValueError('Expected the station to belong to one Chungnam grid cell')
    return matches[0], digest(path)


def model_daily(rate, grid):
    path = RAW / f'chungnam_industry_r{rate:02d}.rds'
    receipt = json.loads(path.with_suffix('.rds.source.json').read_text(encoding='utf-8'))
    if (receipt['sha256'] != digest(path) or receipt['reduction'] != rate / 100 or receipt['source_region'] != 'Chungnam'
            or receipt['sector'] != 'Industry' or receipt['original_ctm_output']):
        raise ValueError(f'Scenario export receipt mismatch: {path.name}')
    if rate:
        inputs = path.with_suffix('.csv')
        control = pd.read_csv(inputs).set_index('Region')
        expected = pd.DataFrame(1., index=control.index, columns=control.columns)
        expected.loc['Chungnam', 'Industry'] = 1 - rate / 100
        if (digest(inputs) != receipt['input_sha256'] or control.shape != (17, 7) or not control.index.is_unique
                or not np.allclose(control, expected, rtol=0, atol=1e-12)):
            raise ValueError('Scenario must change only the Chungnam Industry factor')
    matrix = rdata.read_rds(path)['pm']
    if matrix.shape != (5494, 24, len(case_dates())):
        raise ValueError('Unexpected grid/hour/day export shape')
    local = matrix[grid['export_grid_index_1based'] - 1]
    if not np.isfinite(local).all() or (local < 0).any():
        raise ValueError('Unexpected model concentration in the selected grid')
    if rate == 0 and abs(local.mean() - grid['source_map_rounded_baseline']) > .05000001:
        raise ValueError('Selected grid cannot be reconciled with the published baseline map')
    return local.mean(axis=0), {key: receipt[key] for key in ('name', 'reduction', 'retrieved_at_utc', 'sha256', 'bytes')}


def observation_month(path, days):
    fields = ['날짜', '시도', '측정소명', '측정소코드', 'PM2.5']
    frame = pd.read_excel(path, engine='calamine', usecols=fields)
    if set(zip(frame['시도'], frame['측정소명'], frame['측정소코드'].astype(str))) != {('충남 서산시', '동문동', STATION_CODE)}:
        raise ValueError(f'Unexpected station identity: {path.name}')
    expected = [f'{day.isoformat()} {hour:02d}' for day in days for hour in range(1, 25)]
    if sorted(frame['날짜']) != expected:
        raise ValueError(f'Missing, repeated or misdated hourly rows: {path.name}')
    raw = frame['PM2.5'].astype('string').str.strip()
    measured = raw.mask(raw.isin(['', '-', '-999', '-999.0']))
    values = pd.to_numeric(measured, errors='coerce')
    if (measured.notna() & (~np.isfinite(values) | values.lt(0))).any():
        raise ValueError(f'Unexpected AirKorea concentration: {path.name}')
    keys = frame['날짜'].str.slice(0, 10)
    groups = values.groupby(keys).agg(['mean', 'count'])
    receipt = dict(file=path.name, sha256=digest(path), source_rows=len(frame), url=OBS_EXPORT,
                   form=dict(mang_code='3', district='041', station_list_=STATION_CODE, station_list_cnt='1', flag='Y',
                             from_date=days[0].isoformat(), to_date=days[-1].isoformat()))
    return groups, receipt


def build(source, destination):
    dates = case_dates()
    grid, grid_digest = containing_grid()
    base, base_receipt = model_daily(0, grid)
    policy, policy_receipt = model_daily(30, grid)
    observations, raw_sources = [], []
    for month in MONTHS:
        days = [day for day in dates if day.month == month]
        filename = f'airkorea-{STATION_CODE}-{YEAR}-{month:02d}.bin'
        frame, receipt = observation_month(source / filename, days)
        observations.append(frame)
        raw_sources.append(receipt)
    observed = pd.concat(observations)
    destination.mkdir(parents=True, exist_ok=True)
    ledger = destination / 'daily.csv'
    with ledger.open('w', encoding='utf-8', newline='') as stream:
        writer = csv.writer(stream, lineterminator='\n')
        writer.writerow(FIELDS)
        for day, before, after in zip(dates, base, policy, strict=True):
            iso = day.isoformat()
            mean, hours = observed.loc[iso]
            writer.writerow((iso, f'{before:.8f}', f'{after:.8f}', f'{mean:.8f}' if hours >= MIN_HOURS else '', int(hours)))
    manifest = dict(
        schema=1, case_id=CASE_ID, pollutant='PM2.5', unit='ug/m3', ledger_sha256=digest(ledger),
        station=dict(code=STATION_CODE, name='동문동', region='충남 서산시', longitude=LONGITUDE, latitude=LATITUDE,
                     coordinate_source=YEARBOOK, coordinate_source_page=381, coordinate_source_sha256=YEARBOOK_SHA256),
        model=dict(name='LassoCMAQ', inventory_year=2015, meteorology_year=YEAR, months=MONTHS, grid_km=9,
                   source_region='충청남도', source_sector='Industry', base_reduction=0, policy_reduction=.30,
                   grid=grid, geojson_sha256=grid_digest, exports=[base_receipt, policy_receipt],
                   paper=MODEL_PAPER, code=MODEL_CODE, original_cmaq_archive=MODEL_ARCHIVE,
                   calendar_basis='publication_month_order_inferred_no_timestamps', model_day_timezone_verified=False),
        observation=dict(provider='AirKorea', url=AIRKOREA, local_clock='Asia/Seoul for dates of hour-ending labels 01–24',
                         min_valid_hours=MIN_HOURS, raw_sources=raw_sources),
        implemented_policy_verified=False,
    )
    (destination / 'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--observations', type=Path, required=True)
    parser.add_argument('--output-dir', type=Path, default=ROOT / 'data/paired_daily_pm25' / CASE_ID)
    args = parser.parse_args()
    build(args.observations, args.output_dir)
