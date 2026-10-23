"""Stationary inventory accounting with separate activity/control/grid boundaries.

This is linear mass accounting conditional on fixed factors, not a nonlinear
combustion, heat-recovery or secondary aerosol model. Missing values stay None.
"""
from copy import deepcopy
import math

from .power_actuals import precision_bounds
from .site_energy import review_investments

VERSION='combustion-v1'
POLLUTANTS={'NOx':'nox','PM2.5':'pm25'}


def _number(v,label,*,signed=False,positive=False,maximum=None):
    if (isinstance(v,bool) or not isinstance(v,(float,int)) or not math.isfinite(v)
            or (not signed and v<0) or (positive and v<=0) or (maximum is not None and v>maximum)):
        raise ValueError(label+'의 유한한 범위·단위를 확인하세요.')
    return v


def inventory_mass(factor,activity,unit,pollutant,*,control_efficiency=None):
    """Activity already in the coefficient's unit, including thousand m³.

    For uncontrolled coefficients return both generation potential and outlet
    estimate. A missing control efficiency leaves the outlet unknown, even when
    an uncontrolled mass is available. Already controlled coefficients reject CF.
    """
    _number(activity,'연료 활동량')
    if unit!=factor['activity_unit'] or pollutant not in POLLUTANTS:
        raise ValueError('연료·물질·분모 단위 불일치')
    if control_efficiency is not None:
        _number(control_efficiency,'방지효율',maximum=1)
        if factor['controlled']:
            raise ValueError('방지 적용 계수에 효율 이중 적용 금지')
    ef=factor[POLLUTANTS[pollutant]]
    if ef is None:
        return dict(potential_kg=None,outlet_kg=None)
    _number(ef,'배출계수')
    mass=_number(activity*ef,'배출 질량')
    return dict(potential_kg=None if factor['controlled'] else mass,
                outlet_kg=mass if factor['controlled'] else
                None if control_efficiency is None else mass*(1-control_efficiency))


def grid_catalog(power,actuals):
    """Keep 2018 research cohorts and 2025 reported plant intensities separate."""
    rows=[]
    for p in power['power']['factors']:
        if not p['chp_allocation_unresolved']:
            rows.append(dict(id=p['id'],label='2018 연구 · '+p['label'],year=2018,
                nox=p['nox_kg_mwh'],pm25=p['pm25_kg_mwh'],source_id=p['source_id'],
                locator=p['locator'],status=p['status'],rounding_quantum=None))
    for p in actuals['plants']['records']:
        if not p['boundary_review_required']:
            rows.append(dict(id=p['id'],label='2025 실적 · '+p['name'],year=2025,
                nox=p['NOx']['intensity_tonnes_gwh']['value'],pm25=p['pm25_kg_mwh'],
                source_id=p['source_id'],locator=p['locator'],status=p['evidence_type'],
                rounding_quantum=p['rounding_quantum_tonnes_gwh']))
    return {r['id']:r for r in rows}


def _activity(case_id,site,heat_value,gas_energy_basis,cp_auxiliary_delta_kwh):
    if case_id in ('cp_heat_recovery','sejin_ir_drying'):
        c=next((r for r in site['review']['industry'] if r['id']==case_id),None)
        if c is None:
            raise ValueError('확보한 산업 사례가 필요합니다.')
        r=next(r for r in review_investments(site['review']) if r['id']==case_id)
        if case_id=='cp_heat_recovery':
            gas=c['lng_baseline_nm3_year']*c['saving_fraction']
            factor='industrial_lng_boiler'
            delta=cp_auxiliary_delta_kwh
            if delta is not None:
                _number(delta,'열회수 부대전력 증감',signed=True)
            note='연간 LNG 보고량×2% 고정 절감 가정. 실제 전후 계량 차이·부하별 회수 함수 미확보.'
        else:
            gas=c['lng_nm3_year']
            factor='industrial_lng_furnace'
            delta=c['electric_after_kwh_year']-c['electric_before_kwh_year']
            note='연간 LNG 대체·전력 증감 도입 보고. 원계량·사업연도 미공개. 직접가열 건조를 공정로로 전용하는 분류 가정.'
        return dict(id=case_id,label=c['label'],gas_nm3=gas,additional_electric_kwh=delta,
            factor_id=factor,period='보고 연간 (사업연도 미확보)',activity_year=None,
            activity_status=note,source_snapshot=deepcopy(c),investment_review=deepcopy(r),
            scope=c['scope'],gas_mj=None,gas_energy_basis=None,heat_value=None)
    if case_id!='gamjeon_geothermal_2021':
        raise ValueError('지원하지 않는 사례')
    c=site['case'];h=c['household_reported_totals']
    gas=None
    if heat_value is not None:
        if gas_energy_basis not in ('gross','net'):
            raise ValueError('도시가스 MJ의 총/순 발열량 기준을 선택하세요.')
        gas=h['baseline_gas_mj']/_number(heat_value[gas_energy_basis],'발열량',positive=True)
    elif gas_energy_basis is not None:
        raise ValueError('발열량 판본을 선택하세요.')
    return dict(id=case_id,label=c['label']+' · 가구부하 추정',gas_nm3=gas,
        gas_mj=h['baseline_gas_mj'],gas_energy_basis=gas_energy_basis,heat_value=deepcopy(heat_value),
        additional_electric_kwh=h['geo_electric_kwh']-h['baseline_electric_kwh'],
        factor_id='residential_lng_boiler',period='가구 냉난방 연간 대안 추정',activity_year=2021,
        activity_status='2021 집계를 활용한 연구자 추정 대안. 실제 가스 연소·가구 청구 전력 관측 아님.',
        source_snapshot=deepcopy(c),investment_review=None,
        scope='가구부하 추정만 사용. 전체 시스템 실측408620kWh·급탕·상가·공용 제외. 표4-12/4-11 보고합계 기준.')


