"""Endpoint-aware annual plant proxies with explicit year transfer and rounding.

Reported generation intensity is not a validated marginal grid factor. Precision
bounds describe source rounding only. Unknown PM2.5 and actual cost stay None.
"""
from copy import deepcopy
from decimal import Decimal
import math

from .matched_cases import conditional

VERSION='power-actuals-v1'


def _number(v,label,positive=False,maximum=None):
    if (isinstance(v,bool) or not isinstance(v,(int,float)) or not math.isfinite(v) or v<0
            or (positive and v==0) or (maximum is not None and v>maximum)):
        raise ValueError(label+'의 범위·단위를 확인하세요.')
    return v


def precision_bounds(value,quantum=.001):
    """Conservative closed bounds compatible with the published rounding step."""
    _number(value,'원단위');_number(quantum,'반올림 간격',positive=True)
    centre=Decimal(str(value));half=Decimal(str(quantum))/2
    return float(max(Decimal(0),centre-half)),float(centre+half)


def _activity(case,year,service_equivalent,efficiency):
    method=case['method']
    if method=='metered_heat':
        if service_equivalent is not True:raise ValueError('두 난방 구역군의 동일 유효서비스 가정 확인이 필요합니다.')
        result=conditional(case,confirmed=True,service_equivalent=True)
        rows={r['label']:r['value'] for r in result['rows']}
        years={int(r['date'][:4]) for r in case['records']}
        if len(years)!=1:raise ValueError('난방 활동량 기간을 확인하세요.')
        return dict(year=years.pop(),period='43일',electricity_kwh=sum(r['power_kwh'] for r in case['records']),
                    onsite={'NOx':rows['조건부 온사이트 NOx 대체량'],'PM2.5':rows['조건부 온사이트 PM2.5 대체량']},
                    parameters=result['parameters'])
    if method=='metered_shore':
        _number(efficiency,'발전효율',positive=True,maximum=1)
        records=[r for r in case['records'] if type(year) is int and r['year']==year]
        if len(records)!=1:raise ValueError('확보된 연도의 육상전력 기록을 선택하세요.')
        result=conditional(case,confirmed=True,overrides={'generator_efficiency':efficiency})
        row=next(r for r in result['rows'] if r['label']==str(year)+' 기술파일 전용 온사이트 NOx 대체량')
        return dict(year=year,period=str(year)+'년',electricity_kwh=records[0]['shore_kwh'],
                    onsite={'NOx':row['value'],'PM2.5':None},parameters=result['parameters'])
    raise ValueError('동일 경계의 계량 전력 사례가 필요합니다.')


def assess(case,data,plant_ids,*,case_versions,delivery_ratio,confirmed=False,
           year_transfer_confirmed=False,service_equivalent=False,year=2023,generator_efficiency=.9):
    if confirmed is not True:raise ValueError('발전소 전용·공급비·현장 대용계수 가정을 확인하세요.')
    _number(delivery_ratio,'발전량→현장 공급비',positive=True,maximum=1)
    plants={r['id']:r for r in data['plants']['records']}
    if not plant_ids or len(plant_ids)!=len(set(plant_ids)) or set(plant_ids)-set(plants):
        raise ValueError('중복 없이 공개 발전소 실적을 선택하세요.')
    if any(plants[k]['boundary_review_required'] for k in plant_ids):
        raise ValueError('전사 합계·전력/열 배분 검토 대상은 발전소 비교에서 제외합니다.')
    a=_activity(case,year,service_equivalent,generator_efficiency)
    if any(plants[k]['year']!=a['year'] for k in plant_ids) and year_transfer_confirmed is not True:
        raise ValueError('2025년 발전사 원단위를 다른 연도의 활동량에 전용한다는 확인이 필요합니다.')
    energy=_number(a['electricity_kwh'],'계량 전력',positive=True);rows=[]
    for pid in plant_ids:
        plant=plants[pid]
        for pollutant in ('NOx','PM2.5'):
            native=plant['NOx']['intensity_tonnes_gwh'] if pollutant=='NOx' else None
            factor=native['value'] if native is not None else plant['pm25_kg_mwh']
            onsite=a['onsite'][pollutant]
            low=high=upstream=net=net_low=net_high=consumer=None
            if factor is not None:
                _number(factor,'공개 원단위')
                low,high=precision_bounds(factor,plant['rounding_quantum_tonnes_gwh'])
                consumer=factor/1000/delivery_ratio;upstream=energy*consumer
                if onsite is not None:
                    net=onsite-upstream
                    net_low=onsite-energy*high/1000/delivery_ratio
                    net_high=onsite-energy*low/1000/delivery_ratio
            missing=[]
            if factor is None:missing.append('발전소 PM2.5 계수 미확보' if pollutant=='PM2.5' else '원문 NOx 원단위 공란')
            if onsite is None:missing.append('현장 '+pollutant+' 대체 계수 미확보')
            row=dict(plant_id=pid,plant=plant['name'],pollutant=pollutant,activity_year=a['year'],factor_year=plant['year'],
                     period=a['period'],electricity_kwh=energy,onsite_replaced_kg=onsite,
                     generation_kg_mwh=factor,source_intensity=native,
                     consumption_kg_kwh=consumer,upstream_kg=upstream,net_replaced_kg=net,
                     source_rounding_generation_bounds_kg_mwh=[low,high] if low is not None else None,
                     source_rounding_net_bounds_kg=[net_low,net_high] if net_low is not None else None,
                     break_even_consumption_kg_kwh=None if onsite is None else onsite/energy,
                     status='종점별 미산출' if missing else '공개 발전소 원단위 전용·활동/계수 연도·공급비 가정 포함',
                     missing=missing,source_id=plant['source_id'],locator=plant['locator'],
                     temporal_transfer_assumed=plant['year']!=a['year'])
            if any(v is not None and not math.isfinite(v) for v in (consumer,upstream,net,net_low,net_high)):
                raise ValueError('계산 범위를 초과했습니다. 전력·공급비의 단위를 확인하세요.')
            rows.append(row)
    return dict(schema=1,kind='power_actuals_comparison',version=VERSION,case=deepcopy(case),case_name=case['name'],
                activity=deepcopy(a),selected_plants=[deepcopy(plants[k]) for k in plant_ids],rows=rows,
                assumptions=dict(delivery_ratio=delivery_ratio,year_transfer_confirmed=year_transfer_confirmed,
                                 generator_efficiency=generator_efficiency if case['method']=='metered_shore' else None,
                                 service_equivalent=service_equivalent if case['method']=='metered_heat' else None,
                                 status='공급비·효율·동일서비스·발전원 및 연도 전용은 가정'),
                source_versions=deepcopy(data['versions']),case_source_versions=deepcopy(case_versions),
                rounding_interpretation='원문 원단위 반올림만 반영한 보수 경계. 통계 신뢰구간·전체 불확실성 범위가 아님. 현장계수·서비스·급전·공급비의 불확실성은 미포함.',
                formula='현장대체 kg − 계량 kWh × 공개 톤/GWh(수치상 kg/MWh) /1000 /공급비',
                limitations=deepcopy(data['plants']['limitations'])+[
                    'PM2.5 계수 미확보가 NOx 계산까지 막지는 않지만, NOx 결과를 PM2.5·농도·건강편익으로 대신 쓰지 않음.',
                    '양수는 조건부 순대체, 음수는 증가. 개별 발전소 시나리오는 실제 전력 조달·한계 발전소의 식별이 아님.'],
                npv_krw=None,cost_per_kg_krw=None,health_benefit_krw=None,causal_effect_verified=False)
