"""Public records and conditional execution checks for Ulsan Nam-gu roads."""

from copy import deepcopy
from datetime import date


REGION = '31140'
CONTRACT = 'https://contract.ulsannamgu.go.kr/basis/situationView.do?ctrtAcctBookMngNo='
SERVICE_SEARCH = 'https://contract.ulsannamgu.go.kr/basis/situationServiceList.do'


def local_review(road_activity, road_policies, inventory_url, evidence, source):
    budget = source['budget_2026']
    settlement = source['settlement_2025']
    shorter = source['shorter_rental']
    brushes = source['brush_payments']
    count = budget['cleaning_fleet_budget_count']
    local_brush_budget = 12 * (budget['side_brush_krw_per_vehicle_month'] + budget['main_brush_krw_per_vehicle_month'])
    driver = road_activity['sources']['existing_cost']
    day_cost = round(((budget['second_supplement_fuel_krw'] + budget['repair_krw']) / count + local_brush_budget
                      + driver['daegu_driver_krw_per_month'] * 12 * 1.5) / 240)
    annual_sweeper_kg = 360.
    km = road_activity['candidates']['road_extra']['km_per_day']
    sweeper_rate = annual_sweeper_kg / road_activity['annual_cleaning_km']
    high = km * sweeper_rate
    existing = next(policy for policy in road_policies if policy['id'] == 'road_extra')
    existing['name'] = '기존 진공노면청소차 추가 운행'
    existing['opex_krw'] = [day_cost] * len(existing['opex_krw'])
    existing['effects_annual_kg'] = {
        case: {'PM10': high * (6 if case.endswith('_half') else 12)}
        for case in existing['effects_annual_kg']
    }
    existing['cost_basis'] = '남구 차군 연료·정비 예산, 노면차 솔 예산, 타 지역 인건비 일 환산'
    existing['effect_basis'] = '진공노면청소차 연간 계수 360kg를 타 지역 작업거리로 환산'
    road_activity['candidates']['road_extra'].update(day_krw=day_cost, low_kg_per_day=high/2, high_kg_per_day=high)
    cost_2024 = sum(p['paid_krw'] for p in brushes if p['contract_date'].startswith('2024'))
    calendar_days = (date.fromisoformat(shorter['completed']) - date.fromisoformat(shorter['start'])).days + 1
    entries = [
        evidence('울산 남구', '노면청소차 배치', '관내 공개 업무분장', '장생포 · 무거/삼호 · 신정/달동 · 용연',
                 '정규 담당 구역을 확인했습니다. 환경계획의 휴무일 기동청소반은 별도 사업입니다. 차량별 운행일지·작업 km와 추가 배차 가능 일수는 공개문서에서 확인되지 않았습니다.',
                 ('남구 환경자원과 업무분장', source['routes_url']), ('남구 제4차 환경계획', source['annual_plan_url'])),
        evidence('울산 남구', '노면청소차 브러시 지급', '관내 실제 지급 · 일부 비용',
                 f'2024년 체결 3건 {cost_2024:,}원 · 2025년 체결 1건 {brushes[-1]["paid_krw"]:,}원',
                 '측솔·중솔 구매 지급액입니다. 차량별 사용량·추가 1일에 필요한 비용은 확인되지 않았습니다.',
                 *((p['contract_date'], CONTRACT + p['id']) for p in brushes)),
        evidence('울산 남구', '청소차량 예산·결산', '관내 예산 편성 · 결산 집계',
                 f'2026 추경 연료 {budget["second_supplement_fuel_krw"]:,}원 · 본예산 수리 {budget["repair_krw"]:,}원 · 노면차 소모품 {budget["sweeper_consumables_krw"]:,}원',
                 f'연료 본예산 {budget["initial_fuel_krw"]:,}원. 연료·수리 산출은 전체 청소차 {count}대 기준. '
                 f'2025 생활쓰레기 처리 결산 {settlement["domestic_waste_spend_krw"]:,}원은 차종별 지출을 구분하지 않습니다.',
                 ('2026 본예산 환경자원과 4쪽', budget['url']), ('2026 제2회 추경 환경자원과 1쪽', budget['supplement_url']),
                 ('2025 환경자원과 성과·결산 1쪽', settlement['url'])),
        evidence('울산 남구', 'CNG 노면청소차 구매', '관내 실제 지급',
                 f'{source["purchase"]["paid_krw"]:,}원', '2025년 CNG 노면청소차 구매 실제 완납액을 신규 구매비 비교에 사용합니다.',
                 ('남구 계약 대금지급', CONTRACT + source['purchase']['id'])),
        evidence('기존 차량', '배차 가능 시 비용·감축', '관내 예산 안분 + 대용 가정',
                 f'{day_cost:,}원/일 · 진공노면차 연 {annual_sweeper_kg:g}kg 계수 → {sweeper_rate:.5f}kg/km',
                 f'(남구 연료·수리 전체 예산/{count}대 + 노면차 측솔·중솔 {local_brush_budget:,}원/년 + 대구 인건비 × 1.5) ÷ 240일. '
                 '타 지역 작업거리와 50%·100% 효과를 적용합니다. 추가 운행의 실제 단가·현지 감축 실측은 미확인.',
                 ('KIST 13쪽 진공청소차량', inventory_url), ('대구 운전원 보수 공고', driver['daegu_url'])),
        evidence('분진흡입차 임차', '서울 중구 소규모 계약', '타 지역 실제 지급·준공',
                 f'{shorter["paid_krw"]:,}원 · {shorter["start"]}~{shorter["completed"]} ({calendar_days}일 창)',
                 '서울 중구의 지급 완료 사례입니다. 계약 시작~준공은 달력 기간이며 실제 작업일·km나 울산 남구 1일 견적으로 전환할 수 없습니다.',
                 ('서울 중구 계약·지급 원장', shorter['url'])),
        evidence('분진흡입차 임차', '울산 남구 단축 계약 가능성', '공개 계약 사례 검색 · 미확인',
                 f'{source["searched_through"]}까지 조회', '남구 계약공개에서 분진흡입·노면·가로청소 용역을 조회. 가로청소 대행 계약은 확인되며 '
                 '분진흡입차 1일 발주·지급 또는 업체의 최소 작업일·단가는 확인되지 않았습니다. 울산항의 작업일별 정산은 장기 계약의 조항입니다.',
                 ('남구 용역 계약공개', SERVICE_SEARCH),
                 ('울산항 과업지시서', road_activity['sources']['rental']['spec_url'])),
    ]
    return dict(source=source, conditional_policies=road_policies, entries=entries, annual_sweeper_kg=annual_sweeper_kg)


