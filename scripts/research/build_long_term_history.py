"""Build reviewed long-term implementation rows; never invent missing outcomes."""
import argparse
import hashlib
import json
from pathlib import Path


def main():
    parser=argparse.ArgumentParser(__doc__);parser.add_argument('--raw',type=Path,required=True);parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();args.output.mkdir(parents=True,exist_ok=True)
    def source(name,title,url,locator):
        raw=args.raw/name
        return dict(title=title,url=url,locator=locator,retrieved_on='2026-10-15',raw_sha256=hashlib.sha256(raw.read_bytes()).hexdigest())
    sources={
      'seoul_vehicles':source('seoul-vehicles.html','서울시 자동차 등록현황 2021~2025','https://news.seoul.go.kr/traffic/archives/516115','표 2: 전기·경유·전체 등록차량; 연말 등록 잔량'),
      'seoul_accounts':source('seoul2023.pdf','2023회계연도 기후환경본부 결산 검토보고서','https://ms.smc.seoul.kr/record/appendixDownload.do?download=Y&key=a6df7cf843da9624ed88853d1156858767f3a0d81583ecc6f8afb8b52dae088561b399cdc478d909','PDF 27쪽: 본예산·전년이월 실적, 29쪽: 서울시 충전시설 실적과 지출'),
      'national_facilities':source('national2023.pdf','환경부 2023년 성과관리 시행계획','https://www.evaluation.go.kr/upload2/atch/eval/20240102155054552.pdf','PDF 115쪽/본문 111쪽: 2020~2022 실적과 2023 목표를 구분')}
    records=[]
    def add(case,year,field,value,source_id,status='actual'):
        records.append(dict(case_id=case,year=year,field=field,value=value,source_id=source_id,status=status))
    for year,ev,diesel,total in zip(range(2021,2026),[40564,59327,72937,83868,101331],
        [1084741,1057305,1008457,949200,887929],[3176743,3193351,3191162,3176933,3158598]):
        for field,value in [('ev_stock',ev),('diesel_stock',diesel),('vehicle_stock',total)]:add('seoul_ev',year,field,value,'seoul_vehicles')
    # Keep motorcycles and carry-over cohorts visible instead of silently mixing denominators.
    for field,value in [('supported_current',13541),('supported_carried',1096),('motorcycles_current',1953),
        ('motorcycles_carried',161),('subsidies_current_mkrw',126839),('subsidies_carried_mkrw',32774),
        ('administration_mkrw',214),('city_chargers',2511),('other_chargers',16245),('charger_outlay_mkrw',14342)]:
        add('seoul_ev',2023,field,value,'seoul_accounts')
    for year,count in [(2020,3994),(2021,3755),(2022,2263)]:add('national_industry',year,'supported_facilities',count,'national_facilities')
    add('national_industry',2023,'supported_facilities',1900,'national_facilities','target')
    add('national_industry',2023,'budget_mkrw',106000,'national_facilities','budget')
    fields={
      'ev_stock':['전기차 등록 잔량','대'],'diesel_stock':['경유차 등록 잔량','대'],'vehicle_stock':['전체 등록차량','대'],
      'supported_current':['당해예산 지원 실적(이륜차 포함)','대'],'supported_carried':['전년 이월예산 지원 실적(이륜차 포함)','대'],
      'motorcycles_current':['당해예산 실적 중 이륜차','대'],'motorcycles_carried':['이월예산 실적 중 이륜차','대'],
      'subsidies_current_mkrw':['당해예산 보급 집행액(국비 포함)','백만원'],'subsidies_carried_mkrw':['이월예산 보급 집행액(국비 포함)','백만원'],
      'administration_mkrw':['사무관리·인건비 집행액','백만원'],'city_chargers':['서울시 지원 충전기 실적','기'],
      'other_chargers':['타 기관 충전기 실적','기'],'charger_outlay_mkrw':['충전시설 실제 집행액(서울시 회계)','백만원'],
      'supported_facilities':['방지시설 설치 지원 사업장','개소'],'budget_mkrw':['지원사업 편성예산','백만원']}
    cases=[dict(id='seoul_ev',name='서울 전기차 전환·충전시설 지원',region_prefixes=['11'],scope='서울특별시 전체',policy_kind='ev_transition',
        period='2021~2025 등록 실적 · 2023 결산',default_fields=['ev_stock','diesel_stock'],
        limitations=['등록 잔량은 보조금 지급 대수와 다릅니다. 차량의 이전·말소·민간 구매도 반영됩니다.',
        '결산 지원 실적은 이륜차와 전년 이월분을 구분합니다. 집행액에는 국비가 포함되며 서울시 자체 부담금으로 해석하지 않습니다.',
        '도시 전체 정책 묶음과 경기·기상·역외 유입이 함께 변합니다. 전기차 한 대의 PM2.5 개선 효과를 산정한 자료는 아닙니다.']),
      dict(id='national_industry',name='전국 소규모 사업장 방지시설 설치 지원',region_prefixes=[],scope='전국 지원사업',policy_kind='industrial_control',
        period='2020~2022 실제 지원 · 2023 계획 별도',default_fields=['supported_facilities'],
        limitations=['전국 지원 사업장 수입니다. 선택한 시군구의 설치 실적·배출 저감량으로 바꾸어 쓰지 않습니다.',
        '2023년 1,900개소와 1,060억원은 목표·편성예산입니다. 실제 설치·집행 비용과 구분합니다.',
        '생산량·시설 가동률·처리 전후 배출량이 없어 제거효율과 정책 인과효과는 확인하지 못했습니다.'])]
    bundle=dict(version=1,reviewed_on='2026-10-15',sources=sources,fields=fields,cases=cases,records=records,
        policy_effect_validated=False,missing=['지자체 자체 부담금의 연도별 분리','사회적 자원 비용·기회비용','시설별 생산량·가동률 및 처리 전후 배출량'])
    path=args.output/'reviewed.json';path.write_text(json.dumps(bundle,ensure_ascii=False,indent=2),encoding='utf-8')
    receipt=dict(version=1,outputs={'reviewed.json':hashlib.sha256(path.read_bytes()).hexdigest()},
        builder_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),note='Reviewed table cells; no daily interpolation, no causal coefficient, no automatic model/cost substitution.')
    (args.output/'manifest.json').write_text(json.dumps(receipt,ensure_ascii=False,indent=2),encoding='utf-8')
    print(len(records),'reviewed cells')


if __name__=='__main__':main()
