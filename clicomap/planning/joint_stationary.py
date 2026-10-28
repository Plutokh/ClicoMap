"""Partial identification of joint stationary emissions, with signed boundaries.

Finite ranges use only published rounding, unknown control fractions in [0,1],
and explicitly declared nested particle mass. They are not confidence intervals
or a replacement for nonlinear atmospheric chemistry or field calibration.
"""
from copy import deepcopy
import math

from clicomap.scenarios.emission_inventory import SPECIES
from .documents import fingerprint
from .integrated_physical import assess_combustion_joint
from .power_actuals import precision_bounds

VERSION='joint_stationary_partial_identification_v1'
MASS_SPECIES=[s for s in SPECIES if s!='BC']


def _finite(value,label,low=None,high=None):
    if (isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(value)
            or low is not None and value<low or high is not None and value>high):
        raise ValueError(label+'의 유한한 범위를 확인하세요.')
    return float(value)


def _scale(interval,quantity):
    if quantity==0:return [0.,0.]
    return None if interval is None else sorted(_finite(x*quantity,'물질수지',low=None) for x in interval)


def _difference(left,right):
    if left is None or right is None:return None
    return [_finite(left[0]-right[1],'순감축 범위'),_finite(left[1]-right[0],'순감축 범위')]


def _direction(bounds):
    if bounds is None:return 'missing_required_boundary'
    if bounds[0]>0:return 'reduction_within_bounds'
    if bounds[1]<0:return 'increase_within_bounds'
    if bounds==[0.,0.]:return 'zero_within_boundary'
    if bounds[0]==0:return 'nonnegative_within_bounds'
    if bounds[1]==0:return 'nonpositive_within_bounds'
    return 'direction_unresolved'


def _nested_direct(direct):
    """Intersect marginal ranges with x_PM2.5 <= x_PM10 <= x_TSP.

    No distributions or average efficiencies are assigned. For a chain of
    inequalities, these forward/backward bounds are exact feasible projections.
    """
    species=['PM2.5','PM10','TSP']
    if any(direct[s][2] is None for s in species):return
    intervals=[list(direct[s][2]) for s in species]
    for i in range(1,3):intervals[i][0]=max(intervals[i][0],intervals[i-1][0])
    for i in range(1,-1,-1):intervals[i][1]=min(intervals[i][1],intervals[i+1][1])
    if any(low>high for low,high in intervals):
        raise ValueError('PM2.5≤PM10≤TSP 경계와 방지효율 입력이 충돌합니다. 물질별 효율을 재확인하세요.')
    for s,bounds in zip(species,intervals,strict=True):
        potential,point,_=direct[s]
        if point is None and bounds[0]==bounds[1]:point=bounds[0]
        direct[s]=(potential,point,bounds)


def _grid(profile,species,bundle,plants):
    """Point, finite factor range, source, and the range's actual meaning."""
    catalog=bundle['catalog']
    known=catalog['grid_factors'].get(profile['id'])
    if known is not None:
        value=_finite(known['coefficients'][species],'발전원 계수',0)
        interval=list(precision_bounds(value,known['rounding_quantum_kg_mwh']))
        return (None if value==0 else value),interval,known['source_id']+' · '+known['locator'],'표시 반올림 경계'
    plant=next((p for p in plants if p['id']==profile['id']),None)
    if plant is not None:
        key=species if species in ('NOx','SOx','TSP') else 'TSP' if species in ('PM2.5','PM10') else None
        value=None if key is None else plant[key]['intensity_tonnes_gwh']['value']
        if value is not None:
            value=_finite(value,'공개 발전사 원단위',0)
            interval=list(precision_bounds(value,plant['rounding_quantum_tonnes_gwh']))
            subset=key!=species
            if subset:interval[0]=0.
            return (None if subset or value==0 else value),interval,plant['source_id']+' · '+plant['locator'],('동일 배출 경계의 PM≤TSP 성분 경계·반올림' if subset else '표시 반올림 경계')
    key={'NOx':'nox','PM2.5':'pm25'}.get(species)
    value=None if key is None else profile[key]
    if value is not None:
        value=_finite(value,'기존 발전원 대용계수',0)
        return value,[value,value],profile['source_id']+' · '+profile['locator'],'대용 계수를 고정한 조건부 경계 (전체 추정오차 미포함)'
    return None,None,'해당 발전원·물질 계수 미확보','필수 자료 부족'


