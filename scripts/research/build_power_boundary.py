"""Freeze reviewed electricity factors, engine reference points and CAPSS context.

Uses the bundled analysis Python (pypdf/openpyxl). Originals remain read-only.
Existing outputs must be identical; a changed interpretation needs a new bundle.
"""
from collections import Counter, defaultdict
from hashlib import sha256
import json
import math
from pathlib import Path

from openpyxl import load_workbook
from pypdf import PdfReader

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / 'clicomap/data/raw/power_boundary_2026-10-23'
OUT = ROOT / 'data/power_boundary/2026-10-23'


def encoded(obj):
    return (json.dumps(obj, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False)+'\n').encode('utf-8')


def freeze(name, obj):
    payload = encoded(obj); path = OUT/name
    if path.exists():
        if path.read_bytes() != payload:
            raise ValueError('Frozen evidence differs: '+name)
    else:
        path.write_bytes(payload)
    return sha256(payload).hexdigest()


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    sources = []
    for name in ('kei_power_2021.pdf','kei_pm_2022.pdf','capss_2023_page.html','capss_2023.xlsx',
                 'hyundai_h1728_product.html','hyundai_h1728_2022_mirror.pdf','nara_engine_2018.html'):
        receipt = json.loads((RAW/(name+'.source.json')).read_text(encoding='utf-8'))
        if sha256((RAW/name).read_bytes()).hexdigest() != receipt['sha256']:
            raise ValueError('Original hash differs: '+name)
        sources.append(dict(receipt, id=name, path=(RAW/name).relative_to(ROOT).as_posix(),
                            hosting='제조사 작성 원문 보관본 (외부 자료실)' if 'mirror' in name else '발행기관 원문'))
    # Values transcribed after visual table/footnote review; units remain kg/MWh.
    p21 = PdfReader(RAW/'kei_power_2021.pdf').pages[78].extract_text()
    p22 = PdfReader(RAW/'kei_pm_2022.pdf').pages[57].extract_text()
    guide = PdfReader(RAW/'hyundai_h1728_2022_mirror.pdf')
    if not all(token in p21 for token in ('0.462','0.011','1.466','kg/MWh')):
        raise ValueError('KEI table locator changed')
    if not all(token in p22 for token in ('0.2403','0.0063','1.2140')):
        raise ValueError('KEI table locator changed')
    if '236.4' not in guide.pages[22].extract_text() or '100 % load' not in guide.pages[23].extract_text():
        raise ValueError('Engine table/conditions locator changed')
    cohorts = [
        ('coal','석탄','~1990',.462,.011),('coal','석탄','1991~2000',.253,.011),
        ('coal','석탄','2001~2010',.185,.010),('coal','석탄','2011~2018',.156,.006),
        ('lng_cc','LNG 복합','1991~2000',.263,.007),('lng_cc','LNG 복합','2001~2010',.267,.006),
        ('lng_cc','LNG 복합','2011~2018',.131,.005),
        ('lng_chp','LNG 열병합','~1990',.458,.037),('lng_chp','LNG 열병합','1991~2000',.230,.018),
        ('lng_chp','LNG 열병합','2001~2010',.432,.009),('lng_chp','LNG 열병합','2011~2018',.120,.006),
        ('oil','유류','~1990',.504,.004),('oil','유류','1991~2000',1.466,.012),
        ('oil','유류','2001~2010',.286,.003),('biomass','바이오매스','2011~2018',.548,.007),
        ('igcc','IGCC','2011~2018',.219,.000),
    ]
    factors = [dict(id=f'kei21_{fuel}_{i}',label=f'{label} 준공{period}',fuel=fuel,commissioned=period,
                    nox_kg_mwh=nox,pm25_kg_mwh=pm,source_id='kei_power_2021.pdf',
                    locator='PDF79쪽 / 인쇄49쪽 표3-10·각주40~41; 방법 PDF77~78쪽',
                    status='2018 자료 기반 연구 산정계수·일부 대용 포함',
                    chp_allocation_unresolved=fuel=='lng_chp')
               for i,(fuel,label,period,nox,pm) in enumerate(cohorts)]
    averages = [('bituminous','유연탄',.2403,.0101),('anthracite','무연탄',.5569,.0066),
                ('lng_cc','LNG 복합',.2426,.0063),('lng_chp','집단에너지 LNG',.3700,.0104),
                ('oil','유류 혼합',1.2140,.0086)]
    factors += [dict(id='kei22_'+fuel,label=label+' 단순평균',fuel=fuel,commissioned=None,
                     nox_kg_mwh=nox,pm25_kg_mwh=pm,source_id='kei_pm_2022.pdf',
                     locator='PDF58쪽 / 인쇄32쪽 표3-8·각주17~18',
                     status='2018 자료 기반 비가중 단순평균 연구계수',chp_allocation_unresolved=fuel=='lng_chp')
                for fuel,label,nox,pm in averages]
    power = dict(schema=1,activity_year=2018,unit='kg/MWh (원문 발전량 기준)',factors=factors,
                 national_grid_factor=None,marginal_grid_factor=None,
                 limitations=[
                     '발전원·준공시기 선택은 대용 시나리오이며 전국 전력의 가중평균·시간별 한계계수는 미확보.',
                     'PM2.5는 TMS 직접 측정값이 아니라 TSP와 발전원별 분율로 추정. 2022 본문 표기와 각주17의 불일치는 각주·2021 방법 설명에 따라 구분.',
                     '일부 발전소는 배출·발전량 누락에 다른 발전소 계수를 대용. 모든 계수를 동일 현장 실측으로 해석할 수 없음.',
                     '원문 발전량의 소내소비 포함 여부와 CHP 전력·열 배분은 미확정. 발전량→현장 공급비는 별도 가정이며 송배전손실률 실측으로 표시하지 않음.',
                     '발전량에 상수 계수를 곱하는 연구 모형은 배출량 선형 가정. 새 연료 부하곡선을 NOx 부하곡선으로 전용하지 않음.',
                     '반올림된 0.000은 물리적 무배출을 입증하지 않음. IGCC PM2.5 표값0은 반올림 표기 그대로 보존.',
                 ])
    engine = dict(schema=1,id='h1728_normal_900',label='H17/28 normal rating 900rpm',
                  source_id='hyundai_h1728_2022_mirror.pdf',locator='PDF23~24쪽 / 인쇄22~23쪽 표3.4·각주3',
                  status='제조사 기준성능 대용 (현장 부하별 계량 아님)',edition='2nd Edit. Dec. 2022',
                  rated_kw_per_cylinder=115,rpm=900,
                  points=[dict(load_fraction=x,sfoc_g_shaft_kwh=y) for x,y in
                          [(.25,236.4),(.5,204.4),(.75,190.5),(.9,188.3),(1.,188.),(1.1,191.2)]],
                  operating_domain=[.25,1.],nox_load_curve=None,pm25_load_curve=None,
                  conditions=['ISO3046-1:2002: 공기1bar·흡기25°C·LT냉각수25°C, IMO Tier II, SCR 비작동.',
                              'MDO 저위발열량42700kJ/kg. 엔진 구동 펌프 분리·청정 누유 제외. 현장 보조기 부하는 별도.',
                              '연비 +5% 허용 및 보증은100% 부하에만 명시. 부분부하의 ±5% 오차범위나 통계 신뢰구간으로 확대하지 않음.',
                              '표110% 값은 보존하되 연속 운전의 기본 허용범위는25~100%로 제한. 범위 밖 외삽 금지.',
                              '제조사 공식 사이트의 July2023 다운로드는 HTML 응답으로 미확보. 확보판은 외부 자료실의 제조사 작성 December2022 원문.',
                              '나라호 주기관798kW(2018 논문)·805kW(2024 논문) 차이와 정박용5번째 발전기 사양 미확인. 동일 장비·부하계측 매칭은 미완료.'])
    sheet = load_workbook(RAW/'capss_2023.xlsx',read_only=True,data_only=True)['2023년']
    seen=set(); duplicates=0; sectors=Counter(); nulls=Counter(); groups=defaultdict(list)
    for row in sheet.iter_rows(min_row=5,values_only=True):
        if not any(v is not None for v in row): continue
        key=tuple(row[:7]);duplicates+=key in seen;seen.add(key);sectors[row[2]]+=1
        for i,v in enumerate(row):
            if v is None:nulls[i+1]+=1
        if row[2]=='에너지산업 연소':groups[(row[3],row[4])].append(row)
    pollutants=[('NOx',8),('PM2.5',12)]
    detail=[]
    for (middle,small),rows in sorted(groups.items()):
        detail.append(dict(middle=middle,small=small,records=len(rows),
                           pollutants={p:dict(known_sum_kg_yr=math.fsum(r[i] for r in rows if r[i] is not None),
                                              blank_records=sum(r[i] is None for r in rows)) for p,i in pollutants}))
    inventory=dict(schema=1,source_id='capss_2023.xlsx',locator='2023년!A5:P46713',year=2023,
                   records=sum(sectors.values()),key_columns='시도·시군구·대분류·중분류·소분류·연료대분류·연료소분류',
                   duplicate_keys=duplicates,null_counts_by_column=dict(nulls),sector_counts=dict(sectors),
                   energy_industry=detail,
                   generation_mwh=None,usable_as_grid_factor=False,
                   limitations=['빈 배출량 셀은0으로 채우지 않고 알려진 값 합계와 빈칸 수를 함께 기록.',
                                '연료 소분류 공란은 비연소·미세분류 항목에서도 발생. 원문 공란 유지, 임의 전방 채우기 없음.',
                                '지역·배출원·연료별 추계 원장. 발전기 ID·동일경계 MWh가 없어 계수 분모로 직접 연결 불가.',
                                '에너지산업에는 정유시설·지역난방이 포함. 총량을 전국 발전량으로 나누면 경계가 달라짐.'])
    outputs={name:freeze(name,obj) for name,obj in [
        ('source_manifest.json',dict(sources=sources,unavailable=[
            dict(url='https://www.hyundai-engine.com/Download/TechnicalData?id=105',reason='PDF 대신 HTML 반환; 공식 July2023 판 확보하지 못함'),
            dict(item='동일연도 전국 가중·시간별 한계 전력 NOx·PM2.5 계수',reason='동일경계 발전량·CHP 열배분·소내소비 연결 미완료'),
            dict(item='나라호 정박발전기 ID·25% 미만 부하별 연료·NOx·PM2.5',reason='주기관 사양·제조사 성능표와 정박 운전기록을 직접 매칭할 자료 부족')
        ])),('power_factors.json',power),('engine_curve.json',engine),('inventory_context.json',inventory)]}
    freeze('audit.json',dict(schema=1,new_documents=len(sources),outputs=outputs,
                            review='KEI PDF79·58, 제조사 PDF23·24 표·각주를 렌더링하여 수치·단위·범위 대조',
                            raw_preserved=True,complete_site_cost_ledgers=0))
    print(json.dumps(dict(outputs=outputs,profiles=len(factors),capss_records=inventory['records']),ensure_ascii=False))


if __name__=='__main__':main()
