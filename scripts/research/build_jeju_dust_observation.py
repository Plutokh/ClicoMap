"""Join public Jeju (184) dust dates to archived AirKorea station-hours."""

import argparse
from calendar import monthrange
from datetime import date
from hashlib import sha256
import json
from pathlib import Path
import re

import pandas as pd


ROOT = Path(__file__).resolve().parents[2]
OUTPUT = ROOT / 'clicomap/data/static/jeju_dust_observation.json'
YEARS = (2024, 2025)
MONTHS = (3, 4, 5)
SITES = {'339111': ('이도동', '도시대기'), '339112': ('연동', '도시대기'),
         '339211': ('노형로', '도로변대기'), '339312': ('고산리', '국가배경농도')}


def _table(path, caption):
    raw = path.read_bytes()
    text = raw.decode('utf-8')
    if 'value="184" selected' not in text:
        raise ValueError(f'Wrong KMA station: {path}')
    candidates = [table for table in re.findall(r'<table\b.*?</table>', text, re.S) if caption in table]
    if len(candidates) != 1:
        raise ValueError(f'Cannot find a single table with {caption}')
    return re.findall(r'<tr\b.*?</tr>', candidates[0], re.S), sha256(raw).hexdigest()


def dust_dates(path, year):
    rows, digest = _table(path, f'연도별 관측날짜 184 제주 | {year}년')
    result = set()
    for row in rows:
        day = re.search(r'<th[^>]*>\s*(\d{2})일', row)
        if not day:
            continue
        cells = re.findall(r'<td[^>]*>(.*?)</td>', row, re.S)
        if len(cells) != 12:
            raise ValueError(f'Unexpected month columns for {day[1]}')
        for month in MONTHS:
            if 'class="occur"' in cells[month-1]:
                result.add(date(year, month, int(day[1])).isoformat())
    return sorted(result), digest


def monthly_totals(path):
    rows, digest = _table(path, '연도별,월별 황사 관측일수')
    totals = {}
    for row in rows:
        year = re.search(r'<th[^>]*>\s*(20\d\d)년', row)
        if not year or int(year[1]) not in YEARS:
            continue
        cells = [re.sub(r'<[^>]*>', '', cell).strip() for cell in re.findall(r'<td[^>]*>(.*?)</td>', row, re.S)]
        if len(cells) != 12:
            raise ValueError('Unexpected month columns in KMA totals')
        totals[int(year[1])] = [0 if cells[month-1] == '.' else int(cells[month-1]) for month in MONTHS]
    return totals, digest


def observations(year, month):
    path = ROOT / f'airkorea/{year}/{year}년 {month}월.xlsx'
    names = ['지역', '망', '측정소코드', '측정소명', '측정일시', 'PM10', 'PM25', '주소']
    frame = pd.read_excel(path, engine='calamine', usecols=names)[names]
    frame.columns = ['city', 'network', 'code', 'name', 'stamp', 'pm10', 'pm25', 'address']
    frame['row'] = frame.index + 2
    frame['code'] = frame['code'].astype(str).str.removesuffix('.0')
    frame = frame[frame['code'].isin(SITES)].copy()
    frame['stamp'] = frame['stamp'].astype(str).str.removesuffix('.0')
    frame['day'] = frame['stamp'].str[:8]
    if not frame['city'].eq('제주 제주시').all() or frame.duplicated(['code', 'stamp']).any():
        raise ValueError(f'Unexpected station identity or duplicate: {path}')
    stations, days = {}, {}
    for (day, code), group in frame.groupby(['day', 'code']):
        identity = group[['name', 'network', 'address']].drop_duplicates()
        if len(identity) != 1:
            raise ValueError(f'Station identity changes within {day}: {code}')
        site = identity.iloc[0].to_dict()
        stamp = date(int(day[:4]), int(day[4:6]), int(day[6:])).isoformat()
        sheet_rows = sorted(group['row'].to_list())
        if (stamp[:7] != f'{year}-{month:02d}' or (site['name'], site['network']) != SITES[code] or
                stations.setdefault(code, site) != site or group['stamp'].str[-2:].nunique() != 24 or len(group) != 24 or
                set(group['stamp'].str[-2:]) != {f'{hour:02d}' for hour in range(1, 25)} or sheet_rows[-1]-sheet_rows[0] != 23):
            raise ValueError(f'Unexpected station-day or workbook row order: {day} {code}')
        values = []
        for key in ('pm10', 'pm25'):
            series = pd.to_numeric(group[key], errors='coerce').dropna()
            series = series[series >= 0]
            values.extend((int(len(series)), float(series.sum())))
        days.setdefault(stamp, {})[code] = [sheet_rows[0], sheet_rows[-1], *values]
    if len(days) != monthrange(year, month)[1] or any(set(items) != SITES.keys() for items in days.values()):
        raise ValueError(f'Incomplete station-day indexes: {path}')
    return stations, days, dict(path=path.relative_to(ROOT).as_posix(), sheet='Data',
                                sha256=sha256(path.read_bytes()).hexdigest())


def build(folder):
    totals, monthly_hash = monthly_totals(folder / 'kma-jeju-184-monthly-dust-source.html')
    artifact = dict(version=1, kma_station='184', kma_monthly_sha256=monthly_hash, years={})
    for year in YEARS:
        dates, digest = dust_dates(folder / f'kma-jeju-184-{year}-dust-source.html', year)
        counts = [sum(int(day[5:7]) == month for day in dates) for month in MONTHS]
        if counts != totals[year]:
            raise ValueError(f'KMA calendar does not match reported counts: {year}')
        stations, days, sources = {}, {}, {}
        for month in MONTHS:
            identities, records, source = observations(year, month)
            if stations and identities != stations:
                raise ValueError(f'Station identity changes between months: {year}')
            stations = identities
            days.update(records)
            sources[str(month)] = source
        artifact['years'][str(year)] = dict(kma_sha256=digest, event_dates=dates, month_counts=counts,
                                             air_files=sources, stations=stations, days=days)
    return artifact


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('kma_archive_folder', type=Path)
    args = parser.parse_args()
    OUTPUT.write_text(json.dumps(build(args.kma_archive_folder), ensure_ascii=False, separators=(',', ':'))+'\n',
                      encoding='utf-8', newline='\n')
