"""Archive provisional Seoul PM2.5 labels separately from confirmed observations.

Endpoint and fields are from the official dayAverage page and its statistics.js.
No API key, model fitting, forecast scoring, or production-data replacement.
"""
import argparse
import calendar
from datetime import date, datetime, timezone
from hashlib import sha256
import json
import math
from pathlib import Path
import re

import pandas as pd
import requests

ROOT = Path(__file__).resolve().parents[2]
PAGE = 'https://cleanair.seoul.go.kr/statistics/dayAverage'
ENDPOINT = 'https://cleanair.seoul.go.kr/statistics/period/day'
SCRIPT = 'https://cleanair.seoul.go.kr/js/statistics.js?v=20250930'


def digest(path):
    return sha256(Path(path).read_bytes()).hexdigest()


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False)+'\n', encoding='utf-8')


def normalize(payload, year, month, station_map):
    """Require the registered station set; keep true zeros and missingness distinct."""
    if isinstance(payload, str):
        payload = json.loads(payload)
    raw = payload['list']
    if not isinstance(raw, list):
        raise ValueError('Source list changed')
    seen = set(); rows = []; mean_rows = 0
    for item in raw:
        code = str(item['msradm'])
        if code == '서울시 평균':
            mean_rows += 1
            continue
        if code not in station_map or code in seen:
            raise ValueError('Unknown or duplicate station: '+code)
        if str(item['msrdate'])[:7] != f'{year}-{month:02d}':
            raise ValueError('Source returned a different month')
        seen.add(code)
        for day in range(1, calendar.monthrange(year, month)[1]+1):
            field = 'day'+str(day)
            value = item.get(field)
            if field not in item:
                pm = None; quality = 'source_field_omitted'
            elif value is None or (isinstance(value, str) and value.strip() in ('', '-')):
                pm = None; quality = 'source_missing'
            elif type(value) in (int, float) and math.isfinite(value):
                pm = float(value) if value >= 0 else None
                quality = 'provisional_numeric' if value >= 0 else 'source_negative'
            else:
                raise ValueError('Unrecognized daily measurement')
            rows.append(dict(date=date(year, month, day).isoformat(), station_code=code,
                station_name=item['msrstename'], sgg_code=station_map[code], pm25=pm,
                quality=quality, final_confirmed=False))
    if seen != set(station_map) or mean_rows != 1:
        raise ValueError('Incomplete station set or missing/duplicate Seoul mean')
    return rows


def station_mapping(page, crosswalk):
    codes = set(re.findall(r'data-local="(\d{6})"', page))
    if len(codes) != 25:
        raise ValueError('Official urban station roster changed')
    table = crosswalk[crosswalk.station_code.astype(str).isin(codes)]
    groups = table.groupby(table.station_code.astype(str)).sgg_code.agg(lambda x: set(x.astype(str)))
    if set(groups.index) != codes or any(len(v) != 1 for v in groups):
        raise ValueError('Station-to-district crosswalk missing or ambiguous')
    mapped = {code: next(iter(values)) for code, values in groups.items()}
    if len(set(mapped.values())) != 25 or not all(v.startswith('11') for v in mapped.values()):
        raise ValueError('Expected 25 distinct Seoul districts')
    return mapped


def request_month(month):
    return dict(pollutantType='pm25', searchYear='2026', searchMonth=f'{month:02d}',
        searchDate=f'2026{month:02d}', pageNum=1, localCd=[], allLocalCdYn='Y')


def compare_overlap(frame, confirmed):
    """Source agreement only; do not call this forecast skill or final-label repair."""
    frame = frame.copy(); confirmed = confirmed.copy()
    frame['date'] = pd.to_datetime(frame.date)
    confirmed['date'] = pd.to_datetime(confirmed.date)
    confirmed = confirmed[confirmed.sgg_code.astype(str).str.startswith('11') &
        confirmed.date.between('2026-01-01', '2026-04-30')][['sgg_code', 'date', 'pm25']]
    merged = frame[frame.date.le('2026-04-30')].merge(confirmed, on=['sgg_code', 'date'],
        how='outer', suffixes=('_seoul', '_confirmed'), validate='one_to_one', indicator=True)
    valid = merged.pm25_seoul.notna() & merged.pm25_confirmed.notna()
    if not valid.any(): raise ValueError('No paired source overlap')
    diff = (merged.pm25_seoul-merged.pm25_confirmed)[valid]
    stats = dict(period=['2026-01-01', '2026-04-30'], join=merged._merge.value_counts().to_dict(),
        paired=int(valid.sum()), source_missing=int(merged.pm25_seoul.isna().sum()),
        confirmed_missing=int(merged.pm25_confirmed.isna().sum()), mae=float(diff.abs().mean()),
        max_abs_difference=float(diff.abs().max()), within_half_unit=float(diff.abs().le(.500001).mean()),
        within_one_unit=float(diff.abs().le(1).mean()), bias=float(diff.mean()),
        large_differences=int(diff.abs().gt(1).sum()),
        fresh_period_records=int(frame.date.ge('2026-05-01').sum()),
        fresh_period_observed=int((frame.date.ge('2026-05-01') & frame.pm25.notna()).sum()),
        note='Source agreement, not forecast skill. Provisional integer daily means and final hourly-derived >=18 valid-hour district means differ in rounding/completeness/revisions. No replacement or promotion.')
    return stats, merged.drop(columns='_merge')


