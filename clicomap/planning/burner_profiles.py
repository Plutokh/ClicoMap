"""Measured outlet cohorts and service-equivalent heating counterfactuals.

Fuel demand varies inversely with an explicitly assumed thermal efficiency.
Emission factors remain cohort constants: this is not a validated combustion
load curve. Field heat-pump meters are never mixed with household model loads.
"""
from copy import deepcopy
import math

from .combustion import grid_catalog
from .power_actuals import precision_bounds

VERSION='burner-profiles-v1'


def _number(v,label,*,positive=False,signed=False,maximum=None):
    if (isinstance(v,bool) or not isinstance(v,(int,float)) or not math.isfinite(v)
            or (not signed and v<0) or (positive and v<=0) or (maximum is not None and v>maximum)):
        raise ValueError(label+'의 유한한 범위·단위를 확인하세요.')
    return v


def outlet_mass(profile,pollutant,activity,unit,*,additional_control_efficiency=None):
    """Reported downstream coefficients already describe the measured assembly."""
    _number(activity,'연료 활동량')
    if unit!=profile['activity_unit'] or pollutant not in ('NOx','PM2.5'):
        raise ValueError('계수의 물질·연료 분모 단위가 다릅니다.')
    if additional_control_efficiency is not None:
        raise ValueError('측정 후단계수에 추가 방지효율을 곱할 수 없습니다.')
    e=profile['endpoints'][pollutant]
    if e['basis']!='measured_outlet':raise ValueError('후단 측정 경계를 확인하세요.')
    if e['kg_per_1000m3'] is None:return None
    return _number(activity*_number(e['kg_per_1000m3'],'후단 계수'),'후단 질량')


