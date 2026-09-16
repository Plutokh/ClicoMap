"""Data contracts, boundary mapping and provenance."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re

import geopandas as gpd
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / 'clicomap' / 'data'
PROCESSED = DATA / 'processed'
WEATHER_COLUMNS = ['temperature_2m_c', 'dewpoint_temperature_2m_c',
                   'surface_pressure_hpa', 'u10_ms', 'v10_ms', 'pblh_m', 'precipitation_mm']
SIDO = {'서울특별시': '서울', '부산광역시': '부산', '대구광역시': '대구',
        '인천광역시': '인천', '광주광역시': '광주', '대전광역시': '대전',
        '울산광역시': '울산', '세종특별자치시': '세종', '경기도': '경기',
        '강원도': '강원', '강원특별자치도': '강원', '충청북도': '충북',
        '충청남도': '충남', '전라북도': '전북', '전북특별자치도': '전북',
        '전라남도': '전남', '경상북도': '경북', '경상남도': '경남', '제주특별자치도': '제주'}


def boundaries():
    geo = gpd.read_file(DATA / 'static' / 'sgg.geojson')
    geo['sgg_code'] = geo.sgg_code.astype(str)
    if geo.sgg_code.duplicated().any() or (~geo.geometry.is_valid).any():
        raise ValueError('Invalid or duplicate boundary geometries')
    return geo.sort_values('sgg_code').reset_index(drop=True)


def region_name(value):
    value = re.sub(r'\s+', ' ', str(value).strip().replace('_', ' '))
    for old, new in SIDO.items():
        value = value.replace(old, new)
    return value


def station_address_key(address):
    # Compare the physical street address, not renamed province/district labels.
    # Only an exact station-code AND street-address match permits a fallback.
    street = str(address).split('(')[0].strip().split(maxsplit=2)
    return re.sub(r'\s+', '', street[2]) if len(street) == 3 else ''


class RegionMapper:
    """Names mapped to the repository's fixed boundary vintage. No equal allocation."""
    def __init__(self, geo=None, station_crosswalk=None):
        geo = boundaries() if geo is None else geo
        # Some display labels collapse 충북/충남 to 충청 and concatenate city+district.
        # Build identity from full province + short district name, never display labels.
        self.lookup = {region_name(str(r.sido_name) + ' ' + str(r.sgg_short_name)): str(r.sgg_code)
                       for r in geo.itertuples()}
        # Gunwi changed province, not geographic extent. Resolve to stored geometry.
        gunwi = [c for n, c in self.lookup.items() if n.endswith(' 군위군')]
        if len(gunwi) == 1:
            self.lookup.update({'대구 군위군': gunwi[0], '경북 군위군': gunwi[0]})
        sejong = [c for n, c in self.lookup.items() if n.startswith('세종')]
        if len(sejong) == 1:
            self.lookup['세종'] = sejong[0]
        self.lookup = {k.replace(' ', ''): v for k, v in self.lookup.items()}
        self.names = sorted(self.lookup, key=len, reverse=True)
        self.station_lookup = {}
        if station_crosswalk is not None:
            validate_keys(station_crosswalk, ('station_code', 'address_key'))
            self.station_lookup = {(str(r.station_code), r.address_key): str(r.sgg_code)
                                   for r in station_crosswalk.itertuples()}

    def resolve(self, name, address='', station_code=None):
        for candidate in (region_name(name).replace(' ', ''), region_name(address).replace(' ', '')):
            if candidate in self.lookup:
                return self.lookup[candidate]
            for key in self.names:
                if candidate.startswith(key):
                    return self.lookup[key]
        if station_code is not None:
            return self.station_lookup.get((str(station_code), station_address_key(address)))
        return None


def require_columns(frame, columns):
    missing = set(columns) - set(frame.columns)
    if missing:
        raise ValueError(f'Missing columns: {sorted(missing)}')


def validate_keys(frame, keys=('sgg_code', 'date')):
    require_columns(frame, keys)
    if frame[list(keys)].isna().any().any() or frame.duplicated(list(keys)).any():
        raise ValueError(f'Null or duplicate keys: {keys}')
    if 'sgg_code' in keys and not frame.sgg_code.astype(str).str.fullmatch(r'\d{5}').all():
        raise ValueError('sgg_code must be a five-digit string')


def daily_dates(values):
    """Validate local calendar-day labels; never silently shift UTC or truncate hours."""
    dates = pd.to_datetime(values, errors='raise')
    if dates.isna().any() or dates.dt.tz is not None or not dates.eq(dates.dt.normalize()).all():
        raise ValueError('Dates must be nonmissing, timezone-naive daily labels (KST convention)')
    return dates


def fingerprint(path):
    path = Path(path)
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(block)
    return {'source_file': str(path.relative_to(ROOT)) if path.is_relative_to(ROOT) else path.name,
            'sha256': digest.hexdigest(), 'size_bytes': path.stat().st_size}


def write_json(path, obj):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False), encoding='utf-8')


def write_frame(path, frame):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    frame.to_parquet(path, index=False)


def lineage(frame, path, source):
    frame = frame.copy()
    frame['source_file'] = str(path)
    frame['source'] = source
    frame['processed_at'] = pd.Timestamp.now(tz='UTC').isoformat()
    frame['retrieved_at'] = None  # Do not mistake local file mtime for retrieval date.
    frame['is_interpolated'] = False
    frame['is_aggregated'] = True
    return frame
