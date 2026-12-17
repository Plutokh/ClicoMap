"""Translate independent physical models into period kg per indivisible order.

The two endpoints form a rectangular uncertainty set. Missing coefficients
are never inferred from a different pollutant or from an exposure estimate.
"""
from math import ceil

from . import excavator_upgrade as excavator
from . import forklift_priority as forklift
from . import portfolio_units, sector_public_reference
from .industrial_installation_reference import benchmark
from .program_references import programs
from .ulsan_namgu_road_reference import REGION


def _option(path, name, sector, unit, price, cases, source, assumption, *, cap=None, grant=False):
    keys = set.intersection(*(set(case) for case in cases))
    effects = {s: [case[s] for case in cases] for s in sorted(keys)
               if all(case[s] is not None for case in cases)}
    return dict(path=path, name=name, sector=sector, unit=unit, cost=price, capacity=cap,
                effects={s:min(v) for s,v in effects.items()}, upper={s:max(v) for s,v in effects.items()},
                source=source, assumption=assumption, grant=grant, period_factor=1, sources={})


def _equipment(years):
    arm = dict(fleet=1, old_rated=40, new_rated=40, old_tier='Tier-2', new_tier='Tier-4',
               old_warranty=0, new_warranty=0, capss=True, capss_load=True, grant='ed22')
    cases, forklifts = [], []
    for hours in (500, 1000):
        row = {}
        for species in excavator.SPECIES:
            result = excavator.assess(dict(arm, species=species, hours=hours))
            if result['engine_saved'] is not None:
                row[species] = years * result['engine_saved']
        cases.append(row)
        activity = forklift.assess(dict(rated=40, tier='Tier-2', species='NOx', capss_load=True,
                                        before_h=hours/250, days=250, affected=1, same_duty=True))['activity']
        forklifts.append({'NOx':years * activity['direct']['before']})
    duty = '40kW × 부하율 48% × 연 500~1,000시간 · 첫날부터 운전, 성능 유지'
    yield _option('construction_equipment','굴착기 엔진교체','construction','대',
                  result['grant_rate'], cases, '경기도 5톤급 ED22 지원 참고액 · CAPSS 굴착기',
                  'Tier-2 → Tier-4 · '+duty, grant=True)
    yield _option('construction_equipment','전기 지게차','construction','대',
                  forklift.PUBLIC_COST, forklifts, '2톤급 리튬이온 전동화 개조 장치가격 대용 · CAPSS 지게차',
                  'Tier-2 → 현장 배출 0 · 발전 배출 제외 · '+duty)


def _transport(fields, catalog):
    units = portfolio_units.build(catalog, dict(region=fields['region'], years=fields['years'],
        start=fields.get('start','2027-01-01'), budget_krw=fields['budget'], lead_days=fields.get('lead_days',30),
        bus_capacity=None, boiler_capacity=None, vehicle_month=fields.get('vehicle_month'), speed_kmh=fields.get('speed_kmh'),
        daily_km=fields.get('daily_km'), annual_gas_m3=fields.get('annual_gas_m3'), reference_efficiency=fields.get('reference_efficiency')))
    ref = units['resolved']
    for action in units['actions']:
        bus = action['id']=='bus_pm_nox'
        speeds = '·'.join(f'{v:g}' for v in ref['speeds_kmh'])
        assumption = (f"{ref['daily_basis']} {ref['daily_km']:g}km/일 · {speeds}km/h · 보증한도 적용" if bus else
                      f"기준 가스 {ref['annual_reference_gas_m3']:g}m³/년 · 동일 난방열")
        yield _option('inspection_repair' if bus else 'clean_boiler',
                      '경유버스 저감장치' if bus else 'LNG 보일러', 'vehicle' if bus else 'heating',
                      '대', action['public_cost_krw'], list(action['effects_kg'].values()),
                      action['name']+' 공개 지원단가', assumption+f" · 준비 {ref['lead_days']}일", grant=True)


def _contracts(fields, data):
    months = int(fields['years']) * 12
    policies, info = sector_public_reference.build(months, fields['region'], data)
    industry = policies[0]
    active = months - industry['lead_months']
    case = data['industrial_case']
    hours = case['assumed_days_per_year'] * case['assumed_hours_per_day']
    for fac in case['facilities']:
        name = fac['name']
        if name.startswith('기타'):
            continue
        price = ceil(fac['mean_installation_krw'])
        ref = benchmark(case, fac, price, hours, fields['years'])
        ratio = min(active/12, fac['lifetime_years']) / ref['years_used']
        unit = {s:v*1000*ratio for s,v in ref['tonnes'].items() if s in ('TSP','SOx','NOx')}
        if not unit:
            continue
        path = {'SOx':'desulfurization','NOx':'low_nox_scr','TSP':'stack_particle_control'}[next(iter(unit))]
        cases = [unit]
        note = f"연 {hours:g}시간 · 준비 2개월 · 수명 {fac['lifetime_years']:g}년 이내 · 산업 합계 기본 2곳"
        if name == '여과집진':
            cases = [dict(unit, PM10=r['PM10']*min(active, industry['life_months'])/12)
                     for r in industry['effects_annual_kg'].values()]
            note += ' · PM10은 타 업종 입경비 73.1~85.3% 대용'
        yield _option(path, '산업 '+name, 'industrial', '곳', price, cases,
                      'KEI 평균 설치비·설치비당 수명 감축량', note)
    for action in policies[1:]:
        row = info['road_operations']['candidates'][action['id']]
        name = '청소차 임차' if action['id']=='road_rental' else '청소차 추가운행'
        yield _option('road_cleaning', name, 'road', '일', row['day_krw'],
                      [{'PM10':row[k+'_kg_per_day']} for k in ('low','high')],
                      action['cost_basis']+' · KIST PM10 거리 환산',
                      f"{row['km_per_day']:.2f}km/일 · 효과 50~100% · 별도 노선, 일 단위 집행 가정 · 단축 계약·배차 미확인",
                      cap=min(row['max_days'], months*row['month_days']))


def options(fields, bundle):
    rows = list(_equipment(fields['years']))
    unavailable = {}
    if 'transport' in bundle:
        try:
            rows.extend(_transport(fields, bundle['transport']))
        except ValueError as exc:
            unavailable.update(dict.fromkeys(('clean_boiler','inspection_repair'), str(exc)))
    if 'sector' in bundle:
        rows.extend(_contracts(fields, bundle['sector']))
    for key, paths in [('transport', ('clean_boiler','inspection_repair')),
                       ('sector', ('stack_particle_control','low_nox_scr','desulfurization','road_cleaning'))]:
        if key in bundle['unavailable']:
            unavailable.update(dict.fromkeys(paths, bundle['unavailable'][key]))
    if fields['region'] == REGION:
        unavailable['road_cleaning'] = '울산 남구의 단축 임차·추가 배차 여력 미확인'
    if not bundle.get('legacy'):
        rows.extend(programs(fields,bundle.get('transport')))
        if 'transport' not in bundle:
            unavailable['building_efficiency'] = '난방 연소계수 자료 파일 필요'
    return rows, unavailable
