"""Explicit power boundary scenarios and bounded part-load fuel integration.

No inferred national/marginal grid factor, annual dispatch profile or NOx load
response. SFOC is interpolated piecewise; multiplying it by load makes fuel use
nonlinear. Source points are engineering reference data, not field observations.
"""
from bisect import bisect_left
from copy import deepcopy
import math

from .matched_cases import conditional

VERSION='energy-profiles-v1'


def _number(value,label,*,positive=False,maximum=None):
    if (isinstance(value,bool) or not isinstance(value,(float,int)) or not math.isfinite(value)
            or value<0 or (positive and value==0) or (maximum is not None and value>maximum)):
        raise ValueError(label+'의 유한한 범위·단위를 확인하세요.')
    return value


def consumption_factor(profile,pollutant,delivery_ratio):
    """kg/MWh of source generation -> kg/kWh delivered, applying losses once."""
    _number(delivery_ratio,'발전량→현장 공급비',positive=True,maximum=1)
    key={'NOx':'nox_kg_mwh','PM2.5':'pm25_kg_mwh'}[pollutant]
    return _number(profile[key],'발전원 계수')/1000/delivery_ratio


def compare_power(case,data,profile_ids,*,delivery_ratio,confirmed=False,
                  service_equivalent=False,year=2023,generator_efficiency=.9):
    if confirmed is not True:raise ValueError('발전원 대용·공급비 가정과 경계를 확인하세요.')
    _number(delivery_ratio,'발전량→현장 공급비',positive=True,maximum=1)
    profiles={r['id']:r for r in data['power']['factors']}
    if not profile_ids or len(set(profile_ids))!=len(profile_ids) or set(profile_ids)-set(profiles):
        raise ValueError('중복 없이 확보된 발전원 계수를 선택하세요.')
    if any(profiles[k]['chp_allocation_unresolved'] for k in profile_ids):
        raise ValueError('열병합의 전력·열 배분이 미확정되어 이 비교에서 제외합니다.')
    method=case['method'];rows=[];missing=[]
    if method not in ('metered_heat','metered_shore'):
        raise ValueError('계량 전력과 대응 활동량이 있는 사례만 지원합니다.')
    kwargs=dict(confirmed=True,service_equivalent=service_equivalent)
    if method=='metered_shore':
        _number(generator_efficiency,'축→전기효율',positive=True,maximum=1)
        kwargs['overrides']={'generator_efficiency':generator_efficiency}
    legacy=conditional(case,**kwargs)
    if not legacy['rows']:raise ValueError('난방 구역군의 동일 유효서비스 가정 확인이 필요합니다.')
    if method=='metered_heat':
        energy=sum(r['power_kwh'] for r in case['records']);period='43일'
        pairs=[('NOx','조건부 온사이트 NOx 대체량'),('PM2.5','조건부 온사이트 PM2.5 대체량')]
    else:
        records=[r for r in case['records'] if type(year) is int and r['year']==year]
        if len(records)!=1:raise ValueError('확보된 나라호 연도를 선택하세요.')
        energy=records[0]['shore_kwh'];period=str(year)+'년'
        pairs=[('NOx',str(year)+' 기술파일 전용 온사이트 NOx 대체량')]
        missing.append('선박 PM2.5 현장·동일부하 계수: 순PM2.5·농도·건강편익 미산출')
    lookup={r['label']:r for r in legacy['rows']}
    for pollutant,key in pairs:
        onsite=lookup[key]['value']
        for pid in profile_ids:
            profile=profiles[pid];factor=consumption_factor(profile,pollutant,delivery_ratio)
            upstream=energy*factor
            rows.append(dict(profile_id=pid,profile=profile['label'],pollutant=pollutant,period=period,
                             electricity_kwh=energy,onsite_replaced_kg=onsite,upstream_kg=upstream,
                             net_replaced_kg=None if onsite is None else onsite-upstream,
                             break_even_consumption_kg_kwh=None if onsite is None else onsite/energy,
                             generation_kg_mwh=profile[{'NOx':'nox_kg_mwh','PM2.5':'pm25_kg_mwh'}[pollutant]],
                             consumption_kg_kwh=factor,source_id=profile['source_id'],locator=profile['locator'],
                             status='발전원 전용·서비스·효율·공급비 가정 포함'))
    return dict(schema=1,kind='energy_power_comparison',version=VERSION,case_id=case['id'],case_name=case['name'],
                period=period,rows=rows,missing=missing,
                assumptions=dict(delivery_ratio=delivery_ratio,delivery_ratio_status='사용자 가정',
                                 generator_efficiency=generator_efficiency if method=='metered_shore' else None,
                                 generator_efficiency_status='사용자 가정' if method=='metered_shore' else None,
                                 service_equivalent=service_equivalent if method=='metered_heat' else None,
                                 profile_ids=list(profile_ids),grid_selection_status='발전원 대용 시나리오'),
                onsite_parameters=deepcopy(legacy['parameters']),source_versions=deepcopy(data['versions']),
                case=deepcopy(case),case_source_versions=None,formula='현장대체 kg − 계량 kWh × (원문 kg/MWh /1000 /공급비)',
                limitations=deepcopy(data['power']['limitations'])+[
                    '양수는 조건부 배출 질량 순대체, 음수는 증가. 시나리오 차이는 통계적 신뢰구간이 아님.',
                    '서로 다른 배출 위치·오염물질의 질량을 건강편익으로 환산하지 않음. 에너지비·설치비·운영비는 이 계산으로 새로 확정되지 않음.'],
                npv_krw=None,cost_per_kg_krw=None,health_benefit_krw=None,causal_effect_verified=False)


