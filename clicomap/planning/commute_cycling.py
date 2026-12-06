"""Scoped commuter bus and cycling comparisons with independent weather evidence."""

from datetime import date
from functools import lru_cache
from hashlib import sha256
import json
from math import isfinite
from pathlib import Path


REFERENCE = Path(__file__).resolve().parents[2]/'data/commute_cycling/2026-11-22/daejeon-reference.json'
REFERENCE_SHA = 'acdb33aea9851002cb2c292ddbe097727b6b375ef0db18abf4e7546e987455e8'
ARMS = {'bus':'버스 증차','bike':'사업장 자전거'}
PREVIOUS = {'car':'승용차','walk':'도보','transit':'대중교통','other':'그 밖의 수단'}
FIELDS = {
    'budget':('공통 예산','원'), 'bus_cost':('버스 증차 지출','원'), 'bike_cost':('사업장 자전거 지출','원'),
    'bike_rentals':('계획 기간 자전거 이용','회'),
    'bus_replaced':('증차로 대체한 승용차 통행','건'), 'bike_replaced':('자전거로 대체한 승용차 통행','건'),
    'workdays':('해당 월 실제 근무일','일'), 'wet_days':('근무일 중 비 온 날','일'),
    'dry_rides':('비 없는 날 하루 자전거 이용','건/일'), 'wet_retained':('비 온 날 이용 유지율','%'),
    'survey':('유효 조사 통행','인통행'),
    **{'prior_'+key:(label+'에서 전환한 통행','인통행') for key,label in PREVIOUS.items()},
    'occupancy':('전환 전 승용차 평균 탑승','명/대'), 'trip_km':('대체 차량통행당 회피 거리','km/건'),
    'car_factor':('승용차 배출계수','g/km'), 'bus_car_km':('증차안 회피 승용차 주행','km'),
    'bus_added_km':('증차안 추가 버스 주행','km'), 'bus_factor':('버스 배출계수','g/km'),
}
MONTH_FIELDS = ('workdays','wet_days','dry_rides','wet_retained')
SURVEY_FIELDS = ('survey',*('prior_'+key for key in PREVIOUS))
EMISSION_FIELDS = ('occupancy','trip_km','car_factor','bus_car_km','bus_added_km','bus_factor')
INTEGER = {'bike_rentals','bus_replaced','bike_replaced','workdays','wet_days',*SURVEY_FIELDS}


@lru_cache(maxsize=1)
def references():
    raw=REFERENCE.read_bytes()
    if sha256(raw).hexdigest()!=REFERENCE_SHA:
        raise ValueError('대전 공개 참고자료의 지문을 확인해 주세요.')
    return json.loads(raw)


def n(value):
    return f'{value:,.5f}'.rstrip('0').rstrip('.') if value==0 or abs(value)>=.00001 else f'{value:.5g}'


def validate(key,value):
    low=1 if key=='occupancy' else 0
    high=31 if key in ('workdays','wet_days') else 100 if key=='wet_retained' else 1e13
    if type(value) not in (int,float) or not isfinite(value) or not low<=value<=high or key in INTEGER and int(value)!=value:
        raise ValueError(FIELDS[key][0]+f' 값을 {low:g}~{high:g} {FIELDS[key][1]} 범위에서 확인해 주세요.')


def _record(label,value,unit,formula):
    value=0 if value==0 else value
    return dict(label=label,value=value,unit=unit,expression=f'{formula} = {n(value)} {unit}')


def _costs(fields, data):
    costs = {key:fields.get(key+'_cost') for key in ARMS}
    if fields.get('cost_reference') and costs['bike'] is None and 'bike_rentals' in fields:
        costs['bike']=fields['bike_rentals']*data['tashu'][fields['cost_reference']]['cost_per_rental']
    return costs


