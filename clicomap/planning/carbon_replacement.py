"""Cash timing and VOC balances for a non-regenerated activated-carbon bed."""

from math import fsum, isfinite

from .coating_oxidizer import control_fraction


KIND = 'carbon_replacement'
REFERENCE_WON = 1_500_000
INPUTS = {
    'months': ('평가 기간', '개월', 1, 120),
    'delay': ('설치 전 기간', '개월', 0, 120),
    'cycle_a': ('A안 교체 주기', '개월', 1, 120),
    'cycle_b': ('B안 교체 주기', '개월', 1, 120),
    'replacement': ('1회 교체비', '원', 0, 10**12),
    'initial': ('초기 여재 충전비', '원', 0, 10**12),
    'monthly': ('가동 월 고정 운영비', '원', 0, 10**12),
    'days': ('평가한 실제 가동일', '일', 1, 3660),
    'saturated_days': ('포화 상태 가동일', '일', 0, 3660),
    'contained': ('평가 기간 도료 내 VOC', 'kg', 0, 10**9),
    'saturated_mass': ('포화 기간 도료 내 VOC', 'kg', 0, 10**9),
    'release': ('공기방출분율', '%', 0, 100),
    'capture': ('포집률', '%', 0, 100),
    'efficiency': ('정상 장치 제거율', '%', 0, 100),
    'saturated_efficiency': ('포화 기간 장치 제거율', '%', 0, 100),
}


def checked(key, value):
    label, unit, low, high = INPUTS[key]
    if type(value) not in (int, float) or not isfinite(value) or not low <= value <= high:
        raise ValueError(f'{label}의 범위는 {low:g}~{high:g}{unit}입니다.')
    if unit in ('일', '개월', '원'):
        if value != int(value):
            raise ValueError(f'{label}은 정수로 알려주세요.')
        return int(value)
    return value


def replacement_plan(months, delay, cycle, price, initial, monthly):
    if delay > months:
        raise ValueError('설치 전 기간은 평가 기간을 넘을 수 없습니다.')
    # Month offsets are zero based. The first bed is installed at delay.
    first = delay + 1 if delay < months else None
    changes = list(range(delay + cycle + 1, months + 1, cycle))
    schedule = []
    for month in range(1, months + 1):
        new_bed = month == first
        changed = month in changes
        active = month > delay
        schedule.append(dict(month=month, event='초기 충전' if new_bed else '교체' if changed else '가동' if active else '설치 전',
                             replacement=price if changed else 0,
                             initial=initial if new_bed else 0, monthly=monthly if active else 0))
    return dict(cycle=cycle, first=first, changes=changes, schedule=schedule,
                replacement_cost=0 if not changes else None if price is None else price*len(changes),
                initial_cost=0 if not first else initial,
                fixed_cost=0 if not first else None if monthly is None else monthly*(months-delay))


def _activity(fields):
    total, saturated = fields.get('contained'), fields.get('saturated_mass')
    days, saturated_days = fields.get('days'), fields.get('saturated_days')
    if days is not None and saturated_days is not None and saturated_days > days:
        raise ValueError('포화 가동일은 전체 가동일을 넘을 수 없습니다.')
    if saturated is None and total is not None and saturated_days == 0:
        saturated = 0.
    if saturated is None and fields.get('even_activity') and None not in (total, days, saturated_days):
        saturated = total*saturated_days/days
    if total is not None and saturated is not None:
        if saturated > total or saturated_days == 0 and saturated or days == saturated_days and days is not None and saturated != total:
            raise ValueError('포화 기간 VOC와 가동일은 전체 기간 입력과 일치해야 합니다.')
    return total, saturated


def _mass_balance(fields):
    total, saturated = _activity(fields)
    release, capture, efficiency = (fields.get(k) for k in ('release','capture','efficiency'))
    if total is None or release is None:
        return {}
    generated=total*release/100
    result=dict(total=total, saturated_mass=saturated, generated=generated)
    if capture is None or efficiency is None:
        return result
    ideal=generated*control_fraction(capture,efficiency,100)
    result.update(ideal=ideal, ideal_outlet=generated-ideal)
    saturated_efficiency=fields.get('saturated_efficiency')
    if saturated is None or saturated and saturated_efficiency is None:
        return result
    if saturated and saturated_efficiency>efficiency:
        raise ValueError('포화 기간 제거율은 정상 제거율 이하로 알려주세요.')
    saturated_gas=saturated*release/100
    lost=saturated_gas*control_fraction(capture,efficiency-(saturated_efficiency or 0),100)
    result.update(removed=ideal-lost, loss=lost, outlet=generated-ideal+lost)
    return result


def assess(fields):
    for key in INPUTS.keys() & fields.keys():
        checked(key,fields[key])
    mode=fields['mode']
    work={}
    if mode=='cost':
        months, delay = fields.get('months',12), fields.get('delay')
        price=fields.get('replacement',REFERENCE_WON if fields.get('cost_reference') else None)
        if delay is not None:
            work['plans']={side:replacement_plan(months,delay,fields['cycle_'+side],price,fields.get('initial'),fields.get('monthly'))
                           for side in ('a','b') if 'cycle_'+side in fields}
        work.update(months=months,delay=delay,price=price)
    elif mode=='efficiency':
        if periods:=fields.get('periods'):
            intake=fsum(row[0] for row in periods)
            if not intake:
                raise ValueError('비교 기간의 처리장치 유입량이 0보다 커야 합니다.')
            removed=fsum(mass*rate/100 for mass,rate in periods)
            work.update(periods=periods,intake=intake,removed=removed,efficiency=removed/intake*100)
    else:
        work=_mass_balance(fields)
    return work
