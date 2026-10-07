"""Preserve official road-model inputs, audit them, and export descriptive tables.

Use --download to recover the exact published snapshot requests. Without it,
only locally preserved files are read. No application model or coefficient is
changed. Raw bytes remain under the ignored clicomap/data/raw directory.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
import subprocess
import sys
import xml.etree.ElementTree as ET

import openpyxl
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / 'clicomap/data/raw/road_update_2026-10-07'
OUTPUT = ROOT / 'data/road_model_inputs/2026-10-07'
SEOUL = 'https://data.seoul.go.kr/dataList/OA-21236/F/1/datasetView.do'
SEOUL_FILE = 'https://datafile.seoul.go.kr/bigfile/iot/inf/nio_download.do?useCache=false'
MANUAL = 'https://www.air.go.kr/article/view.do?articleId=491&boardId=8&currentPageNo=1&menuId=49'
TS = 'https://tmacs.kotsa.or.kr/web/TG/TG200/TG2200/Tg1700_02.jsp?mid=S3080'
TS_DATA = 'https://tmacs.kotsa.or.kr/web/TG/TG200/TG2200/Tg2119_AJAX.jsp'
SOURCES = [
    ('seoul_fleet_catalogue.html', SEOUL, SEOUL, 'metadata', None),
    ('seoul_fleet_202608.csv', SEOUL_FILE, SEOUL, 'data', 'infId=OA-21236&seq=50&seqNo=&infSeq=3'),
    ('seoul_fleet_202608.xlsx', SEOUL_FILE, SEOUL, 'data', 'infId=OA-21236&seq=51&seqNo=&infSeq=3'),
    ('capss_manual_catalogue.html', MANUAL, MANUAL, 'metadata', None),
    ('capss_manual_vii.pdf', 'https://www.air.go.kr/file/download.do?fileId=699', MANUAL, 'documentation', None),
    ('ts_fuel_vkt_catalogue.html', TS, TS, 'metadata', None),
    ('ts_fuel_vkt_2023.json', TS_DATA, TS, 'data', 'gubun=Tg1700_03&year=2023&carUse=%EC%A0%84%EC%B2%B4'),
    ('ts_fuel_vkt_2024.json', TS_DATA, TS, 'data', 'gubun=Tg1700_03&year=2024&carUse=%EC%A0%84%EC%B2%B4'),
    ('ts_fuel_vkt_layout.xml', 'https://tmacs.kotsa.or.kr/web/TG/TG200/TG2100/LayOut/Tg1700_02_LayOutXml.jsp?width=75', TS, 'metadata', None),
]
USES = ('관용', '자가용', '영업용')
TYPES = ('승용', '승합', '화물', '특수')
REGIONS = ('ALL', 'SEOUL', 'BUSAN', 'DAEGU', 'INCHEON', 'GWANGJU', 'DAEJEON', 'ULSAN',
           'SEJONG', 'GYEONGGI', 'GANGWON', 'CHUNGBUK', 'CHUNGNAM', 'JEONBUK', 'JEONNAM',
           'GYEONGBUK', 'GYEONGNAM', 'JEJU')


def checked_source(raw, name, url, page, kind, form):
    path = raw / name
    body = path.read_bytes()
    meta = json.loads(path.with_name(name + '.source.json').read_text(encoding='utf-8'))
    if (meta['sha256'] != hashlib.sha256(body).hexdigest() or meta['bytes'] != len(body)
            or meta['request_url'] != url or meta['form'] != form or meta['source_page'] != page
            or meta['kind'] != kind or meta['http_status'] != 200):
        raise ValueError(f'Original source or provenance changed: {name}')
    return dict(file=f'clicomap/data/raw/road_update_2026-10-07/{name}', **meta)


def audit_fleet(csv_path, xlsx_path):
    frame = pd.read_csv(csv_path, encoding='cp949', dtype=str)
    expected = ['기준일자', '시도_코드', '시군구_코드', '동_코드', '연료_코드', '시도명',
                '사용본거지 시군구', '읍면동(행정동)', '연료']
    counts = [t + (f'.{i}' if i else '') for i in range(3) for t in TYPES]
    if frame.columns.tolist() != expected + counts + ['계'] or frame.empty:
        raise ValueError('Unexpected fleet schema')
    if frame[expected].isna().any().any() or set(frame['기준일자']) != {'202608'}:
        raise ValueError('Missing fleet identity or unexpected reference month')
    if frame.duplicated(['기준일자', '시군구_코드', '동_코드', '연료_코드']).any():
        raise ValueError('Duplicate fleet grain; do not silently double count')
    numbers = frame[counts + ['계']].apply(pd.to_numeric, errors='raise')
    if numbers.isna().any().any() or not numbers.ge(0).all().all() or not numbers.mod(1).eq(0).all().all():
        raise ValueError('Fleet counts must be nonnegative integers')
    if not numbers[counts].sum(axis=1).eq(numbers['계']).all():
        raise ValueError('Fleet row totals do not balance')
    workbook = openpyxl.load_workbook(xlsx_path, read_only=True, data_only=True)
    try:
        header = list(workbook.active.iter_rows(min_row=7, max_row=8, values_only=True))
        if tuple(header[0][i] for i in (5, 9, 13)) != USES or any(tuple(header[1][i:i+4]) != TYPES for i in (5, 9, 13)):
            raise ValueError('XLSX grouped header does not confirm CSV column mapping')
    finally:
        workbook.close()
    pieces = []
    for i, use in enumerate(USES):
        for vehicle in TYPES:
            part = frame[['기준일자', '시군구_코드', '사용본거지 시군구', '연료_코드', '연료']].copy()
            part['use'] = use
            part['vehicle_type'] = vehicle
            part['registered_vehicles'] = numbers[vehicle + (f'.{i}' if i else '')].astype('int64')
            pieces.append(part)
    long = pd.concat(pieces).rename(columns={'기준일자': 'reference_month', '시군구_코드': 'sgg_code',
        '사용본거지 시군구': 'region_name', '연료_코드': 'fuel_code', '연료': 'fuel'})
    long = long.groupby(list(long.columns[:-1]), as_index=False).registered_vehicles.sum()
    if int(long.registered_vehicles.sum()) != int(numbers['계'].sum()):
        raise ValueError('Derived fleet total differs from original')
    report = dict(rows=len(frame), districts=frame['시군구_코드'].nunique(), fuel_labels=frame['연료'].nunique(),
        reference_month='202608', vehicles=int(numbers['계'].sum()), duplicate_keys=0, row_balance_failures=0,
        group_headers_confirmed_by='seoul_fleet_202608.xlsx rows 7-8', derived_rows=len(long),
        grain='district x use x vehicle_type x fuel; administrative-dong rows aggregated',
        emissions_share_ready=False, missing=['vehicle age/model year', 'vehicle size', 'district-specific VKT', 'speed', 'emission factors'],
        limitation='2026 stock cannot directly allocate CAPSS 2023 inventory; includes source-labelled 기타 dong records')
    return long, report


def audit_vkt(path, year, layout):
    fields = {node.attrib.get('dataField'): node.attrib.get('headerText')
              for node in ET.fromstring(layout.lstrip()).iter('DataGridColumn')}
    if any(key not in fields for key in REGIONS):
        raise ValueError('VKT region column definition is incomplete')
    records = json.loads(path.read_bytes())
    rows, keys = [], set()
    if not isinstance(records, list) or not records:
        raise ValueError('Empty VKT result')
    for record in records:
        identity = (record['CAR_USE_NM'], record['CAR_CLS_NM'], record['FUEL_CLS_NM'])
        if str(record['YEAR']) != str(year) or identity in keys:
            raise ValueError('Duplicate or wrong-year VKT row')
        keys.add(identity)
        for region in REGIONS:
            value = record[region]
            if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
                raise ValueError('VKT must be finite and nonnegative')
            rows.append(dict(year=year, geography_level='national' if region == 'ALL' else 'province',
                region=fields[region], region_field=region, use=identity[0], vehicle_type=identity[1], fuel=identity[2],
                km_per_vehicle_day=value, aggregate_row='계' in identity, source_zero=value == 0,
                methodology='pre_2025_weighted_estimate', district_applicability='province proxy only',
                source_file=path.name))
    return pd.DataFrame(rows), dict(year=year, source_rows=len(records), regions=len(REGIONS),
        derived_rows=len(rows), zero_cells=sum(r['source_zero'] for r in rows),
        unit='km/vehicle/day', district_resolution=False, age_resolution=False,
        zero_interpretation='source-reported zero; insufficient metadata to distinguish structural zero or lack of sample',
        methodology='weighted estimates through 2024; do not splice with unprocessed 2025+ measurements',
        aggregate_warning='계 rows overlap detailed rows and must never be summed as independent fleet categories')


def build(raw=RAW, output=OUTPUT):
    manifest = [checked_source(raw, *spec) for spec in SOURCES]
    fleet, fleet_report = audit_fleet(raw / 'seoul_fleet_202608.csv', raw / 'seoul_fleet_202608.xlsx')
    layout = (raw / 'ts_fuel_vkt_layout.xml').read_text(encoding='utf-8')
    vkts, reports = [], []
    for year in (2023, 2024):
        frame, report = audit_vkt(raw / f'ts_fuel_vkt_{year}.json', year, layout)
        vkts.append(frame)
        reports.append(report)
    if not (raw / 'capss_manual_vii.pdf').read_bytes().startswith(b'%PDF-'):
        raise ValueError('CAPSS manual is not a PDF')
    if '2025년부터' not in (raw / 'ts_fuel_vkt_catalogue.html').read_text(encoding='utf-8'):
        raise ValueError('VKT methodology-break notice missing')
    output.mkdir(parents=True, exist_ok=True)
    fleet.to_csv(output / 'seoul_fleet_by_district_type_fuel_use.csv', index=False, encoding='utf-8-sig')
    pd.concat(vkts).to_csv(output / 'ts_daily_vkt_by_type_fuel.csv', index=False, encoding='utf-8-sig')
    audit = dict(version=1, fleet=fleet_report, vkt=reports, model_updated=False, training_ready=False,
        manual=dict(edition='VII, April 2025', pages=412, road_chapter_start_pdf_page=171,
            hot_start_method_pdf_page=176, printed_page=148, deterioration_tables_pdf_pages=[177, 178],
            emission_factor_example_pdf_page=179, road_factor_appendix_start_pdf_page=347,
            appendix_inventory_reference_year=2020, factors_verified_for_capss_2023=False,
            scope='full manual including factor appendix acquired; applicable factors not extracted or promoted'),
        outstanding=['same-year district fleet age/type/fuel cross-table', 'local activity and speed distribution',
            'complete auditable NOx factors and category crosswalk', 'policy participation and enforceable cost evidence',
            'independent Korean CMAQ NOx-only policy-response scenarios'],
        failed_attempts=[dict(source='https://www.data.go.kr/data/15088483/fileData.do', outcome='connection timeout; not acquired'),
            dict(source='https://www.codil.or.kr/filebank/original/EC/OTKCEC240468/OTKCEC240468.pdf?stream=T', outcome='TLS handshake timeout; not acquired')])
    outputs = []
    for name in ('seoul_fleet_by_district_type_fuel_use.csv', 'ts_daily_vkt_by_type_fuel.csv'):
        body = (output / name).read_bytes()
        outputs.append(dict(file=name, sha256=hashlib.sha256(body).hexdigest(), bytes=len(body)))
    for name, value in [('manifest.json', dict(version=1, collection_date='2026-10-07', sources=manifest, derived_outputs=outputs)), ('audit.json', audit)]:
        (output / name).write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    return audit


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--download', action='store_true')
    args = parser.parse_args()
    if args.download:
        for name, url, page, kind, form in SOURCES:
            argv = [sys.executable, str(ROOT / 'scripts/collect_public_data.py'), name, url,
                    '--destination', str(RAW), '--source-page', page, '--kind', kind, '--max-mib', '60',
                    '--referer', 'https://data.seoul.go.kr/' if page == SEOUL else page,
                    '--note', 'Official road-model evidence snapshot; original bytes, not automatically approved model inputs.']
            if form:
                argv += ['--form', form]
            subprocess.run(argv, check=True)
    print(json.dumps(build(), ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
