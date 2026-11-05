"""Versioned conditional feasibility with no user-invented preference or budget."""
from copy import deepcopy
from clicomap.planning.documents import fingerprint
from clicomap.scenarios.emission_inventory import SPECIES

VERSION='feasibility_calendar_policy_v1'


def _solver(material,request):
    if request.get('mode')!='feasibility' or request.get('goal') is not None:
        raise ValueError('가능성 질문에서 사용자가 선택하지 않은 우선 물질을 추가하지 않습니다.')
    minima=request.get('minimum_tonnes')
    if not isinstance(minima,dict) or not minima or set(minima)-set(SPECIES):raise ValueError('확인된 물질별 감축 조건이 필요합니다.')
    # The deterministic primary is an internal tie-break only. No pollutant
    # preference is inferred from the user's request or shown as their choice.
    positive=sorted(k for k,v in minima.items() if v>0)
    internal=deepcopy(request);internal['mode']='min_cost';internal['goal']=(positive or sorted(minima))[0]
    if 'inventory_fuel_permissions' in internal:
        from clicomap.planning.inventory_calendar_policy import assess,unit_response
    else:
        from clicomap.planning.funded_calendar_policy import assess,unit_response
    return internal,assess,unit_response


def unit_response(material,request):
    internal,_,native=_solver(material,request);return native(material,internal)


def assess(material,request):
    internal,native,_=_solver(material,request);doc=native(material,internal)
    candidates=[p for p in doc['candidates'] if p['kind']!='baseline' and p['conditional_constraints_satisfied'] is True]
    candidates.sort(key=lambda p:(p['public_cost_krw'],p['quantities']))
    if candidates:status='conditional_feasible_witness'
    elif doc['unassessed_actions']:status='required_effect_unknown'
    else:status='infeasible_with_assessed_bounds'
    doc.update(model=VERSION,request=deepcopy(request),solver_request=internal,
        feasible_plan_ids=[p['id'] for p in candidates],display_plan_id=candidates[0]['id'] if candidates else None,
        best_id=None,diagnostic_plan_id=None,status=status,actual_field_effect_verified=False,actual_eligibility_verified=False)
    doc['model_versions']['feasibility']='conditional_policy_subset_witness_v1'
    doc['conditions'].extend([
        '우선 물질과 미입력 총예산은 사용자가 선택하지 않았습니다. 목표를 모두 만족하는 조건부 대표 실행안을 찾습니다.',
        '기존 정수 최소 지원규모 함수는 각 정책 부분집합의 대표 가능안을 찾는 계산 수단입니다. 그 대표안은 가능한 모든 대수의 목록이나 전체 정책의 최적안이 아닙니다.',
        '미평가 물질이 남은 후보가 있으면 가능한 대표안이 없더라도 전체 정책의 불가능을 판정하지 않습니다.',
        '실제 관내 지원 적격·시공 물량과 공공 재원의 집행 가능성은 확인 전입니다. 지원예약액은 전체 사업비·사회적 경제성의 최소값이 아닙니다.'])
    doc.pop('seal');doc['seal']=fingerprint(doc);return doc


def validate(doc):
    unsigned=deepcopy(doc);seal=unsigned.pop('seal',None)
    if seal!=fingerprint(unsigned) or doc.get('model')!=VERSION:
        raise ValueError('가능안 검토의 목표·재원·자료·재계산 결과가 다릅니다.')
    material=doc['source_snapshot']
    if 'inventory_fuel_facts' in material:
        from .inventory_fuel_proxy import replay_material
        material=replay_material(doc)
    if assess(material,doc['request'])!=doc:
        raise ValueError('가능안 검토의 목표·재원·자료·재계산 결과가 다릅니다.')
    return doc
