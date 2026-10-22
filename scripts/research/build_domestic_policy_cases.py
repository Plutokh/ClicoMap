"""Build source-backed Korean case ledgers; do not alter earlier frozen bundles."""
from hashlib import sha256
import csv
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from clicomap.planning.policy_workspace import parameter_rows
from clicomap.planning.domestic_cases import observed, heating_bins

BUNDLE=ROOT/'data/domestic_policy_cases/2026-10-23'
OLD=ROOT/'data/plant_replay/namjeju_bio_2014'


def save(name,value):
    (BUNDLE/name).write_text(json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf-8',newline='\n')


def parameters(model,known):
    out=[]
    for r in parameter_rows(model):
        r.pop('evidence');r.pop('source')
        r.update(status='미확보',source_id=None,note='공개자료에서 이 입력의 같은 대상·기간 값을 확인하지 못함')
        if r['parameter'] in known:
            value,status,source,note=known[r['parameter']]
            r.update(value=value,status=status,source_id=source,note=note)
        out.append(r)
    return out


def main():
    x=json.loads((BUNDLE/'extracted.json').read_text(encoding='utf-8'))
    receipts=json.loads((BUNDLE/'collection.json').read_text(encoding='utf-8'))
    sources=[dict(r,id=r['name'],role='primary_public_document') for r in receipts if r.get('sha256')]
    frozen=json.loads((OLD/'manifest.json').read_text(encoding='utf-8'))
    for name in ['annual_panel.csv','emissions_unit_month.csv','generation_year.csv','sources.json']:
        assert sha256((OLD/name).read_bytes()).hexdigest()==frozen[name],name
        sources.append(dict(id=name,name=name,path=(OLD/name).relative_to(ROOT).as_posix(),
            sha256=frozen[name],url='https://www.data.go.kr/data/15099713/fileData.do',role='reused_frozen_derived_evidence'))
    origin=json.loads((OLD/'sources.json').read_text(encoding='utf-8'))
    dart=next(r for r in origin if r['id']=='kospo_2016_q3')
    next(s for s in sources if s['id']=='generation_year.csv')['url']=dart['url']
    raw=ROOT/'clicomap/data/raw/plant_replay_2026-09-24/kospo_2016_q3.html'
    assert sha256(raw.read_bytes()).hexdigest()==dart['sha256']
    # Reviewed source rows: 2015 actual corporate purchase amounts (KRW million),
    # not a plant-specific operating budget. Only numeric facts are retained.
    assert all(t in raw.read_text(encoding='utf-8') for t in ['108,426','614.06','447.84'])
    sources.append(dict(id='kospo_2016_q3.html',name=raw.name,path=raw.relative_to(ROOT).as_posix(),
        sha256=dart['sha256'],url=dart['url'],role='reused_primary_corporate_disclosure'))
    panel=list(csv.DictReader((OLD/'annual_panel.csv').open(encoding='utf-8',newline='')))
    def mass(year): return {r['pollutant']:float(r['reported_emissions_kg']) for r in panel if int(r['year'])==year}
    cases=[]
    industry=dict(id='namjeju_thermal_2013_2015',name='산업·발전 — 남제주 기력 바이오중유 전환 전후',model='stack',
        pathway_ids=['industrial_operation','desulfurization','low_nox_scr','stack_particle_control','industrial_fuel_switch'],
        region='제주 서귀포시 남제주 기력 1·2호기 합계; 복합·내연 제외',period='2013년 대 2015년; 전환 혼재 2014년 제외',
        observations=dict(baseline=mass(2013),after=mass(2015),baseline_generation_mwh=1312000.,after_generation_mwh=1332000.),
        evidence=[dict(item='연도별 NOx·SOx·총먼지',status='공개 보고 총량',source_id='annual_panel.csv',locator='2013/2015 행; 월별 2호기×12개월 재집계'),
                  dict(item='동일 기력 발전소 실제 발전량',status='공개 공시',source_id='generation_year.csv',locator='2013 1312 GWh, 2015 1332 GWh; GWh×1000')],
        costs=[dict(item='2015 회사 전체 바이오중유 실제 매입액',value_krw=108426000000,kind='회사 매입 실적',
                    scope='한국남부발전 전체; 남제주 배분 미확인',price_year=2015,source_id='kospo_2016_q3.html',
                    locator='II. 사업의 내용 / 주요 원재료 매입현황 / 바이오중유 108,426 백만원',target_match=False),
               dict(item='2015 바이오중유 평균 실제 구입단가',value=614.06,unit='원/L',kind='회사 평균 구입단가',
                    scope='회사 평균; 발열량·혼합률·대상 연료량 미확보',price_year=2015,source_id='kospo_2016_q3.html',locator='주요 원재료 가격변동 추이',target_match=False),
               dict(item='2015 저유황 B.C유 평균 실제 구입단가',value=447.84,unit='원/L',kind='회사 평균 구입단가',
                    scope='황분 0.5%; 동등 열량·시설 비용 비교 아님',price_year=2015,source_id='kospo_2016_q3.html',locator='주요 원재료 가격변동 추이',target_match=False)],
        gaps=['호기별 농도·유량·표준상태·산소 기준·가동시간의 동시 시계열', '호기별 실제 연료 전환일·혼합률·부하·정비',
              '이 전환의 시설별 설치·개조비와 연료량·운영·정비 집행액'],
        caveats=['연도별 배출 변화와 집약도 변화는 회계적 비교이며 정책 인과효과가 아님.',
                 '총먼지는 PM2.5가 아님. NOx·SOx·총먼지를 합해 미세먼지로 표시하지 않음.',
                 '연간 총량을 이용해 Q나 C를 역산해 관측값으로 만들지 않음. 원 Q×C×t 분해 재현은 보류.'],
        scenario_parameters=parameters('stack',{}))
    cases.append(industry)
    heat=dict(id='gongju_house_2023_2024',name='난방 — 공주 단독주택 공기열 히트펌프 1년 실측',model='heat',
        pathway_ids=['clean_boiler','building_efficiency'],region='충남 공주 단독주택 1채; 9 kW 공기-물 히트펌프',
        period='2023-12~2024-11; 공간난방 SH와 급탕 DHW 구분',
        observations=dict(months=x['heat_months'],table7_heat_kwh=7738,reported_sh_cop=2.27,reported_dhw_cop=2.06),
        evidence=[dict(item='월별 열량·COP·소비전력',status='공개 실증 보고값',source_id='heat_house_article.pdf',locator='PDF 11~12쪽 표5; 저자 분 단위 원시자료 미공개'),
                  dict(item='가스 보일러 효율 92%',status='원연구의 가정',source_id='heat_house_article.pdf',locator='PDF 15쪽 표7; 현장 기존 보일러 실측 아님')],
        costs=[dict(item='한강홍수통제소 수열 시범사업 보고 사업비',value_krw=x['kwater_reported_project_cost_krw'],
                    kind='다른 사업의 공식 보고 사업비',scope='2021년 100RT 공공 수열 사업; 공주 9kW 주택과 설비·규모 상이, 전용 금지',
                    price_year=2021,source_id='heat_government_2021.pdf',locator='PDF 215쪽; 9억원, 100RT; 정산 내역 미공개',target_match=False),
               dict(item='장성군 2026 공기열 히트펌프 지원 기준 상한',value_krw=x['support_cap_krw'],kind='지원사업 기준 상한',
                    scope='1대 설치 최대 1400만원; 지급·견적·공주 실제 설치비 아님',price_year=2026,
                    source_id='heat_jangseong_support.html',locator='2026-1062호 공고; 70% 최대980만원, 자부담30%',target_match=False)],
        gaps=['공주 대상 주택의 실제 설치 계약·정산과 월별 전기 고지서·수선비',
              '같은 주택의 기존 연소보일러 연료·효율·NOx/PM2.5 계수', '전력 발전단의 동일 오염물질 국내 계수·손실 기준',
              '난방·급탕·대기전력 분리 원시 계량값과 표7 열량 불일치에 대한 저자 확인'],
        caveats=['표5 합계 열량 7119.65kWh와 표7 7738kWh가 다름. 자동으로 한 값을 정답으로 교체하지 않음.',
                 '논문의 1532kgCO2eq와 표5 3880kWh×0.4781의 재계산이 일치하지 않음; 논문 탄소결과를 이 모델 검증값으로 채택하지 않음.',
                 '원문 전력 CO2eq 계수는 소비단 손실 포함이며 발전단 계수에 다시 손실을 곱하지 않음. CO2eq를 PM/NOx로 바꾸지 않음.',
                 '표5 개별 월 COP는 반올림됨. 월별 Q/COP 합은 계량 전력을 대신하지 않으며 급탕·대기 소비를 누락할 수 있음.'])
    bins=heating_bins(heat)
    known={k:(v,'대용값','heat_house_article.pdf','표5 월별 SH를 월평균 외기 3℃ 이하/초과로 묶은 열량 가중 조화 COP; 새 시나리오 전용') for k,v in bins.items()}
    known.update(retained_heat=(1.,'가정',None,'동일 난방 서비스·열수요 유지'),
                 efficiency=(.92,'가정','heat_house_article.pdf','표7의 비교 보일러 효율 가정; 실측 아님'))
    heat['scenario_parameters']=parameters('heat',known);cases.append(heat)
    shore=dict(id='daecheon_amp_2020_report',name='항만 — 대천항 관공서·해경 부두 AMP 이용 보고',model='shore',
        pathway_ids=['shore_power'],region='충남 대천항 관공서 부두·해경 부두 각1개소',
        period='2020년 충남연구원 보고서의 연간 사용량; 본문 2019/표 2020.9 기준 혼재',
        observations=dict(berth_mwh=x['amp_berth_mwh'],report_co2_factor=.4653),
        evidence=[dict(item='부두별 연간 공급전력 232·653 MWh',status='공개 기관 보고값',source_id='amp_cni_2020.pdf',locator='PDF 41~42쪽 표2-13; 충남 해양수산국 내부자료 인용'),
                  dict(item='CO2eq 계수 0.4653t/MWh',status='보고서의 산정계수',source_id='amp_cni_2020.pdf',locator='PDF 64쪽; NOx·PM 계수 아님')],
        costs=[dict(item='부산항 AMP 20개소 투자 보고 총액',value_krw=x['bpa_reported_investment_krw'],
                    kind='다른 항만의 보고 투자액',scope='부산항 20개소 합계; 대천항 2개소 설치비 아님; 자동 나눔·전용 금지',
                    price_year=None,source_id='amp_bpa_investment.html',locator='BPA 게재 CEO 인터뷰; 210억원 투자; 집행기간·전압별 내역 미확인',target_match=False)],
        gaps=['대천항 해당2개소의 설치 계약·정산·전기 청구서·유지보수 집행액','해당 선박의 보조엔진 배출계수·부하·정박·접속·발전기 효율',
              '육상 송배전 효율과 국내 전력 NOx·PM2.5 발전단 계수','보고 사용량의 정확한 달력기간과 보고서의 항만명 정정 확인'],
        caveats=['표2-13과 앞 본문은 대천항, PDF64쪽은 같은232·653을 대산항이라 표기. 표·앞 본문의 대천항으로 잠정 연결하고 불일치를 보존.',
                 '보고서가 2020.08인데 표는2020.9 기준으로 기재되어 정확한 시간 정합성 미확인.',
                 '885MWh는 설비 용량이 아닌 보고 사용량. 보조엔진 기계 kWh와 같지 않음.',
                 '보고서 CO2eq 재계산은 전력 배출만이며 대체 엔진을 포함한 순감축·PM 효과가 아님.'],
        scenario_parameters=parameters('shore',{}))
    cases.append(shore)
    indoor=dict(id='daejeon_kindergarten_2023',name='실내 정화 — 대전 유치원 실제 교실 환기·청정 운전',model='indoor',
        pathway_ids=['indoor_filtration'],region='대전 유치원 실제 교실2; 기관명 익명인 원연구',period='2023-01~03 실측; 2023-01-03 교실2 운전 조건 선택',
        observations=x['kindergarten'],
        evidence=[dict(item='교실 면적57.42m²·환기254m³/h·챔버CADR324m³/h',status='공개 현장·챔버 측정 보고값',source_id='indoor_kindergarten.xml',locator='§2.1, §2.3, 표1(b)'),
                  dict(item='침기16m³/h·창 개방207m³/h·공간 혼합계수0.5',status='측정 기반 추정계수',source_id='indoor_kindergarten.xml',locator='§2.3, 그림3·5; CO2감쇠 측정일2022-11-07'),
                  dict(item='환기 필터 효율0.35',status='원연구 사용계수',source_id='indoor_kindergarten.xml',locator='§2.3; MERV11. 제품 등급을 모든 입자 크기의 고정 실측효율로 일반화 금지')],
        costs=[dict(item='울산시청 공기청정기 임차·관리 계약 총액',value_krw=x['indoor_contract']['total_krw'],kind='다른 사업의 실제 계약액',
                    scope='울산 본청 2026-01-05~12-31; 대수·CADR 미공개; 대전 유치원과 다른 대상·사업',price_year=2026,
                    source_id='indoor_ulsan_contract.html',locator='계약번호202600210240; 임차+관리 묶음',target_match=False),
               dict(item='동일 울산 계약 공개 누적 지급액',value_krw=x['indoor_contract']['paid_krw'],kind='실제 지급 내역',
                    scope='2026-01-29~09-22, 83700원×9회; 연간 완료 비용 아님',price_year=2026,
                    source_id='indoor_ulsan_contract.html',locator='지급합계753300원; 잔금251100원',target_match=False)],
        gaps=['해당 유치원의 실제 구매·임차·전기·필터교체·관리 집행액','천장 높이·같은 기간의 시작/외기PM2.5·침착·실내발생 원시 시계열',
              '추가 장치 설치 후 공간 혼합계수와 실제 CADR; 재부유·점유·변동 운전의 재현'],
        caveats=['침기량은 현장 CO2감쇠에서 추정했고 CADR는30m³챔버 측정. 같은 실의 독립 정책효과 검증과 구별.',
                 '원문 §2.1과 §2.3은 시험 때 교실별 청정기 대수 설명이 상이함. 표1(b)의 교실2 합계CADR324를 사용하고 대수로 다시 곱하지 않음.',
                 '논문의 환기 개선 시나리오 결과를 관측효과로 입력하지 않음. 아래 일정계수 시나리오는 해당 관측일 재현이 아님.',
                 'KICT토양필터 실증실과 수덕초 적용 사례도 수집했으나 실제 유치원 교실과 합치지 않음.',
                 '울산 임차 비용은 다른 사업이며 구매 설치비·유지보수 단독 가격과 같지 않음. 자동 비용 입력 금지.'])
    volume=57.42*2.6
    known={'volume':(volume,'가정','indoor_kindergarten.xml','면적57.42m²는 현장 보고; 높이2.6m는 미확보라 가정'),
           'base_cadr':(324*.5,'대용값','indoor_kindergarten.xml','표1(b) 챔버CADR324×공간혼합0.5; 시점·시험조건 전용'),
           'policy_cadr':(324.,'가정',None,'유효 청정유량을 162에서324로 늘리는 가정; 추가 장치의 혼합효과 미검증'),
           'base_air':((16+254)/volume,'가정','indoor_kindergarten.xml','현장 침기16+기계환기254를 가정 체적으로 나눔'),
           'policy_air':((16+254)/volume,'가정','indoor_kindergarten.xml','청정기만 증설하고 외기교환 유지 가정'),
           'penetration':((16+254*(1-.35))/(16+254),'가정','indoor_kindergarten.xml','침기통과율1 가정; 기계환기필터0.35를 반영한 혼합 통과율')}
    for k,v in dict(hours=8,initial=35,outside=35,source=0,deposition=.1).items():
        known[k]=(v,'가정',None,'설명용 가상 동일실8시간 비교; 점유·발생원 변화 제외; 현장 관측일 재현 아님')
    indoor['scenario_parameters']=parameters('indoor',known);cases.append(indoor)
    save('source_manifest.json',dict(schema=1,as_of='2026-10-23',sources=sources,unavailable=[r for r in receipts if not r.get('sha256')],
        reused_upstream_sources=origin,exclusions=x['rejected_extractions']))
    save('cases.json',dict(schema=1,as_of='2026-10-23',cases=cases))
    save('audit.json',dict(schema=1,outputs={n:sha256((BUNDLE/n).read_bytes()).hexdigest() for n in ['source_manifest.json','extracted.json','cases.json']},
        case_count=4,new_documents=sum(1 for r in receipts if r.get('sha256')),reused_sources=5,
        same_target_complete_cost_ledgers=0,automatic_npv=False,observed_policy_effect_validated=False,
        method='Source rows, dates, units, scopes, sums and frozen source hashes checked. Missing costs remain null; cross-project costs not allocated.'))
    for c in cases: print(c['id'],len(observed(c)['values']),'observed calculations;',sum(r['value'] is None for r in c['scenario_parameters']),'missing model inputs')


if __name__=='__main__': main()
