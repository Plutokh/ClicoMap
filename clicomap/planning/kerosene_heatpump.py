"""Heat-service accounting for a kerosene boiler and an air-to-water heat pump."""

from math import isfinite

from .heating_dispatch import allocate_load


KIND = 'kerosene_heatpump'
SEGMENTS = {'cold': '한파', 'regular': '일반 난방'}
HEATING_VALUE = {'lhv': 34.1, 'hhv': 36.6}  # MJ/L, 에너지법 시행규칙 별표
HEATING_NOX = 2.16  # g/L, 난방시설 실내등유, 황 0.001% 조건
REFERENCE = {
    'cold': ((-15, 7.80, 2.22), (-7, 9.00, 2.71)),
    'regular': ((7, 9.00, 4.65),),
}
FIELDS = {
    'place': ('대상 지역', ''), 'month': ('재고 정산 월', ''),
    'basis': ('보일러 효율의 발열량 기준', ''), 'eta': ('기존 등유 보일러 효율', '%'),
    'purchase': ('월 등유 구매량', 'L'), 'opening': ('월초 재고', 'L'),
    'closing': ('월말 재고', 'L'), 'nonheat': ('난방 외 등유 사용량', 'L'),
    'cold_days': ('한파 기간', '일'), 'backup': ('한파 보조 등유 보일러 사용', ''),
    'regular_backup': ('일반 난방 보조 등유 보일러 사용', ''),
    'boiler_kw': ('기존 등유 보일러 유효 난방출력', 'kW'),
    'aux': ('추가 보조전력', 'kWh'), 'pollutant': ('배출 비교 물질', ''),
    'oil_factor': ('등유 배출계수', 'g/L'), 'oil_price': ('등유 단가', '원/L'),
    'power_price': ('추가 전력 유효단가', '원/kWh'), 'grid': ('연도별 소비단 전력 배출계수', 'g/kWh'),
    **{f'{slot}_{key}': (f'{label} {name}', unit)
       for slot, label in SEGMENTS.items()
       for key, name, unit in (('hours', '난방시간', 'h'), ('load', '평균 난방부하', 'kW'),
                               ('kw', '히트펌프 난방출력', 'kW'), ('cop', '유효 COP', ''),
                               ('temperature', '외기온도', '℃'), ('water', '출수온도', '℃'))},
}
INVENTORY = ('purchase', 'opening', 'closing', 'nonheat', 'basis', 'eta')
BOUNDS = {'eta': (1, 100), 'cold_days': (1, 366), 'cold_temperature': (-70, 45),
          'regular_temperature': (-70, 45), 'cold_water': (20, 85), 'regular_water': (20, 85),
          'cold_cop': (0.1, 12), 'regular_cop': (0.1, 12), 'cold_hours': (1, 8784),
          'regular_hours': (0, 8784), 'oil_factor': (0, 10000)}


def checked_number(key, value):
    low, high = BOUNDS.get(key, (0, 10**9))
    if type(value) not in (int, float) or not isfinite(value) or not low <= value <= high:
        raise ValueError(f'{FIELDS[key][0]}의 값과 단위를 확인해 주세요.')


def reference_performance(slot, temperature, water):
    """Interpolate between published manufacturer table values only at W35."""
    points = REFERENCE[slot]
    if water != 35 or not points[0][0] <= temperature <= points[-1][0]:
        raise ValueError('공개 기종 대용은 출수 35℃에서 한파 외기 −15~−7℃ 또는 일반 난방 외기 7℃일 때 적용할 수 있습니다.')
    if len(points) == 1:
        return points[0][1:]
    (t0, kw0, cop0), (t1, kw1, cop1) = points
    weight = (temperature - t0) / (t1 - t0)
    return kw0 + weight*(kw1 - kw0), cop0 + weight*(cop1 - cop0)


def fuel_inventory(fields):
    missing = [key for key in ('place', 'month', *INVENTORY) if key not in fields]
    if missing:
        return dict(missing=missing, inventory=None)
    litres = fields['purchase'] + fields['opening'] - fields['closing'] - fields['nonheat']
    if litres < 0:
        raise ValueError('월말 재고와 난방 외 사용량의 합계가 구매량과 월초 재고의 합계를 넘습니다. 같은 달의 리터 값을 확인해 주세요.')
    heat = litres * HEATING_VALUE[fields['basis']] / 3.6 * fields['eta'] / 100
    return dict(missing=[], inventory=dict(litres=litres, heat=heat))


