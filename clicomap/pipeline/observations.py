"""Normalize local AirKorea hourly workbooks and CAPSS annual workbooks."""
from __future__ import annotations

import json
from pathlib import Path
import re

import numpy as np
import pandas as pd

from .common import (PROCESSED, RegionMapper, boundaries, fingerprint, lineage, station_address_key,
                     require_columns, validate_keys, write_frame, write_json)


def normalize_pm(frame, mapper, min_hours=18):
    require_columns(frame, ['지역', '망', '측정소코드', '측정일시', 'PM25', '주소'])
    frame = frame.copy()
    frame['station_code'] = frame['측정소코드'].astype(str).str.replace(r'\.0$', '', regex=True)
    stamps = frame['측정일시'].astype(str).str.replace(r'\.0$', '', regex=True)
    # AirKorea intervals 01..24 belong to the printed KST calendar day.
    if not stamps.str.fullmatch(r'\d{10}').all():
        raise ValueError('AirKorea timestamp must be YYYYMMDDHH (hour 01..24)')
    hours = stamps.str[-2:].astype(int)
    if not hours.between(1, 24).all():
        raise ValueError('Unexpected AirKorea hour convention; expected 01..24')
    frame['date'] = pd.to_datetime(stamps.str[:8], format='%Y%m%d')
    frame['hour'] = hours
    # Since 2023, the same background site can appear under two networks.
    # Uniqueness is required within the selected urban network, not across networks.
    validate_keys(frame.loc[frame['망'].eq('도시대기')], ('station_code', 'date', 'hour'))
    locations = frame[['지역', '주소', 'station_code']].drop_duplicates()
    codes = {(r['지역'], r['주소'], r['station_code']): mapper.resolve(r['지역'], r['주소'], r['station_code'])
             for _, r in locations.iterrows()}
    frame['sgg_code'] = [codes[(a, b, c)] for a, b, c in zip(frame['지역'], frame['주소'], frame.station_code)]
    eligible = frame['망'].eq('도시대기')
    unmatched = frame.loc[eligible & frame.sgg_code.isna(), ['지역', '주소', 'station_code']].drop_duplicates()
    use = frame.loc[eligible & frame.sgg_code.notna()].copy()
    use['pm25'] = pd.to_numeric(use.PM25, errors='coerce')
    use.loc[~np.isfinite(use.pm25) | (use.pm25 < 0), 'pm25'] = np.nan
    # Station moves within a day are excluded rather than counted twice.
    counts = use.groupby(['station_code', 'date']).sgg_code.transform('nunique')
    use = use[counts == 1]
    stations = use.groupby(['sgg_code', 'station_code', 'date']).agg(
        pm25=('pm25', 'mean'), valid_hours=('pm25', 'count')).reset_index()
    stations.loc[stations.valid_hours < min_hours, 'pm25'] = np.nan
    daily = stations.groupby(['sgg_code', 'date']).agg(
        pm25=('pm25', 'mean'), station_count=('pm25', 'count'),
        reporting_stations=('station_code', 'count'), valid_hours=('valid_hours', 'sum')).reset_index()
    daily['quality_flag'] = np.where(daily.station_count > 0, 'observed', 'insufficient_hours')
    daily['timezone'] = 'Asia/Seoul'
    daily['is_real'] = daily.pm25.notna()
    validate_keys(daily)
    return daily, unmatched, stations


