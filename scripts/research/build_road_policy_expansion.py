"""Rebuild inspectable road-length, fleet marginal and control-measure indexes.

Run with the bundled Python (pdfplumber/openpyxl). Originals are read-only.
No nearest-road match or foreign abatement estimate is promoted to observed effect.
"""
import csv
from collections import Counter
from hashlib import sha256
import io
import json
import math
from pathlib import Path
import re

import openpyxl
import pdfplumber

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT/'clicomap/data/raw/road_policy_expansion_2026-10-22'
OLD = ROOT/'clicomap/data/raw/regional_roads_2026-10-22'
OUT = ROOT/'data/road_policy_expansion/2026-10-22'


def save_json(name, value):
    (OUT/name).write_text(json.dumps(value, ensure_ascii=False, indent=2)+'\n', encoding='utf-8', newline='\n')


def save_csv(name, rows):
    with (OUT/name).open('w', encoding='utf-8', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator='\n')
        writer.writeheader()
        writer.writerows(rows)


def read_csv(path):
    return list(csv.DictReader(path.open(encoding='utf-8', newline='')))


def normalized(s):
    return re.sub(r'[\s·.\-→>↔~]', '', s or '')


def source(path):
    r = json.loads(path.with_suffix(path.suffix+'.source.json').read_text(encoding='utf-8'))
    assert sha256(path.read_bytes()).hexdigest() == r['sha256'], path.name
    return dict(r, local_path=path.relative_to(ROOT).as_posix())


def road_lengths(speeds):
    segments = []
    # These are physical source-defined corridors, not detector influence lengths.
    seen = set()
    for row in speeds:
        if row['region_code'] != '26':
            continue
        key = (row['location'], row['speed_vehicle_scope'])
        if key in seen:
            continue
        seen.add(key)
        road, endpoints = row['location'].split(' · ')
        start, end = endpoints.split('~')
        segments.append(dict(id='BS-C'+str(len(segments)+1), region_code='26', road_name=road,
            start=start, end=end, direction='원문 양방향 가로축', length_km=float(row['source_length_km']),
            vehicle_scope=row['speed_vehicle_scope'], source_file=row['source_file'], source_page=row['source_page'],
            source_row=row['source_row'], source_period='2024-10', status='source_defined_corridor'))
    with pdfplumber.open(OLD/'daegu_2024_report.pdf') as pdf:
        # Only table 4-6, before subsequent period-specific tables repeat the lengths.
        for page in (82, 83, 84):
            road = None
            for table in pdf.pages[page-1].extract_tables():
                for rn, cells in enumerate(table, 1):
                    if len(cells) != 9 or not cells[2] or '→' not in cells[2]:
                        continue
                    if cells[1]:
                        road = cells[1].replace('\n', '')
                    if not road or not re.fullmatch(r'\d+(?:\.\d+)?', cells[3] or ''):
                        continue
                    start, end = cells[2].split('→')
                    segments.append(dict(id=f'DG-C{page}-{rn}', region_code='27', road_name=road,
                        start=start.strip(), end=end.strip(), direction=cells[2].strip(), length_km=float(cells[3]),
                        vehicle_scope='passenger', source_file='daegu_2024_report.pdf', source_page=str(page),
                        source_row=str(rn), source_period='2024', status='source_defined_directional_corridor'))
            pdf.pages[page-1].close()
    with pdfplumber.open(OLD/'incheon_2024_part2.pdf') as pdf:
        for page in range(250, 336):
            original=pdf.pages[page-1]
            # Only the title and physical road header; do not retain 86 dense time tables in memory.
            text = original.crop((0,0,original.width,original.height*.25)).extract_text()
            name = re.search(rf'^{page-249}\.\s+(.+)$', text, re.M)
            fields = [re.search(pattern, text) for pattern in
                      [r'시점\s+([^\n]+)', r'종점\s+([^\n]+)', r'총연장\s+([\d.]+)㎞']]
            assert name and all(fields), page
            segments.append(dict(id=f'IC-C{page}', region_code='28', road_name=name[1].strip(),
                start=fields[0][1].strip(), end=fields[1][1].strip(), direction='원문 양방향 가로축',
                length_km=float(fields[2][1]), vehicle_scope='general_vehicle',
                source_file='incheon_2024_part2.pdf', source_page=str(page), source_row='시점·종점·총연장',
                source_period='2024', status='source_defined_corridor'))
            original.close()
    assert all(0 < s['length_km'] < 100 for s in segments)
    assert len({s['id'] for s in segments}) == len(segments)
    return segments


