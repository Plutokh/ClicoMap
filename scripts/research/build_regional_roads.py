"""Normalize frozen regional road evidence. Research build needs pdfplumber/openpyxl."""
import csv
from hashlib import sha256
import json
import math
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / 'clicomap/data/raw/regional_roads_2026-10-22'
OUT = ROOT / 'data/regional_roads/2026-10-22'
CLASSES = ['passenger', 'van', 'taxi', 'bus_medium', 'bus_large', 'motorcycle',
           'truck_small', 'truck_medium', 'truck_large', 'special']
REGIONS = {'26': '부산', '27': '대구', '28': '인천'}


def write_json(name, value):
    (OUT/name).write_text(json.dumps(value, ensure_ascii=False, indent=2)+'\n', encoding='utf-8', newline='\n')


def write_csv(name, rows):
    keys = list(dict.fromkeys(k for row in rows for k in row))
    with (OUT/name).open('w', encoding='utf-8', newline='') as f:
        writer = csv.DictWriter(f, keys, lineterminator='\n')
        writer.writeheader(); writer.writerows(rows)


def number(value):
    if value is None or str(value).strip() in ('', '-', '―'):
        return None
    if isinstance(value, (float, int)) and not isinstance(value, bool):
        result = float(value)
    else:
        text = str(value).split('\n')[0].replace(',', '').strip()
        result = float(text)
    if not math.isfinite(result) or result < 0:
        raise ValueError('Invalid observed value: '+str(value))
    return int(result) if result.is_integer() else result


def base(name, region, location, direction, window, period, source_page='', source_row='', source_sheet=''):
    return dict(region_code=region, region=REGIONS[region], location=location, direction=direction,
                window=window, period=period, year=2024, source_file=name, source_page=source_page,
                source_row=source_row, source_sheet=source_sheet)


def busan_volume():
    from openpyxl import load_workbook
    name = 'busan_2024_volume.xlsx'
    book = load_workbook(RAW/name, read_only=True, data_only=True)
    records, headers = [], {}
    calendars, hours_by_site = [], {}
    for sheet in ('부록2','부록2(특별)'):
        for i, row in enumerate(book[sheet].iter_rows(values_only=True),1):
            if isinstance(row[0],(int,float)) and '조사지점명' in row:
                labels=[v for v in row if isinstance(v,str)]
                periods=[v for v in labels if re.search(r'(16|24)시간',v)]
                if periods:
                    hours=int(re.search(r'(16|24)시간',periods[0])[1])
                    hours_by_site.setdefault(int(row[0]),set()).add(hours)
                    calendars.append(dict(site_number=int(row[0]),label=labels[3],hours=hours,
                                          source_period=periods[0],source_sheet=sheet,source_row=i))
    write_csv('busan_survey_windows.csv',calendars)
    # 부록1 is the hourly movement table. 부록2 overlaps it and is not added again.
    for i, row in enumerate(book['부록1'].iter_rows(values_only=True), 1):
        for offset in (0, 14):
            label = row[offset] if offset < len(row) else None
            if isinstance(label, str) and '→' in label:
                headers[offset] = label.strip()
            if not isinstance(label, str) or not re.fullmatch(r'\d{2}~\d{2}시', label.strip()):
                continue
            heading = headers.get(offset)
            if not heading or ':' not in heading:
                raise ValueError(f'Unresolved Busan movement header at row {i}')
            location, direction = (x.strip() for x in heading.split(':', 1))
            record = base(name, '26', location, direction, label.strip(),
                          '2024 조사일 패턴: 지점별 정확한 날짜 미연결', source_row=i, source_sheet='부록1')
            record.update(id=f'BS-{i}-{offset}', class_scheme='busan_separate_taxi', unit='vehicles/window')
            station_number=int(re.match(r'\d+',location)[0])
            observed_hours=hours_by_site.get(station_number,set())
            hour=int(label[:2])
            record.update(station_number=station_number,survey_hours='|'.join(map(str,sorted(observed_hours))),
                          observation_status=('within_verified_hours' if observed_hours and
                              (observed_hours=={24} or 6<=hour<22) else 'outside_or_unverified_survey_hours'))
            record['total'] = number(row[offset+1])
            for j, category in enumerate(CLASSES, offset+2):
                record[category] = number(row[j])
            # Source has a speed heading but every hourly speed cell is blank.
            record['speed_cell'] = number(row[offset+12])
            records.append(record)
    book.close()
    return records


