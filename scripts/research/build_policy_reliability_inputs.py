"""Curated primary implementation and cost evidence; never infer missing daily doses."""
import argparse
import hashlib
import json
from pathlib import Path
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--source-dir', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    acquisition = json.loads((args.source_dir / 'acquisition.json').read_text(encoding='utf-8'))
    manifest = {'retrieved_on': '2026-10-13', 'sources': acquisition,
                'note': 'Downloaded originals remain local; page numbers are PDF one-based. Search-index-only sources are not native-download verified.'}
    source_map = {r['id']: r for r in acquisition if 'sha256' in r}
    for sid in ['seoul_2024','incheon_2024','busan_2023','daejeon_2024','ktdb_time_2023','epa_costs_2024','grange_2018']:
        row = source_map[sid]
        if hashlib.sha256((ROOT / row['path']).read_bytes()).hexdigest() != row['sha256']:
            raise ValueError(f'Changed original: {sid}')
    records = []
    def add(sid, prefix, start, end, item, value, unit, locator, note, stage='reported_execution'):
        records.append(dict(id=f'{sid}-{len(records)+1:02d}', source_id=sid, sido_prefix=prefix,
            start=start, end=end, item=item, value=value, unit=unit, source_url=source_map[sid]['url'],
            source_sha256=source_map[sid]['sha256'], locator=locator, evidence_stage=stage,
            causal_effect_validated=False, daily_intensity_available=False, note=note))
    add('seoul_2024','11','2023-12-01','2024-03-31','5등급 운행제한 일평균 적발',46,'대/일','본문 지난 제5차 추진 결과','직전 회차 94대/일. 적발 감소는 준수율 또는 주행량 감축률이 아님')
    add('seoul_2024','11','2024-12-01','2025-03-31','NOx 감축목표',3041,'t','본문 올해 감축목표','실적과 구분',stage='target')
    add('incheon_2024','28','2023-12-01','2024-03-31','5등급 운행제한 위반',6540,'건','본문 ⑩','노출 통행량 분모·차량 중복 미확인')
    add('incheon_2024','28','2023-12-01','2024-03-31','다량배출사업장 자발적 감축',12.7,'t','본문 ⑨','38개 사업장, 직전 회차 대비 17%; 물질별 구성·생산량 보정 미확인. NOx 단독 또는 PM2.5로 사용 금지')
    add('incheon_2024','28','2023-12-01','2024-03-31','도로청소 운행거리',131775,'km','본문 ①','청소 누적 거리이며 도로 고유 길이나 먼지 질량이 아님')
    add('incheon_2024','28','2023-12-01','2024-03-31','건설공사장 점검',908,'개소','비산먼지 소제목','점검 대상 중복·시설별 감축량 미확인')
    add('busan_2023','26','2022-12-01','2023-03-31','5등급 차량 단속',356351,'대','본문 처음 시행한 운행 제한','단속 기록 수; 고유 차량 수 미확인')
    add('busan_2023','26','2022-12-01','2023-03-31','5등급 차량 적발',24359,'대','같은 문단','단속 분모는 위 항목. 개별 차량 준수율로 해석 금지')
    add('busan_2023','26','2022-12-01','2023-03-31','선박 저속운항 참여',3704,'척','본문 분야별 추진','참여율 82%; 해당 선박·항만·일별 배출 식별 필요')
    add('busan_2023','26','2022-12-01','2023-03-31','대기배출사업장 점검',663,'곳','본문 분야별 추진','53곳 적발; 점검 자체는 감축량이 아님')
    add('daejeon_2024','30','2023-12-01','2024-03-31','불법 배출사업장 적발',7,'개소','본문 기동단속반·민간환경감시단','시의 제5차 추진 설명. 일별 배치·이행 강도 미확인')
    add('daejeon_2024','30','2023-12-01','2024-03-31','사업장 계도',2614,'개소','같은 문단','대상 중복·실제 배출 감소 미확인')
    (args.output/'implementation_records.json').write_text(json.dumps(records,ensure_ascii=False,indent=2),encoding='utf-8')
    existing=ROOT/'outputs/public-outlay-2026-10-08-01a111e0/public_outlay_evidence.json'
    costs=json.loads(existing.read_text(encoding='utf-8'))
    manifest['existing_cost_catalog']={'path':existing.relative_to(ROOT).as_posix(),'sha256':hashlib.sha256(existing.read_bytes()).hexdigest(),'record_count':len(costs['records'])}
    costs['reviewed_on']='2026-10-13'
    costs['note']='Historical published records; retain stage, parent_id, exact original scope. No annual-to-daily allocation or app-default import.'
    (args.output/'public_cost_evidence.json').write_text(json.dumps(costs,ensure_ascii=False,indent=2),encoding='utf-8')
    rates=[]
    for area,value,table in [('전국 지역간',25214,'5-18'),('수도권',23528,'5-19'),('부산울산권',23182,'5-20'),('대구광역권',22878,'5-21'),('광주광역권',23051,'5-22'),('대전광역권',23203,'5-23')]:
        rates.append(dict(id='time-'+table,area=area,value_krw=value,unit='vehicle_hour',mode='passenger_car',price_year=2023,source_id='ktdb_time_2023',locator=f'표 {table}, PDF 174~175쪽 / 본문 124~125쪽',note='업무/비업무·재차인원 가중 차량시간 가치. 추가 차량시간 필요, 운행제한 차량 수에 바로 곱하지 않음'))
    for purpose,value in [('business',32490),('nonbusiness',15205)]:
        rates.append(dict(id='person-time-'+purpose,area='통행목적별',value_krw=value,unit='person_hour',purpose=purpose,price_year=2023,source_id='ktdb_time_2023',locator='표 5-13~14, PDF 172쪽 / 본문 122쪽',note='차량시간 가치와 중복 적용하지 않음. 정책으로 늘어난 사람시간과 목적 분포 필요'))
    (args.output/'social_cost_rates.json').write_text(json.dumps(rates,ensure_ascii=False,indent=2),encoding='utf-8')
    events=json.loads((ROOT/'clicomap/data/static/emergency_events.json').read_text(encoding='utf-8'))
    events['events']=[dict(e,evidence_stage='announcement',actual_facility_dose_available=False) for e in events['events']]
    # Regional 2025 dates are supported by the ministry's full indexed article;
    # native URL currently redirects to 404. Preserve that retrieval limitation.
    for date,prefixes in [('2025-01-21',['11','28','41','44']),('2025-03-11',['11','28','41'])]:
        events['events'].append(dict(id='ministry-'+date,date=date,sido_prefixes=prefixes,
            source_url='https://me.go.kr/home/web/board/read.do?boardId=1736970&boardMasterId=1&menuId=286',
            evidence_stage='official_report_search_index',actual_facility_dose_available=False,
            note='2025-04-15 제6차 결과 보도자료 본문. 웹 검색의 전문 확인, 원문 다운로드 404. 운영시간·시설별 실제 이행 미확인'))
    events['reviewed_on']='2026-10-13';events['coverage_note']='공식 공고 3건＋공식 회고 보도 본문 2일; 전체 발령/실제 이행 목록 아님. 미등재는 미시행을 뜻하지 않음.'
    (args.output/'events.json').write_text(json.dumps(events,ensure_ascii=False,indent=2),encoding='utf-8')
    (args.output/'source_manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf-8')
    for name, rows in [('implementation_records',records),('public_cost_evidence',costs['records']),('social_cost_rates',rates)]:
        pd.DataFrame(rows).to_csv(args.output/(name+'.csv'),index=False,encoding='utf-8-sig')
    print(json.dumps(dict(implementation_records=len(records),cost_records=len(costs['records']),social_rates=len(rates),events=len(events['events'])),ensure_ascii=False))

if __name__=='__main__':main()
