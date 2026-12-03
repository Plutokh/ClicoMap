"""Execution-unit responses: speed-dependent bus EF and equal-heat boiler flows."""
from calendar import isleap
from copy import deepcopy
from datetime import date,timedelta
import math

import pandas as pd

from .vehicle_activity import PROVINCES
from .vehicle_cohorts import emission_factor,deterioration
from clicomap.scenarios.emission_inventory import SPECIES

VERSION='domestic_execution_units_v1'


def _number(value,label,lo,hi):
    if type(value) not in (int,float) or not math.isfinite(value) or not lo<=value<=hi:
        raise ValueError(label+'의 범위·단위를 확인하세요.')
    return float(value)


def window(request):
    start=date.fromisoformat(request['start'])
    if start.isoformat()!=request['start']:raise ValueError('시작일을 YYYY-MM-DD로 알려주세요.')
    end=(pd.Timestamp(start)+pd.DateOffset(years=request['years'])-pd.Timedelta(days=1)).date()
    return start,end


def _factor(factors,month,pollutant,speed):
    matches=[r for r in factors if r['pollutant']==pollutant and r['model_start']<=month<=r['model_end']
        and (speed>=r['speed_min_kmh'] if r['speed_min_inclusive'] else speed>r['speed_min_kmh'])
        and (speed<=r['speed_max_kmh'] if r['speed_max_inclusive'] else speed<r['speed_max_kmh'])]
    if len(matches)!=1:raise ValueError('해당 대형 경유버스 연식·속도의 배출계수가 미지원입니다. 2004-09~2007-12 제작군을 확인하세요.')
    r=matches[0]
    return emission_factor(r['formula'],speed)*r['pm_scale'],r['id']


def boiler_balance(boiler, reference_gas, reference_efficiency, policy_efficiency):
    """Fuel and direct emission mass for equal useful heat from the same fuel."""
    policy_gas = reference_gas*reference_efficiency/policy_efficiency
    detail = []
    for species, before_factor in boiler['reference_kg_per_1000m3'].items():
        after_factor = boiler['policy_kg_per_1000m3'][species]
        before, after = reference_gas*before_factor/1000, policy_gas*after_factor/1000
        detail.append(dict(pollutant=species, reference_kg=before, scenario_kg=after, reduction_kg=before-after,
                           reference_ef_kg_1000m3=before_factor, scenario_ef_kg_1000m3=after_factor))
    return policy_gas,detail