def busan_speed():
    import pdfplumber
    name = 'busan_2024_speed.pdf'
    records = []
    with pdfplumber.open(RAW/name) as pdf:
        for page_number in (42, 43, 44, 83, 84):
            scope='passenger' if page_number<80 else 'bus'
            table = pdf.pages[page_number-1].extract_tables()[0]
            road = segment = length = None
            for i, row in enumerate(table):
                if row[3] not in ('가는방향', '오는방향'):
                    continue
                if row[0]:
                    if not row[1] or not row[2]:  # City/category means are not road segments.
                        road = None
                        continue
                    road, segment, length = row[0].replace('\n', ''), row[1].replace('\n', ''), number(row[2])
                if road is None:
                    continue
                for hour in range(6, 22):
                    record = base(name, '26', road+' · '+segment, row[3], f'{hour:02d}시',
                                  '2024-10-01~2024-10-31 평일 평균', page_number, i+1)
                    record.update(id=f'BS-S{page_number}-{i}-{hour}', speed_kmh=number(row[hour-2]),
                                  speed_vehicle_scope=scope, source_length_km=length,
                                  method=('하이패스 검지기·브랜드택시를 활용한 승용차 집계속도' if scope=='passenger'
                                          else '버스정보관리시스템 집계속도'), unit='km/h')
                    records.append(record)
    return records


def incheon_volume():
    import pdfplumber
    name = 'incheon_2024_part1.pdf'
    records = []
    with pdfplumber.open(RAW/name) as pdf:
        table = pdf.pages[36].extract_tables()[0]
        for i, row in enumerate(table):
            for col in (0, 3):
                if row[col] is None or row[col+1] is None:
                    continue
                location = row[col].replace('지점명\n', '').replace('\n', '')
                if location in ('합계', '합 계'):
                    continue
                raw = str(row[col+1]).replace('(대/일)\n', '')
                if not re.fullmatch(r'[\d,]+', raw):
                    continue
                record = base(name, '28', location, '양방향 집계', '07시~익일07시 (24시간)',
                              '2024-10-17/18 본조사·10-31 보완·12-05 추가: 지점별 날짜 미연결', 37, i+1)
                record.update(id=f'IC-V37-{i}-{col}', class_scheme='incheon_total_only',
                              unit='vehicles/survey_day', total=number(raw))
                records.append(record)
    return records


def incheon_speed():
    import pdfplumber
    name = 'incheon_2024_part1.pdf'
    records = []
    with pdfplumber.open(RAW/name) as pdf:
        for page_number in (55, 56, 57):
            page = pdf.pages[page_number-1]
            table = page.find_tables()[0]
            extracted = table.extract()
            for i, row in enumerate(extracted):
                # Road names lie outside the table detector's first vertical line.
                box = table.rows[i].bbox
                road = (page.crop((0, box[1], table.bbox[0], box[3])).extract_text() or '').replace('\n', '')
                if not road or road in ('구 분', '구분', '평균', '평 균') or not row[0] or '시점' in str(row[0]):
                    continue
                segment = str(row[0]).replace('\n', '')
                if len(row) != 13:
                    raise ValueError('Incheon speed table schema changed')
                for j, window in enumerate(('07~09시', '11~15시', '18~20시', '조사 종합 평균')):
                    for k, direction in enumerate(('양방향 평균', '순방향', '역방향')):
                        original_value = row[1+j*3+k]
                        try:
                            parts=str(original_value).split('\n')
                            if parts[0] in ('계','평균','순방향','역방향'):
                                parts=parts[1:]
                            value = number(parts[0])
                            quality_note = ''
                        except ValueError:
                            value, quality_note = None, '원문 수치 표기 불명확: '+str(original_value)
                        record = base(name, '28', road+' · '+segment, direction, window,
                                      '2024년: 도로별 시험차량 조사 또는 표준노드링크 집계', page_number, i+1)
                        record.update(id=f'IC-S{page_number}-{i}-{j}-{k}', speed_kmh=value,
                                      speed_vehicle_scope='general_vehicle', source_length_km=None,
                                      method='시험차량·표준노드링크 혼합: 개별 도로 자료원 미분리', unit='km/h',
                                      quality_note=quality_note)
                        records.append(record)
    return records


