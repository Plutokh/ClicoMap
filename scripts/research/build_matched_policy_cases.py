"""Freeze additional same-boundary records without changing the original cases.

Run offline after collect_matched_policy_cases.py. Primary files stay in raw/;
receipts and narrow numeric extracts are portable, reviewable product evidence.
"""
from hashlib import sha256
from html.parser import HTMLParser
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / 'clicomap/data/raw/matched_policy_cases_2026-10-23'
OUT = ROOT / 'data/matched_policy_cases/2026-10-23'


class Cells(HTMLParser):
    def __init__(self):
        super().__init__(); self.rows = []; self.row = []; self.cell = None

    def handle_starttag(self, tag, attrs):
        if tag == 'tr': self.row = []
        if tag in ('td', 'th'): self.cell = []

    def handle_data(self, data):
        if self.cell is not None: self.cell.append(data)

    def handle_endtag(self, tag):
        if tag in ('td', 'th') and self.cell is not None:
            self.row.append(' '.join(' '.join(self.cell).split())); self.cell = None
        if tag == 'tr' and self.row: self.rows.append(self.row)


def tables(name):
    source = (RAW / name).read_text(encoding='utf-8')
    result = []
    for html in re.findall(r'<table\b.*?</table>', source, re.S):
        parser = Cells(); parser.feed(html); result.append(parser.rows)
    return result


def item(key, label, value, unit, status, source, locator, scope):
    return dict(key=key, label=label, value=value, unit=unit, status=status,
                source_id=source, locator=locator, scope=scope)