def build_pm_file(path, min_hours=18):
    path = Path(path)
    stamp = fingerprint(path)
    cache = PROCESSED / 'pm_partitions' / f'{path.parent.name}_{path.stem}.parquet'
    report_path = cache.with_suffix('.json')
    version = f'pm-v2-urban-{min_hours}-{fingerprint(boundaries_path())["sha256"]}'
    crosswalk_path = PROCESSED / 'station_boundary_crosswalk.parquet'
    crosswalk = pd.read_parquet(crosswalk_path) if crosswalk_path.exists() else None
    mapper = RegionMapper(station_crosswalk=crosswalk)
    if cache.exists() and report_path.exists():
        previous = json.loads(report_path.read_text(encoding='utf-8'))
        # A fallback cannot change an already resolved name. Rebuild only affected
        # cached files; the reference file hash tracks all fallback-based results.
        candidates = previous.get('unmatched_locations', []) + previous.get('reference_matched_locations', [])
        if crosswalk is not None and any(mapper.resolve(r['지역'], r['주소'], r['station_code']) for r in candidates):
            version += '-reference-' + fingerprint(crosswalk_path)['sha256']
        if previous.get('sha256') == stamp['sha256'] and previous.get('version') == version:
            return str(cache)
    raw = pd.read_excel(path, engine='calamine')
    native = RegionMapper()
    locations = raw.loc[raw['망'].eq('도시대기'), ['지역', '주소', '측정소코드']].drop_duplicates()
    matched = []
    for row in locations.to_dict('records'):
        code = str(row['측정소코드']).removesuffix('.0')
        if native.resolve(row['지역'], row['주소']) is None and mapper.resolve(row['지역'], row['주소'], code) is not None:
            matched.append({'지역': row['지역'], '주소': row['주소'], 'station_code': code})
    if matched and '-reference-' not in version:
        version += '-reference-' + fingerprint(crosswalk_path)['sha256']
    daily, unmatched, stations = normalize_pm(raw, mapper, min_hours)
    daily = lineage(daily, stamp['source_file'], 'AirKorea final hourly')
    daily['source_sha256'] = stamp['sha256']
    matched_codes = {r['station_code'] for r in matched}
    fallback_days = stations.loc[stations.station_code.isin(matched_codes), ['sgg_code', 'date']].drop_duplicates()
    daily = daily.merge(fallback_days.assign(station_reference_used=True), how='left', on=['sgg_code', 'date'])
    daily['station_reference_used'] = daily.station_reference_used.fillna(False).astype(bool)
    write_frame(cache, daily)
    write_frame(cache.with_name(cache.stem + '_stations.parquet'), stations)
    write_json(report_path, {**stamp, 'version': version, 'raw_rows': len(raw),
                            'cross_network_duplicate_rows': int(raw.duplicated(['측정소코드', '측정일시'], keep=False).sum()),
                            'daily_rows': len(daily), 'unmatched_locations': unmatched.to_dict('records'),
                            'reference_matched_locations': matched,
                            'station_reference_sha256': fingerprint(crosswalk_path)['sha256'] if matched else None})
    return str(cache)


def boundaries_path():
    from .common import DATA
    return DATA / 'static' / 'sgg.geojson'


def combine_pm(paths):
    if not paths:
        raise ValueError('No AirKorea files found')
    frame = pd.concat([pd.read_parquet(p) for p in paths], ignore_index=True)
    validate_keys(frame)
    # Explicit missing region-days; no synthetic observations or interpolation.
    grid = pd.MultiIndex.from_product([boundaries().sgg_code,
                                      pd.date_range(frame.date.min(), frame.date.max())], names=['sgg_code', 'date'])
    frame = frame.set_index(['sgg_code', 'date']).reindex(grid).reset_index()
    frame['quality_flag'] = frame.quality_flag.fillna('no_station_data')
    for col in ['station_count', 'reporting_stations', 'valid_hours']:
        frame[col] = frame[col].fillna(0).astype(int)
    for col in ['is_real', 'is_interpolated']:
        frame[col] = frame[col].fillna(False).astype(bool)
    if 'station_reference_used' not in frame:
        frame['station_reference_used'] = False
    frame['station_reference_used'] = frame.station_reference_used.fillna(False).astype(bool)
    frame['timezone'] = 'Asia/Seoul'
    write_frame(PROCESSED / 'pm25_sgg_daily.parquet', frame)
    summary = frame.assign(year=frame.date.dt.year).groupby('year').agg(
        rows=('pm25', 'size'), observed=('pm25', 'count'), sgg_count=('sgg_code', 'nunique'))
    write_json(PROCESSED / 'pm_quality.json', summary.reset_index().to_dict('records'))
    return frame