def assess(case_id,data,site,power,actuals,profile_ids,*,confirmed=False,
           classification_confirmed=False,volume_basis_confirmed=False,service_equivalent=False,
           grid_transfer_confirmed=False,control_efficiencies=None,heat_value_id=None,
           gas_energy_basis=None,delivery_ratio=.94,cp_auxiliary_delta_kwh=None):
    if confirmed is not True:
        raise ValueError('자료 구분·가정과 계산 경계를 확인하세요.')
    _number(delivery_ratio,'발전량→현장 공급비',positive=True,maximum=1)
    controls={'NOx':None,'PM2.5':None}
    if control_efficiencies is not None:
        if set(control_efficiencies)-set(controls):
            raise ValueError('방지효율 물질 불일치')
        controls.update(control_efficiencies)
    for v in controls.values():
        if v is not None:
            _number(v,'사용자 방지효율',maximum=1)
    catalog=grid_catalog(power,actuals)
    if (not profile_ids or len(profile_ids)!=len(set(profile_ids))
            or set(profile_ids)-set(catalog)):
        raise ValueError('중복 없이 발전원 대용 시나리오를 선택하세요.')
    hvs={h['id']:h for h in data['catalog']['heat_values']}
    if heat_value_id is not None and heat_value_id not in hvs:
        raise ValueError('공개 발열량 판본을 선택하세요.')
    if case_id!='gamjeon_geothermal_2021' and (heat_value_id is not None or gas_energy_basis is not None):
        raise ValueError('이미 Nm³인 산업 사례에 발열량 재환산 불필요')
    a=_activity(case_id,site,hvs.get(heat_value_id),gas_energy_basis,cp_auxiliary_delta_kwh)
    factor=next(r for r in data['catalog']['factors'] if r['id']==a['factor_id'])
    missing=[]
    if classification_confirmed is not True:
        missing.append('실제 설비 분류 확인 또는 해당 CAPSS 분류 전용 가정 필요')
    if volume_basis_confirmed is not True:
        missing.append('원문 천m³와 현장 Nm³의 온도·압력 기준을 맞춘다는 가정 필요')
    if a['gas_nm3'] is None:
        missing.append('도시가스 MJ의 총/순 기준·발열량 판본 가정 필요')
    if case_id=='gamjeon_geothermal_2021' and service_equivalent is not True:
        missing.append('가구부하 전통 신축대안과 지열의 동일 서비스 가정 필요')
    can_onsite=not missing
    delta=a['additional_electric_kwh']
    if delta is not None:
        _number(delta,'전력 증감',signed=True)
    rows=[]
    for pollutant,key in POLLUTANTS.items():
        mass=inventory_mass(factor,a['gas_nm3']/1000,'1000m3',pollutant,
                            control_efficiency=controls[pollutant]) if can_onsite else dict(potential_kg=None,outlet_kg=None)
        for pid in profile_ids:
            g=catalog[pid];ef=g[key];onsite=mass['outlet_kg'];gaps=list(missing)
            if controls[pollutant] is None:
                gaps.append('현장 방지효율 미확보: 발생 잠재량만 계산, 배출구 감축량 미산출')
            if delta is None:
                gaps.append('열회수 부대 전력 증감 미확보 (0으로 대입하지 않음)')
            if ef is None:
                gaps.append('선택 발전원 '+pollutant+' 계수 미확보 (TSP 대체 금지)')
            if grid_transfer_confirmed is not True:
                gaps.append('2018/2025 발전원 계수를 사례의 다른 연도·지역에 전용하는 가정 필요')
            consumer=upstream=net=None
            if ef is not None and delta is not None and grid_transfer_confirmed is True:
                consumer=_number(ef,'발전원 계수')/1000/delivery_ratio
                upstream=_number(delta*consumer,'상류 배출 증감',signed=True)
                if onsite is not None:
                    net=_number(onsite-upstream,'조건부 순감축',signed=True)
            bounds=None
            if g['rounding_quantum'] is not None and net is not None:
                low,high=precision_bounds(ef,g['rounding_quantum'])
                bounds=sorted([onsite-delta*b/1000/delivery_ratio for b in (low,high)])
            rows.append(dict(profile_id=pid,profile=g['label'],pollutant=pollutant,period=a['period'],
                uncontrolled_potential_replaced_kg=mass['potential_kg'],
                control_efficiency=controls[pollutant],conditional_outlet_replaced_kg=onsite,
                additional_electric_kwh=delta,generation_kg_mwh=ef,consumption_kg_kwh=consumer,
                upstream_change_kg=upstream,conditional_net_replaced_kg=net,
                source_rounding_only_net_bounds_kg=bounds,
                break_even_consumption_kg_kwh=onsite/delta if onsite is not None and delta is not None and delta>0 else None,
                factor_year=g['year'],grid_status=g['status'],grid_source_id=g['source_id'],grid_locator=g['locator'],
                missing=gaps,status='조건부 질량 비교' if net is not None else '필수 경계 미확정·종점 미산출'))
    return dict(schema=1,kind='combustion_comparison',version=VERSION,title=a['label'],activity=a,
        factor_snapshot=deepcopy(factor),selected_grid=[deepcopy(catalog[k]) for k in profile_ids],rows=rows,
        inputs=dict(case_id=case_id,profile_ids=list(profile_ids),confirmed=True,
            classification_confirmed=classification_confirmed,volume_basis_confirmed=volume_basis_confirmed,
            service_equivalent=service_equivalent,grid_transfer_confirmed=grid_transfer_confirmed,
            control_efficiencies=controls,heat_value_id=heat_value_id,gas_energy_basis=gas_energy_basis,
            delivery_ratio=delivery_ratio,cp_auxiliary_delta_kwh=cp_auxiliary_delta_kwh),
        source_versions=deepcopy(data['versions']),site_versions=deepcopy(site['versions']),
        power_versions=deepcopy(power['versions']),actuals_versions=deepcopy(actuals['versions']),
        formulas=['발생 잠재 대체 kg = LNG Nm³/1000 × 원문 kg/천m³ (부피 기준 매칭 가정)',
            '조건부 배출구 대체 kg = 발생 잠재 대체 × (1−사용자 물질별 방지효율)',
            '전력 증감 = 전환 후−전환 전. 상류 증감 kg = 증감 kWh × kg/MWh /1000 /공급비 (손실1회)',
            '조건부 순감축 = 조건부 배출구 대체−상류 증감. 음수는 배출 증가.'],
        limitations=deepcopy(data['catalog']['limitations'])+[
            '현장 활동은 도입 보고/2% 공학 가정/가구 대안 추정을 구분. 현장 연속 배출 관측이나 정책 인과효과 검증 아님.',
            '같은 현장 투자 보고·에너지차액은 함께 제공하되 실 지급·완전한 O&M·건강편익 미확보로 원/kg·실현NPV·사회적BCR 미산출.',
            '2018 연구와2025 발전사 계수는 별도 시나리오. 전국 평균·한계계수 아님. 반올림 경계는 통계적 신뢰구간 아님.',
            '감전동은 표4-11/4-12의179265−92572=86693kWh 사용. 표5-1의179266/92571/86695 및 가스합계−4019031은 불일치로 혼합 금지.',
            '열회수2%는 선형 가정. 공정 온도·열교환기 UA·부하·보조전력의 실측 성능함수는 미확보.'],
        actual_annual_om_krw=None,observed_npv_krw=None,cost_per_kg_krw=None,
        health_benefit_krw=None,causal_effect_verified=False)
