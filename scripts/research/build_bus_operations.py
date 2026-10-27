"""Read-only review of official workbook cells; never infer physical distance units."""
from pathlib import Path
import hashlib
import json
import math
import sys
import zipfile
import xml.etree.ElementTree as ET
import openpyxl
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / 'data/bus_operations/2026-10-25'


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save(name, value):
    path = OUT / name
    text = json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + '\n'
    if path.exists() and path.read_text('utf-8') != text:
        raise ValueError('Frozen review differs: ' + name)
    path.write_text(text, 'utf-8', newline='\n')


def hwpx_text(path):
    with zipfile.ZipFile(path) as archive:
        return '\n'.join(n.text or '' for name in sorted(archive.namelist())
                         if name.startswith('Contents/section') and name.endswith('.xml')
                         for n in ET.fromstring(archive.read(name)).iter() if n.tag.endswith('}t'))


def main():
    manifest = json.loads((OUT / 'source_manifest.json').read_text('utf-8'))
    for source in manifest['sources']:
        path = ROOT / source['path']
        if sha(path) != source['sha256'] or path.stat().st_size != source['bytes']:
            raise ValueError('Original differs: ' + source['id'])
    sheet = openpyxl.load_workbook(OUT/'raw/route-distance.xlsx', read_only=True, data_only=True).active
    cells = sheet.values
    if next(cells) != ('운행일자', '노선명', '운행건수', '운행거리(m)'):
        raise ValueError('Route worksheet schema changed')
    rows = []
    for number, (day, route, trips, distance) in enumerate(cells, 2):
        day = pd.Timestamp(str(day)).date().isoformat()
        if (not isinstance(route, str) or not route.strip() or isinstance(trips, bool) or
                not isinstance(trips, (int, float)) or not math.isfinite(trips) or trips < 0 or
                isinstance(distance, bool) or not isinstance(distance, (int, float)) or
                not math.isfinite(distance) or distance < 0):
            raise ValueError('Invalid published row: ' + str(number))
        rows.append(dict(date=day, route=route, trips=float(trips), distance_as_published=float(distance), source_row=number))
    frame = pd.DataFrame(rows)
    if frame.duplicated(['date', 'route']).any():
        raise ValueError('Duplicate date/route; no aggregation without review')
    target = OUT/'raw/route-days.parquet'
    frame.to_parquet(target, index=False)
    routes = []
    for route, part in frame.groupby('route', sort=True):
        routes.append(dict(route=route, source_days=len(part), first=part.date.min(), last=part.date.max(),
                           trips=float(part.trips.sum()), distance_as_published=float(part.distance_as_published.sum())))
    fuel_sheet = openpyxl.load_workbook(OUT/'raw/fleet-fuel.xlsx', read_only=True, data_only=True).active
    fuel = list(fuel_sheet.values)
    if fuel[2] != ('연번', '회사명', 'CNG', '수소', '전기', '총합계') or fuel[3][:2] != ('총합계', None):
        raise ValueError('Fuel worksheet schema changed')
    companies = [dict(source_row=n, company=row[1], cng=row[2], hydrogen=row[3], electric=row[4], total=row[5])
                 for n, row in enumerate(fuel[4:], 5)]
    if len({r['company'] for r in companies}) != len(companies):
        raise ValueError('Duplicate company')
    totals = dict(zip(('cng', 'hydrogen', 'electric', 'total'), fuel[3][2:]))
    for key in totals:
        values = [r[key] for r in companies if r[key] is not None]
        if any(type(v) is not int or v < 0 for v in values) or sum(values) != totals[key]:
            raise ValueError('Published nonblank fuel sum differs: ' + key)
    for r in companies:
        if sum(v for k, v in r.items() if k in ('cng','hydrogen','electric') and v is not None) != r['total']:
            raise ValueError('Company nonblank subtotal differs')
    cost = hwpx_text(OUT/'raw/cost-2024.hwpx')
    for needle in ('9.061원/km', '9.967원/km', '10.873원/km', '11.779원/km', '31.175원/km', '35.852/km', '40.528/km', '세금계산서'):
        if needle not in cost:
            raise ValueError('2024 standard rate/rule not verified: ' + needle)
    save('fleet_fuel.json', dict(version=1, as_of='2024-10-04', source_id='fleet-fuel',
        totals=totals, companies=companies,
        missing_cells={k:sum(r[k] is None for r in companies) for k in ('cng','hydrogen','electric')},
        note='회사별 특정일 보유대수 보고. 공란을0으로 바꾸지 않음. 노선·차량ID·연식·일별 연료 VKT 없음.'))
    save('cost_rules.json', dict(version=1, year=2024, source_id='cost-2024', evidence_stage='settlement_standard_not_actual_expenditure',
        tyre_krw_per_km=dict(general=9.061,cng_lowfloor=9.967,electric_or_hydrogen=10.873,metropolitan=11.779),
        maintenance_krw_per_km=dict(general=31.175,cng_lowfloor=35.852,metropolitan_or_age_extended=40.528),
        locator='별첨1 버스1대당 표준운송원가의 항목별 내용: 타이어비·정비비; 본문 가동비용 연료비(CNG)',
        cng_rule='일별 표준연비 가정산과 격월 증빙 확정정산을 구분. 실제 연료사용량·단가·증빙은 이 파일에 없음.',
        electric_rule='도입연도별 표준전비·충전시설 감가 항목을 구분. 일률적인 실제 전기요금·현재 단가로 전용하지 않음.',
        actual_fuel_cost_krw=None,actual_total_opex_krw=None,
        automatic_cost_input=False))
    save('routes.json', dict(version=1, routes=routes))
    save('validation.json', dict(version=1, row_count=len(frame), route_count=len(routes),
        first=frame.date.min(),last=frame.date.max(),calendar_days=int((pd.Timestamp(frame.date.max())-pd.Timestamp(frame.date.min())).days)+1,
        represented_dates=int(frame.date.nunique()), duplicate_keys=0, missing_cells=0,
        zero_trip_rows=int(frame.trips.eq(0).sum()),fractional_trip_rows=int(frame.trips.mod(1).ne(0).sum()),
        zero_distance_rows=int(frame.distance_as_published.eq(0).sum()),
        positive_trips_zero_distance_rows=int((frame.trips.gt(0)&frame.distance_as_published.eq(0)).sum()),
        distance_header='운행거리(m)', distance_unit_status='unverified_published_header_m',
        example=dict(date=rows[0]['date'],route=rows[0]['route'],trips=rows[0]['trips'],distance_as_published=rows[0]['distance_as_published'],
                     published_distance_per_trip=rows[0]['distance_as_published']/rows[0]['trips']),
        normalized=dict(path=str(target.relative_to(ROOT)).replace('\\','/'),sha256=sha(target),bytes=target.stat().st_size),
        sources=manifest['sources']))
    print(json.dumps(dict(rows=len(frame),routes=len(routes),dates=frame.date.nunique(),first=frame.date.min(),last=frame.date.max(),
                          fuel_companies=len(companies),output='data/bus_operations/2026-10-25'),ensure_ascii=False))


if __name__ == '__main__':
    main()