def build_station_reference(path):
    """Extract a fallback crosswalk from an original workbook with resolvable names."""
    raw = pd.read_excel(path, engine='calamine')
    require_columns(raw, ['측정소코드', '지역', '주소', '망'])
    out = raw.loc[raw['망'].eq('도시대기'), ['측정소코드', '지역', '주소']].drop_duplicates().copy()
    mapper = RegionMapper()
    out['station_code'] = out['측정소코드'].astype(str).str.replace(r'\.0$', '', regex=True)
    out['address_key'] = out['주소'].map(station_address_key)
    out['sgg_code'] = [mapper.resolve(a, b) for a, b in zip(out['지역'], out['주소'])]
    out = out[out.sgg_code.notna() & out.address_key.ne('')]
    ambiguity = out.groupby(['station_code', 'address_key']).sgg_code.nunique()
    if (ambiguity > 1).any():
        raise ValueError('Reference station and street address map to multiple districts')
    out = out.drop_duplicates(['station_code', 'address_key'])
    out = lineage(out[['station_code', 'address_key', 'sgg_code', '지역', '주소']], str(path), 'AirKorea station-address reference')
    out['source_sha256'] = fingerprint(path)['sha256']
    out['is_aggregated'] = False
    write_frame(PROCESSED / 'station_boundary_crosswalk.parquet', out)
    return f'{len(out)} station/address references; no coordinate-based boundary reconstruction'


def build_capss(paths):
    mapper = RegionMapper()
    frames = []
    for path in paths:
        stamp = fingerprint(path)
        year = int(re.search(r'20\d{2}', Path(path).name).group())
        raw = pd.read_excel(path, header=2, engine='calamine')
        require_columns(raw, ['시도', '시군구', '대분류', 'NOx', 'SOx', 'PM-2.5', 'VOCs', 'NH₃'])
        raw = raw.dropna(subset=['시도', '시군구', '대분류'])
        raw['source_region'] = raw['시도'].astype(str) + ' ' + raw['시군구'].astype(str)
        raw['sgg_code'] = raw.source_region.map(mapper.resolve)
        raw['year'] = year
        raw['sector'] = raw['대분류']
        # kg/year -> tonnes/year, retaining coarse city totals as unmapped records.
        for src, dst in [('NOx', 'nox_tpy'), ('SOx', 'sox_tpy'), ('PM-2.5', 'pm25_tpy'), ('VOCs', 'voc_tpy'), ('NH₃', 'nh3_tpy')]:
            raw[dst] = pd.to_numeric(raw[src], errors='raise') / 1000
            # Blank cells remain unknown; they are not silently converted to zero.
            if (raw[dst] < 0).any() or np.isinf(raw[dst]).any():
                raise ValueError(f'Invalid CAPSS emissions: {path} {src}')
        keep = ['source_region', 'sgg_code', 'year', 'sector', 'nox_tpy', 'sox_tpy', 'pm25_tpy', 'voc_tpy', 'nh3_tpy']
        out = raw[keep].copy()
        validate_keys(out, ('source_region', 'year', 'sector'))
        out['quality_flag'] = np.where(out.sgg_code.notna(), 'observed', 'unmapped_or_coarse_region')
        frames.append(lineage(out, stamp['source_file'], 'CAPSS annual workbook').assign(source_sha256=stamp['sha256']))
    if not frames:
        raise ValueError('No CAPSS files found')
    out = pd.concat(frames, ignore_index=True)
    validate_keys(out, ('source_region', 'year', 'sector'))
    write_frame(PROCESSED / 'capss_sector_yearly.parquet', out)
    write_json(PROCESSED / 'capss_quality.json', {
        'rows': len(out), 'years': sorted(out.year.unique().tolist()),
        'mapped_sgg': int(out.sgg_code.nunique()),
        'unmapped_regions': sorted(out.loc[out.sgg_code.isna(), 'source_region'].unique().tolist()),
        'allocation': 'No city totals allocated to districts'})
    return out
