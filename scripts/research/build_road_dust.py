"""Freeze domestic collection measurements and the separate foreign dry-road EF boundary."""
from hashlib import sha256
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT/'clicomap/data/raw/road_dust_2026-10-24'
OUT = ROOT/'data/road_dust/2026-10-24'
SOURCES = [
    ('seoul_cleaning_2018.pdf','4515069023e1998573cc089fac96baaaeb18117c6f678ae7bbe8e7e56c244277',
     '서울연구원 미세먼지 저감 위한 도로청소 개선방안 (2018 보고·2019 공개)',
     'PDF108~110쪽 Table5-3/5-4·Figure5-4, 인쇄94~96쪽'),
    ('goyang_cleaning_2024.pdf','4cd44785f8b94c2547c1e005793c3887ff467aaea1eded53c55f56f7b622839b',
     '고양시 노면 청소 효율화 방안 연구 (정책24-06)',
     'PDF74/82쪽; 제3장 기존 비점오염 연구 동향. 현재 모델 입력으로 사용하지 않음'),
    ('epa_paved_roads_2011.pdf','a1beae71ae0ef2ffcf520b4d92997a9a187e42ed938134648602b3dec28c280e',
     'US EPA AP-42 13.2.1 Paved Roads (January2011)',
     'PDF4쪽 Eq1/Table13.2.1-1,5쪽 적용범위,11쪽 제어/재분포'),
    ('nist_mass_2026.pdf','41c43b7827bb02725faebe7257bd4032686013975b520ae6671a2ec3cce375db',
     'NIST Handbook44-2026 AppendixC 질량 단위', 'PDF17쪽/C17 정확한 short ton–kg 환산'),
]
MATRIX = [
    ('nambu','05-29',35,8,25.4,6.9,58.1,15.8),('nambu','05-31',38,14,24.4,6.6,89.9,24.3),
    ('nambu','06-05',46,11,25.1,6.8,60,16.3),('nambu','06-07',33,6,24.9,6.4,45.3,11.3),
    ('nambu','06-08',50,7,22.9,6.1,32.1,8.5),('nambu','06-11',45,9,22.6,5.8,45.2,11.6),
    ('nambu','06-18',50,8,25.4,7,40.6,11.2),
    ('sillim','05-29',31,13,24.9,7.5,104.4,31.5),('sillim','05-31',39,11,22.5,6.7,63.5,18.9),
    ('sillim','06-04',52,11,24.9,7.2,52.7,15.2),('sillim','06-05',58,6,21.1,6.5,21.8,6.7),
    ('sillim','06-07',56,10,26.7,7.8,47.7,13.9),('sillim','06-08',59,14,20.8,6.2,49.4,14.7),
    ('sillim','06-12',16,3,16.3,5,30.6,9.4),('sillim','06-18',59,8,21.4,6.4,29,8.7),
]


def dump(path, value):
    body = (json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False)+'\n').encode('utf-8')
    if path.exists() and path.read_bytes()!=body:
        raise ValueError('Frozen output differs: '+str(path))
    path.write_bytes(body)


