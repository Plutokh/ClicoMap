"""Package manually reviewed official cells without changing frozen evidence.

Raw PDFs are downloaded separately into --raw. Counts, funding and aggregation
are transcribed only from visually inspected tables; missing costs stay missing.
"""
import argparse
import hashlib
import json
from pathlib import Path


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def build(raw, output):
    raw, output = Path(raw), Path(output)
    output.mkdir(parents=True, exist_ok=True)
    sources = {
        'ddc_2025': dict(title='동두천시 민선8기 공약사항 보고회 자료',
            url='https://www.ddc.go.kr/site/mayor_new/download/file2026_2025_2.pdf',
            locator='PDF 82쪽 / 본문 81쪽: 2022~2024 추진실적과 2025 추진계획',
            raw_file='dongducheon-2025-q2.pdf'),
        'seo_2025': dict(title='인천 서구 방지시설 개선보조금 공약 이행 자료',
            url='https://www.seo.incheon.kr/open_content/headman/sub/result/202504/4-5.pdf',
            locator='PDF 1쪽: 지급 실적 / 3쪽: 재원별 연도별 집행액',
            raw_file='incheon-seo-2025.pdf')}
    for source in sources.values():
        source.update(retrieved_on='2026-10-15', raw_sha256=digest(raw/source['raw_file']))
    fields = {
        'ev_supported': ['전기자동차 보급 지원 실적', '대'],
        'hydrogen_supported': ['수소자동차 보급 지원 실적', '대'],
        'motorcycle_supported': ['전기이륜차 보급 지원 실적', '대'],
        'ev_budget_mkrw': ['전기차 편성 사업비', '백만원'],
        'hydrogen_budget_mkrw': ['수소차 편성 사업비', '백만원'],
        'motorcycle_budget_mkrw': ['이륜차 편성 사업비', '백만원'],
        'paid_sites': ['선금·준공금 지급 대상 사업장', '개소'],
        'national_paid_mkrw': ['국비 실제 집행', '백만원'],
        'city_paid_mkrw': ['인천시비 실제 집행', '백만원'],
        'district_paid_mkrw': ['서구 자체 구비 실제 집행', '백만원'],
        'private_financing_mkrw': ['민자·기타 실제 재원', '백만원'],
        'reported_total_mkrw': ['원문 전체 집행액(민자·기타 포함)', '백만원'],
        'cumulative_supported': ['2019~2023 누적 교체·IoT 지원', '개'],
        'cumulative_paid_mkrw': ['2019~2023 누적 지원액', '백만원']}
    records = []
    def add(case, year, field, value, source, status='actual', aggregation='annual', start=None):
        records.append(dict(case_id=case, year=year, field=field, value=value,
            source_id=source, status=status, aggregation=aggregation,
            period_start=start or f'{year}-01-01', period_end=f'{year}-12-31'))
    for year, values in [(2022,(143,1,15)), (2023,(190,6,6)), (2024,(122,4,8))]:
        for field, value in zip(['ev_supported','hydrogen_supported','motorcycle_supported'], values):
            add('dongducheon_ev', year, field, value, 'ddc_2025')
    for field, value in [('ev_budget_mkrw',3410), ('hydrogen_budget_mkrw',195), ('motorcycle_budget_mkrw',20.8)]:
        add('dongducheon_ev',2025,field,value,'ddc_2025','budget')
    for field, value in [('ev_supported',468),('hydrogen_supported',6),('motorcycle_supported',13)]:
        add('dongducheon_ev',2025,field,value,'ddc_2025','target')
    for year, values in [(2023,(2369.4,947.7,947.7,1004.6,5269.4)),
                         (2024,(818.9,327.5,327.5,234.4,1708.5))]:
        for field, value in zip(['national_paid_mkrw','city_paid_mkrw','district_paid_mkrw',
                                'private_financing_mkrw','reported_total_mkrw'],values):
            add('incheon_seo_industry',year,field,value,'seo_2025')
    add('incheon_seo_industry',2024,'paid_sites',131,'seo_2025')
    for field, value in [('cumulative_supported',366),('cumulative_paid_mkrw',28168)]:
        add('incheon_seo_industry',2023,field,value,'seo_2025',aggregation='multi_year_total',start='2019-01-01')
    cases = [
        dict(id='dongducheon_ev',name='동두천 전기차·수소차 보급 지원',region_prefixes=[],region_codes=['41250'],
             scope='경기 동두천시',policy_kind='ev_transition',period='2022~2024 보급 실적 · 2025 계획 별도',
             default_fields=['ev_supported'], limitations=[
                 '연간 보급 지원 실적이며 등록 잔량과 다릅니다. 실제 지급·차량 운행 개시 날짜는 미확보입니다.',
                 '2025년 사업비와 대수는 계획입니다. 실지출이나 대당 지급 단가로 사용하지 않습니다.',
                 '2024년 말 시점 자료의 104대와 이후 자료의 122대가 다릅니다. 후속 보고서의 완료 연도 실적을 사용하며 과거 스냅샷을 혼합하지 않습니다.']),
        dict(id='incheon_seo_industry',name='인천 서구 방지시설·IoT 지원',region_prefixes=[],region_codes=['28260'],
             scope='2018~2025 경계의 인천 서구',policy_kind='industrial_control',period='2023~2024 재원별 집행 · 2024 지급 대상',
             default_fields=['district_paid_mkrw'],limitations=[
                 '시설 교체와 IoT 지원을 포함합니다. 지급 대상 사업장 수는 신규 교체 시설 수나 제거효율과 다릅니다.',
                 '국비·시비·구비를 구분합니다. 공공 보조금은 사회적 자원 비용에 다시 더하지 않습니다.',
                 '2019~2023 누적 지원량은 연간 값으로 그리지 않습니다. 2022 하반기·2025 진행 실적도 완료 연간 비교에서 제외합니다.',
                 '원문 누계와 연도별 합계가 일치하지 않습니다. 2024 합계 1,708.5백만원과 구성 재원 합계 1,708.3백만원 차이 0.2백만원을 유지합니다.',
                 '2026 행정구역 개편 전 자료입니다. 과거 경계 코드 28260에만 연결하며 개편 후 구역으로 자동 배분하지 않습니다.'])]
    data = dict(version=1,reviewed_on='2026-10-15',sources=sources,fields=fields,cases=cases,records=records,
                policy_effect_validated=False,missing=['시설별 준공·가동일과 배출·생산량','지역별 실제 지급 대상 차량·운행량',
                    '동두천 실제 지출과 시비 분리','장비 총자원비·유지비·시간손실·생산손실','미시행 비교지역의 정책 집행 원장'])
    path=output/'reviewed.json'
    path.write_text(json.dumps(data,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf-8')
    receipt=dict(version=1,outputs={'reviewed.json':digest(path)},builder_sha256=digest(__file__),
                 note='Annual vs cumulative, actual vs budget, exact historical region codes. No causal or unit-cost substitution.')
    (output/'manifest.json').write_text(json.dumps(receipt,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(f'{len(records)} reviewed regional cells')


if __name__=='__main__':
    parser=argparse.ArgumentParser(__doc__)
    parser.add_argument('--raw',type=Path,required=True);parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();build(args.raw,args.output)
