"""Join KEI's published January 2018 model tables to the AirKorea archive."""

import argparse
import json
import re
from hashlib import file_digest
from pathlib import Path
import sys

import pandas as pd


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from clicomap.data_access.paired_daily_pm25 import MIN_HOURS, ROTATION_CASE_ID, ROTATION_DATES, ROTATION_ISSUED


REPORT_SHA = 'de85f3955ef161bc0ad4b0a87dbaafbb82ccc91ec2fe5b828bf52a928a52b9c4'
AIRKOREA_SHA = 'd3ee1cdf88ee57a94db3ba5bde85365f7c25a484b6d8ee6a6383156dd92cd074'


def check_source(path, expected):
    with path.open('rb') as stream:
        if file_digest(stream, 'sha256').hexdigest() != expected:
            raise ValueError(f'Source archive differs from the reviewed copy: {path.name}')


def read_model_tables(report):
    import pdfplumber  # Only needed to rebuild from the original report.

    tables = []
    with pdfplumber.open(report) as pdf:
        for page, label in ((140, '2-54'), (153, '2-57')):
            printed = pdf.pages[page-1].extract_text()
            if f'<표 {label}>' not in printed:
                raise ValueError(f'Expected KEI Table {label}')
            rows = re.findall(r'^([가-힣]+구)((?: +[-\d.]+){6})$', printed, re.MULTILINE)
            result = {district: tuple(map(float, cells.split())) for district, cells in rows}
            if len(rows) != 25 or len(result) != 25:
                raise ValueError(f'Expected 25 districts in Table {label}')
            tables.append(result)
    if set(tables[0]) != set(tables[1]):
        raise ValueError('Model tables cover different districts')
    return tables


def read_observations(workbook, districts):
    columns = ['지역', '망', '측정소코드', '측정소명', '측정일시', 'PM25']
    frame = pd.read_excel(workbook, engine='openpyxl', usecols=columns)
    sites = frame.loc[frame['지역'].str.startswith('서울 ', na=False) & frame['망'].eq('도시대기')].copy()
    sites['district'] = sites['지역'].str.removeprefix('서울 ')
    stations = sites[['district', '측정소코드', '측정소명']].drop_duplicates()
    if (len(stations) != 25 or stations['측정소코드'].nunique() != 25
            or set(stations.district) != districts or not stations.district.eq(stations['측정소명']).all()):
        raise ValueError('Expected one urban background monitor per district')
    clock = sites['측정일시'].astype('int64').astype(str)
    sites['day'] = pd.to_datetime(clock.str[:8], format='%Y%m%d').dt.strftime('%Y-%m-%d')
    sites = sites.loc[sites.day.isin(ROTATION_DATES)].assign(hour=clock.str[8:].astype(int))
    hourly = sites.groupby(['district', 'day'])
    if (not sites.hour.between(1, 24).all() or sites.duplicated(['district', 'day', 'hour']).any()
            or len(hourly) != 150 or not hourly.size().eq(24).all()):
        raise ValueError('Expected a complete KST 01–24 slot grid')
    sites['PM25'] = pd.to_numeric(sites['PM25']).replace(-999, float('nan'))
    if sites['PM25'].dropna().lt(0).any():
        raise ValueError('Invalid AirKorea PM2.5 concentration')
    return stations, sites.groupby(['district', 'day'])['PM25'].agg(['mean', 'count'])


def build(report, workbook):
    check_source(report, REPORT_SHA)
    check_source(workbook, AIRKOREA_SHA)
    baseline, change = read_model_tables(report)
    stations, observations = read_observations(workbook, set(baseline))
    districts = {}
    for district, codes in stations.set_index('district').iterrows():
        rows = []
        for day, base, delta in zip(ROTATION_DATES, baseline[district], change[district], strict=True):
            observed, hours = observations.loc[district, day]
            rows.append(dict(date=day, base=base, change=delta, hours=int(hours),
                             observed=round(float(observed), 6) if hours >= MIN_HOURS else None))
        districts[district] = dict(station_code=str(codes['측정소코드']), rows=rows)
    return dict(
        schema=1, case_id=ROTATION_CASE_ID, timezone='Asia/Seoul', minimum_observed_hours=MIN_HOURS,
        issued_days=ROTATION_ISSUED, assumed_vehicle_reduction=.5, model_grid_km=1,
        source=dict(report='https://www.kei.re.kr/elibList.es?act=view&c_id=721890&elibName=researchreport&mid=a10101050000',
                    pdf='https://library.kei.re.kr/pyxis-api/1/digital-files/49b9c1f1-4cee-49bf-b977-5094ba8add8b',
                    report_sha256=REPORT_SHA, base_table='2-54', change_table='2-57',
                    observation='https://www.airkorea.or.kr/web/last_amb_hour_data?pMENU_NO=123',
                    observation_sha256=AIRKOREA_SHA,
                    notices=['https://www.korea.kr/briefing/policyBriefingView.do?newsId=156248427',
                             'https://news.seoul.go.kr/env/archives/77378',
                             'https://mediahub.seoul.go.kr/archives/1135834']),
        districts=districts,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--report', type=Path, required=True)
    parser.add_argument('--observation', type=Path, default=ROOT/'airkorea/2018/2018년 1월.xlsx')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    result = build(args.report, args.observation)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False)+'\n',
                           encoding='utf-8', newline='\n')


if __name__ == '__main__':
    main()
