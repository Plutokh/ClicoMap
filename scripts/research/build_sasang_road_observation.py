"""Extract the retained operation sample and matched calendar days of urban air observations."""

import argparse
from collections import Counter, defaultdict
import csv
from datetime import date, timedelta
from hashlib import sha256
from io import StringIO
import json
from math import fsum
from pathlib import Path

import pandas as pd


ROOT = Path(__file__).resolve().parents[2]
ARCHIVE = ROOT / 'airkorea/2021/2021년 1월.xlsx'
OUTPUT = ROOT / 'clicomap/data/static/sasang_road_observation.json'
STATIONS = {'221181': '학장동', '221282': '덕포동'}
WORK_DATE = date(2021, 1, 4)
ROUTES = {
    '가야대로': ('서면교차로 ~ 감전IC', '사상구 쪽 끝점 · 타 구 연결'),
    '강변대로': ('66광장 ~ 감전교차로', '사상구 쪽 끝점 · 관내 거리 미확인'),
    '농산물시장로': ('농산물도매시장교차로 ~ 강변대로', '엄궁시장 인근 · 실제 운행거리 미확인'),
}


def extract_operations(path):
    raw = path.read_bytes()
    try:
        decoded = raw.decode('utf-8-sig')
    except UnicodeDecodeError:
        decoded = raw.decode('cp949')
    entries = list(csv.DictReader(StringIO(decoded)))
    repetitions = Counter(tuple(row.values()) for row in entries)
    candidates = []
    for road, (description, scope) in ROUTES.items():
        matched = [(index, row) for index, row in enumerate(entries, 2)
                   if row['일자'] == WORK_DATE.isoformat() and row['도로명'] == road and row['비고'] == description]
        if not matched or len({tuple(row.values()) for _, row in matched}) != 1:
            raise ValueError(f'Expected one unambiguous record pattern for {road}')
        candidates.append(dict(road=road, endpoints=description, scope=scope,
                               lines=[index for index, _ in matched], line_length=matched[0][1]['라인길이']))
    return dict(rows=len(entries), distinct=len(repetitions), dates=dict(sorted(Counter(row['일자'] for row in entries).items())),
                candidates=candidates, sha256=sha256(raw).hexdigest())


def extract_observations():
    columns = ['지역', '망', '측정소코드', '측정소명', '측정일시', 'PM10', 'PM25', '주소']
    frame = pd.read_excel(ARCHIVE, engine='calamine', usecols=columns)[columns]
    frame.columns = ['city', 'network', 'code', 'station', 'stamp', 'pm10', 'pm25', 'address']
    frame['row'] = frame.index + 2
    frame['code'] = frame['code'].astype(str).str.removesuffix('.0')
    frame['stamp'] = frame['stamp'].astype(str).str.removesuffix('.0')
    station_rows = frame[frame['code'].isin(STATIONS)]
    if not (station_rows['city'].eq('부산 사상구').all() and station_rows['network'].eq('도시대기').all()):
        raise ValueError('Station identities do not match the source')
    days = {(WORK_DATE + timedelta(days=index)).strftime('%Y%m%d') for index in range(7)}
    samples = defaultdict(dict)
    for record in station_rows.itertuples(index=False):
        stamp, hour = record.stamp[:8], int(record.stamp[8:])
        if stamp not in days:
            continue
        key = date(int(stamp[:4]), int(stamp[4:6]), int(stamp[6:])).isoformat(), record.code
        if record.station != STATIONS[record.code] or hour not in range(1, 25) or hour in samples[key]:
            raise ValueError(f'Unexpected station or duplicate hour at {key}')
        samples[key][hour] = record
    entries = []
    for (day, code), hours in sorted(samples.items()):
        if len(hours) != 24:
            raise ValueError(f'Incomplete hour index at {day} {code}')
        original = [hours[hour] for hour in range(1, 25)]
        addressing = {row.address for row in original}
        if len(addressing) != 1:
            raise ValueError(f'Inconsistent station address at {day} {code}')
        data = dict(date=day, code=code, station=STATIONS[code], address=addressing.pop(),
                    sheet_rows=[int(row.row) for row in original])
        for name in ('pm10', 'pm25'):
            values = pd.to_numeric([getattr(row, name) for row in original], errors='coerce')
            valid = [float(value) for value in values if pd.notna(value) and value >= 0]
            data[name] = dict(total=fsum(valid), hours=len(valid))
        entries.append(data)
    if len(entries) != len(days) * len(STATIONS):
        raise ValueError('Expected two urban stations on each calendar day')
    return dict(rows=entries, path=ARCHIVE.relative_to(ROOT).as_posix(), sheet='Data',
                sha256=sha256(ARCHIVE.read_bytes()).hexdigest())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('operations_csv', type=Path)
    args = parser.parse_args()
    snapshot = dict(version=1, operations=extract_operations(args.operations_csv), air=extract_observations())
    OUTPUT.write_text(json.dumps(snapshot, ensure_ascii=False, indent=2) + '\n', encoding='utf-8', newline='\n')


if __name__ == '__main__':
    main()