def flow_ledger(joint_factors,fuel,profiles,plant_records,*,gas_nm3,additional_electric_kwh,
                controls,delivery_ratio,grid_transfer_confirmed,fine_particle_boundary_confirmed):
    """Pure shared mass boundary; callers supply their own validated activities.

    The gas quantity is displaced LNG in Nm3, never a fabricated site record.
    Profiles are alternative upstream scenarios, not separate installations.
    """
    if type(grid_transfer_confirmed) is not bool or type(fine_particle_boundary_confirmed) is not bool:
        raise ValueError('공동 배출 경계 확인은 참·거짓으로 지정하세요.')
    if not isinstance(controls,dict) or set(controls)-set(MASS_SPECIES):
        raise ValueError('8종의 방지효율 입력을 확인하세요.')
    for value in controls.values():
        if value is not None:_finite(value,'물질별 방지효율',0,1)
    _finite(delivery_ratio,'발전량→공급비',0,1)
    if delivery_ratio==0:raise ValueError('발전량→공급비는0보다 커야 합니다.')
    if joint_factors['catalog']['version']!='stationary_joint_factors_v1':
        raise ValueError('공동 계수 판본 불일치')
    if fuel is None or fuel['unit']!='kg/1000m3' or fuel['controlled']:
        raise ValueError('지원하는 LNG 보일러·공정로 공동 계수가 필요합니다.')
    if set(fuel['coefficients'])!=set(MASS_SPECIES):raise ValueError('8종 연료 계수 구성 불일치')
    nested=fine_particle_boundary_confirmed
    gas=None if gas_nm3 is None else _finite(gas_nm3,'대체 LNG 활동량',0)/1000
    direct={}
    for species in MASS_SPECIES:
        ef=_finite(fuel['coefficients'][species],'연료 계수',0)
        potential=None if gas is None else _finite(gas*ef,'현장 잠재량',0)
        control=controls.get(species)
        outlet=None if potential is None or control is None else potential*(1-control)
        interval=None if potential is None else [0.,potential] if control is None else [outlet,outlet]
        direct[species]=(potential,outlet,interval)
    if nested:_nested_direct(direct)
    delta=additional_electric_kwh
    if delta is not None:delta=_finite(delta,'추가 전력')
    ratio=delivery_ratio
    transfer=grid_transfer_confirmed
    ledger=[]
    for profile in profiles:
        rowset={}
        for species in MASS_SPECIES:
            point,factor_bounds,grid_source,basis=_grid(profile,species,joint_factors,plant_records)
            if species in ('PM10','PM2.5') and '성분' in basis and not nested:
                factor_bounds=None
            potential,outlet,direct_bounds=direct[species]
            quantity=None if delta is None else delta/1000/ratio
            if delta==0:
                upstream=0.;upstream_bounds=[0.,0.]
                basis+='; 전력 증감0 명시: 상류 변화0'
            elif transfer and quantity is not None:
                upstream=None if point is None else point*quantity
                upstream_bounds=_scale(factor_bounds,quantity)
            else:upstream=upstream_bounds=None
            net=None if outlet is None or upstream is None else outlet-upstream
            net_bounds=_difference(direct_bounds,upstream_bounds)
            gaps=[]
            if potential is None:gaps.append('현장 분류·부피·열량·서비스 경계 확인 필요')
            if controls.get(species) is None:gaps.append('방지효율 미확보: 0~100%의 물리적 범위만 사용')
            if quantity is None:gaps.append('추가 전력 증감 미확보')
            if not transfer and delta!=0:gaps.append('발전원·연도의 계수 전용 가정 미확인')
            if factor_bounds is None and delta!=0:gaps.append('같은 발전원·물질 계수 또는 성분 경계 확인 필요')
            if point is None and factor_bounds is not None:gaps.append('반올림0 또는 성분 상한만 확보: 점값 미확정')
            row=dict(scenario_id=profile['id'],scenario_label=profile['label'],pollutant=species,
                onsite_potential_replaced_kg=potential,onsite_outlet_replaced_kg=outlet,
                onsite_outlet_bounds_kg=direct_bounds,upstream_change_kg=upstream,
                upstream_change_bounds_kg=upstream_bounds,reduction_kg=net,reduction_bounds_kg=net_bounds,
                direction=_direction(net_bounds),control_efficiency=controls.get(species),
                onsite_factor_source=fuel['source_id']+' · '+fuel['locator'],grid_factor_source=grid_source,
                bounds_basis=basis+'; 방지효율 미입력은[0,1], 확인한 입경 경계와 교집합',missing=gaps)
            ledger.append(row);rowset[species]=row
        pm=rowset['PM2.5']
        onsite=None if not nested or pm['onsite_outlet_bounds_kg'] is None else [0.,pm['onsite_outlet_bounds_kg'][1]]
        # Signed electricity change must be applied after the nonnegative BC factor bound.
        _,pm_factor_bounds,grid_source,_=_grid(profile,'PM2.5',joint_factors,plant_records)
        bc_factor=None if not nested or pm_factor_bounds is None else [0.,pm_factor_bounds[1]]
        up=[0.,0.] if delta==0 else _scale(bc_factor,delta/1000/ratio) if transfer and delta is not None else None
        bounds=_difference(onsite,up)
        bc_point=None if bounds is None or bounds[0]!=bounds[1] else bounds[0]
        ledger.append(dict(scenario_id=profile['id'],scenario_label=profile['label'],pollutant='BC',
            onsite_potential_replaced_kg=None,onsite_outlet_replaced_kg=0. if onsite==[0.,0.] else None,onsite_outlet_bounds_kg=onsite,
            upstream_change_kg=0. if up==[0.,0.] else None,upstream_change_bounds_kg=up,reduction_kg=bc_point,reduction_bounds_kg=bounds,
            direction=_direction(bounds),control_efficiency=None,
            onsite_factor_source='CAPSS VII 부록I: 수치 BC 분율 미제공',grid_factor_source=grid_source,
            bounds_basis='명시한 BC⊆PM2.5의 성분 경계만 적용; BC 점값·성분 분율 추정 아님',
            missing=['BC 수치 분율 미확보']+([] if nested else ['동일 경계 BC⊆PM2.5·PM2.5≤PM10≤TSP 확인 필요'])))
    return ledger