def build():
    sources = []
    for name,digest,title,locator in SOURCES:
        path = RAW/name
        if sha256(path.read_bytes()).hexdigest()!=digest:
            raise ValueError('Original changed: '+name)
        receipt = json.loads(Path(str(path)+'.source.json').read_text('utf-8'))
        sources.append(dict(receipt,id=name,path=path.relative_to(ROOT).as_posix(),title=title,locator=locator,
            sha256=digest,bytes=path.stat().st_size,
            status='국내 관측·연구검토·외국 경험식·단위표는 각각 구분. 실제 정책 인과효과 아님'))
    trips = [dict(id=f'{road}-2018-{date}',road_id=road,date='2018-'+date,cleaning_vehicle_km=km,
        collected_silt_kg=silt,reported_volume_pm10_pct=v10,reported_volume_pm25_pct=v25,
        published_estimated_pm10_g_km=p10,published_estimated_pm25_g_km=p25,
        source_id='seoul_cleaning_2018.pdf',locator='PDF110쪽 Table5-4',
        note='첫 행 PM2.5 15.8*의 별표 설명은 미확정' if i==0 else '')
        for i,(road,date,km,silt,v10,v25,p10,p25) in enumerate(MATRIX)]
    records = dict(schema_version=1,as_of='2026-10-24',trips=trips,
        roads=[dict(id='nambu',label='관악구 남부순환로',nominal_road_length_km=2.6,
                    description='서울대입구역~사당역,5차로·녹지/중앙분리대',reported_secondary_collection_kg=126),
               dict(id='sillim',label='관악구 신림로 등',nominal_road_length_km=3.3,
                    description='신림역~서울대입구,2~4차로·대형공사장',reported_secondary_collection_kg=184)],
        collection_context=dict(source_id='seoul_cleaning_2018.pdf',locator='PDF108~110쪽',
            nominal_start='2018-05-29',nominal_end='2018-06-18',cleaning_speed_kph=10,
            equipment_description='8.5톤 분진흡입청소차2대,1차 침강실 분리 후2차 분진에서75µm이하 체분리',
            particle_analysis='HELOS(H1534)&RODOS KS A ISO13320 레이저 입도 부피분율',
            reported_collection_kg=310,reported_silt_kg=139,reported_cleaning_km=667,
            published_mean_estimated_pm10_g_km=51.4,published_mean_estimated_pm25_g_km=14.5,
            reported_design_visits_per_road=8,tabulated_visits_by_road=dict(nambu=7,sillim=8),
            counts_conflict='Table5-3는 도로별8회,Table5-4에 보이는 행은 남부7/신림8의15행. 보이지 않는16번째 시료를 만들지 않음.',
            actual_installation_paid_krw=None,actual_incremental_om_paid_krw=None),
        dry_paved_ef=dict(source_id='epa_paved_roads_2011.pdf',revision='January2011',
            equation='E(g/VKT)=k*sL(g/m²)^0.91*W(US short ton)^1.02',
            silt_exponent=.91,weight_exponent=1.02,k_g_vkt=dict(PM10=.62,PM25=.15),
            silt_g_m2_range=[.03,400.],weight_short_ton_range=[2.,42.],speed_kph_range=[1.,88.],
            source_approx_metric_weight_range_mg=[1.8,38.],kg_per_short_ton=907.18474,
            conversion_source_id='nist_mass_2026.pdf',conversion_locator='PDF17쪽/C17',
            source_quality_ratings=dict(PM10='A (원문 조건 내)',PM25='D (원문 조건 내)'),
            fleet_weight_note='전체 통행 차량군 평균중량1개에 적용. 차종별 EF를 각각 구해 합산하는 식 아님.',
            scope='건조 포장도로 노면 재비산만. 직접 배기관·브레이크·타이어 마모는 별도 경계.',
            korea_policy_effect_validated=False),
        exclusions=[
            dict(source_id='goyang_cleaning_2024.pdf',status='확보했으나 현장 EF·비용 기본값으로 채택하지 않음',
                reason='제3장 기존 수질/TS 연구의63µm 입도와75µm 노면 미사,수거량과대기배출량을 동일시하지 않음. 고양의 실제 설치/운영 지급액 미확보.'),
            dict(source_id='seoul_cleaning_2018.pdf',status='수거관측과9월 교통/농도실험은 별도',
                reason='PDF111쪽9월8일 교통·농도8시간은5~6월 수거와 날짜가 다름. PDF113~114쪽 현장 미사시료 탈거·무게 측정 한계로 동시 sL 미확보. 이동측정농도를 보정식 없이sL로 치환하지 않음.'),
            dict(source_id='busan_fixed_spray.pdf',status='원문 미확보; 모형 미채택',
                reason='공식 공개 URL의 원격 연결 종료/시간초과. 검색 발췌만으로 실증 수치·표를 동결하지 않음.'),
        ],limitations=[
            '수거 미사 질량은 도로면에서 회수한75µm이하 물질이다. 대기로 배출될 PM 질량 감축·주변 농도감소·건강편익을 직접 뜻하지 않는다.',
            '레이저 입경 부피분율은 공기역학적 PM 질량분율이 아니다. 균일밀도 전용을 명시해도 기하학적 입도 질량 대용 산술이며 실측 PM 포집질량은 미확정이다.',
            '청소차 반복 운행거리는 일반 통행 차량 VKT·고유 도로 길이·청소면적이 아니다. 두 모드 사이 자동 환산·결합을 하지 않는다.',
            '회차별 원단위의 평균,총 질량/총 거리의 비율과 원문 반올림 평균은 다른 집계량이다. 원문 값을 수정하거나16번째 회차를 만들지 않는다.',
            '재비산 시나리오는 미국2011 경험식의 현장 전용 가정이다. 국내 정책 인과효과·일반 비선형 대기모형 검증이 아니다. 원문 등급·회귀범위를 국내 효과의 신뢰구간으로 사용하지 않는다.',
            'EF의 차량중량 W는 미국 short ton이다. Mg 입력을 NIST 정확환산으로 변환한 뒤 원문 W2~42범위를 검사한다. 원문 병기 Mg범위는 반올림된 값이다.',
            '속도는 원식의 시험범위 확인에만 사용하며 독립적인 속도 반응식을 만들지 않는다. 노면 미사와 통행중량은 같은 구간·기간에 맞는 근거가 필요하다.',
            '습윤·살수·강우 후 잔류효과·청소 후 재축적·분배·거리협곡을 자동 예측하지 않는다. 국내 수거물로 노면 sL을 자동 생성하거나 EPA 장기 습윤보정을 단기 살수효과로 쓰지 않는다.',
            '미확보·지원범위 밖 구간을0으로 합산하지 않는다. 확인된 소계와 전체 결과를 구분하며 음수 감소량을 보존한다.',
            '실제 설치·증분운영 지급액·청소장비 자체 배출·수질 전이·농도·건강·전체 순편익은 미확보다. 명시한 추가비용은 사용자 시나리오로만 표시한다.',
        ])
    OUT.mkdir(parents=True,exist_ok=True)
    dump(OUT/'records.json',records)
    dump(OUT/'source_manifest.json',dict(schema_version=1,sources=sources,
        visual_review=[dict(source_id='seoul_cleaning_2018.pdf',pdf_pages=[108,109,110]),
                       dict(source_id='epa_paved_roads_2011.pdf',pdf_pages=[4,5,11]),
                       dict(source_id='nist_mass_2026.pdf',pdf_pages=[17])],
        reuse_note='원문 로컬 보존·사실/방법 적용범위 검토. 서울연구원 원문 공공누리 출처표시+비상업+변경금지 조건,원문 이미지 외부게시 없음.'))
    dump(OUT/'audit.json',dict(schema_version=1,trips=15,roads=2,
        collection_volume_is_not_observed_pm_mass=True,actual_costs_available=False,
        outputs={n:sha256((OUT/n).read_bytes()).hexdigest() for n in ('records.json','source_manifest.json')}))
    print('국내15회 수거 관측·부피/질량 경계·해외 건조EF·단위표·제외근거 동결')


if __name__=='__main__':
    build()