def assess_heating(data,site,combustion,power,actuals,profile_ids,grid_ids,*,efficiencies,
                   heat_value_id,energy_basis,confirmed=False,source_transfer_confirmed=False,
                   thermal_service_confirmed=False,boundary_proxy_confirmed=False,
                   delivery_ratio=.94,baseline_boiler_aux_kwh=None):
    if confirmed is not True:raise ValueError('측정군·동일서비스·대용 경계를 확인하세요.')
    if energy_basis not in ('gross','net'):raise ValueError('총/순 발열량 기준을 선택하세요.')
    _number(delivery_ratio,'발전량→현장 공급비',positive=True,maximum=1)
    if baseline_boiler_aux_kwh is not None:
        _number(baseline_boiler_aux_kwh,'가스보일러 보조전력')
    profiles={p['id']:p for p in data['profiles']['profiles']}
    grids=grid_catalog(power,actuals)
    for ids,catalog,label in [(profile_ids,profiles,'측정군'),(grid_ids,grids,'발전원')]:
        if not ids or len(ids)!=len(set(ids)) or set(ids)-set(catalog):
            raise ValueError('중복 없이 확보한 '+label+'을 선택하세요.')
    if any(profiles[k]['family']!='household_boiler' for k in profile_ids):
        raise ValueError('가정용 난방 대안에 가스터빈 측정군을 적용하지 않습니다.')
    if set(efficiencies)!=set(profile_ids):raise ValueError('선택한 측정군별 효율을 구분하세요.')
    for e in efficiencies.values():
        if e is not None:_number(e,'보일러 효율',positive=True,maximum=1 if energy_basis=='gross' else 1.2)
    heat_values={h['id']:h for h in combustion['catalog']['heat_values']}
    if heat_value_id not in heat_values:raise ValueError('공개 발열량 판본을 선택하세요.')
    hv=heat_values[heat_value_id]
    h=site['case']['household_reported_totals'];context=data['context']
    reference_efficiency=_number(context['reference_efficiency'],'원문 대안 효율',positive=True,maximum=1)
    reference_gas=_number(h['baseline_gas_mj'],'원문 대안 가스 MJ',positive=True)
    heat=_number(reference_gas*reference_efficiency,'가정 유효난방 열량',positive=True)
    delta=None if baseline_boiler_aux_kwh is None else _number(
        h['geo_electric_kwh']-h['baseline_electric_kwh']-baseline_boiler_aux_kwh,'전력 증감',signed=True)
    rows=[];activities=[]
    for pid in profile_ids:
        p=profiles[pid];eta=efficiencies[pid];gaps=[]
        if source_transfer_confirmed is not True:
            gaps.append('신제품 연속운전 실험 및 용량표 충돌을 소형 가정용 대안으로 전용하는 가정 필요')
        if thermal_service_confirmed is not True:
            gaps.append('가구 동일난방서비스·효율·가스 MJ 총/순 기준 일치 가정 필요')
        if boundary_proxy_confirmed is not True:
            gaps.append('가스 부피 기준·발전원/연도·여과성 입자 대용 범위 가정 필요')
        if eta is None:gaps.append('해당 보일러 유형의 열효율 미입력')
        gas_mj=gas_nm3=None
        if not gaps:
            gas_mj=_number(heat/eta,'동일 서비스 가스 MJ')
            gas_nm3=_number(gas_mj/_number(hv[energy_basis],'발열량',positive=True),'동일 서비스 가스 Nm³')
        a=dict(profile_id=pid,profile=p['label'],thermal_efficiency=eta,
            thermal_efficiency_status='사용자 가정; 원문 대안92.3%와 별도 구분',
            gas_mj=gas_mj,gas_nm3=gas_nm3,
            historical_gas_charge_krw=None if gas_mj is None else _number(gas_mj*context['gas_price_krw_mj'],'과거 요금 가스비'),
            gas_charge_status='2022-04-01 원문 요금 가정·가스비 성분만; 실제 청구·전체O&M 아님',missing=list(gaps))
        activities.append(a)
        for pollutant in ('NOx','PM2.5'):
            endpoint=p['endpoints'][pollutant]
            onsite=None if gas_nm3 is None else outlet_mass(p,pollutant,gas_nm3/1000,'1000m3')
            for gid in grid_ids:
                g=grids[gid];ef=g['nox' if pollutant=='NOx' else 'pm25'];missing=list(gaps)
                if delta is None:missing.append('기준선 가스보일러의 펌프·제어 등 보조전력 미확보 (0 자동대입 금지)')
                if ef is None:missing.append('선택 발전원 '+pollutant+' 계수 미확보')
                consumer=upstream=net=bounds=None
                if delta is not None and ef is not None and boundary_proxy_confirmed is True:
                    consumer=_number(ef,'발전원 kg/MWh')/1000/delivery_ratio
                    upstream=_number(delta*consumer,'상류 증감',signed=True)
                    if onsite is not None:
                        net=_number(onsite-upstream,'조건부 순대체',signed=True)
                        if g['rounding_quantum'] is not None:
                            lo,hi=precision_bounds(ef,g['rounding_quantum'])
                            bounds=sorted([onsite-delta*x/1000/delivery_ratio for x in (lo,hi)])
                rows.append(dict(boiler_profile_id=pid,boiler_profile=p['label'],grid_id=gid,grid=g['label'],
                    pollutant=pollutant,particle_scope='여과성 PM2.5 대용 비교, 응축성·2차 생성 제외' if pollutant=='PM2.5' else None,
                    thermal_efficiency=eta,gas_mj=gas_mj,gas_nm3=gas_nm3,
                    onsite_outlet_replaced_kg=onsite,onsite_kg_per_1000m3=endpoint['kg_per_1000m3'],
                    apcd=endpoint['apcd'],cohort=endpoint['cohort'],onsite_locator=p['locator'],
                    additional_electric_kwh=delta,grid_generation_kg_mwh=ef,grid_consumption_kg_kwh=consumer,
                    upstream_change_kg=upstream,conditional_net_replaced_kg=net,
                    source_rounding_only_net_bounds_kg=bounds,grid_year=g['year'],grid_source_id=g['source_id'],
                    grid_locator=g['locator'],missing=missing,status='조건부 대용 질량' if net is not None else '미산출 항목 있음'))
    return dict(schema=1,kind='household_burner_comparison',version=VERSION,
        title='감전동 가구 냉난방 대안 · 보일러 유형별 측정계수 비교',period='가구 대안 연간 (2021 집계 활용, 연구2022)',
        inputs=dict(profile_ids=list(profile_ids),grid_ids=list(grid_ids),efficiencies=deepcopy(efficiencies),
            heat_value_id=heat_value_id,energy_basis=energy_basis,confirmed=True,
            source_transfer_confirmed=source_transfer_confirmed,thermal_service_confirmed=thermal_service_confirmed,
            boundary_proxy_confirmed=boundary_proxy_confirmed,delivery_ratio=delivery_ratio,
            baseline_boiler_aux_kwh=baseline_boiler_aux_kwh),
        service=dict(reference_gas_mj=reference_gas,reference_efficiency=reference_efficiency,
            assumed_useful_heating_mj=heat,status='원문 가정으로 환산한 유효열; 전달열량 실측 아님',
            household_geo_kwh=h['geo_electric_kwh'],household_baseline_cooling_kwh=h['baseline_electric_kwh'],
            additional_electric_kwh=delta,whole_system_measured_kwh_excluded=408620,
            heat_value=deepcopy(hv),context=deepcopy(context)),
        activities=activities,rows=rows,selected_profiles=[deepcopy(profiles[k]) for k in profile_ids],
        selected_grids=[deepcopy(grids[k]) for k in grid_ids],site_snapshot=deepcopy(site['case']),
        particle_audit=deepcopy(data['particle_audit']),
        inventory_reference_snapshot=deepcopy(next(p for p in combustion['catalog']['factors']
            if p['id']=='residential_lng_boiler')),
        cost_context=dict(reported_geo_capex_krw=site['case']['reported_project_capex_krw'],
            source_hypothetical_baseline_capex_krw=site['case']['reported_baseline_capex_krw'],
            status='지열 같은 현장 시공비 보고와 콘덴싱 신축대안 추정. 일반형 비용으로 자동전용·재산정하지 않음'),
        formulas=['가정 유효난방 MJ = 원문 대안 가스 MJ × 원문 적용효율0.923',
            '유형별 가스 MJ = 가정 유효난방 MJ / 해당 유형 효율 (같은 총/순 기준 가정)',
            '가스 Nm³ = 가스 MJ / 선택 발열량. 후단 배출 kg = Nm³/1000 × 유형·물질별 후단 계수',
            '전력 증감 = 가구 지열전력 − 대안 냉방전력 − 가스보일러 보조전력',
            '조건부 순대체 = 후단대체 − 전력증감 × kg/MWh /1000 /공급비. 음수 보존.'],
        limitations=deepcopy(data['profiles']['limits'])+deepcopy(context['conflicts'])+[
            '효율 보정은1/η이며 배출은 측정군별 상수계수×연료량. 검증된 부하·온도별 비선형 연소모델 아님.',
            '실험실·용량·가스 부피·연도·효율·입자 경계 전용은 가정. 원문92.3%도 실제 현장 열효율 관측 아님.',
            '가구 대안 전력179265/92572만 사용. 전체 설비 계량408620kWh와 비용을 혼합하지 않음.',
            '2018 발전 PM2.5는TSP 기반 분율 연구 대용이며 응축성 경계 독립 확인 미완료. 잠정 여과성 비교만 허용; 완전한 PM2.5·농도·건강편익 미산출.',
            '2025 발전소PM2.5 공란을2018계수로 채우지 않음. 반올림 경계는 통계적 신뢰구간 아님.',
            '가스비는 과거 요금 성분 계산. 보일러 보조전기요금·설비가격·실제O&M·교체비는 이번에 새로 확보하지 못함.'],
        source_versions=deepcopy(data['versions']),site_versions=deepcopy(site['versions']),
        combustion_versions=deepcopy(combustion['versions']),power_versions=deepcopy(power['versions']),
        actuals_versions=deepcopy(actuals['versions']),actual_annual_om_krw=None,observed_npv_krw=None,
        cost_per_kg_krw=None,complete_primary_pm25_net_kg=None,secondary_pm25_kg=None,
        health_benefit_krw=None,causal_effect_verified=False)
