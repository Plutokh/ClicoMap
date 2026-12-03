"""Equal-service building HVAC comparison and independent observed-case replay."""

from math import isfinite

from .lifecycle_references import DISCOUNT
from .field_costs import capital_recovery_factor


KIND = 'building_hvac'
ARMS = {'ground': '지열', 'air': '공기열'}
GONGJU = '44150'
LIBRARIES = {'ungjin': '웅진도서관 일반자료실', 'miracle': '기적의도서관 종합·어린이자료실'}
COOLING_REFERENCE = 4.2
# Table 6, Park et al. (2018). The thermal output here is cooling delivered by
# the heat pump in operating intervals, not all heat delivered at the building.
OBSERVED = (
    ('2018-09-19', 871, 178, 8.9, 18.5),
    ('2018-09-20', 907, 186, 8.9, 18.5),
    ('2018-09-22', 1490, 293, 10.7, 24.2),
    ('2018-09-27', 977, 190, 7.9, 16.3),
)

FIELDS = {
    'place': ('지역', ''), 'years': ('평가 기간', '년'), 'price_year': ('비용 기준연도', '년'),
    'heat': ('연간 유효 난방열', 'kWh'), 'cool': ('연간 유효 냉방열', 'kWh'),
    'ground_heat': ('지열 난방 시스템 계절효율', '배'), 'ground_cool': ('지열 냉방 시스템 환산효율', '배'),
    'air_heat': ('공기열 난방 시스템 계절효율', '배'), 'air_cool': ('공기열 냉방 시스템 계절효율', '배'),
    'old_heat': ('기존 전기설비 난방 시스템 계절효율', '배'), 'old_cool': ('기존 전기설비 냉방 시스템 계절효율', '배'),
    'ground_capex': ('지열 초기비', '원'), 'air_capex': ('공기열 초기비', '원'),
    'ground_om': ('지열 연간 비전력 비용', '원'), 'air_om': ('공기열 연간 비전력 비용', '원'),
    'flat': ('단일 전력량 요율', '원/kWh'), 'offpeak': ('경부하 전력량 요율', '원/kWh'),
    'peak': ('기타 시간대 전력량 요율', '원/kWh'), 'ground_share': ('지열의 경부하 전력 비중', '%'),
    'air_share': ('공기열의 경부하 전력 비중', '%'), 'discount': ('실질 할인율', '%'),
    'ground_rise': ('지열 초기비 상승률', '%'), 'extra_heat': ('연장에 따른 추가 연간 난방시간', '시간'),
    'extra_cool': ('연장에 따른 추가 연간 냉방시간', '시간'),
    'load_heat': ('연장 중 평균 유효 난방부하', 'kW'), 'load_cool': ('연장 중 평균 유효 냉방부하', 'kW'),
    'actual_ground': ('동일 범위 지열 연간 냉난방 계량전력', 'kWh'),
    'actual_air': ('동일 범위 공기열 연간 냉난방 계량전력', 'kWh'),
}
INTEGERS = {'years', 'price_year'}


def checked(key, value):
    if key not in FIELDS or key == 'place':
        raise ValueError('지원하는 설비 계산 항목을 확인해 주세요.')
    label, unit = FIELDS[key]
    lower, upper = {
        '배': (.1, 30), '%': (0, 100), '시간': (0, 8784), '원': (0, 1e15),
        '원/kWh': (0, 1e5), 'kWh': (0, 1e12), 'kW': (0, 1e8), '년': (1, 50),
    }[unit]
    if key == 'price_year':
        lower, upper = 1900, 2200
    if key == 'ground_rise':
        lower, upper = -100, 1000
    if type(value) not in (int, float) or not isfinite(value) or not lower <= value <= upper:
        raise ValueError(f'{label}의 범위와 단위({unit})를 확인해 주세요.')
    if key in INTEGERS:
        if value != int(value):
            raise ValueError(f'{label}을 정수로 알려주세요.')
        return int(value)
    return value


def public_schedule(fields):
    branch = fields.get('branch')
    if fields.get('region') != GONGJU or branch not in LIBRARIES:
        return None
    # Tuesday–Friday, Saturday, Sunday. Monday is regularly closed for both.
    sunday = 0 if fields.get('sunday_closed') else 9
    return dict(branch=LIBRARIES[branch], weekday_days=4, weekday_hours=13,
                saturday_hours=9, sunday_hours=sunday, hours=4*13+9+sunday)


