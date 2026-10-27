"""Freeze reported program estimates separately from activity proxies and current inventory methods."""
from hashlib import sha256
import json
from pathlib import Path

ROOT=Path(__file__).resolve().parents[2]
OUT=ROOT/'data/voc/2026-10-24'
SOURCES=[
    ('seoul_voc_2026.pdf','clicomap/data/raw/voc_2026-10-24/seoul_voc_2026.pdf',
     '27f0b5da8d53f3fd978458927dd6ddae47bfa7e9d4d5e9b33f37a80d0d124505',
     '서울연구원 송민영·전혜준, 서울시 VOCs 배출원 관리 효과분석과 개선방안(2026)',
     'PDF38 Table2-8/printed22,PDF57~66 Table4-1~4-10/printed43~52'),
    ('capss_manual_vii.pdf','clicomap/data/raw/road_update_2026-10-07/capss_manual_vii.pdf',
     'fd84b21d6b0e54408e376ca027948a0355c65546d50a15b46ee0da1e08b7ed37',
     '국가미세먼지정보센터 국가 대기오염물질 배출량 산정방법 편람VII(2025)',
     'PDF161/printed133 Table6-20,PDF164/printed136 Table6-22;기보유 원문 재사용'),
]


def dump(path,value):
    body=(json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False)+'\n').encode('utf-8')
    if path.exists() and path.read_bytes()!=body:raise ValueError('Frozen output differs: '+str(path))
    path.write_bytes(body)


