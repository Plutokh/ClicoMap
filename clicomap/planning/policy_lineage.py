"""Compare the declared lineage of activity and air-quality results."""

from collections import deque
from datetime import date
from math import isfinite


SIDES = ('fuel', 'air')
IDENTITY = {'project':'사업 ID', 'baseline':'미시행 시나리오 ID', 'policy':'시행 시나리오 ID',
            'period':'평가 기간', 'version':'연료 활동량 자료 버전'}
DIFFERENCE = ('before', 'after')
STAGES = {
    'activity':'연료 활동량', 'emission':'직접 배출', 'concentration':'지역 대기농도',
    'exposure':'인구 노출', 'health':'건강 영향', 'cost':'사업·연료 비용', 'economics':'경제성',
}
DOWNSTREAM = {
    'activity':('emission','cost'), 'emission':('concentration',), 'concentration':('exposure',),
    'exposure':('health',), 'health':('economics',), 'cost':('economics',), 'economics':(),
}
CHANGES = {
    'fuel':('연료 사용량·활동량',('activity',)), 'factor':('배출계수',('emission',)),
    'weather':('기상·대기화학',('concentration',)), 'population':('인구 자료',('exposure',)),
    'incidence':('기저 발생률·건강반응',('health',)), 'price':('연료·사업 단가',('cost',)),
    'valuation':('화폐가치·할인율',('economics',)),
}


def descendants(initial):
    queue = deque(initial)
    found = set(queue)
    while queue:
        for child in DOWNSTREAM[queue.popleft()]:
            if child not in found:
                found.add(child)
                queue.append(child)
    return [key for key in STAGES if key in found]


def _check_period(period):
    if period is None:
        return
    if len(period)!=2 or not all(isinstance(value,str) and len(value)==10 for value in period):
        raise ValueError('평가 시작일과 종료일을 확인해 주세요.')
    try:
        start,end = map(date.fromisoformat,period)
    except ValueError:
        raise ValueError('평가 시작일과 종료일을 실제 달력 날짜로 입력해 주세요.') from None
    if end < start:
        raise ValueError('평가 종료일이 시작일보다 빠릅니다.')


def _difference(values):
    if not all(key in values for key in DIFFERENCE):
        return None
    return values['before']-values['after']


def assess(identity, numbers, change, fixed_plan):
    """Use only the supplied values. No cross-unit or causal effect is inferred."""
    for side in SIDES:
        _check_period(identity[side].get('period'))
    for value in numbers.values():
        if type(value) not in (float,int) or not isfinite(value) or not 0<=value<=1e15:
            raise ValueError('입력한 값과 단위를 확인해 주세요. 0 이상의 수치 한 개가 필요합니다.')
    checks = []
    for key,label in IDENTITY.items():
        fuel,air = (identity[side].get(key) for side in SIDES)
        match = None if fuel is None or air is None else fuel==air
        checks.append(dict(key=key,label=label,fuel=fuel,air=air,match=match))
    fuel = {r:numbers['fuel_'+r] for r in DIFFERENCE if 'fuel_'+r in numbers}
    air = {r:numbers['air_'+r] for r in DIFFERENCE if 'air_'+r in numbers}
    fuel_delta = _difference(fuel)
    factor = numbers.get('factor')
    direct = None if fuel_delta is None or factor is None else fuel_delta*factor/1000
    roots = sorted({stage for key in change for stage in CHANGES[key][1]})
    possible_roots = roots
    if 'price' in change:
        if fixed_plan is False:
            roots = ['activity',*roots]
            possible_roots = roots
        elif fixed_plan is None:
            possible_roots = ['activity',*roots]
    return dict(checks=checks, matched=sum(row['match'] is True for row in checks),
                mismatched=sum(row['match'] is False for row in checks),
                fuel_delta=fuel_delta, direct_kg=direct, air_delta=_difference(air),
                affected=descendants(roots), potential=descendants(possible_roots))
