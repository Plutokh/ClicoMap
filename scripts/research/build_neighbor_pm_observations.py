"""Rebuild the small station-day archive from preserved AirKorea and ERA5 inputs."""

from collections import defaultdict
from datetime import date
import json
from math import fsum
from pathlib import Path
import sys

import pandas as pd


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from clicomap.data_access.replay_predictions import digest
from clicomap.data_access.weather_clock import load_clock
from clicomap.planning.weather_clock import clock_times


SITES = {'534421': ('44210', '충남 서산시', '독곶리', 'coastal'),
         '534422': ('44210', '충남 서산시', '동문동', 'inland'),
         '534433': ('44270', '충남 당진시', '송산면', 'coastal'),
         '534435': ('44270', '충남 당진시', '합덕읍', 'inland')}
MONTHS = ((2024, 12), (2025, 1), (2025, 2), (2025, 12))
DESTINATION = 'data/neighbor_pm_observations/seosan-dangjin-2025.json'


def read_month(year, month):
    path = ROOT / f'airkorea/{year}/{year}년 {month}월.xlsx'
    columns = ['지역', '망', '측정소코드', '측정소명', '측정일시', 'PM25', '주소']
    original = pd.read_excel(path, engine='calamine', usecols=columns)
    original.columns = ['city', 'network', 'code', 'site', 'time', 'pm', 'address']
    original['row'] = original.index + 2  # Excel header is row 1.
    original['code'] = original['code'].astype(str).str.removesuffix('.0')
    records = original[original['code'].isin(SITES)].copy()
    records['pm'] = pd.to_numeric(records['pm'], errors='coerce')
    groups, stations = defaultdict(list), {}
    used = set()
    for row in records.itertuples(index=False):
        region, city, site, group = SITES[row.code]
        stamp = str(row.time).removesuffix('.0')
        assert (row.city, row.network, row.site) == (city, '도시대기', site)
        assert len(stamp) == 10 and stamp[:6] == f'{year:04d}{month:02d}' and 1 <= int(stamp[-2:]) <= 24
        key = (row.code, stamp)
        if key in used:
            raise ValueError(f'Duplicate AirKorea station-hour {key}')
        used.add(key)
        day = date(int(stamp[:4]), int(stamp[4:6]), int(stamp[6:8])).isoformat()
        identity = dict(region=region, city=city, name=site, group=group, network=row.network, address=row.address)
        assert stations.setdefault(row.code, identity) == identity
        groups[day, row.code].append((int(row.row), None if not pd.notna(row.pm) or row.pm < 0 else float(row.pm)))
    assert set(stations) == set(SITES)
    dates = {}
    for (stamp, code), numbered in sorted(groups.items()):
        numbers = [p for _, p in numbered if p is not None]
        dates.setdefault(stamp, {})[code] = [fsum(numbers), len(numbers), len(numbered), numbered[0][0], numbered[-1][0]]
    src = dict(path=path.relative_to(ROOT).as_posix(), sha256=digest(path))
    return dates, stations, src


def wind_days(data):
    output, references = {}, {}
    for region in sorted({row[0] for row in SITES.values()}):
        material = load_clock(region)
        utc = {entry['utc_date']: entry for entry in material['rows']}
        references[region] = material['source_version']['manifest_sha256']
        for stamp in data:
            day = date.fromisoformat(stamp)
            if day.year != 2025 or day.month != 1:
                continue
            times = clock_times(stamp, 0, 24, 'instant')
            pairs = [(utc[at.date().isoformat()]['values']['u10_ms'][at.hour],
                      utc[at.date().isoformat()]['values']['v10_ms'][at.hour])
                     for at in times if at.date().isoformat() in utc]
            valid = [(u, v) for u, v in pairs if u is not None and v is not None]
            output.setdefault(stamp, {})[region] = [fsum(u for u, _ in valid), fsum(v for _, v in valid), len(valid)]
    return output, references


def main():
    daily, station_versions, files = {}, {}, {}
    for year, month in MONTHS:
        rows, identities, source = read_month(year, month)
        daily.update(rows)
        key = f'{year:04d}-{month:02d}'
        files[key], station_versions[key] = source, identities
    weather, references = wind_days(daily)
    artifact = dict(version=1, sources=files, station_versions=station_versions, daily=daily, wind=weather, weather_manifest=references)
    path = ROOT / DESTINATION
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(artifact, ensure_ascii=False, sort_keys=True, separators=(',', ':'))+'\n', encoding='utf-8', newline='\n')
    print(path, len(daily), len(weather), digest(path))


if __name__ == '__main__':
    main()
