"""Capacity, integer sizing and joint emissions under declared operating bounds.

This reuses condition-specific certified capacity/power pairs. It does not learn
an unobserved COP/weather curve. Finite enumeration is global over the supplied
unit counts, not over all policies; grid scenarios remain an uncertainty set.
"""
from copy import deepcopy
import math

from clicomap.scenarios.emission_inventory import SPECIES
from .combustion import grid_catalog
from .documents import fingerprint
from .heating_dispatch import assess as dispatch
from .joint_stationary import flow_ledger,MASS_SPECIES

VERSION='joint_heating_capacity_v1'
KEYS={'heating','grid_profile_ids','fuel_factor_id','classification_confirmed','volume_basis_confirmed',
      'grid_transfer_confirmed','fine_particle_boundary_confirmed','delivery_ratio','control_efficiencies',
      'electric_boundary','boundary_note','confirmed'}


def _number(value,label,*,low=0,high=None,optional=False):
    if value is None and optional:return None
    if (type(value) not in (int,float) or not math.isfinite(value) or value<low or high is not None and value>high):
        raise ValueError(label+'의 유한한 범위를 확인하세요.')
    return value


def _energy_cost(gas,electric,gp,ep):
    # Known zero quantity or explicitly zero price identifies that term without
    # inventing the missing price/quantity. Fixed and demand charges are excluded.
    terms=[0. if quantity==0 or price==0 else None if quantity is None or price is None else quantity*price
           for quantity,price in ((gas,gp),(electric,ep))]
    value=None if any(x is None for x in terms) else math.fsum(terms)
    return _number(value,'선택 경계 에너지비',optional=True)


def _price_condition(gas_saved,electric_added):
    if gas_saved is None or electric_added is None:
        return dict(mode='unknown_boundary',electric_to_gas_price_ratio_limit=None,unit='Nm3/kWh')
    if gas_saved>=0 and electric_added<=0:
        return dict(mode='nonnegative_energy_saving',electric_to_gas_price_ratio_limit=None,unit='Nm3/kWh',
            condition='비음수 변동단가에서 선택 경계 에너지비 증가 없음. 설치·전체 유지비 미포함.')
    if gas_saved>=0 and electric_added>0:
        ratio=_number(gas_saved/electric_added,'에너지비 동률 단가비')
        return dict(mode='tariff_ratio_threshold',electric_to_gas_price_ratio_limit=ratio,unit='Nm3/kWh',
            condition='가스 변동단가가 양수일 때 전기 원/kWh ÷ 가스 원/Nm³가 이 값보다 낮으면 선택 경계 에너지비 감소. 설치·전체 유지비 미포함.')
    return dict(mode='unresolved_tradeoff',electric_to_gas_price_ratio_limit=None,unit='Nm3/kWh')