def param(key, label, value, unit, status, source, note):
    return dict(key=key, label=label, value=value, unit=unit, status=status,
                source_id=source, note=note)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    sources = []
    for path in sorted(RAW.glob('*.source.json')):
        r = json.loads(path.read_text(encoding='utf-8'))
        assert sha256((RAW/r['name']).read_bytes()).hexdigest() == r['sha256']
        sources.append(dict(r, id=r['name'], path=(RAW/r['name']).relative_to(ROOT).as_posix()))
    daily_table = next(t for t in tables('gangneung_heat_2019.html')
                       if any('Daily heat pump power' in ' '.join(row) for row in t))
    daily = [dict(date='2017-'+r[0], power_kwh=float(r[1]), diesel_l=float(r[2]),
                  boiler_input_kcal=float(r[3]), electric_equivalent_kcal=float(r[4]))
             for r in daily_table if len(r) == 5 and re.fullmatch(r'\d{2}-\d{2}', r[0])]
    assert len(daily) == 43 and len({r['date'] for r in daily}) == 43
    nara_table = next(t for t in tables('nara_amp_2024.html')
                      if any('Average MGO' in ' '.join(row) for row in t))
    nara = [dict(year=int(r[0]), shore_kwh=float(r[1]), electricity_krw=float(r[2])*1000,
                 mgo_krw_l=float(r[3]))
            for r in nara_table if len(r) == 4 and re.fullmatch(r'20\d{2}', r[0])]
    assert len(nara) == 5 and nara[-1]['electricity_krw'] == 68406000
    ef_table = next(t for t in tables('agricultural_ef_2024.html')
                    if any('Stationary engine' in ' '.join(row) for row in t))
    assert any('5.460' in row and '0.072' in row for row in ef_table)
    assert any('2.400' in row and '0.100' in row for row in ef_table)
    # Exactly the published category, not measured boiler/greenhouse factors.
    factors = dict(diesel=dict(NOx=5.460, PM25=.072), kerosene=dict(NOx=2.400, PM25=.100))
    industry = [dict(year=y, NOx=n, SOx=s, total_dust=d, company_capex_krw=c*1e6,
                     government_capex_krw=g*1e6 if g is not None else None,
                     environmental_cost_krw=e*1e6, combined_facility_opex_krw=o*1e6)
                for y,n,s,d,c,g,e,o in [(2022,5134,1411,631,102.7,None,861.9,349.4),
                                       (2023,8194,1841,531,103.0,None,1225.7,549.5),
                                       (2024,7000,803,1420,520.4,983.9,1044.2,470.0)]]
    plant_scope = '화승알앤에이 별도 비재무 보고 경계; 집진설비 한 기·배출구 경계와 다름'
    cases = [dict(
        id='hsrna_2024', name='산업 — 화승알앤에이 배출·환경투자 실적', sector='산업', method='company_ledger',
        scope=plant_scope, period='2022~2024; 전후 비교는 2023→2024', records=industry,
        evidence=[item('emissions','NOx·SOx·먼지 연도별 총량',None,'kg/년','공개 실적','hsrna_2025.pdf','PDF 43쪽; 97쪽 총계 교차 확인',plant_scope)],
        costs=[item('company_capex','2024 회사 환경설비 투자',520400000,'KRW/2024','공개 실적','hsrna_2025.pdf','43·98쪽 / 520.4백만원',plant_scope),
               item('government_capex','2024 정부 환경설비 투자',983900000,'KRW/2024','공개 실적','hsrna_2025.pdf','43·98쪽 / 983.9백만원',plant_scope),
               item('facility_opex','2024 집진기·폐수처리장 합산 운영비',470000000,'KRW/2024','공개 실적','hsrna_2025.pdf','43·98쪽 / 470.0백만원',plant_scope),
               item('all_environment','2024 환경설비 운영비 및 환경비용',1044200000,'KRW/2024','공개 실적','hsrna_2025.pdf','43·98쪽 / 운영비470.0이 포함된 상위 합계',plant_scope)],
        parameters=[],
        gaps=['교체 집진기만의 준공·설치 정산액과 전력·소모품·정비 운영비',
              '같은 배출구의 교체 전후 동시 Q·C·가동시간·산소/수분/온도 기준',
              '생산량·원료·가동률 변화와 배출 산정 방법의 일관성'],
        limitations=['원문은 2024 습식 전기집진기 교체를 설명하지만 환경투자 합계를 그 집진기의 설치비로 특정하지 않는다.',
                    'NOx·SOx 감소와 먼지 증가를 모두 보존한다. 연도 차이는 교체의 인과효과가 아니다.',
                    '먼지는 PM2.5가 아니다. 보고서 비재무 별도 경계를 특정 단일 현장으로 축소하지 않는다.',
                    '정부투자·당사투자는 부담주체별로 표시한다. 정산 경계 미확인 상태에서 사업 총설치비로 합산하지 않는다.',
                    '상위 환경비용과 그 안의 집진기·폐수처리장 운영비를 더하지 않는다. 원 지급·계약 증빙은 미공개.'],
        connection='같은 회사 보고 범위에서 배출·비용을 함께 검토합니다. 특정 굴뚝의 유량×농도×시간 계산과 교체 집진기만의 비용효과비는 자료가 더 필요합니다.'),
    dict(
        id='gangneung_2017', name='난방 — 북강릉 온실 지열 히트펌프 일자료', sector='난방', method='metered_heat',
        scope='KIST 천연물연구소 북강릉 300평 실증팜; 경유1·2구역 / 히트펌프3·4구역',
        period='2017-10-20~12-01, 43일 공개 표', records=daily,
        evidence=[item('daily_energy','일별 적산 전력·경유 소비량 43행',None,'kWh·L/일','공개 실측 보고','gangneung_heat_2019.html','표3; 방법2.4 매일09시 기록','두 비교 구역군; 동일 유효열 미확인'),
                  item('reported_totals','본문 전력 합계',5852,'kW(원문)','공개 보고','gangneung_heat_2019.html','3.2.1; 표 합계와 별도 보존','실험기간'),
                  item('reported_fuel','본문 경유 합계',4782.9,'L','공개 보고','gangneung_heat_2019.html','3.2.1; 표 합계와 별도 보존','실험기간'),
                  item('reported_bill','본문 히트펌프 에너지 투입비',5505000,'KRW','연구 산정','gangneung_heat_2019.html','3.2.1; 계량전력×공식요금과 불일치','실험기간; 실제 고지서 아님')],
        costs=[item('installed_cost','30RT 설비 총비용 약2억원',200000000,'KRW/설비','현장 관련 개략비','gangneung_heat_2019.html','3.3; 약2억 필요','전체300평 설비; 설치 정산 실적 아님'),
               item('private_cost','연구의 농가 자부담 20%',40000000,'KRW/설비','연구 가정','gangneung_heat_2019.html','3.3·표4; 2억×20%','가상 부담; 실제 보조금 지급 아님'),
               item('table2_cost','표2 초기 투자비',20000000,'KRW/설비','연구 가정','gangneung_heat_2019.html','표2; 표4 4천만원과 충돌','본문 값으로 조용히 덮어쓰지 않음')],
        parameters=[param('diesel_price','경유 평균 단가',1309,'KRW/L','대용값','gangneung_heat_2019.html','3.2.1 기간 평균; 3.3의1313원과 구별. 구매 고지서 미공개'),
                    param('electricity_price','전력량 요금',39.2,'KRW/kWh','대용값','agri_tariff_2018.pdf','PDF6쪽 표5 / 2017 농사용을 저압; 현장 계약종별 미확인. 기본료·세금·기금 제외'),
                    param('fuel_nox','경유 고정연소 NOx 계수',5.46,'kg/kL','대용값','agricultural_ef_2024.html','표7 Stationary engine other fixed equipment; 현장 보일러 시험계수 아님'),
                    param('fuel_pm25','경유 고정연소 PM2.5 계수',.072,'kg/kL','대용값','agricultural_ef_2024.html','표7; 해당 기종·운전부하 일치 여부 미확인'),
                    param('grid_nox','전력 NOx 소비단 계수',None,'kg/kWh소비','미확보',None,'발전단 계수는 손실을 반영해 소비단으로 변환해야 함'),
                    param('grid_pm25','전력 PM2.5 소비단 계수',None,'kg/kWh소비','미확보',None,'CO2 계수로 대체 금지')],
        gaps=['같은 유효 공급열·난방면적/조건에 대한 원 계량값', '현장 전기·연료 고지서, 설치 준공·정산액과 유지관리비',
              '같은 오염물질의 국내 전력 소비단 계수와 현장 보일러 배출계수'],
        limitations=['표3의 kW는 일별 적산전력이며 ×860=kcal 관계를 확인해 계산에서는 kWh로 해석한다.',
                    '전력×860은 전기 투입의 열량환산이며 히트펌프 공급열·COP가 아니다. 경유×8300도 연료 투입열이다.',
                    '11/25~29의5행이 완전히 같다. 원시 계측자료가 없어 대체·중복 여부는 미확인이고 실측 독립성 검증은 불가하다.',
                    '일별 전력·경유의 표 합계는 본문과 일치한다. 본문 비용·표2/4 투자 불일치는 별도로 기록하며 연구 연간비·현재가치를 실지출·NPV로 채택하지 않는다.',
                    '반사실 비교는 구역군 간 동일 난방서비스를 가정할 때만 해석할 수 있다. 43일을365일로 외삽하지 않는다.'],
        connection='계량 연료량L·전력량kWh로 비교합니다. 두 구역군이 같은 난방서비스를 제공한다는 가정과 배출계수의 전용 조건을 먼저 확인해야 합니다.'),
    dict(
        id='nara_2019_2023', name='항만 — 나라호 육상전력 5년 이용·요금', sector='항만', method='metered_shore',
        scope='부경대 탐사선 나라호; 정박 중 전력', period='2019~2023 연간5행; 연료 반사실은 정격/저부하 분리', records=nara,
        evidence=[item('annual_power_bill','연도별 육상전력·전기요금·MGO가격',None,'kWh·KRW·KRW/L','공개 운영 실적','nara_amp_2024.pdf','PDF5쪽 표4','나라호 정박 전력·요금; 요금 원청구서 미공개'),
                  item('nox_factor','엔진 기술파일 NOx',8.14,'g/kWh축','공개 시험 보고','nara_amp_2024.html','표3; 본문8.1과 구별','Bunker A ISO8217 DMC 시험; 실제 MGO 정박저부하로 전용은 대용값'),
                  item('fuel_test','통상130kW 공급 시 연료소비',80,'L/h','공개 현장시험 보고','nara_amp_2024.html','2. 연구방법; 직접 측정 서술','130kW 전기 부하 한 점; 연간 일정 부하 아님'),
                  item('fuel_density','경유 밀도15℃',.8504,'kg/L','공개 보고','nara_amp_2024.html','표2·2. 연구방법','사용 경유의 성상'),
                  item('rated_sfoc','MCR 연료소비율',186,'g/kWh축','공개 정격 제원','nara_amp_2024.html','2. 연구방법; 720rpm MCR','표1 엔진900rpm과도 차이; 정박 실측 제원 아님')],
        costs=[item('shore_bill','2023 실제 사용 전기요금 보고',68406000,'KRW/2023','공개 운영 실적','nara_amp_2024.pdf','5쪽 표4 / 68406천원','나라호 육상전력; 전체 정비 운영비 아님'),
               item('capex','나라호·해당 부두 육상전원 설치비',None,'KRW','미확보',None,'원문은 초기비용의 수치 없음','다른 항만210억 등 배분 금지'),
               item('maintenance','육상전원·발전기 유지관리비 차이',None,'KRW/년','미확보',None,'원문 미공개','연료절감액이 전체 운영비절감액은 아님')],
        parameters=[param('generator_efficiency','발전기 축→전기 효율',.90,'비율','가정',None,'현장 효율 미확보; NOx축계수·정격SFOC에만 적용. 연료 실측L/h에 중복 적용 금지'),
                    param('nox_factor','NOx 기술파일 계수 전용',8.14,'g/kWh축','대용값','nara_amp_2024.html','표3; 기술파일 시험 연료·부하와 정박 조건 다름'),
                    param('berth_power','저부하 시험 전력',130,'kW전기','대용값','nara_amp_2024.html','본문 통상 부하 한 점을 전기간에 전용'),
                    param('fuel_rate','저부하 시험 연료량',80,'L/h','대용값','nara_amp_2024.html','본문 실험값; 연간 부하곡선 미확보'),
                    param('fuel_density','경유 밀도',.8504,'kg/L','대용값','nara_amp_2024.html','15℃ 성상; 원 소비량 산정과 온도 일치 가정'),
                    param('sfoc','정격 연료소비율',186,'g/kWh축','대용값','nara_amp_2024.html','MCR값을 정박 전력에 전용하는 별도 시나리오; 저부하 실측법과 섞지 않음'),
                    param('grid_nox','육상전력 NOx 소비단 계수',None,'kg/kWh소비','미확보',None,'전력 공급단 상류 배출 미확보')],
        gaps=['나라호·해당 부두의 설치 계약·준공 정산액', '같은 기간 유지보수·접속·인력비와 발전기 정비비',
              '실제 정박 부하곡선·부분부하별 연료 및 NOx/PM계수, 발전효율', '국내 육상전력의 NOx·PM2.5 소비단 배출계수'],
        limitations=['정격SFOC와130kW에서80L/h 시험은 서로 다른 조건이다. 두 반사실을 각각 제시하고 검증된 연간 절감액으로 합치지 않는다.',
                    '육상전력kWh를 기계출력kWh로 그대로 사용하지 않는다. NOx에는 축→전기 효율 가정이 필요하다.',
                    'NOx 기술파일은 Bunker A 시험이며 실제MGO와 부하가 다르다. 현장 연간 배출 실측이 아니다.',
                    '황함량0.04%와80L/h·밀도를 SO2 질량수지(황×2)에 대입하면54.4256g/h로 원문27.21g/h와 다르다. SOx 정량결과는 채택하지 않는다.',
                    '육상전력 전환 후에도 보일러 등 잔여 배출이 있을 수 있다. 항만 전체 배출 0을 의미하지 않는다.'],
        connection='계량 전력에서 정박 발전기 사용량을 추정합니다. 정격·저부하 연료 추정과 선박의 NOx 대체량을 구분하고, 전력 생산단 배출은 별도로 차감합니다.'),
    dict(
        id='yangpyeong_aerogel_2020', name='난방 대안 — 양평 농가 보온커튼 설치·난방비', sector='난방', method='bill_ledger',
        scope='경기 양평 단동온실1743m² 딸기 농가; 익산·태안과 혼합하지 않음', period='설치2020; 난방비 전후의 정확한 연도·기간 미공개',
        records=[dict(area_m2=1743, capex_krw=40000000, baseline_bill_krw=10000000, policy_bill_krw=6000000)],
        evidence=[item('farm','동일 농가 설치비·전후 난방비',None,'KRW','공식 현장사례 보고','rda_aerogel_2025.html','경기도 양평 우수사례','연구원문·구매영수증 미공개')],
        costs=[item('capex','보온커튼 설치비2020',40000000,'KRW/설치','공식 현장사례 보고','rda_aerogel_2025.html','경기도 양평 / 설치비(2020)','동일 농가 설치비; 지급·정산 증빙 미확보'),
               item('before','설치 전 난방비 보고',10000000,'KRW/보고기간','공식 현장사례 보고','rda_aerogel_2025.html','경기도 양평','보고기간 불명; 전체 O&M 아님'),
               item('after','설치 후 난방비 보고',6000000,'KRW/보고기간','공식 현장사례 보고','rda_aerogel_2025.html','경기도 양평','단가·연료량 미공개')],
        parameters=[param('baseline_l','설치 전 동일기간 연료량',None,'L','미확보',None,'원문 비용40% 감소로 연료량40% 감소를 단정하지 않음'),
                    param('policy_l','설치 후 동일기간 연료량',None,'L','미확보',None,'연료 종류·가격·기상·재배조건 비교 필요'),
                    param('fuel_nox','일치하는 연료·기기 NOx 계수',None,'kg/kL','미확보',None,'연료 종류 확인 전 경유/등유 계수를 자동 선택하지 않음'),
                    param('fuel_pm25','일치하는 연료·기기 PM2.5 계수',None,'kg/kL','미확보',None,'2020 다른 온실의 절감률을 양평 실적으로 전용 금지')],
        gaps=['전후 원시 연료량·유종·단가·난방일수·기상·실내 설정조건', '설치 정산·보조금 실제 지급과 보수·구동전력비', '난방비의 동일기간 여부·가격연도'],
        limitations=['같은 농가 설치비와 난방비의 보고 수준 연결은 확보했지만 원 회계증빙의 독립 검증은 아니다.',
                    '40%는 비용 차이이며 에너지·미세먼지 감축률이 아니다. 기간 미확보로 회수기간(년)·NPV는 미산출.',
                    '2020 에어로겔 논문은 별도 시험온실의 등유396.9→337.5L,81.8→65.6L를 제시한다. 양평의 측정치가 아니므로 비용과 자동 결합하지 않는다.'],
        connection='보온 개선에 따른 난방 수요 저감 사례입니다. 전후 연료량을 확보하면 연료량 차이×기종별 배출계수로 계산할 수 있습니다. 비용 감소40%를 미세먼지 감소40%로 입력하지 않습니다.')]
    for c in cases:
        c['actual_causal_effect_verified'] = False
        c['complete_installation_operating_ledger'] = False
        c['verified_paid_receipts_available'] = False
        for r in c['costs']:
            r['price_year'] = (2024 if c['id']=='hsrna_2024' else
                               2023 if c['id']=='nara_2019_2023' and r['key']=='shore_bill' else
                               2020 if c['id']=='yangpyeong_aerogel_2020' and r['key']=='capex' else None)
    def save(name, data):
        (OUT/name).write_text(json.dumps(data,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf-8',newline='\n')
    save('cases.json', dict(schema=1, cases=cases))
    save('factors.json', dict(source_id='agricultural_ef_2024.html',locator='Table7',unit='kg/kL',
         status='국내 인벤토리 연구의 분류별 계수; 현장 실측 아님',factors=factors))
    save('source_manifest.json', dict(schema=1, sources=sources,
        reuse=['기존4종 동결 묶음과 남제주 원자료는 변경 없이 앱에서 계속 제공'],
        excluded=[dict(source='gangneung_heat_2019.html',reason='본문550.5만원 전력비와 계량전력·공식요금 불일치; 표2/4 투자 및 pellet/oil 명칭 충돌; 실지출·NPV로 미채택'),
                  dict(source='daegu_heat_2020.pdf',reason='실제 호텔이나 비교운전은 시뮬레이션, 설치비310백만원은 저자 추정; 실지출로 미채택'),
                  dict(source='heat_keei_2024.pdf',reason='국내 가구 경제성 정책 모의; 현장 설치비·지출 증빙 아님'),
                  dict(source='aerogel_2020.html',reason='양평과 별도 시험온실; 등유 실측 절감량을 양평 실적에 결합 금지'),
                  dict(source='esco_cases.html',reason='목록은 확보했으나 사례집 첨부는 로그인 필요; 원문 확보로 처리하지 않음')],
        unavailable=[dict(url='https://www.kncpc.or.kr/v2024/info/echo_case_view1.asp?id=284&page=3',reason='기본TLS 인증서 검증 실패; 인증 검증을 끄지 않음; 검색 발췌의4%는 예상치라 실적 미채택'),
                     dict(url='https://www.kncpc.or.kr/v2024/info/echo_case_view1.asp?id=236&page=8',reason='기본TLS 인증서 검증 실패; 원문 미확보'),
                     dict(url='https://www.lscns.co.kr/upload/download/LS_2019_reports_korean.pdf',reason='연결시간 초과; 원문 미확보')]))
    outputs={name:sha256((OUT/name).read_bytes()).hexdigest() for name in ('cases.json','factors.json','source_manifest.json')}
    save('audit.json',dict(schema=1,outputs=outputs,new_documents=len(sources),
        annual_industry_rows=3,heat_daily_rows=len(daily),shore_annual_rows=len(nara),
        same_target_complete_cost_ledgers=0,paid_receipts=0,
        meaning='동일 경계·같은 기간·원단위 조건 확인; 완전 비용원장0을 0원 비용으로 해석하지 않음'))
    print(json.dumps(dict(documents=len(sources),daily_rows=len(daily),shore_rows=len(nara),
        heat_power=sum(r['power_kwh'] for r in daily),diesel=sum(r['diesel_l'] for r in daily)),ensure_ascii=False))


if __name__ == '__main__': main()
