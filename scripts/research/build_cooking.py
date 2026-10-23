"""Freeze reviewed domestic device observations, preserving conflicts and cost boundaries."""
from hashlib import sha256
import json
from pathlib import Path

ROOT=Path(__file__).resolve().parents[2]
RAW=ROOT/'clicomap/data/raw/cooking_2026-10-24'
OUT=ROOT/'data/cooking/2026-10-24'
SOURCES=[
    ('aaqr_charbroiling_2020_dnb.pdf','aefae60fd4fccd37e49e5a9c012b225a5e77ebba8f1d09937576845bfe1354f0',
     'Kim 등(2020), 국내 직화구이 음식점5곳의 입자·장치 현장시험',
     'PDF2 Table1,3 Table2,8 문맥,9 Table7; 인쇄2186/2187/2192/2193쪽'),
    ('cni_cooking_2024.pdf','8006aa19f559a7d3206a2ca4d32b423b555a9514a45c6a5f89098d1439f021e5',
     '충남연구원(김종범·황규철), 조리시설 대기오염물질 배출특성 및 적용기술 조사(2024-10-31)',
     'PDF28/인쇄26쪽 Table12, 환경부2024를 인용한 기술·비용 참고표'),
]
# Table7 triples: inlet mg/m3, outlet mg/m3, reported concentration reduction percent.
MATRIX={
    'A':[(30.8,.3,99.1,46.2,.91,98.),(31.6,.6,98.2,47.,.95,98.),(32.,.9,97.3,47.1,.98,97.9)],
    'B':[(2.5,1.7,31.5,6.1,.59,90.2),(2.8,2.,26.7,6.2,.63,89.8),(3.,2.3,23.2,6.2,.66,89.4)],
    'C':[(54.6,4.1,92.5,27.6,3.22,88.3),(55.1,4.4,91.9,27.7,3.30,88.1),(55.7,4.8,91.3,27.8,3.35,87.9)],
    'D':[(.2,.1,39.6,24.9,1.40,94.4),(.5,.4,31.1,25.8,1.41,94.5),(1.2,.8,34.1,25.9,1.41,94.6)],
    'E':[(12.9,.9,92.9,15.4,11.7,24.4),(13.3,1.3,90.3,15.6,11.9,23.8),(13.6,1.6,88.3,15.7,12.,23.8)],
}
# Table2 dates have conflicting years (body2018 vs table footnote2017): MM-DD only.
CONDITIONS=[
    ('A',1,'07-30','07-22',dict(beef=14,pork=4),4.4,2.2,102),
    ('B',1,'07-31','07-27',dict(pork=13),3.5,2.,99),
    ('C',1,'08-03','07-31',dict(duck=15),7.9,1.8,101),
    ('D',1,'08-01','07-29',dict(pork=3.3),2.8,2.4,102),
    ('E',1,'08-02','07-30',dict(pork=5),3.7,1.5,105),
    ('A',2,'11-20','11-10',dict(beef=12,pork=1),4.3,2.1,103),
    ('B',2,'11-22','11-17',dict(pork=10),5.9,2.,97),
    ('C',2,'11-24','11-14',dict(duck=12),7.5,1.7,101),
    ('D',2,'11-23','11-07',dict(pork=3.3),2.6,1.8,103),
    ('E',2,'11-21','10-03',dict(pork=16),4.8,2.1,102),
]


def dump(path,value):
    body=(json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False)+'\n').encode('utf-8')
    if path.exists() and path.read_bytes()!=body:raise ValueError('Frozen output differs: '+str(path))
    path.write_bytes(body)


