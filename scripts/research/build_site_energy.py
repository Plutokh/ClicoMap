"""Freeze reviewed domestic cost/energy evidence without changing raw sources.

Run with the bundled Python (pypdf). Numeric cells were checked against page
images. Original text, anonymous identities, reporting boundaries and conflicts
are retained; no investment amount is promoted to a verified payment.
"""
from hashlib import sha256
import json
from pathlib import Path

from pypdf import PdfReader

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / 'clicomap/data/raw/site_cost_followup_2026-10-23'
OUT = ROOT / 'data/site_energy/2026-10-23'


def freeze(name, value):
    payload = (json.dumps(value, ensure_ascii=False, sort_keys=True,
                          indent=2, allow_nan=False) + '\n').encode('utf-8')
    target = OUT / name
    if target.exists():
        if target.read_bytes() != payload:
            raise ValueError('Frozen output differs: ' + name)
    else:
        target.write_bytes(payload)
    return sha256(payload).hexdigest()


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    titles = {
        'bizinfo_esco_2022_page.html': '기업마당 공개 ESCO 사업안내서 배포',
        'kea_esco_2022_guide.pdf': '한국에너지공단 ESCO 사업안내서 (2022.5)',
        'esco_contract_outline.html': 'ESCO협회 계약 방식 설명',
        'kncpc_ir_drying_289.html': '국가청정생산지원센터 부산 세진이앤드티 건조 전기화',
        'kncpc_heat_recovery_185.html': '국가청정생산지원센터 광주 씨피코리아 열회수',
        'hd_infracore_2023_report.pdf': 'HD현대인프라코어 2023 통합보고서',
        'keei_geothermal_2022_page.html': '에너지경제연구원 기본연구22-12 배포 페이지',
        'keei_geothermal_2022.pdf': '지열냉난방 시스템 보급을 통한 환경편익 개선효과 분석',
    }
    sources = []
    for name, title in titles.items():
        receipt = json.loads((RAW / (name + '.source.json')).read_text(encoding='utf-8'))
        if sha256((RAW / name).read_bytes()).hexdigest() != receipt['sha256']:
            raise ValueError('Raw source hash differs: ' + name)
        sources.append(dict(receipt, id=name, title=title,
                            path=(RAW/name).relative_to(ROOT).as_posix()))
    reader = PdfReader(RAW / 'keei_geothermal_2022.pdf')
    page = reader.pages[55].extract_text()
    if not all(x in page for x in ['1,292,092', '408,620', '304,296', '리셋']):
        raise ValueError('Measurement table anchor changed')
    heat = [117478,161168,189737,45990,34295,60449,150555,168079,76761,55805,83320,148455]
    electric = [36523,56911,63890,21172,8947,19390,49277,56911,24505,15801,22541,32752]
    hp = [34493,33712,26971,7410,7138,17742,45384,51393,19759,11800,20171,28323]
    cop = [3.22,2.83,2.97,2.17,3.83,3.12,3.06,2.95,3.13,3.53,3.70,4.53]
    hp_cop = [3.41,4.78,7.03,6.21,4.80,3.41,3.32,3.27,3.88,4.73,4.13,5.24]
    measured = [dict(month=i+1, mode='cooling' if 5 <= i+1 <= 9 else 'heating',
                     produced_thermal_kwh=h, system_electric_kwh=e, heat_pump_electric_kwh=p,
                     reported_system_cop=c, reported_heat_pump_cop=pc,
                     evidence='보고서가 게재한 실측 집계',
                     source_id='keei_geothermal_2022.pdf', locator=f'PDF56쪽/인쇄39쪽 표4-5 {i+1}월')
                for i,(h,e,p,c,pc) in enumerate(zip(heat,electric,hp,cop,hp_cop))]
    # Costs are thousand KRW in the original; store KRW explicitly once.
    geo_items = [
        ('히트펌프',300000,10),('심정펌프',31500,10),('기타 지열장비',210000,30),
        ('지열 우물공',720000,100),('트렌치 배관',31500,100),('지열 자동제어',50000,50),
        ('축열조 내부공사',200000,50),('축열장비',50000,30),('실내 기계실 장비',50000,30),
        ('바닥코일·FCU 배관',415500,10),('실내 자동제어',120000,50)]
    base_items = [('가스보일러',243608,10),('바닥난방',340500,50),
                  ('실내배관',136200,10),('에어컨',681000,10),('에어컨 자동제어',120000,50)]
    def items(rows, table):
        return [dict(item=n, installation_krw=v*1000, lifetime_years=y,
                     source_id='keei_geothermal_2022.pdf', locator=table) for n,v,y in rows]
    loads = [104.1,65.8,37.2,15.8,4.2,37.4,109.,107.,20.2,24.5,26.3,65.]
    household_e = [26958,17037,9640,4092,1378,12316,35935,35259,6646,6334,6825,16845]
    night = [16954,13096,9640,4092,1378,8830,17891,18318,5295,6334,6825,13318]
    day = [10004,3941,None,None,None,3486,18044,16941,1352,None,None,3527]
    baseline_e = [None,None,None,None,1394,12455,36342,35659,6722,None,None,None]
    baseline_gas = [405847,256486,145132,61609,None,None,None,None,None,95349,102748,253601]
    geo_bills = [2627,1592,619,369,246,1232,3333,3214,736,470,609,1529]
    base_bills = [6319,3994,2260,959,554,2182,5698,5598,1338,1485,1600,3949]
    household = [dict(month=i+1, estimated_load_mwh=loads[i], modeled_geo_electric_kwh=household_e[i],
                      modeled_night_kwh=night[i], modeled_day_kwh=day[i],
                      modeled_baseline_electric_kwh=baseline_e[i], modeled_baseline_gas_mj=baseline_gas[i],
                      modeled_geo_energy_cost_krw=geo_bills[i]*1000,
                      modeled_baseline_energy_cost_krw=base_bills[i]*1000,
                      evidence='연구자 추정·대안 계산 (가구 냉난방, 급탕·상가·공용 제외)',
                      source_id='keei_geothermal_2022.pdf', locator='표4-6/4-10/4-11/4-12') for i in range(12)]
    geothermal = dict(
        id='gamjeon_geothermal_2021', label='부산 감전동 277세대 지열 냉난방',
        source_id='keei_geothermal_2022.pdf', operation_year=2021, installed_year=2018,
        cost_information_obtained='2022-04-02', measurement_information_obtained='2022-04-05',
        measurement_scope='설비 전체 생산열량·시스템/히트펌프 소비전력; 가구별 청구·유효 전달열량 아님',
        measurements=measured, reported_measurement_totals=dict(produced_thermal_kwh=1292092,
            system_electric_kwh=408620,heat_pump_electric_kwh=304296),
        reset_intervals='계량기 오류로 리셋된 데이터 제외. 제외한 시각·길이·원시10분 자료 미확보',
        project_capex_components=items(geo_items,'PDF51쪽/인쇄34쪽 표4-1'),
        baseline_capex_components=items(base_items,'PDF54쪽/인쇄37쪽 표4-3'),
        reported_project_capex_krw=2178500000, reported_baseline_capex_krw=1521308000,
        project_capex_status='동일 설비 시공비에 대한 운영업체 제공·연구보고 (지급·세금계산서 독립 검증 아님)',
        baseline_capex_status='동일 아파트에 가스보일러+에어컨을 설치한다는 가상 신축 대안',
        household_months=household,
        household_reported_totals=dict(load_mwh=616.4,geo_electric_kwh=179265,
            baseline_electric_kwh=92572,baseline_gas_mj=1320772,
            geo_energy_cost_krw=16575000,baseline_energy_cost_krw=35936000),
        annual_om_assumption=dict(project_krw=23300000,baseline_krw=21400000,
            common_general_krw=6000000,common_labor_krw=15000000,common_inspection_krw=400000,
            geo_heat_exchanger_annualized_krw=100000,geo_groundwater_annualized_krw=1800000,
            status='선행연구2019 준용·운영업체 자문에 따른 가정, 실제 지출 아님',locator='PDF54-55쪽 표4-4'),
        historical_price_basis='에너지2022-04-01 요금 적용 추정. 투자 원가격연도·VAT 미확인; 최신견적 아님',
        source_projection_assumptions=dict(years=30,discount_rate=.045,annual_escalation_rate=.0157),
        verified_installation_payment_available=False, actual_annual_om_krw=None,
        actual_energy_bill_krw=None, onsite_nox_factor=None,onsite_pm25_factor=None,
        limitations=[
            '전체 실측408620kWh와 가구부하 추정179265kWh는 다른 경계이며 교차 조합하지 않음.',
            '실측 합계의 COP는 열합계/전력합계. 월별 COP 산술평균과 구분하며 히트펌프 단독 COP로 시스템 전체 전력을 대신하지 않음.',
            '계량 리셋 제외 기간·불확실성·공용/상가 부문 분리 원시자료 미확보. 완전한 연간 실측으로 단정하지 않음.',
            '실측 생산열량은 세대 유효 전달열량이나 난방·급탕 전체가 아님. 급탕 제외.',
            '표4-6 월별 부하 합계616.5MWh와 원문합계616.4MWh, 표4-10 9월 세부합6647과 총6646kWh, 표4-11 월합16576천원과 연합16575천원을 각각 보존. 반올림 가능성은 있으나 원인 미확인.',
            '표4-1 실내 기계실 장비 수명30년과 PDF73쪽 본문의10년 설비교체 설명이 다름. 10년 대안은 별도 가정으로 비교.',
            '가구부하 추정에 전체 설비비를 배정하는 보고서 경계를 따른다는 비용 배분 가정. 공용/상가/소유자별 배분 미확인.',
            '전통대안은 신축 가상 설치. 이미 설치된 보일러 교체 사업에 그 초기비용을 회피비용으로 자동 적용하지 않음.',
            '에너지비용은 요금 산정치, 유지관리비는 선행연구 준용치. 실제 청구·정산 원장이 아님.',
            '냉방 서비스·가동일·기후·요금·노후화가 다른 타 지역에 자동 전용하지 않음.',
            'NOx·PM2.5 현장계수·송배전·대기반응·건강편익 미확보. CO2eq를 미세먼지로 치환하지 않음.',
        ])
    esco_cases = [
        dict(id='esco_city_led',label='△△시청 LED',page=143,contract='성과확정',investment_krw=810000000,
             before_toe_year=270.4,after_toe_year=53.3,reported_saved_toe_year=217.1,
             reported_saved_energy_krw_year=110000000,reported_payback_years=7.4,
             scope='가로·보행·보안등1262개. ESCO 조달은 전체 사업비0을 뜻하지 않음'),
        dict(id='esco_army_led',label='육군▽▽▽▽부대 LED',page=143,contract='사업자파이낸싱성과보증',investment_krw=672000000,
             before_toe_year=439.7,after_toe_year=91.5,reported_saved_toe_year=348.2,
             reported_saved_energy_krw_year=165000000,reported_payback_years=4.1,scope='경계등1746개'),
        dict(id='esco_cement_package',label='□□양회 폐열·공정개선 묶음',page=144,contract='사용자파이낸싱성과보증',investment_krw=6500000000,
             before_toe_year=36391,after_toe_year=31517,reported_saved_toe_year=4874,
             reported_saved_energy_krw_year=2516000000,reported_payback_years=2.6,
             scope='14.2t/h 폐열보일러1대+압축기8대+원료수송 변경. 보일러 단독 비용/성과로 배분 금지'),
        dict(id='esco_food_compressor',label='OO식품 압축기·통합제어',page=145,contract='사용자파이낸싱성과보증',investment_krw=650000000,
             before_toe_year=663.78,after_toe_year=267.03,reported_saved_toe_year=397.75,
             reported_saved_energy_krw_year=227000000,reported_payback_years=2.9,scope='일반압축기11대→인버터4대·통합제어'),
    ]
    for r in esco_cases:
        r.update(source_id='kea_esco_2022_guide.pdf',locator=f'PDF{r["page"]}쪽/인쇄{r["page"]-6}쪽',
            status='공공기관 대표사업 보고값; 계약 유형만으로 실측·정산 입증 불가',
            anonymous=True,measurement_year=None,carrier_conversion_to_kwh=None,
            verified_payment_available=False,actual_om_krw_year=None)
    industry = [
        dict(id='sejin_ir_drying',label='부산 세진이앤드티 원적외선 건조',source_id='kncpc_ir_drying_289.html',
             locator='개선효과/에너지·경제적 효과 표',investment_krw=291000000,
             lng_nm3_year=74378,electric_before_kwh_year=60000,electric_after_kwh_year=192000,
             lng_price_krw_nm3=1069,electric_price_krw_kwh=164.7,
             reported_energy_saving_krw_year=57769000,reported_material_saving_krw_year=123814000,
             reported_combined_saving_krw_year=181583000,reported_payback_years=1.6,
             toe_terms=[75.8,13.7,-43.97],reported_saved_toe_year=45.56,
             status='도입 우수사례의 연간 활동·가격 보고값. 사업연도·원계량·지급원장·전체O&M 미공개',
             actual_om_krw_year=None,verified_payment_available=False,
             scope='건조설비 전기화. 원부자재 절감 편익은 에너지 편익과 분리. LNG 감소와 전력 증가를 모두 보존'),
        dict(id='cp_heat_recovery',label='광주 씨피코리아 냉각수 열회수',source_id='kncpc_heat_recovery_185.html',
             locator='개선효과/에너지·경제적 효과 표',investment_krw=20900000,
             lng_baseline_nm3_year=3534740,saving_fraction=.02,reported_saved_nm3_year=70694,
             lng_price_krw_nm3=860,raw_conflicting_price_unit='860.00원/kWh',
             reported_energy_saving_krw_year=60797528,reported_payback_years=.3,
             status='열회수 도입 보고·2% 절감률 계산. 전후 연료 계량 차이 미공개',
             actual_om_krw_year=None,verified_payment_available=False,
             scope='냉각수 약60℃·급수40→50℃. 2% 고정비율의 계산이며 측정 기반 온도·부하 성능함수가 아님'),
    ]
    hd = [dict(id='hd23_'+str(i),label=n,count=c,saved_electric_tj=t,reported_investment_krw=v*1000000,
               source_id='hd_infracore_2023_report.pdf',locator='PDF28쪽 2023년 에너지 절감활동 및 실적',
               status='회사 사업군별 실적 보고, 개별 현장·설비 단독 성과 아님',
               actual_om_krw_year=None,verified_payment_available=False)
          for i,(n,c,t,v) in enumerate([('설비교체·보완',4,3.3,70),('운전관리 합리화',3,3.,36),
                                       ('조명 개선',7,2.3,47),('조업·공정개선',3,.2,4)])]
    review = dict(esco=esco_cases,industry=industry,company_packages=hd,
        constraints=['익명 사업체의 실명을 추정하지 않음. 다른 현장·연도 비용을 합치지 않음.',
            'ESCO TOE의 전력 환산 기준·에너지원 구성 미확보. 0.086/0.229 등을 임의 선택하지 않음.',
            '기업 실적·공공기관 도입 보고는 쓸 수 있는 근거이나 실측 인과효과·지급 검증과 구분.',
            '비용 절감은 전체 O&M 절대액과 다름. 근거 없는 연간 NPV·원/kg·사회적 BCR 계산 금지.'])
    manifest = dict(sources=sources,unavailable=[
        dict(item='KEA2015 삼천리ES 열회수 첨부',url='https://tips.energy.or.kr/knowledge/FileDown.do?key=1744',
             reason='정상 공개 다운로드가 로그인으로 이동. 첨부 원문 미확보; 공개 요약 설계 사양만 확보'),
        dict(item='ESCO협회 투자사례 상세',url='https://www.esco.or.kr/information/investmentcase?bc_seq=3',
             reason='공개 목록에서 로그인 필요. 상세 원문 미확보; 정부가 공개 배포한2022안내서로 대체'),
        dict(item='나라호 설치·전용 유지비',reason='기존 공개 논문은 계량전력·전력비만 재사용 가능. 다른 항만 예산으로 배분하지 않음'),
        dict(item='동일 현장 전체 실제 O&M·지급원장',reason='이번 추가 원문에도 완전 정산 원장은 없음. 보고·준용·가정 구분 유지'),
    ])
    outputs = {name:freeze(name,value) for name,value in [
        ('source_manifest.json',manifest),('geothermal.json',geothermal),('investment_review.json',review)]}
    freeze('audit.json',dict(schema=1,outputs=outputs,originals_changed=False,
        visual_review=['KEA2022 PDF143-145','KEEI2022 PDF51/54-57/61-63','HD2023 PDF28'],
        original_pdf_pages=dict(keei=139,kea=147),verified_complete_site_cost_ledgers=0))
    print(json.dumps(dict(outputs=outputs,measured_months=len(measured),esco_cases=len(esco_cases),
                         industry_cases=len(industry),company_packages=len(hd)),ensure_ascii=False))


if __name__ == '__main__':
    main()