def assess(data,site,power,actuals,joint_factors,request):
    r=deepcopy(request)
    extras=r.pop('joint_control_efficiencies',{})
    nested=r.pop('fine_particle_boundary_confirmed',False)
    if type(nested) is not bool:raise ValueError('입경·성분 경계 확인이 필요합니다.')
    if not isinstance(extras,dict) or set(extras)-set(MASS_SPECIES)-{'NOx','PM2.5'}:
        raise ValueError('공동 방지효율의 물질을 확인하세요.')
    # Existing NOx/PM controls remain authoritative and replay unchanged.
    if set(extras)&{'NOx','PM2.5'}:
        raise ValueError('NOx·PM2.5 효율은 기존 입력에서 한 번만 지정하세요.')
    native=assess_combustion_joint(data,site,power,actuals,r)
    original=native['native_result'];activity=original['activity']
    controls={**original['inputs']['control_efficiencies'],**extras}
    for value in controls.values():
        if value is not None:_finite(value,'물질별 방지효율',0,1)
    catalog=joint_factors['catalog']
    if catalog['version']!='stationary_joint_factors_v1':raise ValueError('공동 계수 판본 불일치')
    fuel=catalog['fuel_factors'].get(activity['factor_id'])
    if fuel is None or fuel['unit']!='kg/1000m3' or fuel['controlled']:
        raise ValueError('지원하는 LNG 보일러·공정로 공동 계수가 필요합니다.')
    if set(fuel['coefficients'])!=set(MASS_SPECIES):raise ValueError('8종 연료 계수 구성 불일치')
    can_direct=all(x['uncontrolled_potential_replaced_kg'] is not None for x in original['rows'])
    ledger=flow_ledger(joint_factors,fuel,original['selected_grid'],native['source_snapshot']['actuals']['plants']['records'],
        gas_nm3=None if not can_direct else activity['gas_nm3'],
        additional_electric_kwh=activity['additional_electric_kwh'],controls=controls,
        delivery_ratio=original['inputs']['delivery_ratio'],
        grid_transfer_confirmed=original['inputs']['grid_transfer_confirmed'],
        fine_particle_boundary_confirmed=nested)
    counts=dict(point_estimates=sum(x['reduction_kg'] is not None for x in ledger),
                finite_bounds=sum(x['reduction_bounds_kg'] is not None for x in ledger),total=len(ledger))
    doc=dict(schema=1,kind='joint_stationary_case',model=VERSION,title=native['title'],
        request=deepcopy(request),native_joint=native,joint_factors_snapshot=deepcopy(joint_factors),
        species_ledger=ledger,coverage=counts,costs=deepcopy(native['costs']),
        assumptions=dict(fine_particle_boundary_confirmed=nested,
            control_efficiencies=controls,intervals_are_confidence_intervals=False,
            underlying_activity_and_transfer_error_quantified=False),
        stages=[dict(stage='emissions',status='conditional_bounds' if counts['finite_bounds']==counts['total'] else 'partial',
                     reason='공개8종 계수·같은 활동량의 현장/상류 물질수지와 성분·방지효율·표시 반올림 경계'),*deepcopy(native['stages'][1:])],
        conditions=[*catalog['limitations'],'순감축 kg는 현장 대체−상류 증감입니다. 음수는 증가이며 물질을 합산하지 않습니다.',
            '효율을 입력하지 않은 물질의0~100%는 물리적 허용 범위입니다. 균등분포·확률·평균50%를 뜻하지 않습니다.',
            '입경·성분 경계를 확인한 경우에만 PM≤TSP·BC⊆PM2.5의 상한을 사용합니다. TSP를 PM2.5 점값으로 대체하지 않습니다.',
            '범위 내 방향 판정은 입력 가정에 한정됩니다. 현장 오차·방지효율 분포·전체 모델 불확실성을 검증한 결과가 아닙니다.'],
        ambient_concentration=None,health_benefit=None,policy_effect_validated=False)
    doc['seal']=fingerprint(doc)
    return doc


