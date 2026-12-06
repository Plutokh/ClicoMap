"""Compare monthly records and conditional design estimates at the same outlet."""

from decimal import Decimal
from math import isfinite


IDENTITY = ('시설','배출구')
OBSERVATIONS = ('before_kg','after_kg','before_tonnes','after_tonnes')


def calendar_months(window):
    if window is None:
        return []
    if not isinstance(window,list) or len(window)!=2:
        raise ValueError('비교 시작월과 종료월을 알려주세요.')
    positions = []
    for value in window:
        year,month = map(int,value.split('-'))
        if not 2000<=year<2100 or not 1<=month<=12 or value!=f'{year:04d}-{month:02d}':
            raise ValueError('비교 기간을 연도와 월로 알려주세요.')
        positions.append(year*12+month-1)
    if positions[0]>positions[1]:
        raise ValueError('비교 종료월은 시작월과 같거나 이후여야 합니다.')
    return [f'{month//12:04d}-{month%12+1:02d}' for month in range(positions[0],positions[1]+1)]


def _numeric(value, *, signed=False):
    if type(value) not in (int,float) or not isfinite(value) or not (-1e12 if signed else 0)<=value<=1e12:
        raise ValueError('월별 배출량·처리량과 설계 감축계수의 값, 단위를 확인해 주세요.')
    return Decimal(str(value))


def _design_state(fields):
    checks = {}
    for item in IDENTITY:
        left,right = [fields['identity'].get(side,{}).get(item) for side in ('design','observed')]
        checks[item] = None if not left or not right else left.casefold()==right.casefold()
    checks['공정·측정 기준'] = fields['same_basis']
    return checks


def assess(fields):
    checks = _design_state(fields)
    compatible = all(value is True for value in checks.values()) and bool(fields['pollutant'])
    months = calendar_months(fields['window'])
    if not months:
        months = sorted(fields['measured'].keys() | fields['activity'].keys())
        for label in months:
            calendar_months([label,label])
    low = high = None
    if (limits:=fields['factor']) is not None:
        if not isinstance(limits,list) or len(limits)!=2:
            raise ValueError('설계 감축계수는 kg/톤 단위의 값 또는 범위로 알려주세요.')
        low,high = [_numeric(value,signed=True) for value in limits]
        if low>high:
            raise ValueError('설계 감축계수의 낮은 값부터 높은 값까지 알려주세요.')
    load_limits = fields['design_load']
    if load_limits is not None:
        if not isinstance(load_limits,list) or len(load_limits)!=2:
            raise ValueError('설계계수를 적용할 월 처리량 범위를 톤/월 단위로 알려주세요.')
        load_limits = [_numeric(value) for value in load_limits]
        if load_limits[0]>load_limits[1]:
            raise ValueError('설계 처리량을 낮은 값부터 높은 값까지 알려주세요.')
    observed, modeled, rows = [], [], []
    for month in months:
        values = {key:_numeric(value) for key,value in fields['measured'].get(month,{}).items()}
        if not values.keys()<=set(OBSERVATIONS):
            raise ValueError('실측 월의 전후 배출량과 처리량을 구분해 주세요.')
        a,b,p,q = (values.get(key) for key in OBSERVATIONS)
        activity = _numeric(fields['activity'][month]) if month in fields['activity'] else None
        change = None
        if fields['pollutant'] and a is not None and b is not None:
            change = a-b
            observed.append(change)
        conditional = None
        load_ok = None if activity is None or load_limits is None else load_limits[0]<=activity<=load_limits[1]
        if (fields['estimate'] and compatible and low is not None and activity is not None
            and load_ok and a is None and b is None):
            conditional = [activity*low,activity*high]
            modeled.append(conditional)
        rows.append(dict(month=month,before_kg=a,after_kg=b,before_tonnes=p,after_tonnes=q,
                         before_intensity=a/p if a is not None and p else None,
                         after_intensity=b/q if b is not None and q else None,
                         same_throughput=None if p is None or q is None else p==q,
                         observed=change,estimate_activity=activity,conditional=conditional,estimate_load_ok=load_ok))
    sums = [sum(row[i] for row in modeled) for i in (0,1)] if modeled else None
    actual = sum(observed) if observed else None
    full = bool(fields['window']) and len(observed)+len(modeled)==len(months)
    combined = [actual+value for value in sums] if full and sums is not None and actual is not None else None

    def serial(value):
        if isinstance(value,Decimal):
            return float(value)
        if isinstance(value,list):
            return [serial(item) for item in value]
        if isinstance(value,dict):
            return {key:serial(item) for key,item in value.items()}
        return value

    return serial(dict(checks=checks,compatible=compatible,rows=rows,actual=actual,conditional=sums,combined=combined,
                       observed_months=len(observed),estimated_months=len(modeled),unresolved=len(months)-len(observed)-len(modeled)))