def speed_matches(speeds, segments):
    matches = []
    for speed in speeds:
        road, _, direction = speed['location'].partition(' · ')
        exact = []
        for seg in segments:
            if seg['region_code'] != speed['region_code'] or normalized(seg['road_name']) != normalized(road):
                continue
            if speed['region_code'] == '26':
                if speed['speed_vehicle_scope'] == seg['vehicle_scope'] and normalized(direction) == normalized(seg['start']+'~'+seg['end']):
                    exact.append(seg)
            elif speed['region_code'] == '28':
                # Summary and detailed appendices disagree on a number of named boundaries.
                # Matching the road name alone must never supply a whole-corridor distance.
                if normalized(direction) in (normalized(seg['start']+'↔'+seg['end']),
                                              normalized(seg['end']+'↔'+seg['start'])):
                    exact.append(seg)
            elif normalized(direction) == normalized(seg['start']+'->'+seg['end']):
                exact.append(seg)
        seg = exact[0] if len(exact) == 1 else None
        matches.append(dict(speed_id=speed['id'], segment_id=seg['id'] if seg else '',
            status='source_labels_match' if seg else 'unmatched_or_ambiguous',
            length_km=seg['length_km'] if seg else '',
            boundary_basis='원문 가로명/시종점 대조; 좌표 위상 검증 아님' if seg else 'no unique exact source-label match',
            volume_link_join_verified=False))
    return matches


def distance_to_line(point, coordinates):
    # Local equirectangular metres; candidate screening only, not a survey.
    x,y=point
    scale=111320*math.cos(math.radians(y))
    def xy(p): return ((p[0]-x)*scale,(p[1]-y)*111320)
    best=math.inf
    for line in coordinates:
        for a,b in zip(line,line[1:]):
            ax,ay=xy(a);bx,by=xy(b);dx,dy=bx-ax,by-ay
            t=max(0,min(1,-(ax*dx+ay*dy)/(dx*dx+dy*dy))) if dx or dy else 0
            best=min(best,math.hypot(ax+t*dx,ay+t*dy))
    return best


def spatial_candidates():
    info=json.loads((RAW/'daegu_vds7_info.json').read_text(encoding='utf-8'))['result'][0]
    features=json.loads(json.loads((RAW/'daegu_vds7_map_buffer.json').read_text(encoding='utf-8'))['result'])
    receipt=source(RAW/'daegu_vds7_map_buffer.json')
    rows=[]
    for f in features['features']:
        p=f['properties']; coords=f['geometry']['coordinates']
        rows.append(dict(id='DG-VDS7-L'+p['link_id'], region_code='27', volume_prefix='DG-VDS7-',
            station_name=info['FCLTY_NM'], station_lon=info['XCRD'], station_lat=info['YCRD'],
            link_id=p['link_id'], from_node=p['f_node'], to_node=p['t_node'], road_name=p['road_name'],
            length_km=round(p['shape_stle']/1000,6), lanes=p['lanes'], geometry=f['geometry'],
            direction_candidate=(p['road_name']=='유니버시아드로' and
                                 coords[0][-1][0]<coords[0][0][0] and coords[0][-1][1]>coords[0][0][1]),
            distance_to_geometry_m=round(distance_to_line((info['XCRD'],info['YCRD']),coords),2),
            source_file=receipt['name'], source_sha256=receipt['sha256'], source_url=receipt['source_page'],
            retrieved_at_utc=receipt['retrieved_at_utc'], map_time=features['timeStamp'],
            live_map_speed_kmh=p['link_speed'], historical_speed_join_verified=False,
            status='spatial_candidate', direction_review='대구방향은 서북향 후보; 검지기-링크 공식 대응표 미확보',
            topology_2024_verified=False, all_lanes_coverage_verified=False))
    return sorted(rows,key=lambda r:r['distance_to_geometry_m'])


def fleet_marginals():
    out=[]
    for name,dimension,year in [('ts_fuel.csv','fuel',2025),('ts_age.csv','age_band',2024)]:
        rows=list(csv.DictReader(io.StringIO((RAW/name).read_bytes().decode('cp949'))))
        for rn,row in enumerate(rows,2):
            for column,value in row.items():
                if '검사대수' not in column:
                    continue
                category=column.split('검사대수')[0].strip()
                out.append(dict(source_file=name,source_row=rn,source_column=column,
                    year=year,year_basis='portal_reference_date_only' if dimension=='fuel' else 'CSV header 2024',
                    use=row['자동차등록용도별'],vehicle_type=row['차종별'],size=row['규모별'],dimension=dimension,
                    category=category,count=int(value.replace(',','')),unit='inspection_count',
                    geography='전국; 지역 차원 없음',role='inspection_sample_proxy',joint_fuel_age_available=False))
    name='ts_age_size_2022.csv'
    for rn,row in enumerate(csv.DictReader(io.StringIO((RAW/name).read_bytes().decode('cp949'))),2):
        out.append(dict(source_file=name,source_row=rn,source_column='검사대수',year=2022,
            year_basis='portal_reference_date',use='전체; 용도 분리 없음',vehicle_type=row['규모별'][:2],
            size=row['규모별'][2:],dimension='age_band',category=row['차령'],count=int(row['검사대수']),
            unit='inspection_count',geography='전국; 지역 차원 없음',role='inspection_sample_proxy',joint_fuel_age_available=False))
    keys=[(r['source_file'],r['use'],r['vehicle_type'],r['size'],r['dimension'],r['category']) for r in out]
    assert len(keys)==len(set(keys))
    assert all(r['count']>=0 for r in out)
    # Rates are deliberately not normalized: the fuel CSV's percent-labelled values use a different scale.
    return out