def validate(doc):
    unsigned=deepcopy(doc);seal=unsigned.pop('seal',None)
    if doc.get('model')!=VERSION or fingerprint(unsigned)!=seal:raise ValueError('공동 구간 계산 기록이 변경됐습니다.')
    source=doc['native_joint']['source_snapshot']
    # The complete replay below includes the native result and its nested seal;
    # replaying that same native model separately would duplicate the work.
    expected=assess(source['combustion'],source['site'],source['power'],source['actuals'],doc['joint_factors_snapshot'],doc['request'])
    if expected!=doc:raise ValueError('원래 자료·물질수지와 공동 구간 결과가 일치하지 않습니다.')
    return doc


def matrix_rows(doc):
    profiles=doc['native_joint']['native_result']['selected_grid']
    rows=[]
    for species in SPECIES:
        row={'물질':species}
        for profile in profiles:
            value=next(r for r in doc['species_ledger'] if r['pollutant']==species and r['scenario_id']==profile['id'])
            point=value['reduction_kg'];bounds=value['reduction_bounds_kg']
            row[profile['label']]=('점값 '+f'{point:,.4f}' if point is not None else '점값 미확정')+(' · 범위 '+f'{bounds[0]:,.4f} ~ {bounds[1]:,.4f}' if bounds is not None else ' · 필수 경계 확인 필요')
        rows.append(row)
    return rows