def build(catalog,request):
    """Return per-installed-unit scenarios; quantities/costs are optimized later."""
    start,end=window(request)
    lead=request['lead_days'];active_start=start+timedelta(days=lead)
    vehicle=catalog['vehicle'];boiler=catalog['boiler']
    province=PROVINCES.get(request['region'][:2])
    measured=[r for r in vehicle['daily_distance'] if r['region']==province]
    if request['daily_km'] is None:
        if len(measured)!=1 or type(measured[0]['value']) not in (int,float) or measured[0]['value']<=0:
            raise ValueError('해당 시도의 양의 경유 승합차 주행거리 대용값이 없습니다. 일평균 주행거리(km/대/일)를 알려주세요.')
        daily=_number(measured[0]['value'],'시도 일평균 주행거리',0.001,2000)
        daily_basis='2025 시도·사업용·승합차·경유 측정치 대용'
    else:
        daily=_number(request['daily_km'],'일평균 주행거리',0.001,2000)
        daily_basis='사용자 입력 · 실제 운행자료 검증 전'
    month=request['vehicle_month'] or vehicle['model_month']
    if not isinstance(month,str) or len(month)!=7 or month[4]!='-':raise ValueError('차량 제작연월은 YYYY-MM 형식입니다.')
    date.fromisoformat(month+'-01')
    speed=request['speed_kmh']
    speeds=[20.,30.,40.] if speed is None else [_number(speed,'차량 평균속도',5,120)]
    case_ids=['speed_'+format(v,'g') for v in speeds]
    fuel=_number(request['annual_gas_m3'] if request['annual_gas_m3'] is not None else boiler['annual_reference_m3_assumption'],
        '보일러 기준 연간 연료량',0,1e7)
    efficiency=_number(request['reference_efficiency'] if request['reference_efficiency'] is not None else boiler['reference_efficiency_assumption'],
        '기준 보일러 효율',0.01,1.)
    policy_efficiency=boiler['policy_efficiency_reference']
    if not 0<policy_efficiency<=1:raise ValueError('대안 보일러 효율을 확인하세요.')
    support=vehicle['support']['seoul' if request['region'].startswith('11') else 'other_reference']
    bus_cost=support['grant_krw']+support['maintenance_reserve_krw']
    boiler_cost=boiler['support']['grant_krw']
    yearly=[];remaining=float(vehicle['warranty_km'])
    for year in range(start.year,end.year+1):
        first=max(active_start,date(year,1,1));last=min(end,date(year,12,31))
        days=max(0,(last-first).days+1)
        # No benefit is extrapolated past the supported 3-year/160000km envelope.
        distance=min(days*daily,remaining);remaining-=distance
        yearly.append(dict(year=year,active_days=days,vehicle_km=distance,
            reference_gas_m3=fuel*days/(366 if isleap(year) else 365)))
    scenarios=[];bus_effects={};boiler_effects={};bus_detail=[]
    reference_total=math.fsum(r['reference_gas_m3'] for r in yearly)
    policy_total,boiler_detail = boiler_balance(boiler,reference_total,efficiency,policy_efficiency)
    for detail in boiler_detail:
        detail.update(basis=boiler['evidence'],source_id=boiler['source_id'],locator=boiler['locator'])
    for case_id,speed in zip(case_ids,speeds):
        values={s:None for s in SPECIES}
        for species in ('NOx','PM2.5'):
            ef,factor_id=_factor(vehicle['road_factors'],month,species,speed)
            source_fraction=vehicle['device_fraction']['NOx' if species=='NOx' else 'PM2_5']
            base=math.fsum(r['vehicle_km']*ef*deterioration('bus_large','diesel',month,r['year'],species)/1000 for r in yearly)
            alt=base*(1-source_fraction);values[species]=base-alt
            bus_detail.append(dict(case_id=case_id,pollutant=species,reference_kg=base,scenario_kg=alt,
                reduction_kg=base-alt,weighted_ef_g_km=ef,device_fraction=source_fraction,factor_id=factor_id,
                basis='공개 속도함수·열화규칙×전용 주행량×인증시험 기준 시나리오. 실제 도로 효율 미검증'))
        bus_effects[case_id]=values
        boiler_effects[case_id]={s:next((r['reduction_kg'] for r in boiler_detail if r['pollutant']==s),None) for s in SPECIES}
        scenarios.append(dict(id=case_id,label=f'차량 {speed:g}km/h '+('검토 가정' if request['speed_kmh'] is None else '사용자 입력'),
            speed_kmh=speed,probability=None,basis='명시한 고정속도 스트레스 경우. 관측 분포·신뢰구간 아님'))
    actions=[]
    for key,name,pool,cost,effects in [('bus_pm_nox',vehicle['label'],'eligible_buses',bus_cost,bus_effects),
                                      ('lng_boiler',boiler['label'],'eligible_boilers',boiler_cost,boiler_effects)]:
        count=request['bus_capacity' if key=='bus_pm_nox' else 'boiler_capacity']
        cap=int(request['budget_krw']//cost) if count is None else count
        actions.append(dict(id=key,name=name,pool=pool,capacity=cap,public_cost_krw=cost,effects_kg=effects,
            capacity_basis='예산이 허용하는 물량을 가용물량으로 놓은 검토 가정 · 관내 대상 미확보' if count is None else '사용자가 제시한 지원 가능·시공 가능 상한 · 현장 검증 전',
            eligibility_verified=False))
    total_vkt=math.fsum(r['vehicle_km'] for r in yearly)
    return dict(version=VERSION,actions=actions,scenarios=scenarios,yearly_unit_activity=yearly,
        bus_detail=bus_detail,boiler_detail=boiler_detail,
        extra_filterable_pm_total_kg=reference_total*boiler['extra_filterable_pm_total']['reference']/1000-policy_total*boiler['extra_filterable_pm_total']['policy']/1000,
        reference_total_gas_m3=reference_total,scenario_total_gas_m3=policy_total,unit_vehicle_vkt_km=total_vkt,
        driving_clipped_at_warranty=total_vkt<sum(r['active_days']*daily for r in yearly)-1e-7,
        resolved=dict(daily_km=daily,daily_basis=daily_basis,source_distance_row=deepcopy(measured[0]) if measured else None,
            vehicle_month=month,speeds_kmh=speeds,annual_reference_gas_m3=fuel,reference_efficiency=efficiency,
            policy_efficiency=policy_efficiency,lead_days=lead,active_start=active_start.isoformat(),support=deepcopy(support)),
        unsupported={s:'연결한 두 실행 경로의 해당 물질 계수·현장 질량 또는 반응 자료 미확보' for s in SPECIES if all(a['effects_kg'][case_ids[0]][s] is None for a in actions)})
