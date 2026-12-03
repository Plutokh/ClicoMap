"""Transfer published road-cleaning activity and cost to additional workdays."""

from copy import deepcopy
from math import ceil
from statistics import mean

SEOUL_STUDY = 'https://www.codil.or.kr/filebank/original/RK/OTKCRK190797/OTKCRK190797.pdf?stream=T'
ROAD_IDS = ('road_rental', 'road_extra')


def operations(month_count, inventory_pm10_kg, industry, industry_labels, evidence, road_reference):
    sources, observed = road_reference
    rental, activity, cost = (sources[key] for key in ('rental', 'annual_activity', 'existing_cost'))
    annual_km = mean(activity['cleaning_km_by_vehicle'].values())
    rate = inventory_pm10_kg / annual_km
    route_passes = 8
    rented_km = rental['primary_route_km'] * route_passes
    existing_km = observed['distance_km'] / observed['trips']
    regular_workdays = 20
    driver_multiplier = 1.5
    existing_day = round((cost['gimpo_fuel_krw_per_month'] + cost['gimpo_service_krw_per_month']
                          + cost['daegu_driver_krw_per_month'] * driver_multiplier) / regular_workdays)
    rental_day = ceil(rental['contract_krw'] / rental['contract_workdays'])
    road_cases = {'half': .5, 'full': 1.}
    original_effects = industry['effects_annual_kg']
    cases = {f'{case}_{suffix}': (case, multiplier) for case in original_effects for suffix, multiplier in road_cases.items()}
    labels = {name: f'{industry_labels[case]} · 도로 거리효과 {multiplier:.0%}' for name, (case, multiplier) in cases.items()}
    industry['effects_annual_kg'] = {name: original_effects[case].copy() for name, (case, _) in cases.items()}
    candidates = [
        ('road_rental', '도로 분진흡입차 임차', rental_day, rented_km, rental['contract_workdays'], 15,
         '울산항 계약 총액/55일의 참고 일단가'),
        ('road_extra', '기존 분진흡입차 추가 운행', existing_day, existing_km, 20, 5,
         '김포 노면청소차 비용과 대구 운전원 보수의 일 환산 대용'),
    ]
    policies, details = [], {}
    for pid, name, day_krw, km, max_days, month_days, cost_basis in candidates:
        daily = {key: rate * km * multiplier for key, (_, multiplier) in cases.items()}
        policies.append(dict(id=pid, name=name, domain='road_dust', pool=pid, stock=max_days,
                             capacity=[month_days]*month_count, participation=[1.]*month_count, duty=[1.]*month_count,
                             capex_krw=[0]*month_count, opex_krw=[day_krw]*month_count, orders=[None]*month_count,
                             existing=[], lead_months=0, lag_months=0, ramp_months=0., life_months=1, decay_annual=0.,
                             seasonal_weights=[1/12]*12, effects_annual_kg={key: {'PM10': kg*12} for key, kg in daily.items()},
                             effect_basis=f'추가 청소 {km:,.2f}km/일 × 거리당 PM10 대용 × 50% 또는 100%',
                             cost_basis=cost_basis))
        details[pid] = dict(day_krw=day_krw, km_per_day=km, max_days=max_days, month_days=month_days,
                            low_kg_per_day=min(daily.values()), high_kg_per_day=max(daily.values()))

    entries = [
        evidence('도로 임차', '계약비·작업일·노선', '공개 계약·계약 조건',
                 f'{rental["contract_krw"]:,}원 · {rental["contract_workdays"]}일 × {rental["work_hours_per_day"]}시간 · 기본 노선 {rental["primary_route_km"]:g}km',
                 '울산항만공사 2026년 2월 계약(2월 6일~5월 15일)과 과업지시서. 실제 작업일과 GPS 거리, 최종 지급액은 미확보.',
                 ('울산항만공사 실제 계약금액', rental['contract_url']), ('나라장터 과업지시서 1~3쪽', rental['spec_url'])),
        evidence('도로 임차', '일 단가·거리 적용', '공개값 환산 → 시나리오 가정',
                 f'{rental_day:,}원/일 · {rental["primary_route_km"]:g}km × {route_passes}회 = {rented_km:g}km/일',
                 '정비·유류비 포함 계약금액을 55일로 나눠 원 단위 올림. 단축 계약도 같은 단가, 기본 노선 하루 8회 작업이라고 가정.'),
        evidence('기존 차량', '실제 청소거리와 작업 기록', '공개 작업 관측 → 지역 대용',
                 f'{observed["distance_km"]:,}km ÷ 노선별 {observed["trips"]}건 = {existing_km:.2f}km/일',
                 f'2018년 관악구 실제 작업기록({observed["dates"]}개 날짜). 한 날짜에 두 노선 기록이 있으면 노선별로 집계. 울산 추가 작업일지는 미확보.',
                 ('서울연구원 도로청소 연구 표 5-4', SEOUL_STUDY)),
        evidence('기존 차량', '추가 운행비', '공개 예산·보수 → 일 비용 대용', f'{existing_day:,}원/일',
                 f'김포 노면차 유류 {cost["gimpo_fuel_krw_per_month"]:,}원·소모품/수리 {cost["gimpo_service_krw_per_month"]:,}원/월과 '
                 f'대구 분진흡입차 운전원 보수 {cost["daegu_driver_krw_per_month"]:,}원/월 사용. 월 {regular_workdays}일과 인력 비용 {driver_multiplier:g}배를 가정.',
                 ('김포시 예산 사업설명서 790쪽', cost['gimpo_url']), ('대구공공시설관리공단 채용 공고', cost['daegu_url'])),
        evidence('도로 공통', '거리당 직접 PM10 대용', '공개 계수·실제 작업거리 → 전용 가정',
                 f'{inventory_pm10_kg:,.1f}kg/대·년 ÷ {annual_km:,}km/대·년 = {rate:.5f}kg/km',
                 f'KIST 신규 보급 계수를 대전 7대 실제 작업거리 평균({activity["from_month"]}~{activity["through_month"]})으로 환산. '
                 '추가 작업 거리의 효과를 기준의 50%와 100%로 비교. 현장 순배출 실측, 청소차 자체 배출, 재축적·기상 차이는 미반영.',
                 ('대전도시공사 차량별 월 작업거리', activity['url'])),
        evidence('도로 공통', '추가 작업 가능 일정', '시나리오 가정', '임차 최대 55일(월 15일) · 기존 최대 20일(월 5일)',
                 '상시 청소에 더하는 작업만 계산. 기존 차량의 배차·인력 여유와 중복 없는 일정 및 노선을 가정. '
                 '월별 감축 효과가 같을 때 할인 지출이 낮은 배치를 선택하므로 늦은 달이 선택될 수 있음.'),
    ]
    return policies, entries, labels, dict(candidates=details, contract_krw=rental['contract_krw'],
                                          contract_workdays=rental['contract_workdays'], annual_cleaning_km=annual_km,
                                          kg_per_km=rate, sources=sources)