def control_indexes():
    menu=[]
    wb=openpyxl.load_workbook(RAW/'epa_menu.xlsx',read_only=True,data_only=True)
    for sheet in wb:
        if not sheet.title.startswith('Point and NonPoint '): continue
        pollutant=sheet.title.removeprefix('Point and NonPoint ')
        for rn,cells in enumerate(sheet.iter_rows(min_row=2,values_only=True),2):
            if not cells[2] or not cells[3]: continue
            menu.append(dict(source_file='epa_menu.xlsx',source_sheet=sheet.title,source_row=rn,
                pollutant=pollutant,sector=cells[0],category=cells[1],measure_id=cells[2],measure=cells[3],
                foreign_control_efficiency_pct=cells[4],foreign_cost_2018_usd_per_ton=cells[5],references=cells[8],
                applicability='foreign_reference_only; no Korean automatic defaults'))
    save_csv('foreign_control_menu.csv',menu)
    wb=openpyxl.load_workbook(RAW/'epa_control_library.xlsx',read_only=True,data_only=True)
    library=[]
    for rn,c in enumerate(wb['Data'].iter_rows(min_row=2,values_only=True),2):
        if not c[0]:continue
        library.append(dict(source_file='epa_control_library.xlsx',source_sheet='Data',source_row=rn,
            id=c[0],state=c[1],pollutant=c[3],sector=c[6],subcategory=c[7],fuel=c[10],technology=c[11],
            limit_1=c[12],limit_1_units=c[13],averaging_time=c[14],reference_url=c[19],
            applicability='foreign_regulatory_reference; emission limit is not removal efficiency'))
    save_csv('foreign_control_reference_index.csv',library)
    return dict(menu_records=len(menu),library_records=len(library))


def main():
    OUT.mkdir(parents=True,exist_ok=True)
    reused=['busan_2024_volume.xlsx','busan_2024_speed.pdf','daegu_2024_report.pdf','incheon_2024_part2.pdf']
    manifest=[source(p) for p in sorted(RAW.iterdir()) if not p.name.endswith('.source.json')]
    manifest += [dict(source(OLD/name),reused=True) for name in reused]
    save_json('source_manifest.json',dict(sources=manifest))
    save_json('source_catalog.json',[{k:r[k] for k in ('name','url','source_page','method','form') if k in r}
                                      for r in manifest if not r.get('reused')])
    speeds=read_csv(ROOT/'data/regional_roads/2026-10-22/speed_records.csv')
    segments=road_lengths(speeds);save_csv('road_segments.csv',segments)
    matches=speed_matches(speeds,segments);save_csv('speed_segment_matches.csv',matches)
    save_json('vds_link_candidates.json',spatial_candidates())
    fleet=fleet_marginals();save_csv('fleet_marginals.csv',fleet)
    controls=control_indexes()
    save_json('audit.json',dict(schema=1,segments=len(segments),
        segments_by_region={c:sum(s['region_code']==c for s in segments) for c in ['26','27','28']},
        speed_records=len(matches),speed_length_matched=sum(bool(m['segment_id']) for m in matches),
        speed_length_matches_by_region=dict(Counter(s['region_code'] for s,m in zip(speeds,matches) if m['segment_id'])),
        spatial_candidates=len(spatial_candidates()),verified_point_link_time_joins=0,
        fleet_marginal_cells=len(fleet),fleet_zero_cells=sum(r['count']==0 for r in fleet),
        fleet_joint_fuel_age_cells=0,**controls,
        limitations=['속도 구간의 실제 길이와 검지기 대표구간 길이는 다름',
            '도로망은 2026-10-22 공개 지도이며 2024 형상 동일성·검지기 방향 공식 대응 미확보',
            '실시간 지도 속도는 2024 관측 시간대 속도로 사용하지 않음',
            '연료 표 연도는 포털 2025-12-31 표기만 확인; 파일 자체 연도 없음',
            '검사 구성은 등록대수/도로 통행/주행량 구성과 다름; 연료×차령 결합 금지',
            '미국 효율·단가·규제한계는 기술 탐색용, 한국 자동 입력값 아님'],
        outputs={p.name:sha256(p.read_bytes()).hexdigest() for p in sorted(OUT.iterdir())
                 if p.suffix in ('.csv','.json') and p.name!='audit.json'}))
    print(json.dumps(json.loads((OUT/'audit.json').read_text(encoding='utf-8')),ensure_ascii=False,indent=2))


if __name__=='__main__': main()
