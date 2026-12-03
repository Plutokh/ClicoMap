"""Cooking exhaust grant priorities, service cycles and evidence boundaries."""

from math import exp, expm1, isclose, isfinite, log


GROUPS = {'bakery': '제과점', 'fryer': '튀김점', 'afternoon': '오후 영업 그룹'}
GROUP_INPUTS = {'shops': ('업소 수', '곳'), 'hours': ('곳당 연간 조리시간', '시간/곳·년'),
                'rate': ('조리 중 PM 발생률', 'g/시간'), 'removed': ('전체 감축률', '%')}
INPUTS = {
    'months_a': ('기준 관리 간격', '개월'), 'months_b': ('대안 관리 간격', '개월'),
    'fresh_pct': ('관리 직후 효율', '%'), 'tested_month': ('효율 측정 시점', '개월'),
    'tested_pct': ('경과 후 효율', '%'), 'inlet_kg': ('연간 장치 유입 질량', 'kg/년'),
    'duct_a': ('덕트 상류 농도', 'mg/m³'), 'duct_b': ('덕트 하류 농도', 'mg/m³'),
    'flow_a': ('덕트 상류 유량', 'm³/시간'), 'flow_b': ('덕트 하류 유량', 'm³/시간'),
    'complaints_a': ('시행 전 민원', '건'), 'complaints_b': ('시행 후 민원', '건'),
    'days_a': ('시행 전 집계 일수', '일'), 'days_b': ('시행 후 집계 일수', '일'),
    'ambient_a': ('시행 전 실외 농도', 'µg/m³'), 'ambient_b': ('시행 후 실외 농도', 'µg/m³'),
}
INPUTS.update({f'{group}_{key}': (f'{title} {label}', unit)
               for group, title in GROUPS.items() for key, (label, unit) in GROUP_INPUTS.items()})
INTEGER_UNITS = {'곳', '건', '일', '개월'}
POSITIVE = {'months_a', 'months_b', 'tested_month', 'days_a', 'days_b', 'flow_a', 'flow_b'}
MODES = {'rank', 'service', 'duct', 'evidence'}
POLLUTANTS = {'PM2.5', 'PM10', 'TSP'}


def _rank(fields):
    groups = list(GROUPS) if fields.get('include_afternoon') else list(GROUPS)[:2]
    rows = {}
    for key in groups:
        n,h,g,e = (fields.get(key+'_'+part) for part in GROUP_INPUTS)
        total = n*h if n is not None and h is not None else None
        saved = total*g*e/100/1000 if None not in (total,g,e) and fields.get('pollutant') else None
        rows[key] = dict(shops=n, hours=total, saved=saved)
    orders = {}
    for metric in ('shops','hours','saved'):
        if all(row[metric] is not None for row in rows.values()):
            ranking = sorted(rows,key=lambda key: -rows[key][metric])
            tiers = []
            for key in ranking:
                if tiers and isclose(rows[key][metric],rows[tiers[-1][0]][metric],rel_tol=1e-12):
                    tiers[-1].append(key)
                else:
                    tiers.append([key])
            orders[metric] = tiers
    return dict(groups=rows, orders=orders)


def _service(fields):
    intervals = (fields.get('months_a'), fields.get('months_b'))
    action = fields.get('action')
    if None in intervals or not action:
        return {}
    if action == 'inspect':
        # Only the inspection interval changes in this branch.
        return {'inspection_delta': 0}
    if action != 'restore':
        raise ValueError('점검과 성능을 복원하는 관리를 구분해 주세요.')
    initial, at, measured = (fields.get(key) for key in ('fresh_pct','tested_month','tested_pct'))
    if None in (initial,at,measured):
        return {}
    if not 0 < measured <= initial <= 100:
        raise ValueError('열화 모형에는 같은 장치의 양수 효율이 필요합니다. 경과 후 효율은 관리 직후 효율 이하여야 합니다.')
    decay = log(initial/measured)/at
    result = {'decay':decay, 'arms':{}}
    for key, months in zip(('a','b'),intervals,strict=True):
        full,tail = divmod(12, months)

        def integrated(length):
            return initial*length if not decay else initial*(-expm1(-decay*length))/decay

        average = (full*integrated(months)+integrated(tail))/12
        load = fields.get('inlet_kg')
        result['arms'][key] = dict(months=months, cycles=int(full), tail=tail,
                                  mean_pct=average, pre_service_pct=initial*exp(-decay*months),
                                  monthly_pct=[initial*exp(-decay*((month-1)%months+1)) for month in range(1,13)],
                                  removed_kg=load*average/100 if load is not None and fields.get('pollutant') else None)
    return result


def _duct(fields):
    rows = {}
    for arm in ('a','b'):
        c,q = (fields.get(key+arm) for key in ('duct_','flow_'))
        rows[arm] = dict(concentration=c, flow=q, mass_g_h=c*q/1000 if c is not None and q is not None else None)
    masses = [row['mass_g_h'] for row in rows.values()]
    paired = fields.get('paired_duct') and fields.get('pollutant') and None not in masses
    delta = masses[0]-masses[1] if paired else None
    return dict(rows=rows, delta=delta, efficiency=100*delta/masses[0] if delta is not None and masses[0]>0 else None)


def _evidence(fields):
    rows = {}
    for arm in ('a','b'):
        count,days,ambient = (fields.get(key+arm) for key in ('complaints_','days_','ambient_'))
        rows[arm] = dict(complaints=count,days=days,ambient=ambient,
                         per_day=count/days if count is not None and days is not None else None)
    a,b = rows.values()
    complaint_change = (a['per_day']-b['per_day'] if fields.get('comparable_complaints')
                        and None not in (a['per_day'],b['per_day']) else None)
    ambient_change = (a['ambient']-b['ambient'] if fields.get('paired_ambient') and fields.get('pollutant')
                      and None not in (a['ambient'], b['ambient']) else None)
    return dict(rows=rows, complaint_change=complaint_change, ambient_change=ambient_change)


def calculate(fields):
    mode = fields.get('mode')
    if mode not in MODES or fields.get('pollutant') not in (None,*POLLUTANTS):
        raise ValueError('검토 항목과 대상 입경을 확인해 주세요.')
    for key in INPUTS.keys() & fields.keys():
        value,unit = fields[key],INPUTS[key][1]
        if (type(value) not in (float,int) or not isfinite(value) or not 0 <= value <= 1e12
                or (unit in INTEGER_UNITS and int(value)!=value)
                or (key in POSITIVE and value==0)
                or (unit=='%' and value>100)
                or (unit=='개월' and value>120)
                or (key.endswith('_hours') and value>8784)):
            raise ValueError(f'{INPUTS[key][0]}에 적용할 {unit} 값을 확인해 주세요.')
    evaluator = {'rank':_rank,'service':_service,'duct':_duct,'evidence':_evidence}[mode]
    return evaluator(fields)
