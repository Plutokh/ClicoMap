"""Domestic evidence for a screening comparison of baghouses and road cleaning."""

from .industrial_installation_reference import benchmark


STACK_STUDY = 'https://jekosae.or.kr/_PR/view/index.php?aidx=11429&bidx=860'
ROAD_PURCHASE = 'https://www.nyj.go.kr/www/newselectContractWebView.do?ctrtAcctBookMngNo=202100310373&key=2450&menuIdx=5352&pageIndex=1159&pageUnit=10&searchCnd=all'
ROAD_FILTERS = 'https://www.ddm.go.kr/www/ehojoCntrctSttusWebView.do?ctrt_acct_book_mng_no=202300312024&ehojoCntrctSttusSe=%EB%AC%BC%ED%92%88&key=180&pageIndex=508&pageUnit=10&searchCnd=all'
ROAD_RENTAL = 'https://www.junggu.seoul.kr/content.do?cmsid=15509&companyNm=&contractName=&govNm=&page=475'
ROAD_INVENTORY = 'https://www.kist.re.kr/cleanair/insightList.do?articleNo=14031&attachNo=14386&mode=download'
ROAD_DUST_TONNES, ROAD_PM10_FRACTION = 5.42, 0.19


def build(month_count, region, source):
    case = source['industrial_case']
    facility = next(row for row in case['facilities'] if row['name'] == '여과집진')
    installation = facility['mean_installation_krw']
    lifetime = facility['lifetime_years']
    hours = case['assumed_days_per_year'] * case['assumed_hours_per_day']
    tsp = benchmark(case, facility, installation, hours, 1)['tonnes']['TSP'] * 1000
    repair, maintenance = source['repair'], source['maintenance_krw']
    monthly_maintenance = round(maintenance / 12)
    labels = {'coal_proxy': '석탄화력 입경비 73.1%', 'refinery_proxy': '정유시설 입경비 85.3%'}
    fractions = {'coal_proxy': 0.731, 'refinery_proxy': 0.853}
    annual = {name: {'PM10': tsp * fraction} for name, fraction in fractions.items()}
    road_cost = 288_864_000
    road_dust_tonnes, road_pm10_fraction = ROAD_DUST_TONNES, ROAD_PM10_FRACTION
    road_annual = road_dust_tonnes * 1000 * road_pm10_fraction

    def evidence(policy, item, kind, value, use, *sources):
        return dict(policy=policy, item=item, classification=kind, value=value, use=use,
                    sources=[dict(label=label, url=url) for label, url in sources])

    industry = '산업 여과집진'
    road = '도로 분진흡입'
    entries = [
        evidence(industry, '설치비', '공개 집계 → 지역 대용', f'{installation:,}원/개소',
                 f'2021~2023년 여과집진 {facility["installations"]:,}건의 평균을 신규 1개소 설치비로 적용.',
                 ('KEI 표 4-11 (66쪽)', case['source'])),
        evidence(industry, '운영비 중 여과포 교체', '공개 지급 → 타 시설 대용',
                 f'{maintenance:,}원/년 → {monthly_maintenance:,}원/가동월',
                 '영월군 소각시설 2022년 지급 2건을 12개월로 나눔. 인력·전기·폐기물 등 다른 운영비 미포함.',
                 *((f'{int(row["signed"][5:7])}월 계약 지급 내역', row['url']) for row in repair)),
        evidence(industry, '총먼지(TSP) 감축', '공개 산정 → 기준 성능',
                 f'{facility["tonnes_per_billion"]["TSP"]:g}t/10억원·수명 → {tsp:,.2f}kg/개소·년',
                 f'설치비/10억원 × 공개 수명 비용효과 ÷ {lifetime}년. 기준 가동 {hours:,}시간/년.',
                 ('KEI 표 4-13·4-14 (68~69쪽)', case['source'])),
        evidence(industry, '직접 PM10 감축', '입경 실측 → 전용 가정',
                 ' / '.join(f'{fractions[key]:.1%} → {row["PM10"]:,.2f}kg/개소·년' for key, row in annual.items()),
                 'TSP 감축 × PM10/TSP. 타 업종 배출구 입경비가 설치 전후 같다고 둔 두 경우. 현장 PM10 감축 실측과 불확실성 구간은 미확보.',
                 ('국내 고정오염원 연구 표 2', STACK_STUDY)),
        evidence(road, '신규 청소차 구매', '공개 지급 → 예산 선별', f'{road_cost:,}원/기준 차량',
                 '남양주시 2021년 완납액. 운영비를 넣기 전 구매비로 예산을 점검.',
                 ('남양주시 구매계약·지급액', ROAD_PURCHASE)),
        evidence(road, '집진필터 교체·서울 중구 임차', '공개 지급·계약 → 보조 참고',
                 '9,400,000원/2대·1회 · 별도 임차계약 18,810,000원',
                 '동대문구 2023년 교체 지급과 서울 중구 2021년 계약. 구매차 연간 총운영비와 서울 중구 임차 작업량은 미확보.',
                 ('동대문구 필터 교체 지급', ROAD_FILTERS), ('서울 중구 임차계약', ROAD_RENTAL)),
        evidence(road, '직접 PM10 감축', '공개 배출량 산정계수',
                 f'{road_dust_tonnes:g}t × {road_pm10_fraction:g} = {road_annual:,.1f}kg/대·년',
                 'KIST 신규 분진흡입장비 보급 산정식. 임차와 추가운행은 이 계수를 공개 작업거리로 환산.',
                 ('KIST 미세먼지 인사이트 13쪽', ROAD_INVENTORY)),
        evidence(industry, '집행 조건', '시나리오 가정', '최대 2개소 · 월 2개소 · 준비 2개월',
                 '설치비는 발주월에 반영. 준공 뒤 월별 운영·효과 균등, 기준 가동 유지, 가격과 성능 유지 가정. 관내 적격 재고·공사 일정·2027년 단가 미확보.'),
    ]
    policy = dict(id='industry_control', name='산업 방지시설', domain='industrial', pool='industry_control',
                  stock=2, capacity=[2]*month_count, participation=[1.]*month_count, duty=[1.]*month_count,
                  capex_krw=[installation]*month_count, opex_krw=[monthly_maintenance]*month_count,
                  orders=[None]*month_count, existing=[], lead_months=2, lag_months=0, ramp_months=0.,
                  life_months=lifetime*12, decay_annual=0., seasonal_weights=[1/12]*12,
                  effects_annual_kg=annual, effect_basis='KEI TSP 비용효과에 국내 타 업종 입경비 적용 · 월별 균등',
                  cost_basis='KEI 설치 평균과 영월군 여과포 교체비 대용 · 전체 운영비 미확보')
    from .road_cleaning_operations import operations

    alternatives, activity_entries, labels, road_activity = operations(month_count, road_annual, policy, labels, evidence,
                                                                        source['road_reference'])
    from .ulsan_namgu_road_reference import REGION, local_review

    snapshot = dict(version=2, entries=[*entries, *activity_entries], case_labels=labels, road_operations=road_activity,
                    screened=dict(id='road_dust', name='도로 먼지 저감 · 신규 청소차', capex_krw=road_cost,
                                  annual_pm10_kg=road_annual), annual_tsp_kg=tsp,
                    annual_maintenance_krw=maintenance)
    if region == REGION:
        review = local_review(road_activity, alternatives, ROAD_INVENTORY, evidence, source['ulsan'])
        for row in entries:
            if row['policy'] == road and row['item'] == '직접 PM10 감축':
                row['use'] = '분진흡입차 임차 가정에 사용. 남구의 진공노면청소차는 별도 연 360kg 계수를 적용.'
        activity_entries = [row for row in activity_entries if row['item'] != '추가 운행비']
        for row in activity_entries:
            if row['item'] == '거리당 직접 PM10 대용':
                row['policy'] = '도로 임차'
        snapshot.update(version=3, local_review=review,
                        entries=[*review.pop('entries'), *entries, *activity_entries],
                        screened=dict(id='road_dust', name='도로 · CNG 노면청소차 구매',
                                      capex_krw=review['source']['purchase']['paid_krw'],
                                      annual_pm10_kg=review['annual_sweeper_kg']))
        return [policy], snapshot
    return [policy, *alternatives], snapshot


def screened_candidate(request):
    snapshot = request['provenance'].get('sector_reference')
    if snapshot is None:
        return None
    road = snapshot['screened']
    if road['capex_krw'] > sum(request['budget_krw']):
        reason = '공개 구매비가 평가기간 총예산 초과'
    else:
        reason = '공개 구매비는 예산 범위 · 전체 운영비와 작업계획 확인 필요'
    return dict(road, reason=reason)