def daegu_volume():
    import pdfplumber
    name = 'daegu_2024_report.pdf'
    records = []
    # Arterial survey, not all 129 sites, and not the PCU/peak-converted columns.
    with pdfplumber.open(RAW/name) as pdf:
        for page_number in (32, 33, 34):
            for table in pdf.pages[page_number-1].extract_tables():
                location = None
                for i, row in enumerate(table):
                    if len(row) != 13 or row[1] in (None, '방 향', '방향') or row[3] in (None, '승용차'):
                        continue
                    if row[0]:
                        location = row[0].replace('\n', '')
                    if not location:
                        raise ValueError('Daegu road header unresolved')
                    if location in ('전체', '전 체'):
                        continue
                    record = base(name, '27', location, row[1].replace('\n', ''), '07~19시 (12시간)',
                                  '2024-10-24', page_number, i+1)
                    record.update(id=f'DG-V{page_number}-{i}', class_scheme='daegu_combined_taxi',
                                  unit='vehicles/12h', motorcycle=number(row[2]), passenger=number(row[3]),
                                  van=number(row[4]), bus_medium=number(row[5]), bus_large=number(row[6]),
                                  truck_small=number(row[7]), truck_medium=number(row[8]), truck_large=number(row[9]),
                                  total=number(row[10]))
                    records.append(record)
    # Public VDS lane counts. A lane is kept separate; the full site's lane coverage is unknown.
    for path in sorted(RAW.glob('daegu_vds*_20241024.json')):
        payload = json.loads(path.read_text(encoding='utf-8'))
        for i, row in enumerate(payload['result']):
            for hour in range(24):
                record = base(path.name, '27', row['FAC_NM'], f"원문 차로 {row['LANE_NO']}",
                              f'{hour:02d}시', '2024-10-24', source_row=i+1)
                record.update(id=f"DG-VDS{row['FAC_SN']}-{row['LANE_NO']}-{hour}",
                              class_scheme='vds_unclassified_lane', unit='vehicles/lane/hour', total=number(row.get(f'{hour:02d}')))
                records.append(record)
    return records


