"""Read historical PM2.5 model comparisons and their observation records."""

import calendar
import csv
import json
from datetime import date
from hashlib import sha256
from math import isfinite
from statistics import mean

from .paths import DataPaths, REPOSITORY


CASE_ID = 'seosan-2017-chungnam-industry'
SEOUL_CASE_ID = 'seoul-2020-12-11-seasonal-policy'
ROTATION_CASE_ID = 'seoul-2018-01-vehicle-rotation'
ROTATION_DATES = tuple(date(2018, 1, day).isoformat() for day in range(13, 19))
ROTATION_ISSUED = ('2018-01-15', '2018-01-17', '2018-01-18')
YEAR = 2017
MONTHS = (1, 4, 7, 10)
MIN_HOURS = 18
STATION_CODE = '534422'
FIELDS = ('date', 'base_ug_m3', 'policy_ug_m3', 'observed_ug_m3', 'observed_hours')


def case_dates():
    return tuple(date(YEAR, month, day) for month in MONTHS for day in range(1, calendar.monthrange(YEAR, month)[1] + 1))


def _case_directory(case_id, paths):
    paths = paths or DataPaths.from_environment()
    return (REPOSITORY / 'data/paired_daily_pm25' if paths.data_root == (REPOSITORY / 'clicomap/data').resolve()
            else paths.processed / 'paired_daily_pm25') / case_id


def load_case(paths=None):
    directory = _case_directory(CASE_ID, paths)
    manifest = json.loads((directory / 'manifest.json').read_text(encoding='utf-8'))
    raw = (directory / 'daily.csv').read_bytes()
    if (manifest['schema'] != 1 or manifest['case_id'] != CASE_ID or manifest['station']['code'] != STATION_CODE
            or manifest['model']['base_reduction'] != 0 or manifest['model']['policy_reduction'] != 0.3
            or manifest['ledger_sha256'] != sha256(raw).hexdigest()):
        raise ValueError('공개 일별 대조 자료의 식별자 또는 지문이 일치하지 않습니다.')
    reader = csv.DictReader(raw.decode('utf-8').splitlines())
    if tuple(reader.fieldnames or ()) != FIELDS:
        raise ValueError('일별 대조 자료의 열이 일치하지 않습니다.')

    rows = []
    for day, record in zip(case_dates(), reader, strict=True):
        base, policy = (float(record[key]) for key in FIELDS[1:3])
        observed = float(record['observed_ug_m3']) if record['observed_ug_m3'] else None
        hours = int(record['observed_hours'])
        concentrations = (base, policy) if observed is None else (base, policy, observed)
        if (record['date'] != day.isoformat() or not 0 <= hours <= 24 or (observed is not None) != (hours >= MIN_HOURS)
                or any(not isfinite(value) or value < 0 for value in concentrations)):
            raise ValueError('일별 대조 자료의 날짜·농도·관측시간이 유효하지 않습니다.')
        rows.append(dict(day=day, base=base, policy=policy, observed=observed, hours=hours, effect=base-policy))
    return manifest, rows


def load_clock_review(paths=None):
    directory = _case_directory(CASE_ID, paths)
    audit = json.loads((directory / 'clock-review.json').read_text(encoding='utf-8'))
    if (audit['schema'] != 1 or audit['case_id'] != CASE_ID or audit['trace_clock_verified'] is not False
            or audit['parent_ledger_sha256'] != sha256((directory / 'daily.csv').read_bytes()).hexdigest()):
        raise ValueError('서산 시각 점검과 원장의 연결을 확인할 수 없습니다.')
    return audit


def load_seoul_case(paths=None):
    directory = _case_directory(SEOUL_CASE_ID, paths)
    data = json.loads((directory / 'comparison.json').read_text(encoding='utf-8'))
    if (data['schema'] != 1 or data['case_id'] != SEOUL_CASE_ID or data['date'] != '2020-12-11'
            or data['station_count'] != 25 or [row['hour'] for row in data['rows']] != list(range(1, 25))):
        raise ValueError('서울 공식 발표 사례의 날짜 또는 관측 범위가 다릅니다.')
    concentrations = [row[key] for row in data['rows'] for key in ('observed', 'estimated_without')]
    if any(not isfinite(value) or value < 0 for value in concentrations):
        raise ValueError('서울 공식 발표 사례에 유효하지 않은 농도가 있습니다.')
    return data


