"""Bind the Gangneung AirKorea hour rows to public fire, dust, and weather records."""

import argparse
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
from pathlib import Path
import re

import pandas as pd


ROOT = Path(__file__).resolve().parents[2]
OUTPUT = ROOT / 'clicomap/data/static/gangneung_fire_observation.json'
XLSX = ROOT / 'airkorea/2023/2023년 4월.xlsx'
SITES = {'632131': '주문진읍', '632132': '옥천동'}
KST = timezone(timedelta(hours=9))
DAYS = tuple(f'2023-04-{day:02d}' for day in range(9, 18))
NOAA_SOURCE = 'https://noaa-global-hourly-pds.s3.amazonaws.com/2023/47105099999.csv'
FIRMS_SOURCE = ('https://firms.modaps.eosdis.nasa.gov/data/country/viirs-jpss1/2023/'
               'viirs-jpss1_2023_Republic_of_Korea.csv')
WEATHER_DIGEST = 'e5c3632fa01c421817bb5dcdbc8333d7a25cc1e04d058a245147bdde8903b26d'
FIRE_DIGEST = 'fdf0c3308f2640a62d8de869883cdd35abb526436d078f479f423d4d189507a3'


def _read_pm():
    names = ['지역', '망', '측정소코드', '측정소명', '측정일시', 'PM10', 'PM25', '주소']
    frame = pd.read_excel(XLSX, engine='calamine', usecols=names)[names]
    frame.columns = ['region', 'network', 'code', 'name', 'stamp', 'pm10', 'pm25', 'address']
    frame['line'] = frame.index + 2
    frame['code'] = frame['code'].astype(str).str.removesuffix('.0')
    frame['stamp'] = frame['stamp'].astype(str).str.removesuffix('.0')
    frame = frame[frame['code'].isin(SITES) & frame['stamp'].str[:8].between('20230409', '20230417')]
    if len(frame) != len(DAYS)*24*len(SITES) or frame.duplicated(['code', 'stamp']).any():
        raise ValueError('Incorrect or duplicate AirKorea source keys')
    for pollutant in ('pm10', 'pm25'):
        frame[pollutant] = pd.to_numeric(frame[pollutant], errors='coerce')
    identity, entries = {}, {}
    for row in frame.itertuples(index=False):
        site = dict(name=row.name, network=row.network, address=row.address)
        if (row.region, row.network, row.name) != ('강원 강릉시', '도시대기', SITES[row.code]) or identity.setdefault(row.code, site) != site:
            raise ValueError(f'Unexpected AirKorea station {row.code}')
        day, hour = f'{row.stamp[:4]}-{row.stamp[4:6]}-{row.stamp[6:8]}', int(row.stamp[-2:])
        if day not in DAYS or not 1 <= hour <= 24:
            raise ValueError(f'Invalid AirKorea hour index {row.stamp}')
        values = [float(value) if pd.notna(value) and value >= 0 else None for value in (row.pm10, row.pm25)]
        entries.setdefault(day, {}).setdefault(hour, {})[row.code] = [int(row.line), *values]
    return dict(workbook=XLSX.relative_to(ROOT).as_posix(), sheet='Data',
                sha256=sha256(XLSX.read_bytes()).hexdigest(), stations=identity, days=entries)


def _dust(path):
    raw = path.read_bytes()
    text = raw.decode('utf-8')
    if '연도별 관측날짜 104 북강릉 | 2023년' not in text:
        raise ValueError('Wrong KMA station archive')
    table, = (item for item in re.findall(r'<table\b.*?</table>', text, re.S)
              if '연도별 관측날짜 104 북강릉 | 2023년' in item)
    dates = []
    for row in re.findall(r'<tr\b.*?</tr>', table, re.S):
        day = re.search(r'<th[^>]*>\s*(\d{2})일', row)
        if day:
            cells = re.findall(r'<td[^>]*>(.*?)</td>', row, re.S)
            if len(cells) != 12:
                raise ValueError(f'Wrong KMA grid for {day[1]}')
            if 'class="occur"' in cells[3]:
                dates.append(f'2023-04-{day[1]}')
    if not {'2023-04-11', '2023-04-12', '2023-04-13', '2023-04-14'} <= set(dates):
        raise ValueError('KMA dust dates changed for the case')
    return dict(sha256=sha256(raw).hexdigest(), dates=sorted(set(DAYS) & set(dates)))


def _fire(path):
    value = json.loads(path.read_text(encoding='utf-8'))
    if value['source'] != FIRMS_SOURCE or value['sha256'] != FIRE_DIGEST or value['national_rows'] != 8184:
        raise ValueError('NASA FIRMS source does not match')
    saved = []
    for row in value['window']:
        hour = row['acq_time'].zfill(4)
        utc = datetime.fromisoformat(f"{row['acq_date']}T{hour[:2]}:{hour[2:]}").replace(tzinfo=timezone.utc)
        local = utc.astimezone(KST)
        lat, lon = float(row['latitude']), float(row['longitude'])
        if (row['satellite'] != 'N20' or row['instrument'] != 'VIIRS' or row['time_kst'] != local.isoformat()
                or not 37.60 <= lat <= 37.95 or not 128.70 <= lon <= 129.05):
            raise ValueError('Unexpected NOAA-20 product, time, or coordinate')
        saved.append(dict(utc=utc.isoformat(), kst=local.isoformat(), lat=lat, lon=lon,
                          type=int(row['type']), confidence=row['confidence']))
    if len(saved) != 11 or len({(row['utc'], row['lat'], row['lon']) for row in saved}) != len(saved):
        raise ValueError('Unexpected NOAA-20 fire rows')
    return dict(sha256=FIRE_DIGEST, station='NOAA-20 VIIRS', rows=saved)


def _weather(path):
    value = json.loads(path.read_text(encoding='utf-8'))
    if value['source'] != NOAA_SOURCE or value['sha256'] != WEATHER_DIGEST or value['station'] != '47105099999':
        raise ValueError('NOAA weather station source does not match')
    rows = {}
    for row in value['selected']:
        utc = datetime.fromisoformat(row['DATE']).replace(tzinfo=timezone.utc)
        local = utc.astimezone(KST)
        if local.date().isoformat() not in DAYS or local.minute or row['REPORT_TYPE'] != 'FM-12':
            continue
        direction, dq, mode, speed, sq = row['WND'].split(',')
        if mode != 'N' or dq not in ('0', '1', '4', '5') or sq not in ('0', '1', '4', '5') or direction == '999' or speed == '9999':
            continue
        stamp = local.isoformat()
        if stamp in rows:
            raise ValueError('Duplicate NOAA wind slot')
        rows[stamp] = dict(direction=int(direction), speed_m_s=int(speed)/10,
                           quality=[dq, sq], utc=utc.isoformat(), line=row['line'])
    if rows.get('2023-04-11T13:00:00+09:00', {}).get('speed_m_s') != 10.3:
        raise ValueError('NOAA wind row for the overpass not found')
    return dict(source=NOAA_SOURCE, sha256=WEATHER_DIGEST, rows=rows)


def build(folder):
    return dict(version=1, pm=_read_pm(), dust=_dust(folder/'kma-north-gangneung-104-2023-dust-source.html'),
                satellite=_fire(folder/'gangneung-viirs-noaa20-2023-04.json'),
                wind=_weather(folder/'gangneung-noaa-47105099999.json'))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('capture_folder', type=Path)
    args = parser.parse_args()
    OUTPUT.write_text(json.dumps(build(args.capture_folder), ensure_ascii=False, separators=(',', ':'))+'\n',
                      encoding='utf-8', newline='\n')
