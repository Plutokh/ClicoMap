"""Freeze reviewed domestic references, without inventing field inputs or prices."""
from hashlib import sha256
import json
from pathlib import Path
import xml.etree.ElementTree as ET

ROOT=Path(__file__).resolve().parents[2]
RAW=ROOT/'clicomap/data/raw/indoor_followup_2026-10-23'
OUT=ROOT/'data/indoor_schedule/2026-10-24'
EXPECTED={
 'residential_2022.xml':'80395ffcb8c370ba517ab6230ebbe8a5e94fffb5ce1946dd1a074d25780bd27d',
 'kca_aircleaner_2023.pdf':'56fc5c69c7ec44593a2cbcada77265548e8772e718daddda47e895dd0597fc6c',
 'kca_2023_aircleaner.html':'56b6630a7151e2ee6e60952f5e9c5ebe34fb17a9cad34caaa6e68e73d885510c',
}


def dump(path,value):
    body=(json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False)+'\n').encode('utf-8')
    if path.exists() and path.read_bytes()!=body:raise ValueError('Frozen output differs: '+str(path))
    path.write_bytes(body)


def build():
    sources=[]
    for name,digest in EXPECTED.items():
        p=RAW/name
        if sha256(p.read_bytes()).hexdigest()!=digest:raise ValueError('Original changed: '+name)
        meta=json.loads(Path(str(p)+'.source.json').read_text(encoding='utf-8'))
        sources.append(dict(meta,id=name,path=p.relative_to(ROOT).as_posix(),role='public_primary_reference'))
    epa=ROOT/'clicomap/data/raw/policy_methods_2026-10-23/epa_indoor_model.pdf'
    meta=json.loads(Path(str(epa)+'.source.json').read_text(encoding='utf-8'))
    if sha256(epa.read_bytes()).hexdigest()!=meta['sha256']:raise ValueError('EPA original changed')
    sources.append(dict(meta,id='epa_indoor_model.pdf',path=epa.relative_to(ROOT).as_posix(),role='reused_method_reference'))
    article=ET.fromstring((RAW/'residential_2022.xml').read_bytes())
    rows=article.findall(".//table-wrap[@id='toxics-10-00616-t001']/table/tbody/tr")[1:]
    houses=[]
    for i,row in enumerate(rows):
        c=[''.join(x.itertext()).strip() for x in row.findall('td')]
        houses.append(dict(id=c[0],city='대전' if i==0 else '세종',exclusive_area_m2=float(c[1]),
            experimental_area_m2=float(c[2]),experimental_volume_m3=float(c[3]),built_year=int(c[4]),
            source_model_deposition_h=float(c[5]),reported_table_ach50_h=float(c[6]),
            alternate_reported_ach50_h=[4.8,2.1,1.8][i],natural_ach_h=None,
            locator='Table1 / experimental setup; alternate values in abstract/results',
            source_id='residential_2022.xml',status='공개 실험장소 보고값; 현장 전용·기밀시험 경계 확인 필요'))
    body=' '.join(''.join(article.find('body').itertext()).split())
    if '1.68, 4.37, 6.02, and 10.60' not in body:raise ValueError('CADR source locator changed')
    cadr=[dict(level=i+1,cadr_m3_min=v,cadr_m3_h=v*60,source_id='residential_2022.xml',
        locator='Experimental setup: CADRAP for each level',particle_scope='0.3–1.0µm 입자수 감쇠시험',
        device_model=None,power_w=None,status='시험 챔버 보고값; PM2.5 질량·현장 전용은 대용 가정 필요')
        for i,v in enumerate([1.68,4.37,6.02,10.60])]
    # PDF13 printed13, visually checked. Rounded standardized costs are not watts.
    costs=[]
    for model,area,price,energy,filters,months,flags in [
        ('CA-7000WS',41.7,199000,15000,110000,6,[]),
        ('KA650F',44.6,134850,15000,15000,12,['당시 표시정확성 1㎡당소비전력 부적합']),
        ('HSAC-550',46.4,137050,15000,59000,12,[]),
        ('RCAPS-F050YRRW',40.9,163720,8000,94000,6,[]),
        ('ThinkAir AD24S',43.9,109650,29000,80000,6,['당시 시험필터 CMIT/MIT 검출·업체교환회신','당시 유해가스 제거 준용기준 미달']),
        ('ZWA-210DW',41.2,239000,15000,34800,12,['당시 유해가스 제거 준용기준 미달']),
        ('HK1705',49.4,254600,15000,45000,12,['당시 암모니아 개별가스40%미만','당시 최대소음 준용기준 미달','기본특수형필터품절·헤파형가격']),
        ('HAP-1318A1',47.9,253800,32000,184800,6,['당시 유해가스 제거 준용기준 미달','당시 최대소음 준용기준 미달']),
    ]:
        costs.append(dict(model=model,test_standard_area_m2=area,test_purchase_price_krw=price,
            reported_annual_energy_cost_krw=energy,reported_annual_filter_cost_krw=filters,
            recommended_filter_interval_months=months,discontinued_as_reported_2023=model!='CA-7000WS',
            historical_quality_flags=flags,source_id='kca_aircleaner_2023.pdf',locator='PDF13 printed13 붙임2',
            exact_power_w=None,actual_field_installation_paid_krw=None,actual_field_om_paid_krw=None))
    limitations=[
        '단일 실 완전혼합·구간별 일정 계수 시나리오. 실제 정책효과·다구역·CFD·날씨 예보·건강함수는 검증하지 않았습니다.',
        '주택2022의 ACH50는50Pa 기밀시험 값이며 자연침기율이 아닙니다. 표의 B2.3/C1.7과 본문·초록의 B2.1/C1.8을 함께 보존했습니다.',
        '주택A의 보고 침기0.74m³/min은 실험체적86m³×ACH50/20과 다릅니다. 주택전체 기밀시험과 거실·주방 농도시험의 경계 미확정이며 자동 침기량을 만들지 않습니다.',
        '현장 apparent CADRActual는 외기 유입을 포함한 순감쇠 차이입니다. 정화항에 넣고 침기항을 다시 더하는 중복을 피해야 합니다.',
        '주택연구 챔버CADR는0.3–1.0µm 입자수 시험입니다. PM2.5 질량의 유효CADR로 직접 전용하지 않으며 이 계산의 값은 사용자가 근거·대용 가정을 명시해야 합니다.',
        'KCA 가격은2023-04 시험 온라인 구입가, 필터는2023-05 판매처 가격·권장교체주기입니다. 연에너지비는최대풍량7.2h/일·365일·160원/kWh 산정치이며 실제청구액이 아닙니다.',
        '과거8기종 중7기종은2023 시험 당시 단종 표시입니다. 당시 품질태그를 보존했으며 현재 판매·안전상태·구매추천을 확인한 자료가 아닙니다.',
        '익명 주택 시험청정기와 KCA8기종은 매칭되지 않습니다. 가격·소비전력·필터수명·CADR를 서로 자동 결합하지 않습니다.',
        '같은 현장의 설치 지급액·전체 운영정산·농도 시계열·W는 미확보입니다. 실제 비용·전체 순편익·건강편익·지역배출 감축량은 미산출입니다.',
    ]
    records=dict(schema_version=1,snapshot_date='2026-10-24',houses=houses,chamber_cadr=cadr,historical_costs=costs,
        cost_basis=dict(purchase_month='2023-04',filter_price_month='2023-05',hours_day=7.2,days_year=365,
            krw_kwh=160,current_prices_verified=False,matched_to_research_device=False),limitations=limitations)
    OUT.mkdir(parents=True,exist_ok=True)
    dump(OUT/'records.json',records);dump(OUT/'source_manifest.json',dict(sources=sources))
    dump(OUT/'audit.json',dict(outputs={n:sha256((OUT/n).read_bytes()).hexdigest() for n in ['records.json','source_manifest.json']},
        quality=dict(houses=len(houses),chamber_levels=len(cadr),historical_products=len(costs),ach50_conflicts=2,
            matched_field_cost_and_performance=0,actual_paid_installation_and_full_om_cases=0),
        visual_check='KCA PDF13 printed13; original table viewed, not chart digitization'))
    return records


if __name__=='__main__':
    r=build();print('국내 주택3·챔버CADR4·과거제품8; 자동 현장값·비용 전용 없음')