def build():
    sources=[]
    for id,relative,digest,title,locator in SOURCES:
        path=ROOT/relative
        if sha256(path.read_bytes()).hexdigest()!=digest:raise ValueError('Original changed: '+id)
        receipt=json.loads(Path(str(path)+'.source.json').read_text('utf-8'))
        sources.append(dict(receipt,id=id,path=relative,sha256=digest,bytes=path.stat().st_size,title=title,locator=locator,
            url=receipt.get('url') or receipt['request_url'],
            evidence='공개 사업 산정·지원 실적;같은 현장 실측배출·실제 전체 지급액 아님' if id.startswith('seoul') else '국가 재고 산정계수·단위;현장 정책효과 아님'))
    records=[]
    def row(id,program,year,formula,parameters,before,after,change,locator,activity_basis,share_basis,cost_id=None):
        records.append(dict(id=id,program=program,year=year,formula_kind=formula,parameters=parameters,
            reported_baseline_kg_per_year=before,reported_policy_kg_per_year=after,reported_change_kg_per_year=change,
            source_id='seoul_voc_2026.pdf',locator=locator,activity_basis=activity_basis,share_basis=share_basis,
            cost_reference_id=cost_id,actual_measured_policy_mass_available=False))
    row('auto-2023','자동차 수성도료 장비',2023,'paint_volume',
        dict(quantity=82599,share_pct=49,base_content_g_l=450,policy_content_g_l=200,control_pct=31),
        12503,5557,6946,'PDF57/62 Table4-1/4-6',
        '89개 지원 실적×정비업체 전형 도료사용량2578L×베이스코트36%의 대용 사용량;실제 도료 구매량 아님',
        '2025면담의 수성도료 구매 증감률 평균49%. 절대 치환 비중과 같은 정의인지 미확인. 원문 산정에서는 곱셈 분율로 사용.', 'auto-2023-support')
    for year,q,share,b,p,d in [(2022,346758,81.3,45911,35192,10719),(2023,256570,86.8,36268,27800,8468),(2024,324989,87.4,46257,35457,10800)]:
        row(f'building-{year}','관급공사 환경표지도료',year,'paint_volume',
            dict(quantity=q,share_pct=share,base_content_g_l=163,policy_content_g_l=125,control_pct=None),b,p,d,
            'PDF58/63 Table4-2/4-7','연면적 비율·전국 생산량·공사 건수의 배분으로 추정한 도료L;현장 구매량 아님',
            '연도별 관급공사 환경표지인증 도료 사용률. 모든 공사의 동일 사용량·함유기준을 전용한 산정.')
    for i,n,b,p,d in [(1,20,4966,3427,1539),(2,11,2731,1885,847),(3,1,248,171,77)]:
        row(f'print-control-{i}','오프셋 흡착설비',2022,'employee_factor',
            dict(employees=n,factor_kg_employee_year=248.3,control_pct=31),b,p,d,
            'PDF59/64 Table4-3/4-8','익명 현장의 종사자 수는 면담 자료;248.3kg/종사자·년은 원문이 인용한 재고계수',
            '흡착시설31%는 원문이 다른 업종의 방지효율을 참고한 가정. 현장 실측효율이 아님.')
    for year,share,b,p,d in [(2022,12.6,677,649,28),(2023,30.7,1649,1581,68),(2024,31.9,1714,1643,71)]:
        row(f'ink-{year}','공공간행물 친환경 잉크',year,'ink_mass',
            dict(quantity=20399,share_pct=share,base_content_mass_pct=26.3,policy_content_mass_pct=25.2),b,p,d,
            'PDF60/65 Table4-4/4-9','28개 업체×2016연구의 평균 잉크 사용량728.52kg/년의 대용;실제 해당 연도 소비량 아님',
            '시 전체 친환경 잉크 사용률을28개 표본의 대용 활동에 적용. 원문의 g/L·kg/L 표기와 달리 산정요소는 kg/년·질량%로 해석해 재계산.')
    for year,n,b,p,d in [(2023,13,7935,3319,4615),(2024,23,14038,5873,8166)]:
        row(f'laundry-{year}','세탁기·회수건조기 지원',year,'facility_factor',
            dict(facilities=n,factor_kg_facility_year=610.368,purchase_reduction_pct=58),b,p,d,
            'PDF61/66 Table4-5/4-10','업체/설치 수13·23은 지원 실적;610.368은2005연구에 기초한 업소별 평균 재고계수',
            '구매량 감소 설문 평균58%를 배출 감소율로 전용. 100%감소 응답에는 평균58%를 대입했다고 원문 명시. 장치 실측 질량효율 아님.',f'laundry-{year}-support')
    costs=[dict(id=id,program=program,year=year,reported_supported_units=n,
        reported_supported_unit='개소' if id.startswith('auto') else '대',reported_program_support_krw=amount,
        source_id='seoul_voc_2026.pdf',locator='PDF38 Table2-8/printed22',
        payment_verified=False,total_installation_cost_available=False,actual_om_available=False,
        note='동일 연도·지원사업 실적의 보고액. 개별 현장 지급증빙·민간 부담·전체 설치비·운영비 미확인.')
        for id,program,year,n,amount in [('auto-2023-support','자동차 수성도료 장비',2023,89,276000000),
            ('laundry-2023-support','친환경 세탁기',2023,13,478000000),
            ('laundry-2024-support','친환경 세탁기·회수건조기',2024,23,468000000)]]
    payload=dict(schema_version=1,as_of='2026-10-24',records=records,cost_references=costs,
        current_inventory_context=[
            dict(id='dryclean-vii-2025',source_id='capss_manual_vii.pdf',locator='PDF161 Table6-20',
                factor=610.368,unit='kg/업소 수·년',underlying_study_year=2005,
                note='세탁업소 평균 용제사용·폐용제에 기초. 보고서 일부 kg/인 표기를 이 기준과 교차 확인. 현장 신규 관측 아님.'),
            dict(id='offset-vii-2025',source_id='capss_manual_vii.pdf',locator='PDF164 Table6-22',
                factor=310.5,unit='kg/종사자 수·년',underlying_study_year=2022,
                note='2026서울보고서가2023편람을 인용해 사용한248.3과 다름. 원문 재현에310.5를 자동 대체하거나31%를 검증된 현장효율로 적용하지 않음.')],
        published_program_summaries=[
            dict(program='관급공사 환경표지도료',years=[2022,2023,2024],before=128437,after=98450,
                boundary='여러 연도 행의 합과 거의 일치하며 표시 행합계와 각각1kg차이. 단일연도 결과·2022부터 누적효과로 자동 해석하지 않음.'),
            dict(program='공공간행물 친환경 잉크',years=[2022,2023,2024],before=4040,after=3873,
                boundary='2022/23/24 표시 연간 추정치 합. 한 해의 효과가 아님.'),
            dict(program='세탁기·회수건조기 지원',years=[2023,2024],before=21973,after=9192,
                boundary='서로 다른 지원 코호트의 연간 추정치 합. 2023코호트의2024 지속운전을 추가 확인한 누적량이 아님.')],
        conflicts=[
            '표시 입력을 차원에 맞게 재계산한 값과 원문 출력은 다를 수 있다. 반올림 전 원자료·계산 정밀도는 미확보이므로 숨은 정밀값을 역추정하거나 원문을 덮어쓰지 않음.',
            '자동차 도장 구매량 증감률49%는 절대 치환율과 정의가 같다고 확인되지 않았다. 원문의 산정 가정을 조회할 뿐 새로운 정책의 치환율 기본값으로 적용하지 않음.',
            '원문의 함유기준 g/L를 kg산정에 연결할 때 /1000을 명시. 잉크는 방법표의 kg/년·질량%를 채택하며 결과표 kg/L·방법표 일부 g/L 표기와 구분.',
            '세탁 계수610.368은 공식VII에서 kg/업소·년. 보고서의 일부 kg/인·년 표기와 충돌을 남기고,PDF문자 추출의610,368 표기는 렌더링을 대조해610.368로 전사.',
            '인쇄248.3과2025편람310.5의 버전·근거 차이를 보존. 보유2025편람으로2023편람의 내용까지 확인했다고 주장하지 않음.',
        ],limitations=[
            '공개 사업 배출량은 실제 굴뚝 전후 질량 측정이 아니라 재고식·전형 활동량·함유기준·설문을 조합한 산정이다. 지원 업체 수와 산정 배출량의 증거 유형을 구분한다.',
            '한 번에 하나의 연도·현장/코호트 산정행을 조회한다. 서로 다른 연도 합을 한 해 배출량으로 표시하거나 설치연도 합을 정책 누적효과로 바꾸지 않는다.',
            '평균 용제 구매량 감소는 생산량·재고·회수/재사용·폐기물의 영향을 받는다. 장치 질량효율·인과 배출감축과 자동으로 동일시하지 않는다.',
            '과거 함유기준·인증 상한은 실제 제품 함유량 측정이 아니며 현재 규정 준수 판정에도 사용하지 않는다. 제품명·시험기준·가격/기준시점이 맞는 자료가 필요하다.',
            'MSDS 성분 함량의 최소·최대 범위를 모두 동시에 더하면100%를 넘을 수 있다. 그 합을 실제 전체VOC 질량분율·노출/건강위험으로 쓰지 않는다.',
            '별도 시나리오는 L×g/L÷1000 또는kg×질량%÷100의 함유VOC량과 명시한 공기배출분율의 곱셈이다. 일반 비선형 휘발·흡착 파과·대기화학 모델이 아니다.',
            '구매량과 실제 사용량·방출량은 다르다. 재고·제품 잔류·용제 회수·폐기물·가동시간과 같은 서비스 범위를 확인하고,내부 회수 순환량을 신규 구매와 중복 계상하지 않는다.',
            '잔여VOC는 공기방출로 계상하지 않은 투입VOC의 산술 잔차다. 실제 잔류·회수·분해·폐기물의 측정량이나 실내 노출량을 뜻하지 않는다.',
            '명시한 공기배출분율은 해당 경계의 가정/대용/사용자 관측이다. 출처가 다른 함유기준·방지효율을 자동 채우지 않는다. 미확보 전체값을0으로 합산하지 않는다.',
            '지원 실적 보고액은 전체 설치비·지급 확인액·증분운영비·사회적 비용이 아니다. 실제 전체 순편익·투자수익은 미산출이다.',
            'VOC 총질량 감소를 PM2.5·오존·SOA 감소로 고정 비율 환산하지 않는다. 성분별 반응성·NOx·기상·배출 위치/시간과 검증된 대기 반응 자료가 필요하다. 건강편익·인과 효과는 미산출이다.',
        ])
    OUT.mkdir(parents=True,exist_ok=True)
    dump(OUT/'records.json',payload)
    dump(OUT/'source_manifest.json',dict(schema_version=1,sources=sources,
        visual_review=[dict(source_id='seoul_voc_2026.pdf',pdf_pages=[38,*range(57,67)]),
                       dict(source_id='capss_manual_vii.pdf',pdf_pages=[161,164])],
        reuse_note='서울연구원 공개 원문을 발행기관 무료 배포 경로로 확보. 원문 이미지 외부 게시 없음. 공공누리 출처표시/비상업/변경금지 조건을 보존. 국가VII는 기존2026-10-07 보존본을 재사용.'))
    dump(OUT/'audit.json',dict(schema_version=1,source_calculation_rows=12,cost_reference_cohorts=3,
        measured_policy_mass_available=False,actual_paid_costs_available=False,
        outputs={n:sha256((OUT/n).read_bytes()).hexdigest() for n in ('records.json','source_manifest.json')}))
    print('국내12개 사업 산정행·3코호트 지원실적·계수 버전/단위/연도 경계 동결')


if __name__=='__main__':build()
