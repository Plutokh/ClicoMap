"""Freeze visually reviewed domestic intervention contexts, without a universal EF."""
from hashlib import sha256
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / 'clicomap/data/raw/agri_intervention_2026-10-24'
OUT = ROOT / 'data/farm_interventions/2026-10-24'
SOURCES = [
    ('buyeo_recharge_2019.pdf', 'e17679ddee04272d7fdc22f5539178c6c60e7e01aea0ada7aed1813679a372f1',
     '부여 액비순환 처리·비교 돈방 가을 관측 (2019)', '10.3390/atmos10040170'),
    ('treated_manure_2020.pdf', 'f5664f48eabfe824bf31cc15099999775fb60a9fdfcbdfe6c7d0bcb61599ac33',
     '같은 시설 액비순환 여름 관측 · NH3 증가 (2020)', '10.3390/atmos11070713'),
]


def dump(path, value):
    body = (json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False)+'\n').encode('utf-8')
    if path.exists() and path.read_bytes() != body:
        raise ValueError('Frozen output differs: '+str(path))
    path.write_bytes(body)


def build():
    sources = []
    for name, digest, title, doi in SOURCES:
        p = RAW/name
        if sha256(p.read_bytes()).hexdigest() != digest:
            raise ValueError('Original changed: '+name)
        receipt = json.loads(Path(str(p)+'.source.json').read_text(encoding='utf-8'))
        sources.append(dict(receipt, id=name, title=title, path=p.relative_to(ROOT).as_posix(),
                            canonical_doi=doi, canonical_url='https://doi.org/'+doi,
                            reuse_license='CC BY4.0, paper copyright statement visually/text checked',
                            bytes=p.stat().st_size, sha256=digest))
    common = dict(site='충남 부여 상업양돈장', rooms_per_arm=1, head_per_room=240,
                  approximate_live_weight_kg=80, housing='전면 슬랫·독립 환기/피트·처리와 비교 돈방1개씩',
                  intervention='호기 처리 액비의 반연속 피트 순환', recharge_m3_day=12.,
                  actual_installation_paid_krw=None, actual_incremental_om_paid_krw=None,
                  whole_chain_n_balance_measured=False, causal_general_policy_effect=None)
    fall_context = dict(season='autumn', dates=['2017-09-30','2017-10-13'],
        ambient_temperature_c=17.3, room_temperature_c=[25.0,25.1],
        ventilation_m3_h_head=[62.,47.], feed_cp_pct_dry=17.48,
        recharge_liquid_initial_final=dict(pH=[8.6,8.2], tn_mg_l=[1175.8,1199.9], nh4_n_mg_l=[918.2,216.3]),
        pit_day13_control_treatment=dict(pH=[7.7,8.0], tn_mg_l=[6037,2207], nh4_n_mg_l=[3806,801]),
        nh3_ppm_control_treatment=[14.9,10.3],
        h2s_mg_day_head_control_treatment=[2146,338],
        notes=['가을 처리 돈방의 일평균 n13,비교 n14. 실제 짝일별 원시자료·1일 결측의 직접 재생 미확보.',
               '2019 Table5 TN6037과 본문6307을 임의로 통일하지 않음. 분획·깊이·시점이 다른 자료를 자동 결합하지 않음.'])
    summer_context = dict(season='summer', dates=['2018-07-17','2018-07-30'],
        ambient_temperature_c=29., room_temperature_c=[31.7,31.2],
        ventilation_m3_h_head=[125.,125.], feed_cp_pct_dry=18.36, atad_hrt_days=30,
        recharge_liquid_day7=dict(pH=8.6, tn_mg_l=3580, nh4_n_mg_l=1860),
        pit_day7_control_treatment=dict(pH=[7.8,7.9], tn_mg_l=[7170,5630], nh4_n_mg_l=[4140,2720]),
        nh3_ppm_control_treatment=[14.,17.3], h2s_mg_day_head_control_treatment=[1400,628],
        notes=['같은 시설이나 다른 계절·사육군·사료·처리액 조건. 온도 하나가 효과 반전의 원인이라고 식별하지 않음.',
               '2020 Table3 NH3 비교14.0ppm과 본문 일부14.9ppm이 다름. Table3를 본 계산의 출처로 보존.'])
    cases = [
        dict(id='fall-daily', label='가을2017 · 일평균 · 감축 관측', kind='daily', context=fall_context,
             source_id='buyeo_recharge_2019.pdf', locator=dict(pdf_page=11, printed_page=11, table='3'),
             original_unit='g/두/일', original_hours_per_unit=24.,
             control_mean=13.8, treatment_mean=6.6, control_sd=4.5, treatment_sd=2.4,
             control_n=14, treatment_n=13, sample_unit='일평균(독립 농장 반복수 아님)',
             published_reduction_pct=53.3, published_reduction_sd_pct=6.6,
             other_reported_reduction=dict(abstract_mean_pct=49., abstract_plusminus_pct=6.,
                 table_concentration_pct=32.6, narrative_concentration_pct=37.1)),
        dict(id='summer-daily', label='여름2018 · 일평균 · NH3 증가 관측', kind='daily', context=summer_context,
             source_id='treated_manure_2020.pdf', locator=dict(pdf_page=10, printed_page=7, table='3'),
             original_unit='g/두/일', original_hours_per_unit=24.,
             control_mean=25.9, treatment_mean=33.7, control_sd=2.4, treatment_sd=1.4,
             control_n=14, treatment_n=14, sample_unit='일평균(독립 농장 반복수 아님)',
             published_reduction_pct=-31., published_reduction_sd_pct=14.4,
             other_reported_reduction=dict(table_concentration_pct=-24.4, h2s_mass_reduction_pct=54.6)),
    ]
    for low, high, cm, tm, cs, ts, cn, tn, published in [
        (20.,25.,.21,.13,.16,.08,40,75,40.),
        (50.,55.,.63,.27,.24,.07,33,25,58.),
        (70.,78.,.69,.51,.20,.23,138,46,26.9),
    ]:
        cases.append(dict(id=f'fall-q{int(low)}-{int(high)}',
            label=f'가을2017 · 환기{low:g}~{high:g}m³/h/두 관측', kind='ventilation_bin', context=fall_context,
            source_id='buyeo_recharge_2019.pdf', locator=dict(pdf_page=11, printed_page=11, table='4'),
            original_unit='g/두/h', original_hours_per_unit=1., ventilation_range_m3_h_head=[low,high],
            control_mean=cm, treatment_mean=tm, control_sd=cs, treatment_sd=ts,
            control_n=cn, treatment_n=tn, sample_unit='같은 돈방쌍의 시간별 표본(독립 농장 반복수 아님)',
            published_reduction_pct=published, published_reduction_sd_pct=None,
            other_reported_reduction=None))
    limitations = [
        '서로 다른 계절·사료·액비 질소·pH·환기·미생물 상태를 한 감축률로 합치지 않습니다. 겨울·봄의 같은 시설 실증은 미확보입니다.',
        '같은 건물의 처리/비교 돈방1개씩입니다. 일평균·시간별 n은 독립 농장 반복수가 아니며 일반 정책 인과효과를 식별하지 않습니다.',
        '표시된 평균의 비율과 원문 공표 감소율은 다릅니다. 시간별/일별 비율의 평균과 반올림·유효 표본 차이가 있을 수 있어 원문값을 고치지 않습니다.',
        '원문의 ±와 SD/n은 기술통계로만 보존합니다. 다른 농장 효과의 신뢰구간·확률분포·불확도 범위로 사용하지 않습니다.',
        '환기 구간 사이 공백과 범위 밖은 미지원입니다. 세 구간 또는 여름/가을2점을 이어 일반 함수·기상 반응곡선으로 보간하지 않습니다.',
        '활동량 전용은 선택한 관측 평균을 명시한 두수·시간에 일정하게 유지하는 가정입니다. 대상 계절이 다르거나 구간 조건이 맞지 않으면 산출하지 않습니다. 일치해도 전용 타당성이 검증된 것은 아닙니다.',
        '돈방 배출의 감소는 ATAD 처리·외부 저장·퇴비·살포까지 포함한 전체 NH3/질소·N2O 감소를 뜻하지 않습니다. 전과정 질소수지와 실측 에너지·실제 설치/운영 지급액은 미확보입니다.',
        '배출 차이를2차PM2.5 농도·건강편익·전체 순편익으로 자동 전환하지 않습니다. 음수 감소량과 증가 사례를 보존합니다.',
    ]
    records = dict(schema='farm-intervention-sources-v1', as_of='2026-10-24', common=common, cases=cases,
                   limitations=limitations, unsupported_seasons=['spring','winter'],
                   observation_years=[2017,2018], source_published_years=[2019,2020],
                   note='논문의 공개 관측 기술통계. 새 일반효과 계수·현장 예측기·현재 설비 추천 아님.')
    manifest = dict(schema='farm-intervention-manifest-v1', as_of='2026-10-24', sources=sources,
        reviewed_visible_tables=[dict(source_id='buyeo_recharge_2019.pdf', pdf_pages=[11,12], tables=['3','4','5']),
                                 dict(source_id='treated_manure_2020.pdf', pdf_pages=[7,10,13,14,15], tables=['1','3','4','5','6'])],
        extraction_note='PDF 그림 내부에 과거 심사본 글자가 중복 추출되므로 실제 보이는 최종 표·본문을 우선 대조. 원문 PDF는 수정하지 않음.')
    OUT.mkdir(parents=True, exist_ok=True)
    dump(OUT/'records.json', records); dump(OUT/'source_manifest.json', manifest)
    dump(OUT/'audit.json', dict(schema='farm-intervention-audit-v1', cases=len(cases), daily_cases=2, ventilation_bins=3,
        sign_reversal_preserved=True, general_causal_model=False, actual_paid_costs_available=False,
        outputs={n:sha256((OUT/n).read_bytes()).hexdigest() for n in ('records.json','source_manifest.json')}))
    print('계절2·가을환기3구간의 실증 조건 동결 완료')


if __name__ == '__main__':
    build()