def _segment(fields, slot, missing, performance):
    keys = [f'{slot}_hours', f'{slot}_load']
    if fields.get(keys[0]) == 0:
        return None
    source = fields.get(f'{slot}_reference')
    keys.extend(f'{slot}_{extra}' for extra in (('temperature', 'water') if source else ('kw', 'cop')))
    incomplete = [key for key in keys if key not in fields]
    if incomplete:
        missing.extend(incomplete)
        return None
    hours, load = (fields[key] for key in keys[:2])
    kw, cop = ((performance['kw'], performance['cop']) if source
               else tuple(fields[key] for key in keys[2:]))
    if 'backup' not in fields or 'boiler_kw' not in fields:
        return None
    backup_key = 'backup' if slot=='cold' else 'regular_backup'
    if slot=='regular' and load > kw and backup_key not in fields:
        missing.append(backup_key)
        return None
    hp, backup, unmet = allocate_load(load, kw, fields['boiler_kw'] if fields.get(backup_key) else 0)
    base_unmet = max(0, load - fields['boiler_kw'])
    return dict(hours=hours, load=load, kw=kw, cop=cop, heat=load*hours,
                hp=hp*hours, backup=backup*hours, unmet=unmet*hours, base_unmet=base_unmet*hours,
                electricity=hp*hours/cop, reference=bool(source))


def dispatch(fields):
    """Evaluate equal service over an explicit cold-only or full-year partition."""
    missing = [key for key in ('place', 'eta', 'basis', 'boiler_kw', 'backup', 'aux') if key not in fields]
    cold_hours, regular_hours = (fields.get(f'{slot}_hours', 0) for slot in SEGMENTS)
    if 'cold_days' in fields and cold_hours > fields['cold_days']*24:
        raise ValueError('한파 난방시간이 지정한 한파일의 전체 시간을 넘습니다.')
    if cold_hours + regular_hours > 8760:
        raise ValueError('한파와 일반 난방시간의 합계가 8,760시간을 넘습니다.')
    annual = bool(fields.get('annual'))
    if annual and not fields.get('annual_confirmed'):
        missing.append('annual_confirmed')
    slots = tuple(SEGMENTS) if annual else ('cold',)
    performance = {}
    for slot in slots:
        temperature, water = (fields.get(slot+'_'+key) for key in ('temperature','water'))
        if fields.get(slot+'_reference') and fields.get(slot+'_hours') != 0 and temperature is not None and water is not None:
            kw, cop = reference_performance(slot, temperature, water)
            performance[slot] = dict(kw=kw, cop=cop)
    segments = {slot: row for slot in slots if (row := _segment(fields, slot, missing, performance.get(slot))) is not None}
    if fields.get('want_emissions'):
        missing.extend(key for key in ('pollutant', 'oil_factor') if key not in fields)
        grid = fields.get('grid', {})
        if not grid or any(str(year) not in grid for year in fields.get('grid_years', [])):
            missing.append('grid')
    if fields.get('want_cost'):
        missing.extend(key for key in ('oil_price', 'power_price') if key not in fields)
    work = dict(missing=missing, segments=segments, performance=performance, fuel=None, cost=None, emissions={}, annual=False)
    if len(segments) != (2 if annual and fields.get('regular_hours') != 0 else 1) or annual and not fields.get('annual_confirmed'):
        return work
    work['annual'] = annual
    if any(row['unmet'] or row['base_unmet'] for row in segments.values()):
        work['issue'] = '등유 기준안 또는 전환안에 미충족 난방열이 있습니다. 같은 난방량을 충족할 때 비용과 순배출을 비교할 수 있습니다.'
        return work
    if any(key not in fields for key in ('place', 'eta', 'basis', 'aux')):
        return work
    heat = sum(row['heat'] for row in segments.values())
    backup = sum(row['backup'] for row in segments.values())
    useful_per_litre = HEATING_VALUE[fields['basis']]/3.6 * fields['eta']/100
    base_oil, hybrid_oil = heat/useful_per_litre, backup/useful_per_litre
    electricity = sum(row['electricity'] for row in segments.values()) + fields['aux']
    saved_oil = base_oil - hybrid_oil
    work['fuel'] = dict(base=base_oil, hybrid=hybrid_oil, saved=saved_oil, electricity=electricity)
    if 'oil_price' in fields and 'power_price' in fields:
        work['cost'] = dict(base=base_oil*fields['oil_price'],
                            hybrid=hybrid_oil*fields['oil_price']+electricity*fields['power_price'])
    if 'oil_factor' in fields and fields.get('pollutant'):
        avoided_g = saved_oil*fields['oil_factor']
        work['threshold'] = avoided_g/electricity if electricity else None
        work['emissions'] = {year: dict(avoided=avoided_g/1000, power=electricity*factor/1000,
                                         reduction=(avoided_g-electricity*factor)/1000)
                             for year, factor in sorted(fields.get('grid', {}).items())}
    return work