def build():
    sources=[]
    for name,digest,title,locator in SOURCES:
        path=RAW/name
        if sha256(path.read_bytes()).hexdigest()!=digest:raise ValueError('Original changed: '+name)
        receipt=json.loads(Path(str(path)+'.source.json').read_text('utf-8'))
        sources.append(dict(receipt,id=name,path=path.relative_to(ROOT).as_posix(),title=title,locator=locator,
            sha256=digest,bytes=path.stat().st_size,
            evidence='국내 현장 농도 관측; 정책 인과효과 아님' if name.startswith('aaqr') else '공개 문헌 비용참고; 같은 현장의 실제 지급액 아님'))
    sites=[dict(id=s,location=loc,main_meat=meat,area_m2=area,tables=tables,connected_tables=conn,
        table1_device_capacity_m3_h=cap,device=device,source_id=SOURCES[0][0],locator='PDF2 Table1')
        for s,loc,meat,area,tables,conn,cap,device in [
            ('A','경기 용인','소고기',360,39,8,5400,'전기집진+활성탄 후단필터'),
            ('B','경기 군포','돼지고기',400,43,12,11600,'원통형 전기집진'),
            ('C','경기 하남','오리고기',400,37,19,13900,'원통형 전기집진'),
            ('D','경기 오산','돼지고기',300,30,1,10000,'다공성 세라믹필터'),
            ('E','경기 부천','돼지고기',330,44,10,4500,'전기집진+활성탄 후단필터')]]
    episodes=[dict(id=f'{s}-{campaign}',site_id=s,campaign=campaign,sampling_month_day=sample,
        cleaning_month_day=clean,calendar_year=None,meat_kg=meat,exhaust_velocity_m_s=speed,
        duct_flow_m3_s=flow,isokinetic_sampling_pct=ratio,sampling_minutes=20 if campaign==1 else 30,
        roasting='medium' if (s,campaign)==('D',1) else 'very well-done' if (s,campaign)==('D',2) else None,
        source_id=SOURCES[0][0],locator='PDF3 Table2;D 조리상태는PDF8 Table6',
        gas_reference_basis_verified=False,inlet_outlet_separate_flow_verified=False)
        for s,campaign,sample,clean,meat,speed,flow,ratio in CONDITIONS]
    pairs=[]
    for site,groups in MATRIX.items():
        for pm,values in zip(('PM25','PM10','TMP'),groups):
            for campaign in (1,2):
                cin,cout,eta=values[3*(campaign-1):3*campaign]
                pairs.append(dict(id=f'{site}-{campaign}-{pm}',site_id=site,episode_id=f'{site}-{campaign}',
                    campaign=campaign,pollutant=pm,inlet_mg_m3=cin,outlet_mg_m3=cout,
                    reported_device_concentration_reduction_pct=eta,
                    source_id=SOURCES[0][0],locator='PDF9 Table7/인쇄2193쪽'))
    cost_references=[dict(id=id,label=label,installation_reference_krw=cap,annual_maintenance_reference_krw=om,
        source_id=SOURCES[1][0],locator='PDF28 Table12/인쇄26쪽',reference_year=2024,
        paid_invoice_available=False,capacity_verified=False,vat_basis=None,price_basis_year=None,
        matched_field_site=None,separate_autoclean_om_verified=False,
        note='자동세척 별도 연간운영비 미확인; 같은 기술군의500만원/년을 자동 전용하지 않음' if autoclean else '문헌의 기술군 참고비,현장 지급액 아님')
        for id,label,cap,om,autoclean in [
            ('ceramic-catalyst','세라믹(DPF 응용)+촉매',45000000,4000000,False),
            ('esp-catalyst','전기집진+촉매',20000000,5000000,False),
            ('esp-catalyst-autoclean','전기집진+촉매·자동세척 포함',40000000,None,True),
            ('powder-oxidation','분말촉매필터+건식산화',30000000,4000000,False),
            ('wet-esp-oxidation','습식전기집진+건식산화',30000000,4000000,False)]]
    records=dict(schema_version=1,as_of='2026-10-24',sites=sites,episodes=episodes,pairs=pairs,
        cost_references=cost_references,reported_overall_conclusion_pct=dict(PM25=88.7,PM10=88.1,TMP=None),
        aggregation_note='원문 전체 결론88.7%는 표시 PM2.5 농도의 합계비88.734...%와 수치상 일치한다는 검토자의 추론. 원문 집계 정의가 명확하지 않으며 단순 제거율 평균75.09%나 유량·시간 가중 질량제거율과 다르다.',
        source_method='장치 전/후3단 캐스케이드 임팩터 입자농도 측정. 19~21시 두 회차,반복 측정 평균. 표준상태·건습 기준과 전후 개별 유량 대응은 확보 자료에서 확인되지 않아 kg으로 자동 변환하지 않음.',
        conflicts=[
            '측정연도: 본문2018년과 Table2 각주2017년이 충돌. 연도를 선택하거나 날씨에 자동 결합하지 않음.',
            '장치용량: Table1 D10,000/E4,500m³/h와 본문D4,500m³/h 설명이 다름. Table2의 실측 덕트유량과 정격용량을 분리.',
            'E 청소경과: Table2는08-02/07-30과11-21/10-03,본문은2/21일. 경과일별 성능곡선이나 권장 청소주기를 추정하지 않음.',
            'E2 PM2.5 발표효율은 Table7 24.4%,다른 본문23.8%/24%;D2도 본문94.9%와 표94.4% 차이. 모델은 Table7을 채택하고 충돌을 보존.',
            '반올림 표시농도비와 발표효율이 다름. 특히D1 PM2.5 .2→.1mg/m³의 표시비50%와 발표39.6%를 별도 보존.',
        ],limitations=[
            '연결된 식탁 수/전체 식탁 수는 발생 입자의 후드 포집분율이 아니다. 장치 전후 농도제거율도 전체 조리 발생량의 제거분율과 다르다.',
            '원문 Table5 음식 무게당 계수는 장치입구 경계다. 후드·덕트 손실/유량 기준을 확인하지 않고 전체 조리 발생량으로 전용하지 않음.',
            'PM2.5는PM10에 포함되는 입도다. 두 입도와 원문의TMP를 더하지 않으며, 한 계산은 하나의 입도만 다룬다.',
            '측정쌍은 같은 장치의 입·출구 농도다. 전후 개별유량·건습·온압 기준 대응이 확인되지 않아 원문 농도×유량×시간을 실측 포집kg으로 자동 계산하지 않는다.',
            '반복 측정 수·표준오차·신뢰구간을 만들어내지 않는다. 농도 합계의 비율이나 발표효율 평균을 질량가중·인과 정책효과로 해석하지 않는다.',
            '두 캠페인은 식재료 투입·굽기·유량 등 조건이 다르다. 청소효과·성능저하곡선·최적 유지관리 주기를 분리 식별할 수 없다.',
            '별도 물질수지는 구간별 일정 입력의 곱셈과 합산이다. 일반 비선형 조리·포집·유지관리 반응함수가 아니며 입력효율의 현장 인과검증도 아니다.',
            '미포집과 장치출구의 합은 미처리 경로의 입자량이다. 실외 유출·실내 체류/침착·노출·주변 농도를 자동 예측하지 않는다. 덕트잔류와 장치포집물의 재비산·폐기물 처리도 미연결이다.',
            '발표농도제거율을 질량제거분율로 가정 전용하려면 명시 확인과 같은 입도 선택이 필요하다. 범위 밖 현장의 성능보증이나 신규 음식점의 관측으로 표시하지 않는다.',
            'CNI2024 비용은 기술 문헌 참고표다. 처리용량·세금·가격 기준연도·계약/지급 근거가 미확보이며 AAQR 실증장치와 같은 현장·같은 구성으로 결합하지 않는다. 자동세척형의 별도 운영비도 미확인이다.',
            '실제 설치·증분운영 지급액,전체 순편익,실외 PM감축,건강편익,악취·기상 PAH 제거는 미산출이다. 추가비용은 사용자 가정으로만 기록한다.',
        ])
    OUT.mkdir(parents=True,exist_ok=True)
    dump(OUT/'records.json',records)
    dump(OUT/'source_manifest.json',dict(schema_version=1,sources=sources,
        visual_review=[dict(source_id=SOURCES[0][0],pdf_pages=[2,3,8,9]),dict(source_id=SOURCES[1][0],pdf_pages=[28])],
        reuse_note='AAQR 원문CC BY4.0,DOI10.4209/aaqr.2019.09.0457. 공개 DNB 원문 미러 수집URL과 DOI를 분리 보존. CNI는 사실·비용단위 검토이며 원문 이미지를 외부 게시하지 않음.'))
    dump(OUT/'audit.json',dict(schema_version=1,sites=5,episodes=10,paired_observations=30,cost_reference_variants=5,
        actual_paid_costs_available=False,observed_mass_efficiency_verified=False,
        outputs={n:sha256((OUT/n).read_bytes()).hexdigest() for n in ('records.json','source_manifest.json')}))
    print('국내5현장10회차30농도쌍·5비용참고·상충/미확보 경계 동결')


if __name__=='__main__':build()