def assess(heating_data,power,actuals,joint_factors,request):
    if not isinstance(request,dict) or set(request)!=KEYS:
        raise ValueError('공동 난방 평가의 입력 항목을 확인하세요.')
    r=deepcopy(request)
    for key in ('confirmed','classification_confirmed','volume_basis_confirmed','grid_transfer_confirmed','fine_particle_boundary_confirmed'):
        if type(r[key]) is not bool:raise ValueError('난방 경계 확인은 참·거짓으로 입력하세요.')
    if not r['confirmed']:raise ValueError('용량·동일 서비스·배출 경계를 확인하세요.')
    if not isinstance(r['boundary_note'],str) or not r['boundary_note'].strip() or len(r['boundary_note'])>4000:
        raise ValueError('기간·같은 열서비스·제외 범위의 근거를 입력하세요.')
    if r['electric_boundary'] not in ('thermal_units_only','with_reported_aux'):
        raise ValueError('열원 본체 또는 부대전력 포함 경계를 선택하세요.')
    ratio=_number(r['delivery_ratio'],'발전량→현장 공급비',high=1)
    if ratio==0:raise ValueError('공급비는0보다 커야 합니다.')
    if r['fuel_factor_id'] not in ('residential_lng_boiler','industrial_lng_boiler'):
        raise ValueError('온수보일러에 맞는 LNG 보일러 분류를 선택하세요.')
    controls=r['control_efficiencies']
    if not isinstance(controls,dict) or set(controls)-set(MASS_SPECIES):
        raise ValueError('8종의 방지효율 입력을 확인하세요.')
    controls={s:controls.get(s) for s in MASS_SPECIES}
    for value in controls.values():_number(value,'방지효율',high=1,optional=True)
    catalog=grid_catalog(power,actuals)
    ids=r['grid_profile_ids']
    if (not isinstance(ids,list) or not 1<=len(ids)<=12 or len(ids)!=len(set(ids)) or set(ids)-set(catalog)):
        raise ValueError('중복 없이 발전원 시나리오1~12개를 선택하세요.')
    profiles=[deepcopy(catalog[i]) for i in ids]
    native=dispatch(heating_data,r['heating'])
    results=native['result'];same_service=results['same_full_demand_met_assuming_inputs']
    gas_displaced=None
    if same_service is True:
        # Same boiler efficiency/fuel boundary for the reference and gas backup.
        gas_displaced=math.fsum(row['base_gas_nm3']-row['backup_gas_nm3'] for row in native['rows'])
        if -1e-12<gas_displaced<0:gas_displaced=0.
        _number(gas_displaced,'같은 서비스의 LNG 대체량')
    if r['electric_boundary']=='thermal_units_only':
        base_electric=0.
        policy_electric=results['policy_core_kwh']
        excluded=['기준·대안의 부대·대기·펌프·제어 전력','기동·제상·축열·부분부하의 미확보 추가 손실']
    else:
        base_electric=r['heating']['base_aux_kwh']
        policy_electric=results['policy_total_kwh']
        excluded=['입력한 부대전력 범위 밖의 미확보 항목']
    delta=None if base_electric is None or policy_electric is None else policy_electric-base_electric
    fuel=joint_factors['catalog']['fuel_factors'][r['fuel_factor_id']]
    matched=r['classification_confirmed'] and r['volume_basis_confirmed']
    ledger=flow_ledger(joint_factors,fuel,profiles,actuals['plants']['records'],
        gas_nm3=gas_displaced if matched else None,additional_electric_kwh=delta,
        controls=controls,delivery_ratio=ratio,grid_transfer_confirmed=r['grid_transfer_confirmed'],
        fine_particle_boundary_confirmed=r['fine_particle_boundary_confirmed'])
    # When heat service differs, even a known upstream change is not an avoided
    # pollution benefit for an equivalent policy service.
    if same_service is not True:
        for row in ledger:
            row.update(reduction_kg=None,reduction_bounds_kg=None,direction='incomparable_heat_service')
            row['missing'].append('같은 전체 열수요 충족을 먼저 확인해야 합니다. 미공급열은 감축 편익이 아닙니다.')
    gp=r['heating']['gas_price_krw_nm3'];ep=r['heating']['electric_price_krw_kwh']
    reference_cost=_energy_cost(results['base_gas_nm3'],base_electric,gp,ep)
    policy_cost=_energy_cost(results['backup_gas_nm3'],policy_electric,gp,ep)
    saving=None
    if same_service is True and reference_cost is not None and policy_cost is not None:
        saving=reference_cost-policy_cost
        _number(abs(saving),'에너지비 차이')
    worst={s:None if any(x['reduction_bounds_kg'] is None for x in ledger if x['pollutant']==s)
           else min(x['reduction_bounds_kg'][0] for x in ledger if x['pollutant']==s) for s in SPECIES}
    coverage=dict(total=len(ledger),point_estimates=sum(x['reduction_kg'] is not None for x in ledger),
                  finite_bounds=sum(x['reduction_bounds_kg'] is not None for x in ledger))
    conditions=[
        '히트펌프 출력=min(부하,시험점 능력×정수 대수), 보조출력=min(남는 부하,명시한 보조용량)입니다. 미공급열을 따로 보존합니다.',
        '선택한 시험점의 능력·전력쌍과 같은 기종 동등 듀티를 전용합니다. 검증된 연속 기상·제상·인버터 부분부하 곡선이 아닙니다.',
        '인증 용량과 사용자 시간·부하의 조건부 열수지입니다. 현장 최대부하나 동일 열등급의 실제 충족을 검증한 것은 아닙니다.',
        '같은 전체 열서비스를 충족할 때만 순감축과 에너지비 차이를 비교합니다. 부족한 열의 미소비 에너지를 편익으로 산정하지 않습니다.',
        '기준과 LNG 보조열원의 동일 효율·연료·방지효율을 가정합니다. 인증 ppm을 질량 배출계수로 변환하지 않습니다.',
        '각 발전원은 계수 전용의 불확실성 시나리오입니다. 유리한 발전원만 선택해 추천하거나 물질별 비용을 중복 계산하지 않습니다.',
        '물질수지는 고정 계수 가정입니다. 입경·방지효율·표시 반올림 범위는 전체 오차의 통계적 신뢰구간이 아닙니다.',
        '방지효율 범위는 고정 발생계수와 감쇠형 제거의 조건부 모형입니다. NH3 슬립·CO 증가 같은 장치의 추가 생성은 후단 계수·추가 흐름이 필요하며 이 범위로 추정하지 않습니다.',
        '열원 본체 경계는 제외 전력의 실제값이0이라는 뜻이 아닙니다. 전체 설비 비용·배출은 부대·대기·펌프 전력을 추가 확인해야 합니다.',
        '에너지비만 계산합니다. 설치비·실제 전체 유지운영비·금융·할인·건강편익·사회적 순편익을 자동 완성하지 않습니다.',
    ]
    doc=dict(schema=1,kind='joint_heating_dispatch',model=VERSION,request=r,native_heating=native,
        source_snapshot=dict(heating=deepcopy(heating_data),power=deepcopy(power),actuals=deepcopy(actuals),joint_factors=deepcopy(joint_factors)),
        title='같은 열수요의 용량·보조열원·공동 배출 평가',profiles=profiles,species_ledger=ledger,coverage=coverage,
        flows=dict(same_full_service=same_service,gas_displaced_nm3=gas_displaced,
            selected_boundary_electric_change_kwh=delta,reference_electric_kwh=base_electric,policy_electric_kwh=policy_electric,
            electric_boundary=r['electric_boundary'],excluded=excluded),
        costs=dict(policy_cost_count=1,selected_boundary_reference_energy_cost_krw=reference_cost,
            selected_boundary_policy_energy_cost_krw=policy_cost,selected_boundary_energy_saving_krw=saving,
            energy_price_condition=_price_condition(gas_displaced,delta),
            actual_installation_paid_krw=None,actual_incremental_om_paid_krw=None,net_present_cost_krw=None,
            basis='명시한 기간·부하·단가·전력 경계의 에너지비. 실제 청구·완전한 사업비 아님.'),
        worst_reduction_lower_kg=worst,conditions=conditions,ambient_concentration=None,health_benefit=None,
        actual_capacity_feasibility_verified=False,policy_causal_effect_verified=False)
    doc['seal']=fingerprint(doc)
    return doc