def compare_available_roads(request):
    from .policy_pathways import assess
    from .road_cleaning_operations import one_day_rental

    review = request['provenance']['sector_reference']['local_review']
    # Keep the original constraints and the frozen assumptions supplied at calculation time.
    conditional = deepcopy(request)
    for road in review['conditional_policies']:
        if len(road['orders']) != request['months'] or request['frozen_months']:
            return None
        conditional['policies'].append(deepcopy(road))
    result = assess(conditional)
    snapshot = review['source']['shorter_rental']
    minimum_installation = min(request['policies'][0]['capex_krw'])
    package_floor = minimum_installation + snapshot['paid_krw']
    package = dict(paid_krw=snapshot['paid_krw'], pre_op_floor=package_floor,
                   fits_installation=sum(request['budget_krw']) >= package_floor)
    if (request['carryover'] and not any(request['budget_krw'][1:]) and package['fits_installation']
            and not any(request[k] for k in ('targets', 'rules', 'observations', 'source_limits'))):
        reserved = deepcopy(request)
        reserved['budget_krw'][0] -= snapshot['paid_krw']
        industry_only = assess(reserved)
        for row in industry_only['monthly']:
            if row['new_units'].get('industry_control'):
                package.update(order_month=row['month'],
                               spend=industry_only['nominal_spend_krw'] + snapshot['paid_krw'])
                break
    return dict(document=result, one_day_rental=one_day_rental(conditional), package=package)
