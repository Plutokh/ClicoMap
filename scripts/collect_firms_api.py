"""Resumable NASA FIRMS regional archive collection; credentials never persisted.

Run `availability` first. Select one homogeneous product/range explicitly. Public
MAP_KEY is loaded locally; request URLs with the key are never logged or saved.
"""
import argparse
import hashlib
import io
import json
from pathlib import Path
import sys
import time

import pandas as pd
import requests

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from clicomap.pipeline.common import fingerprint, write_json

DEST = ROOT / 'clicomap/data/raw/model_improvement_2026-09-12/firms_api'
BASE = 'https://firms.modaps.eosdis.nasa.gov/api'
BOX = '110,25,135,45'


def get_key():
    path = Path.home() / '.firms_map_key.txt'
    key = path.read_text(encoding='utf-8-sig').strip()
    if not key.isalnum() or not 20 <= len(key) <= 100:
        raise ValueError('Local MAP_KEY file is empty or has an unexpected format')
    return key


def fetch(endpoint):
    try:
        r = requests.get(BASE + endpoint, timeout=90)
        if r.status_code != 200:
            raise RuntimeError(f'HTTP status {r.status_code}')
        if not r.content or r.text.lstrip().lower().startswith(('<html','<!doctype','invalid','error')):
            raise RuntimeError('Non-CSV response')
        frame = pd.read_csv(io.StringIO(r.text))
        return r.content, frame
    except Exception:
        # requests exceptions can expose the key embedded in the URL.
        raise RuntimeError('FIRMS API request failed; credential-bearing details suppressed') from None


def main():
    parser = argparse.ArgumentParser(__doc__)
    parser.add_argument('action', choices=['availability','collect'])
    parser.add_argument('--product', default='VIIRS_SNPP_SP', choices=['VIIRS_SNPP_SP','VIIRS_SNPP_NRT'])
    parser.add_argument('--start', default='2025-01-01')
    parser.add_argument('--end', default='2026-02-28')
    args = parser.parse_args()
    key = get_key()
    body, availability = fetch(f'/data_availability/csv/{key}/all')
    if not {'data_id','min_date','max_date'} <= set(availability):
        raise ValueError('Unexpected availability schema')
    write_json(DEST / 'availability.json', {'retrieved_at':pd.Timestamp.now(tz='UTC').isoformat(),
        'source':'https://firms.modaps.eosdis.nasa.gov/api/data_availability/',
        'products':availability.to_dict('records')})
    if args.action == 'availability':
        print(availability.to_json(orient='records'))
        return
    info = availability.loc[availability.data_id.eq(args.product)].iloc[0]
    start, end = pd.Timestamp(args.start), pd.Timestamp(args.end)
    if start < pd.Timestamp(info.min_date) or end > pd.Timestamp(info.max_date) or start > end:
        raise ValueError('Requested dates exceed published product availability')
    for day in pd.date_range(start, end, freq='5D'):
        last = min(day + pd.Timedelta(days=4), end)
        days = (last - day).days + 1
        name = f'{args.product}_{day:%Y-%m-%d}_{last:%Y-%m-%d}.csv'
        target = DEST / name
        sidecar = target.with_suffix('.source.json')
        if target.exists():
            meta = json.loads(sidecar.read_text())
            if fingerprint(target)['sha256'] != meta['sha256'] or meta['area'] != BOX:
                raise ValueError('Existing FIRMS file does not match its provenance')
            print(f'Reused {name}', flush=True)
            continue
        body, raw = fetch(f'/area/csv/{key}/{args.product}/{BOX}/{days}/{day:%Y-%m-%d}')
        required = {'latitude','longitude','acq_date','acq_time','frp','confidence'}
        if not required <= set(raw):
            raise ValueError('Unexpected archive CSV schema')
        dates = pd.to_datetime(raw.acq_date)
        if not dates.between(day,last).all():
            raise ValueError('Archive contains dates outside requested range')
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open('xb') as stream:
            stream.write(body)
        write_json(sidecar, {'source_page':'https://firms.modaps.eosdis.nasa.gov/api/area/',
            'product':args.product, 'area':BOX, 'start':str(day.date()), 'end':str(last.date()),
            'retrieved_at':pd.Timestamp.now(tz='UTC').isoformat(), 'rows':len(raw),
            'columns':raw.columns.tolist(), 'bytes':len(body), 'sha256':hashlib.sha256(body).hexdigest(),
            'credentials_stored':False, 'units':'FRP MW per detection; NOT PM emissions'})
        print(json.dumps({'file':name,'rows':len(raw),'columns':raw.columns.tolist()}), flush=True)
        time.sleep(.25)  # gentle request pacing, well below the documented quota


if __name__ == '__main__':
    try:
        main()
    except Exception as exc:
        print(f'FIRMS collection stopped: {type(exc).__name__}; credentials suppressed.', file=sys.stderr)
        raise SystemExit(1) from None
