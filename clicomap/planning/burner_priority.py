"""Allocate equipment replacements within a declared local funding envelope."""

from calendar import isleap, monthrange
from decimal import Decimal
from math import isfinite
import re


KIND = 'burner_priority'
PRIORITIES = {'load':'연간 환산 가동률 순','count':'시비 한도에서 최대 교체 수량'}
SPECIES = ('NOx','CO','PM10','PM2.5','SOx')
SITE_KEYS = re.compile(r'site_(\d+)_(?:capacity|cost|load|m\d+|rate_.+|scheduled|planned|delayed)')


def _number(value,lower,upper,*,integer=False):
    return type(value) in (int,float) and isfinite(value) and lower<=value<=upper and (not integer or value==int(value))


def weighted_load(base,overrides,year):
    if base is None or any(value=='lower_pending' for value in overrides.values()) or overrides and year is None:
        return None
    if not overrides:
        return Decimal(str(base))
    days = 366 if isleap(year) else 365
    total = sum(Decimal(str(overrides.get(month,base)))*monthrange(year,month)[1] for month in range(1,13))
    return total/Decimal(days)


def spend(sites,budget,priority):
    """Allocate whole burners, skipping unaffordable units and retaining rank."""
    ordered = sorted(sites,key=(lambda row:(-row['score'],row['cost'],row['site'])) if priority=='load'
                     else (lambda row:(row['cost'],row['site'])))
    remaining = budget
    allocation = []
    for site in ordered:
        count = min(site['capacity'],remaining//site['cost'])
        cost = count*site['cost']
        allocation.append(dict(site=site['site'],before=remaining,count=count,cost=cost,after=remaining-cost))
        remaining -= cost
    return dict(rows=allocation, count=sum(row['count'] for row in allocation),cost=budget-remaining,remaining=remaining)


def _pollutants(fields,sites,plan,year):
    if plan is None or year is None:
        return {}
    hours = (366 if isleap(year) else 365)*24
    picked = {row['site']:row['count'] for row in plan['rows'] if row['count']}
    effects = {}
    for pollutant in fields.get('pollutants',()):
        rows = []
        for site in sites:
            if site['site'] not in picked:
                continue
            key = f"site_{site['site']}_rate_{pollutant}"
            if key not in fields or site['score'] is None:
                break
            quantity = picked[site['site']]
            equivalent = Decimal(str(site['score']))/100*hours
            rate = Decimal(str(fields[key]))
            rows.append(dict(site=site['site'],quantity=quantity,hours=float(equivalent),rate=float(rate),
                             reduction=float(quantity*equivalent*rate)))
        if len(rows)==len(picked):
            effects[pollutant] = dict(rows=rows,kg=sum(row['reduction'] for row in rows))
    return effects


def assess(fields):
    count,budget,year,priority = (fields.get(key) for key in ('site_count','budget','year','priority'))
    if count is not None and (type(count) is not int or not 1<=count<=12):
        raise ValueError('같이 비교할 공장은 1–12곳으로 알려주세요.')
    if budget is not None and not _number(budget,0,1e12,integer=True):
        raise ValueError('시비 예산을 0–1조 원 범위의 원 단위 정수로 알려주세요.')
    if year is not None and (type(year) is not int or not 1990<=year<=2100):
        raise ValueError('가동률을 평가할 기준연도를 1990–2100년으로 알려주세요.')
    site_ids = {int(match[1]) for key in fields if (match:=SITE_KEYS.fullmatch(key))}
    if site_ids and (min(site_ids)<1 or max(site_ids)>(count or 12)):
        raise ValueError('입력한 공장 번호가 비교 대상 범위를 벗어납니다. 대상 공장 수 또는 번호를 확인해 주세요.')
    common_cost = fields.get('common_cost')
    sites = []
    for site in range(1,(count or max(site_ids,default=0))+1):
        prefix = f'site_{site}_'
        cap,base = (fields.get(prefix+key) for key in ('capacity','load'))
        cost = fields.get(prefix+'cost',common_cost)
        overrides = {month:fields[prefix+f'm{month}'] for month in range(1,13) if prefix+f'm{month}' in fields}
        if cap is not None and not _number(cap,0,10**6,integer=True):
            raise ValueError(f'{site}번 공장의 교체 가능 수량을 0 이상의 정수로 알려주세요.')
        if cost is not None and not _number(cost,1,1e12,integer=True):
            raise ValueError(f'{site}번 공장의 버너 1기당 시비를 0원보다 큰 원 단위 정수로 알려주세요.')
        if any(not _number(value,0,100) for value in (base,*overrides.values()) if value not in (None,'lower_pending')):
            raise ValueError(f'{site}번 공장의 가동률을 0–100% 범위로 알려주세요.')
        if any(not _number(fields[prefix+'rate_'+pollutant],-1e6,1e6) for pollutant in SPECIES if prefix+'rate_'+pollutant in fields):
            raise ValueError(f'{site}번 공장의 정격 직접 배출률 차이를 kg/h로 확인해 주세요.')
        score = weighted_load(base,overrides,year)
        sites.append(dict(site=site,capacity=cap,cost=cost,load=base,
                          overrides={str(month):value for month,value in overrides.items()},score=score))
    delay = fields.get('mode')=='delay'
    carried = fields.get('schedule_from_allocation') if delay else None
    plan = carried['allocation'] if carried else None
    if not delay and count is not None and budget is not None and priority in PRIORITIES and all(
            row['capacity'] is not None and (row['capacity']==0 or row['cost'] is not None and
                                             (priority=='count' or row['score'] is not None)) for row in sites):
        active = [row for row in sites if row['capacity']]
        plan = spend(active,int(budget),priority)
    effects = {} if delay else _pollutants(fields,sites,plan,year)
    for row in sites:
        if row['score'] is not None:
            row['score'] = float(row['score'])
    work = dict(sites=sites,allocation=plan,effects=effects)
    if delay:
        from .burner_schedule import assess as schedule

        view,missing = schedule(fields,sites,plan)
        work.update(schedule=view,schedule_missing=list(missing) if missing else None)
    return work


def next_input(fields,work):
    if fields.get('mode')=='delay':
        return work['schedule_missing'] or ([],None)
    if 'site_count' not in fields:
        return ['site_count'],'함께 비교할 공장 수를 알려주세요. 예를 들어 3곳입니다.'
    if 'budget' not in fields:
        return ['budget'],'이 버너 교체에 쓸 시비 한도를 알려주세요. 예를 들어 시비 4억원입니다.'
    if 'priority' not in fields:
        return ['priority'],'가동률이 높은 공장부터 교체할까요, 예산으로 교체 대수를 최대화할까요?'
    needs_load = fields['priority']=='load' or bool(fields.get('pollutants'))
    if needs_load:
        for site in work['sites']:
            for month,value in site['overrides'].items():
                if value=='lower_pending':
                    return ([f"site_{site['site']}_m{month}"],
                            f"{site['site']}번 공장의 {month}월 최종 가동률은 몇 %인가요? 다른 월의 조건은 유지합니다.")
    if needs_load and 'year' not in fields and (fields.get('pollutants') or any(row['overrides'] for row in work['sites'])):
        return ['year'],'월별 날짜 수와 연간 가동시간을 맞출 기준연도를 알려주세요.'
    if work['allocation'] is None:
        missing = []
        for row in work['sites']:
            keys = ['capacity'] if row['capacity'] is None else []
            if row['capacity']!=0:
                if row['cost'] is None:
                    keys.append('cost')
                if fields['priority']=='load' and row['load'] is None:
                    keys.append('load')
            if keys:
                label = '·'.join({'capacity':'교체 가능 수량(기)','cost':'1기당 시비(원)','load':'평소 가동률(%)'}[key] for key in keys)
                return [f"site_{row['site']}_{key}" for key in keys], f"{row['site']}번 공장의 {label}을 알려주세요."
    if fields.get('pollutants') and work['allocation']:
        for row in work['allocation']['rows']:
            if not row['count']:
                continue
            site = next(site for site in work['sites'] if site['site']==row['site'])
            if site['score'] is None:
                return [f"site_{row['site']}_load"],f"배출 효과에 적용할 {row['site']}번 공장의 평소 가동률을 알려주세요."
            for pollutant in fields['pollutants']:
                key = f"site_{row['site']}_rate_{pollutant}"
                if key not in fields:
                    return [key],(f"{row['site']}번 공장 버너 1기의 정격 {pollutant} 배출률 차이(교체 전 − 후)를 kg/h로 알려주세요. "
                                  '배출이 늘면 음수로 입력합니다.')
    return [],None