def comparison(fields,data):
    """Apply the same cap to fixed-size independent alternatives."""
    costs = _costs(fields,data)
    limit = fields.get('budget')
    proof, rows, missing, feasible = [], [], [], []
    known_scope = bool(fields.get('period'))
    proxy_cost = fields.get('cost_reference') and 'bike_cost' not in fields
    aligned_costs = not proxy_cost or fields.get('operating_scope') is True
    if not known_scope:
        missing.append('period')
    if limit is None:
        missing.append('budget')
    if not aligned_costs:
        missing.append('bike_project_cost' if fields.get('operating_scope') is False else 'operating_scope')
    for key,label in ARMS.items():
        cost, count = costs[key],fields.get(key+'_replaced')
        reference = key=='bike' and fields.get('cost_reference') and fields.get('bike_cost') is None
        remaining = limit-cost if limit is not None and cost is not None and known_scope and aligned_costs else None
        rows.append({'대안':label,'지출(원)':cost,'지출 근거':'타슈 도시 평균 대용' if reference else '사용자 입력' if cost is not None else '미입력',
                     '한도 잔여(원)':remaining,'대체 차량통행(건)':count})
        if cost is None:
            missing.append('bike_rentals' if reference else key+'_cost')
        if not known_scope:
            continue
        if cost is not None and reference:
            unit = data['tashu'][fields['cost_reference']]['cost_per_rental']
            proof.append(_record(label+' 운영비 대용',cost,'원',f"{n(fields['bike_rentals'])} × {n(unit)}"))
        if remaining is not None:
            proof.append(_record(label+' 예산 잔여',remaining,'원',f'{n(limit)} − {n(cost)}'))
            if remaining>=0:
                feasible.append(key)
    complete_budget = known_scope and aligned_costs and limit is not None and all(cost is not None for cost in costs.values())
    if complete_budget:
        missing.extend(key+'_replaced' for key in feasible if key+'_replaced' not in fields)
    best = []
    if complete_budget and not missing and feasible:
        best = [key for key in feasible if fields[key+'_replaced']==max(fields[arm+'_replaced'] for arm in feasible)]
    if known_scope and all(arm+'_replaced' in fields for arm in ARMS):
        bus,bike = (fields[key+'_replaced'] for key in ARMS)
        proof.append(_record('대체 통행 차이 · 자전거 − 증차',bike-bus,'건',f'{n(bike)} − {n(bus)}'))
    return dict(outputs=proof,comparison=rows,missing=missing,feasible=feasible,best=best,complete_budget=complete_budget)


def rain_observation(month, data, weekdays=False):
    """Use published numeric measurements only. Missing cells may be wet or dry."""
    values=data['daily_precipitation_mm'].get(month)
    if values is None:
        return None
    year,num=map(int,month.split('-'))
    selected=[value for day,value in enumerate(values,1) if not weekdays or date(year,num,day).weekday()<5]
    wet=sum(value is not None and value>=1 for value in selected)
    unknown=sum(value is None for value in selected)
    return dict(days=len(selected),wet=wet,unknown=unknown,dry=len(selected)-wet-unknown,weekdays=weekdays)


def weather_month(month,fields,data):
    days,wet,base,retained = (fields.get(key) for key in MONTH_FIELDS)
    proxy = bool(fields.get('station_weekdays'))
    observed = rain_observation(month,data,weekdays=proxy)
    wet_bounds = [wet,wet] if wet is not None else None
    if proxy and observed is not None:
        if days is not None or wet is not None:
            raise ValueError('실제 근무일·강수일을 입력했으면 해당 값을 적용하세요. 관측소 평일 대용과는 한 가지만 선택해 주세요.')
        days=observed['days']
        wet_bounds=[observed['wet'],observed['wet']+observed['unknown']]
    missing=[key for key,value in zip(MONTH_FIELDS,(days,wet_bounds,base,retained)) if value is None]
    if days is not None and wet_bounds is not None and wet_bounds[1]>days:
        raise ValueError('비 온 근무일은 해당 월 근무일을 넘을 수 없습니다.')
    if days is not None and days>len_calendar(month):
        raise ValueError('실제 근무일은 달력 일수를 넘을 수 없습니다.')
    proof=[]
    if not missing:
        potential = days*base
        proof.append(_record('모두 비가 없을 때 이용',potential,'건',f'{n(days)} × {n(base)}'))
        for k,label in [(wet_bounds[1],'강수 반영 하한'),(wet_bounds[0],'강수 반영 상한')] if wet_bounds[0]!=wet_bounds[1] else [(wet_bounds[0],'강수 반영 월 이용')]:
            actual=base*((days-k)+k*retained/100)
            proof.append(_record(label,actual,'건',f'{n(base)} × [({n(days)} − {n(k)}) + {n(k)} × {n(retained)}%]'))
        if len(proof)==2:
            proof.append(_record('비가 없을 때와의 차이',proof[1]['value']-potential,'건',f"{n(proof[1]['value'])} − {n(potential)}"))
    return dict(month=month,observed=observed,days=days,wet=wet_bounds,proxy=proxy,outputs=proof,missing=missing)