def load_rotation_case(paths=None):
    directory = _case_directory(ROTATION_CASE_ID, paths)
    data = json.loads((directory / 'comparison.json').read_text(encoding='utf-8'))
    if (data['schema'] != 1 or data['case_id'] != ROTATION_CASE_ID or data['timezone'] != 'Asia/Seoul'
            or tuple(data['issued_days']) != ROTATION_ISSUED or data['minimum_observed_hours'] != MIN_HOURS
            or len(data['districts']) != 25 or data['model_grid_km'] != 1
            or data['assumed_vehicle_reduction'] != .5):
        raise ValueError('서울 차량 2부제 비교 자료의 범위 또는 연구 가정이 다릅니다.')
    if len({item['station_code'] for item in data['districts'].values()}) != 25:
        raise ValueError('서울 차량 2부제 비교 자료의 측정소가 중복됩니다.')
    for district in data['districts'].values():
        if tuple(row['date'] for row in district['rows']) != ROTATION_DATES:
            raise ValueError('서울 차량 2부제 모의와 관측의 날짜가 다릅니다.')
        for row in district['rows']:
            observed, hours = row['observed'], row['hours']
            values = [row['base'], row['change'], row['base'] + row['change']]
            if (not 0 <= hours <= 24 or (observed is not None) != (hours >= MIN_HOURS)
                    or not all(isfinite(value) for value in values) or min(values[0], values[2]) < 0
                    or (observed is not None and (not isfinite(observed) or observed < 0))):
                raise ValueError('서울 차량 2부제 비교 자료의 농도 또는 관측시간이 유효하지 않습니다.')
    return data


def rotation_average(case, district=None):
    """Use the same cohort for every day and every curve in the Seoul aggregate."""
    districts = case['districts']
    selected = [districts[district]] if district else [
        item for item in districts.values() if all(row['observed'] is not None for row in item['rows'])
    ]
    output = []
    for rows in zip(*(item['rows'] for item in selected), strict=True):
        base = mean(row['base'] for row in rows)
        change = mean(row['change'] for row in rows)
        observed = [row['observed'] for row in rows if row['observed'] is not None]
        output.append(dict(date=rows[0]['date'], base=base, change=change, applied=base+change,
                           observed=mean(observed) if observed else None))
    return len(selected), output


def load_rotation_weather(case, paths=None):
    directory = _case_directory(ROTATION_CASE_ID, paths)
    data = json.loads((directory / 'weather-reconstruction.json').read_text(encoding='utf-8'))
    cohort = {name for name, item in case['districts'].items()
              if all(row['observed'] is not None for row in item['rows'])}
    if (data['schema'] != 1 or data['case_id'] != ROTATION_CASE_ID
            or data['comparison_sha256'] != sha256((directory / 'comparison.json').read_bytes()).hexdigest()
            or tuple(row['date'] for row in data['rows']) != ROTATION_DATES
            or any(row['districts'].keys() != cohort for row in data['rows'])):
        raise ValueError('서울 기상 재구성의 날짜·지역 또는 원자료가 일치하지 않습니다.')
    signals = ('wind_ms', 'humidity_pct', 'mixing_height_m', 'temperature_c', 'rain_mm')
    for day in data['rows']:
        if (not all(isfinite(day['signals'][key]) for key in signals) or not isfinite(day['weather_shift'])
                or any(not isfinite(values[key]) or values[key] < 0
                       for values in day['districts'].values() for key in ('lag_only', 'weather'))):
            raise ValueError('서울 기상 재구성에 유효하지 않은 수치가 있습니다.')
    for key in ('overall', 'high', '2024', '2025'):
        metrics = data['holdout'][key]
        if (metrics['days'] <= 0 or metrics['district_days'] <= 0
                or not 0 <= metrics['weather'] < metrics['lag_only'] < float('inf')):
            raise ValueError('서울 기상 재구성의 검증 자료를 확인할 수 없습니다.')
    return data


def rotation_weather_series(data, observations, district=None):
    weather = {row['date']: row for row in data['rows']}
    result = []
    for row in observations:
        day = weather[row['date']]
        districts = day['districts']
        values = list(districts.values()) if district is None else [districts[district]] if district in districts else []
        additions = {key: mean(value[key] for value in values) if values else None for key in ('lag_only', 'weather')}
        result.append({**row, **additions, 'signals': day['signals'], 'weather_shift': day['weather_shift']})
    return result