def _energy(fields, arm, demand):
    use = {}
    for service, load in demand.items():
        efficiency = fields.get(f'{arm}_{service}')
        if load is None or (load and efficiency is None):
            return None
        use[service] = load/efficiency if load else 0
    return use


def _annual_bill(fields, arm, energy, tariff):
    if tariff == 'flat' and 'flat' in fields:
        return energy*fields['flat']
    share = fields.get(f'{arm}_share')
    if tariff == 'tou' and share is not None and {'offpeak','peak'} <= fields.keys():
        return energy*(share/100*fields['offpeak']+(1-share/100)*fields['peak'])
    return None


def _scenario(fields, systems, tariff, rate, increase):
    if len(systems) != 2:
        return {}
    result = {}
    factor = 1/capital_recovery_factor(fields['years'], rate/100) if rate is not None and 'years' in fields else None
    for arm, use in systems.items():
        energy = sum(use.values())
        bill = _annual_bill(fields, arm, energy, tariff)
        capex, om = (fields.get(f'{arm}_{key}') for key in ('capex','om'))
        if capex is not None and arm == 'ground':
            capex *= 1+increase/100
        total = (capex+(bill+om)*factor if bill is not None and om is not None and capex is not None
                 and factor is not None and 'price_year' in fields else None)
        result[arm] = dict(energy=energy, bill=bill, capex=capex, om=om, pv=total)
    return result


def _extension(fields, demand, systems):
    if not all(f'extra_{s}' in fields for s in demand) or len(systems)!=2:
        return {}
    annual_hours = sum(fields[f'extra_{s}'] for s in demand)
    if annual_hours > 8784:
        raise ValueError('겹치지 않는 연간 추가 냉방·난방 시간의 합을 확인해 주세요.')
    more = {s: fields[f'extra_{s}']*fields.get(f'load_{s}', 0) for s in demand}
    if any(fields[f'extra_{s}'] and f'load_{s}' not in fields for s in demand):
        return {}
    old = _energy(fields,'old',demand)
    baseline = None if old is None else sum(old.values())
    result = {}
    for arm, use in systems.items():
        added = _energy(fields,arm,more)
        if added is None:
            continue
        original, added_total = sum(use.values()), sum(added.values())
        result[arm] = dict(old=baseline, unchanged=original, added=added_total, extended=original+added_total,
                           equipment=None if baseline is None else original-baseline, loads=more)
    return result


def public_validation():
    """Reproduce equal-boundary cooling errors on two later days."""
    def observations(row):
        day, heat, pump, loop, storage = row
        return day, heat, pump+loop+storage

    train = [observations(row) for row in OBSERVED[:2]]
    fitted = sum(r[1] for r in train)/sum(r[2] for r in train)
    rows = []
    for row in OBSERVED:
        day, heat, actual = observations(row)
        design, adjusted = heat/3.4, heat/fitted
        rows.append(dict(day=day,cooling=heat,actual=actual,design=design,adjusted=adjusted,
                         heldout=row in OBSERVED[2:]))
    test_rows = rows[2:]
    errors = {name:sum(abs(row[name]-row['actual']) for row in test_rows)/len(test_rows)
              for name in ('design','adjusted')}
    return dict(fitted=fitted, rows=rows, errors=errors)


def assess(fields):
    for key in fields.keys() & (FIELDS.keys()-{'place'}):
        checked(key, fields[key])
    demand = {key:fields.get(key) for key in ('heat','cool')}
    rate = fields.get('discount', DISCOUNT['percent'] if fields.get('discount_ref') else None)
    effective = dict(fields)
    if fields.get('cooling_ref') and 'ground_cool' not in effective:
        effective['ground_cool'] = COOLING_REFERENCE
    systems = {arm:use for arm in ARMS if (use:=_energy(effective,arm,demand)) is not None}
    tariff = fields.get('tariff', 'flat')
    scenario = _scenario(fields,systems,tariff,rate,fields.get('ground_rise',0))
    comparison = _scenario(fields,systems,'flat',rate,0) if tariff=='tou' or 'ground_rise' in fields else {}
    extension = _extension(effective,demand,systems)
    meter = {arm: dict(actual=fields[f'actual_{arm}'], predicted=sum(use.values()),
                       residual=sum(use.values())-fields[f'actual_{arm}'])
             for arm,use in systems.items() if f'actual_{arm}' in fields}
    return dict(effective=effective,rate=rate,systems=systems,scenario=scenario,comparison=comparison,
                extension=extension,schedule=public_schedule(fields),meter=meter,
                published=public_validation() if fields.get('mode')=='verify' or fields.get('show_bems') else None)