def daegu_speed():
    name = 'daegu_speed_20241024.json'
    payload = json.loads((RAW/name).read_text(encoding='utf-8'))
    records = []
    for i, row in enumerate(payload['result']):
        for hour in range(24):
            record = base(name, '27', row['ROAD_NM']+' · '+row['HEAD_DIRE'], row['DIRE_NM'],
                          f'{hour:02d}시', '2024-10-24', source_row=i+1)
            # ROAD_SN + direction alone is not unique (테크노순환로 has two sections).
            record.update(id=f"DG-S{row['ROAD_SN']}-{row['DIRE_TYP']}-R{i+1}-{hour}", speed_kmh=number(row.get(f'{hour:02d}')),
                          speed_vehicle_scope='general_vehicle', source_length_km=None,
                          method='공개 가로별 시간대 집계속도: 원문 차량별 분류 없음', unit='km/h')
            records.append(record)
    return records


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    receipts = []
    catalogue=json.loads((OUT/'source_catalog.json').read_text(encoding='utf-8'))
    for spec in catalogue:
        path=RAW/(spec['name']+'.source.json')
        receipt = json.loads(path.read_text(encoding='utf-8'))
        if any(receipt.get(k, 'GET' if k=='method' else None)!=spec.get(k, 'GET' if k=='method' else None)
               for k in ('url','method','form')):
            raise ValueError('Source request changed: '+spec['name'])
        original = RAW/receipt['name']
        if sha256(original.read_bytes()).hexdigest() != receipt['sha256']:
            raise ValueError('Frozen source changed: '+str(original))
        receipts.append(receipt)
    write_json('source_manifest.json', dict(version=1, sources=receipts))
    volumes = busan_volume()+incheon_volume()+daegu_volume()
    speeds = busan_speed()+incheon_speed()+daegu_speed()
    mismatches = []
    for row in volumes:
        categories = CLASSES if row['class_scheme']=='busan_separate_taxi' else [
            'passenger','van','bus_medium','bus_large','truck_small','truck_medium','truck_large']
        if row['class_scheme'] not in ('busan_separate_taxi', 'daegu_combined_taxi'):
            continue
        if row.get('total') is not None and all(row.get(c) is not None for c in categories):
            if sum(row[c] for c in categories) != row['total']:
                mismatches.append(dict(id=row['id'], reported=row['total'], class_sum=sum(row[c] for c in categories)))
    for group in (volumes, speeds):
        if len({r['id'] for r in group}) != len(group):
            raise ValueError('Duplicate observation keys')
    write_csv('volume_records.csv', volumes)
    write_csv('speed_records.csv', speeds)
    coverage=[]
    for code, name in REGIONS.items():
        v=[r for r in volumes if r['region_code']==code];s=[r for r in speeds if r['region_code']==code]
        coverage.append(dict(region_code=code, region=name, volume_records=len(v), speed_records=len(s),
            volume_locations=len({r['location'] for r in v}), speed_locations=len({r['location'] for r in s}),
            volume_site_numbers=len({r['station_number'] for r in v}) if code=='26' else '',
            location_note='부산 명칭은 본선·램프 포함, 대구 속도 명칭은 방향·구간 포함. 행 수를 독립 지점 수로 합산하지 않음.',
            fuel_matched=False, model_month_matched=False, fleet_vkt_observed=False,
            point_link_time_join_verified=False, status='observed_roads_conditional_transfer_only'))
    write_csv('coverage.csv', coverage)
    write_json('join_assessment.json', dict(
        version=1, ts_reused_bundle='road_expansion_2026-10-22',
        shared_keys=['시도', '2024 기준연도', '일부 넓은 차종명'],
        blocked_keys=['등록지 주행통계와 도로 이용지 VKT', '연료별 도로 통과량', '제작연월별 도로 통과량',
                      '소형/분사방식별 도로 통과량', '지점-가로축의 링크·방향 매핑', '같은 조사일·시간대의 차량군별 속도 분포'],
        no_independence_join=True, no_vehicle_registration_share_as_traffic_share=True,
        classifications={
            'busan_separate_taxi':'승용차·택시 분리; 승합·버스 중/대·화물 소/중/대·이륜·특수. 연료·연식 없음.',
            'daegu_combined_taxi':'승용차에 택시 포함; 소형 버스 열은 승합차. 합계는 이륜 제외. PCU·첨두환산 사용 금지.',
            'incheon_total_only':'일반도로구간 51지점 표의 양방향 통과량만 정규화. 연료·연식·개별 차종 없음.',
            'vds_unclassified_lane':'검지기 원문 차로별 시간 통과대수. 모든 차로 완전 수록 여부 미확인. 차량군 구분 없음.'},
        model_connection=dict(status='conditional', volume='관측 통과대수 × 별도 대표 구간거리 × 선택 차량군 배분비 × 관측 패턴 반복횟수',
                              speed='선택한 도로 집계속도를 한 속도 구간으로 전용하는 명시적 가정',
                              policy='정책 후 VKT·속도는 별도 입력, 자동 예측 아님',
                              exact_fleet_observation=False, public_fleet_age_fuel_join_available=False),
        unsupported='서울 외 모든 지역의 도로 관측을 확보한 것은 아님. 부산·대구·인천의 명시한 범위만 포함.'))
    audit=dict(version=1, source_count=len(receipts), regions=coverage,
               class_total_mismatches=mismatches,
               busan_empty_hourly_speed_cells=sum(r['speed_cell'] is None for r in volumes if r['region_code']=='26'),
               volume_missing_total=sum(r.get('total') is None for r in volumes),
               volume_observed_zero=sum(r.get('total')==0 and r.get('observation_status','within_verified_hours')=='within_verified_hours' for r in volumes),
               busan_outside_or_unverified_hours=sum(r.get('observation_status')=='outside_or_unverified_survey_hours' for r in volumes),
               speed_missing=sum(r['speed_kmh'] is None for r in speeds),
               speed_nonpositive=sum(r['speed_kmh'] is not None and r['speed_kmh']<=0 for r in speeds),
               source_hashes={r['name']:r['sha256'] for r in receipts})
    audit['outputs']={p.name:sha256(p.read_bytes()).hexdigest() for p in sorted(OUT.iterdir())
                      if p.suffix in ('.json','.csv') and p.name not in ('audit.json','model_examples.json')}
    write_json('audit.json', audit)
    print(json.dumps({k:v for k,v in audit.items() if k not in ('outputs','source_hashes','class_total_mismatches')},ensure_ascii=False))
    print('class total mismatches',len(mismatches))


if __name__=='__main__':
    main()