def collect(folder, protocol, *, offline=False, confirmed_panel=None):
    if not protocol.exists():
        raise ValueError('Register validation protocol before target access')
    folder.mkdir(parents=True, exist_ok=True)
    session = requests.Session()
    page_path = folder/'dayAverage.html'; script_path = folder/'statistics.js'
    headers = {'Content-Type': 'application/json; charset=utf-8', 'Referer': PAGE}
    if not offline:
        page = session.get(PAGE, timeout=20); page.raise_for_status()
        # Only use normal anonymous-page CSRF fields in memory; never log cookies/tokens.
        for tag in re.findall(r'<meta\b[^>]+>', page.text):
            attrs = dict(re.findall(r'([\w_-]+)=["\']([^"\']*)["\']', tag))
            if attrs.get('name') == '_csrf':
                headers['X-CSRF-TOKEN'] = attrs.get('content', '')
        if not page_path.exists(): page_path.write_bytes(page.content)
        if not script_path.exists():
            script = session.get(SCRIPT, timeout=20); script.raise_for_status()
            script_path.write_bytes(script.content)
    crosswalk = ROOT/'clicomap/data/processed/station_boundary_crosswalk.parquet'
    mapping = station_mapping(page_path.read_text(encoding='utf-8'), pd.read_parquet(crosswalk))
    rows = []; receipts = []
    for month in range(1, 11):
        raw_path = folder/f'2026-{month:02d}.raw.json'
        receipt_path = folder/f'2026-{month:02d}.receipt.json'
        payload = request_month(month)
        if not raw_path.exists():
            if offline: raise ValueError('Missing cached month')
            response = session.post(ENDPOINT, json=payload, headers=headers, timeout=30)
            response.raise_for_status()
            # Keep the raw response even if the schema check fails; never treat it
            # as normalized evidence until its receipt and station set validate.
            raw_path.write_bytes(response.content)
            write_json(receipt_path, dict(retrieved_at=datetime.now(timezone.utc).isoformat(),
                url=ENDPOINT, request=payload, sha256=digest(raw_path), bytes=len(response.content), status=response.status_code))
        receipt = json.loads(receipt_path.read_text(encoding='utf-8'))
        if receipt['url'] != ENDPOINT or receipt['request'] != payload or receipt['sha256'] != digest(raw_path):
            raise ValueError('Cached source receipt mismatch')
        for row in normalize(json.loads(raw_path.read_bytes()), 2026, month, mapping):
            rows.append(row | dict(source_file=raw_path.name, source_sha256=receipt['sha256']))
        receipts.append(receipt | dict(file=raw_path.name))
        print(f'Validated 2026-{month:02d}: 25 districts', flush=True)
    frame = pd.DataFrame(rows)
    target = folder/'seoul_pm25_daily_provisional_2026_01_10.parquet'
    frame.to_parquet(target, index=False)
    write_json(folder/'collection.json', dict(source_page=PAGE, service_script=SCRIPT,
        source_status='not final confirmed; official notice on source page', unit='µg/m³',
        page_sha256=digest(page_path), service_script_sha256=digest(script_path),
        crosswalk_sha256=digest(crosswalk), protocol_sha256=digest(protocol),
        normalized_sha256=digest(target), normalized_file=target.name,
        records=len(frame), observed=int(frame.pm25.notna().sum()), missing=int(frame.pm25.isna().sum()),
        start=frame.date.min(), end=frame.date.max(), station_map=mapping, receipts=receipts,
        limits=['Seoul mean row excluded', 'No interpolation or missing-to-zero substitution',
            'Daily-hour completeness unavailable; not equivalent to confirmed AirKorea labels',
            'January-April overlap must be reconciled before May-October forecast scoring',
            'No forecasts computed; weather and all past-only contexts still required']))
    if confirmed_panel is not None:
        stats, overlap = compare_overlap(frame, pd.read_parquet(confirmed_panel))
        stats['confirmed_panel_sha256'] = digest(confirmed_panel)
        write_json(folder/'overlap.json', stats)
        overlap.to_parquet(folder/'overlap.parquet', index=False)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--folder', type=Path, required=True)
    parser.add_argument('--protocol', type=Path, required=True)
    parser.add_argument('--offline', action='store_true')
    parser.add_argument('--confirmed-panel', type=Path)
    args = parser.parse_args()
    collect(args.folder, args.protocol, offline=args.offline, confirmed_panel=args.confirmed_panel)
