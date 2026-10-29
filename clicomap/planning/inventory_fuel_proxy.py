"""Reviewed inventory defaults applied only under explicit common-fuel assumptions."""
from copy import deepcopy
import math
from clicomap.planning.documents import fingerprint

VERSION='residential_lng_common_fuel_proxy_v1'
FACTS_PIN='e7f6644f18c2208e2b2edabd445ad014a8f798dec48d26187f3ce31d9e5d5c27'
BOILER_KEYS=('id','unit','target','source_id','locator','reference_kg_per_1000m3','policy_kg_per_1000m3','policy_efficiency_reference')
BOILER_PIN='4026e7d87623a482a85380ec64f7066125b0f080e1680754f1c30815092c1d8b'
PERMISSIONS={'same_pre_post_factors','inventory_volume_basis_assumed','control_factor_zero_assumed'}
SHAPES={'national_monthly':'seasonal_gas_m3','uniform_daily':'uniform_gas_m3'}


def validate_facts(facts):
    if fingerprint(facts)!=FACTS_PIN:raise ValueError('공개 편람의 배출원·계수·단위·원문 해시와 검수 내용이 다릅니다.')
    return deepcopy(facts)


def validate_applicability(boiler):
    try:packet={k:boiler[k] for k in BOILER_KEYS}
    except (KeyError,TypeError):raise ValueError('검수한 가정용 LNG 교체 모형이 필요합니다.') from None
    if fingerprint(packet)!=BOILER_PIN:raise ValueError('다른 연료·배출원·장치 모형에 가정용 LNG 기본계수를 전용하지 않습니다.')


def replay_material(doc):
    """Restore the original displayed species order after JSON object sorting.

    The sealed component rows bind the order; the full assessment is still
    recomputed and compared by the caller, including every factor and value.
    """
    try:
        material=deepcopy(doc['source_snapshot'])
        facts=material['inventory_fuel_facts'];factors=facts['factors_kg_per_1000m3']
        rows=doc['inventory_proxy_components']
        if not isinstance(rows,list) or not rows:raise ValueError
        order=list(dict.fromkeys(row['pollutant'] for row in rows))
        if len(order)!=len(factors) or set(order)!=set(factors):raise ValueError
        facts['factors_kg_per_1000m3']={species:factors[species] for species in order}
        return material
    except (KeyError,TypeError,ValueError):
        raise ValueError('공동 물질 기록의 계수와 구성 순서를 확인하세요.') from None


def add_to_units(units,facts,permissions):
    facts=validate_facts(facts)
    if not isinstance(permissions,dict) or set(permissions)!=PERMISSIONS or any(v is not True for v in permissions.values()):
        raise ValueError('전후 같은 계수·인벤토리 부피 기준·추가 방지처리0 가정을 각각 확인해야 합니다.')
    if units.get('version')!='calendar_execution_units_v1' or len(units.get('actions',[]))!=2:
        raise ValueError('검수한 달력 기반 실행 단위가 필요합니다.')
    out=deepcopy(units);boiler=out['actions'][1]
    if boiler['id']!='lng_boiler':raise ValueError('가정용 LNG 보일러에만 적용합니다.')
    factors=facts['factors_kg_per_1000m3']
    if any(values.get(s) is not None for values in boiler['effects_kg'].values() for s in factors):
        raise ValueError('이미 연결한 전후 물질 효과를 공통 연료계수로 덮어쓰지 않습니다.')
    before=out['resolved']['reference_efficiency'];after=out['resolved']['policy_efficiency']
    if not all(type(v) in (int,float) and math.isfinite(v) and 0<v<=1 for v in (before,after)):
        raise ValueError('같은 발열량 기준의 유효 효율이 필요합니다.')
    ratio=before/after;rows=[];values_by_shape={}
    for shape,key in SHAPES.items():
        reference=out['calendar'][key]
        if type(reference) not in (int,float) or not math.isfinite(reference) or reference<0:raise ValueError('평가창의 비음수 연료량이 필요합니다.')
        policy=reference*ratio;values_by_shape[shape]={}
        for species,factor in factors.items():
            base=reference*factor/1000;post=policy*factor/1000;delta=base-post
            values_by_shape[shape][species]=delta
            rows.append(dict(activity_shape=shape,pollutant=species,reference_kg=base,scenario_kg=post,reduction_kg=delta,
                reference_gas_m3=reference,policy_gas_m3=policy,factor_kg_per_1000m3=factor,
                method=VERSION,source_id=facts['source']['id'],source_pdf_page=54,source_scc=facts['source']['scc'],
                control_efficiency_assumed=0,field_verified=False,technology_response_verified=False))
    shapes={c['id']:c['activity_shape'] for c in out['scenarios']}
    if set(shapes)!=set(boiler['effects_kg']):raise ValueError('활동 경우와 물질 원장의 범위가 다릅니다.')
    for case,values in boiler['effects_kg'].items():
        if shapes[case] not in values_by_shape:raise ValueError('연료 이용 분포의 근거가 없습니다.')
        values.update(values_by_shape[shapes[case]])
    out['boiler_detail'].extend(deepcopy(rows));out['version']='calendar_inventory_fuel_units_v1'
    out['inventory_fuel_proxy']=dict(version=VERSION,facts=facts,permissions=deepcopy(permissions),
        added_species=sorted(factors),field_effect_verified=False,ambient_effect_assessed=False)
    return out,rows