def len_calendar(month):
    from calendar import monthrange

    return monthrange(*map(int,month.split('-')))[1]


def prior_modes(fields):
    total = fields.get('survey')
    counts = {key:fields['prior_'+key] for key in PREVIOUS if 'prior_'+key in fields}
    known = sum(counts.values())
    if total is not None and known>total:
        raise ValueError('이전 이동수단별 통행 합계가 유효 조사 통행보다 큽니다.')
    if len(counts)==len(PREVIOUS) and total is not None and known<total:
        raise ValueError('수단별 통행 합계와 유효 조사 통행을 맞춰 주세요. 응답이 비어 있으면 미분류 범위로 남길 수 있습니다.')
    rows = [{'이전 수단':label,'확인한 통행':counts.get(key),'비중(%)':100*counts[key]/total if total and key in counts else None}
            for key,label in PREVIOUS.items()]
    if total is not None and len(counts)<len(PREVIOUS):
        rows.append({'이전 수단':'미입력 수단의 합계','확인한 통행':total-known,'비중(%)':100*(total-known)/total if total else None})
    missing = ['survey'] if total is None else [key for key in ('prior_car','prior_walk') if key not in fields]
    proof = [_record(PREVIOUS[key]+'에서 바뀐 통행 비중',100*value/total,'%',f'{n(value)} ÷ {n(total)} × 100')
             for key,value in counts.items() if total]
    return dict(survey=rows,missing=missing,outputs=proof)


def emissions(fields):
    """Track displaced passenger-car km and added bus km for the selected pollutant."""
    prior_modes(fields)
    species,period = fields.get('species'),fields.get('period')
    missing = [name for name,value in (('period',period),('species',species)) if not value]
    bike = [key for key in ('prior_car','occupancy','trip_km','car_factor') if key not in fields]
    bus = [key for key in ('bus_car_km','bus_added_km','car_factor','bus_factor')
           if key not in fields and not (key=='bus_factor' and fields.get('bus_added_km')==0)]
    proof=[]
    focus=fields.get('emission_focus','both')
    if not missing and not bike and focus in ('bike','both'):
        previous,occupancy,trip,rate = (fields[key] for key in ('prior_car','occupancy','trip_km','car_factor'))
        km=previous/occupancy*trip
        proof.extend([_record('자전거안 회피 승용차 거리',km,'km',f'{n(previous)} ÷ {n(occupancy)} × {n(trip)}'),
                      _record('자전거안 회피 '+species,km*rate/1000,'kg',f'{n(km)} × {n(rate)} ÷ 1,000')])
    if not missing and not bus and focus in ('bus','both'):
        car, added, rate = (fields[key] for key in ('bus_car_km','bus_added_km','car_factor'))
        bus_rate=fields.get('bus_factor',0)
        proof.append(_record('증차안 순감축 '+species,(car*rate-added*bus_rate)/1000,'kg',
                             f'({n(car)} × {n(rate)} − {n(added)} × {n(bus_rate)}) ÷ 1,000'))
    needed = bike if focus=='bike' else bus if focus=='bus' else [*bike,*bus]
    return dict(outputs=proof,missing=list(dict.fromkeys([*missing,*needed])))