def one_day_rental(request):
    """Find the industry schedule left after reserving one rental day and paying it up front."""
    ids = {policy['id']: policy for policy in request['policies']}
    if (request['months'] != 12 or not request['carryover'] or any(request['budget_krw'][1:])
            or any(request[name] for name in ('rules', 'observations', 'frozen_months', 'source_limits', 'targets'))
            or not {'industry_control', 'road_rental'} <= ids.keys()):
        return None
    rental = ids['road_rental']
    industry = ids['industry_control']
    if (not rental['stock'] or not rental['capacity'][0] or not rental['participation'][0]
            or any(policy['existing'] or any(value is not None for value in policy['orders']) for policy in ids.values())):
        return None

    from . import policy_pathways as planning

    clock = planning.months(request['start'], request['months'])
    cases = sorted(rental['effects_annual_kg'])
    cost, _, effects, _ = planning._cohort(rental, 0, len(clock), clock, cases)
    rental_cost = round(float(cost.sum()))
    if rental_cost > request['budget_krw'][0]:
        return None
    study = deepcopy(request)
    study['policies'] = [deepcopy(industry)]
    study['budget_krw'][0] -= rental_cost
    assessment = planning.assess(study)
    issued = next((month for month, quantity in zip(clock, assessment['orders']['industry_control'], strict=True) if quantity), None)
    if issued is None:
        return None
    species_index = planning.SPECIES.index('PM10')
    totals = [assessment['scenario_totals'][case]['PM10'] + float(effects[index, species_index].sum())
              for index, case in enumerate(cases)]
    return dict(industry_order_month=issued, cost=assessment['nominal_spend_krw'] + rental_cost,
                low_kg=min(totals), rental_month=clock[0])