def validate(doc):
    body=deepcopy(doc);seal=body.pop('seal',None)
    if doc.get('model')!=VERSION or fingerprint(body)!=seal:raise ValueError('공동 난방 기록이 변경됐습니다.')
    s=doc['source_snapshot']
    expected=assess(s['heating'],s['power'],s['actuals'],s['joint_factors'],doc['request'])
    if expected!=doc:raise ValueError('원래 난방·공동 배출 계산과 기록이 일치하지 않습니다.')
    return doc


def size_units(heating_data,power,actuals,joint_factors,request,search):
    if not isinstance(search,dict) or set(search)!={'unit_counts','objective','minimum_reduction_kg','maximum_energy_cost_krw'}:
        raise ValueError('설비 대수 검토 조건을 확인하세요.')
    search=deepcopy(search);counts=search['unit_counts']
    if (not isinstance(counts,list) or not 1<=len(counts)<=50 or any(type(x) is not int or not 1<=x<=10000 for x in counts)
            or len(counts)!=len(set(counts))):
        raise ValueError('중복 없는 정수 대수 후보1~50개를 입력하세요.')
    if search['objective'] not in ('minimum_units','minimum_energy_cost'):
        raise ValueError('최소 설비 대수 또는 경계 내 최소 에너지비를 선택하세요.')
    targets=search['minimum_reduction_kg']
    if not isinstance(targets,dict) or set(targets)-set(SPECIES):raise ValueError('물질별 감축 목표를 확인하세요.')
    for value in targets.values():_number(value,'물질별 순감축 하한 kg (음수는 증가 허용)',low=-1e12,high=1e12)
    budget=_number(search['maximum_energy_cost_krw'],'선택 경계의 에너지비 상한',optional=True)
    rows=[]
    for units in sorted(counts):
        candidate=deepcopy(request);candidate['heating']['units']=units
        doc=assess(heating_data,power,actuals,joint_factors,candidate)
        heat=doc['native_heating']['result'];checks={}
        service=doc['flows']['same_full_service']
        checks['heat_service']='pass' if service is True else 'unknown' if service is None else 'fail'
        for species,target in targets.items():
            lower=doc['worst_reduction_lower_kg'][species]
            checks[species]='unknown' if lower is None else 'pass' if lower>=target else 'not_guaranteed'
        cost=doc['costs']['selected_boundary_policy_energy_cost_krw']
        if budget is not None:checks['energy_cost']='unknown' if cost is None else 'pass' if cost<=budget else 'fail'
        objective_value=units if search['objective']=='minimum_units' else cost
        if objective_value is None:checks['objective']='unknown'
        status='fail' if any(x in ('fail','not_guaranteed') for x in checks.values()) else 'unknown' if 'unknown' in checks.values() else 'pass'
        demand=heat['demand_kwh']
        if demand==0:status='no_heat_demand'
        rows.append(dict(units=units,status=status,checks=checks,demand_kwh=demand,
            unserved_heat_kwh=heat['policy_unserved_kwh'],hp_heat_kwh=heat['hp_heat_kwh'],
            backup_heat_kwh=heat['backup_heat_kwh'],policy_energy_cost_krw=cost,
            policy_gas_nm3=heat['backup_gas_nm3'],policy_electric_kwh=doc['flows']['policy_electric_kwh'],
            worst_reduction_lower_kg=doc['worst_reduction_lower_kg'],objective_value=objective_value,
            candidate_seal=doc['seal']))
    feasible=[r for r in rows if r['status']=='pass']
    best=min((r['objective_value'] for r in feasible),default=None)
    evaluable_best=[r['units'] for r in feasible if math.isclose(r['objective_value'],best,rel_tol=1e-10,abs_tol=1e-10)]
    ranking_complete=not any(r['status'] in ('unknown','no_heat_demand') for r in rows)
    optimal=evaluable_best if ranking_complete else []
    # Materialize only a selected record, not50 repeated source snapshots.
    selected=None
    if optimal:
        chosen=deepcopy(request);chosen['heating']['units']=min(optimal)
        selected=assess(heating_data,power,actuals,joint_factors,chosen)
    engineering=[x for x in rows if x['checks']['heat_service']=='pass' and x['demand_kwh']>0
                 and x['policy_gas_nm3'] is not None and x['policy_electric_kwh'] is not None]
    def dominates(a,b):
        av=[a['units'],a['policy_gas_nm3'],a['policy_electric_kwh']]
        bv=[b['units'],b['policy_gas_nm3'],b['policy_electric_kwh']]
        pairs=list(zip(av,bv))
        return all(x<=y or math.isclose(x,y,rel_tol=1e-10,abs_tol=1e-10) for x,y in pairs) and any(x<y and not math.isclose(x,y,rel_tol=1e-10,abs_tol=1e-10) for x,y in pairs)
    frontier=[x for x in engineering if not any(dominates(other,x) for other in engineering if other is not x)]
    transitions=[]
    for first,second in zip(frontier,frontier[1:]):
        gas=first['policy_gas_nm3']-second['policy_gas_nm3']
        electric=second['policy_electric_kwh']-first['policy_electric_kwh']
        if math.isclose(gas,0.,abs_tol=1e-10):gas=0.
        if math.isclose(electric,0.,abs_tol=1e-10):electric=0.
        transitions.append(dict(from_units=first['units'],to_units=second['units'],gas_saved_nm3=gas,
            electricity_added_kwh=electric,energy_price_condition=_price_condition(gas,electric)))
    result=dict(schema=1,kind='joint_heating_sizing',model=VERSION,request=deepcopy(request),search=search,
        source_snapshot=dict(heating=deepcopy(heating_data),power=deepcopy(power),actuals=deepcopy(actuals),joint_factors=deepcopy(joint_factors)),
        candidates=rows,optimal_unit_counts=optimal,best_evaluable_unit_counts=evaluable_best,
        ranking_complete=ranking_complete,selected_units=min(optimal) if optimal else None,
        selected_assessment=selected,enumeration_complete=True,provided_candidate_count=len(counts),
        engineering_pareto_unit_counts=[x['units'] for x in frontier],
        engineering_frontier_complete=not any(x['checks']['heat_service']=='unknown' or x['checks']['heat_service']=='pass' and (x['policy_gas_nm3'] is None or x['policy_electric_kwh'] is None or x['demand_kwh']==0) for x in rows),
        engineering_transitions=transitions,
        conditions=['입력한 대수 후보를 모두 열수지·공동 배출 원장으로 재계산합니다. 모든 정책·기종의 전역 최적해를 뜻하지 않습니다.',
            '배출 목표는 선택한 발전원 시나리오 각각의 하한에서 충족해야 합니다. not_guaranteed는 가정 범위 전체에서 보장하지 못한다는 뜻이며 정책의 물리적 실행 불가능 판정이 아닙니다.',
            '에너지비 동률이면 최소 대수를 표시하고 모든 동률 대수를 보존합니다. 부대·기동·부분부하 손실과 설치비가 없는 경계의 동률일 수 있습니다.',
            '경쟁 가능한 미확인 후보가 있으면 확인 가능한 후보 중 결과만 보존하고 전체 최적 대수를 확정하지 않습니다.',
            '공학적 파레토 후보는 같은 열수요의 대수·가스·전력 사용량을 비교합니다. 물질·에너지비 제약 충족 또는 실제 사업 경제성의 순위와 구분합니다.',
            '전체 에너지비가 필요하면 부대전력 포함 경계를 선택하고 자료를 입력하세요. 현재 경계의 에너지비 상한은 실제 사업 총예산이 아닙니다.'])
    result['seal']=fingerprint(result)
    return result


def validate_sizing(doc):
    body=deepcopy(doc);seal=body.pop('seal',None)
    if doc.get('model')!=VERSION or fingerprint(body)!=seal:raise ValueError('설비 대수 비교 기록이 변경됐습니다.')
    s=doc['source_snapshot']
    expected=size_units(s['heating'],s['power'],s['actuals'],s['joint_factors'],doc['request'],doc['search'])
    if expected!=doc:raise ValueError('원래 설비 대수 후보 계산과 기록이 일치하지 않습니다.')
    return doc