def interpolate_sfoc(curve,load):
    _number(load,'부하율',positive=True,maximum=1)
    lower,upper=curve['operating_domain']
    if not lower<=load<=upper:
        raise ValueError('제조사 기본 적용범위25~100% 밖입니다. 외삽 대신 같은 저부하 실측이 필요합니다.')
    points=curve['points'];xs=[p['load_fraction'] for p in points]
    ys=[p['sfoc_g_shaft_kwh'] for p in points]
    if xs!=sorted(set(xs)) or any(not math.isfinite(x) or x<=0 for x in xs+ys):
        raise ValueError('제조사 부하곡선 자료를 확인하세요.')
    i=bisect_left(xs,load)
    if i==len(xs) or (i==0 and xs[0]!=load):raise ValueError('곡선 자료 범위 밖입니다.')
    if xs[i]==load:return ys[i]
    return ys[i-1]+(ys[i]-ys[i-1])*(load-xs[i-1])/(xs[i]-xs[i-1])


def integrate_fuel(curve,segments,*,rated_shaft_kw,efficiency,fuel_density_kg_l,fuel_price_krw_l,
                   confirmed=False):
    if confirmed is not True:raise ValueError('시간별 운전 입력·제조사 전용 가정을 확인하세요.')
    _number(rated_shaft_kw,'정격축출력',positive=True)
    _number(efficiency,'축→전기효율',positive=True,maximum=1)
    _number(fuel_density_kg_l,'연료밀도',positive=True)
    _number(fuel_price_krw_l,'연료가격')
    if not segments:raise ValueError('부하별 가동시간이 필요합니다.')
    rows=[]
    for s in segments:
        h=_number(s['hours'],'가동시간',positive=True);load=s['load_fraction']
        sfoc=interpolate_sfoc(curve,load);shaft=rated_shaft_kw*load*h
        kg=shaft*sfoc/1000;litres=kg/fuel_density_kg_l
        rows.append(dict(hours=h,load_fraction=load,sfoc_g_shaft_kwh=sfoc,shaft_kwh=shaft,
                         electric_kwh=shaft*efficiency,fuel_kg=kg,fuel_l=litres,
                         fuel_cost_krw=litres*fuel_price_krw_l))
    if any(not math.isfinite(v) for r in rows for v in r.values()):
        raise ValueError('계산 범위를 초과했습니다. 단위와 운전값을 확인하세요.')
    totals={k:math.fsum(r[k] for r in rows) for k in ('hours','shaft_kwh','electric_kwh','fuel_kg','fuel_l','fuel_cost_krw')}
    flat_kg=totals['shaft_kwh']*interpolate_sfoc(curve,1.)/1000
    return dict(schema=1,kind='part_load_fuel',version=VERSION,rows=rows,totals=totals,
                constant_full_load_sfoc_fuel_kg=flat_kg,additional_fuel_vs_constant_kg=totals['fuel_kg']-flat_kg,
                assumptions=dict(rated_shaft_kw=rated_shaft_kw,efficiency=efficiency,
                                 fuel_density_kg_l=fuel_density_kg_l,fuel_price_krw_l=fuel_price_krw_l,
                                 segments=deepcopy(segments),status='사용자 운전 시나리오·제조사 기준성능 전용'),
                curve_source=deepcopy(curve),source_versions={},
                formula='Σ[정격 kW축 × 부하율 × 시간 × 구간보간 SFOC g/kWh축 /1000]',
                limitations=deepcopy(curve['conditions'])+[
                    '연비를 구간별 선형 보간한 뒤 부하와 곱하므로 연료량은 부하의 단순비례식이 아님. NOx·PM 부하반응은 미확보.',
                    '가동시간·부하·효율·밀도·단가는 사용자 가정. 계량된 동일 서비스·연간 운전표가 없으면 실제 연간 절감·전체 운영비로 해석할 수 없음.'],
                nox_kg=None,pm25_kg=None,npv_krw=None,health_benefit_krw=None,causal_effect_verified=False)


def nara_curve_coverage(curve,*,electric_kw=130.,rated_shaft_kw=805.,efficiency=.94):
    _number(electric_kw,'정박전력',positive=True)
    _number(rated_shaft_kw,'주발전기 정격',positive=True)
    _number(efficiency,'발전효율',positive=True,maximum=1)
    load=electric_kw/efficiency/rated_shaft_kw
    lower,upper=curve['operating_domain']
    return dict(load_fraction=load,in_domain=lower<=load<=upper,
                fuel_l_h=None,matched_engine_verified=False,
                assumptions=dict(electric_kw=electric_kw,rated_shaft_kw=rated_shaft_kw,efficiency=efficiency),
                reason='주발전기805kW·효율0.94 전용 검토. 정박용 별도 발전기 ID·사양 미확인. 25% 미만은 제조사 표 외삽 불가.')
