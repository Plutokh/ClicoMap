"""Evaluate one plan without Streamlit, global paths, or file writes."""
from typing import Callable
from .contracts import PlanningRequest, PlanningInputs, CalculationSnapshot, ComparisonResult, Progress
from .comparison import (calculate_project, calculate_emissions, research_comparisons,
                         EMISSION_CONDITIONS, PROJECT_CONDITIONS)
from .documents import snapshot
from .validation import validate_draft
from .policy_goals import comparison_basis, GOAL_CONDITION


def compute_plan(request: PlanningRequest, inputs: PlanningInputs,
                 progress: Progress | None = None) -> ComparisonResult:
    """Calculate a validated request. The UI may cache this deterministic step."""
    if request['workflow'] == 'research':
        return ComparisonResult(research_comparisons(request, inputs.curve), list(inputs.curve.bundle['conditions']))
    if 'multi_species' in request:
        from .multi_species import compute as compute_multi
        return compute_multi(request, inputs)
    if request.get('project_kind') in ('long_term', 'short_term'):
        records, series = calculate_project(request, inputs, progress)
        if 'road_comparison' in request:
            from .road_comparison import analyze_road_comparison, CONDITIONS
            conditions = [*PROJECT_CONDITIONS[:2], *PROJECT_CONDITIONS[3:], *CONDITIONS]
            return ComparisonResult(records, conditions, series, analyze_road_comparison(request, inputs.capss))
        if 'compound_comparison' in request:
            from .compound_comparison import analyze_compound_comparison
            analysis = analyze_compound_comparison(request, inputs.capss)
            return ComparisonResult(records, [*PROJECT_CONDITIONS, *analysis['conditions']], series,
                                    compound_analysis=analysis)
        return ComparisonResult(records, list(PROJECT_CONDITIONS), series)
    return ComparisonResult(calculate_emissions(request, inputs), list(EMISSION_CONDITIONS))


def evaluate_plan(request: PlanningRequest, inputs: PlanningInputs, *,
                  progress: Progress | None = None,
                  decision_evidence: dict | None = None,
                  compute: Callable[[PlanningRequest, PlanningInputs, Progress | None], ComparisonResult] = compute_plan
                  ) -> CalculationSnapshot:
    """Validate on every call and take a fresh snapshot, including on cache hits.

    ``compute`` is a calculation-only hook for the UI cache. It must preserve
    compute_plan's contract; validation and snapshot creation remain here.
    """
    receptors = inputs.curve.bundle['receptor_ids'] if inputs.curve is not None else []
    draft = validate_draft(request, inputs.codes, receptors)
    if not isinstance(inputs.versions.get('response_model'), str):
        raise ValueError('계산에 사용할 자료·모델 버전이 필요합니다.')
    if draft['workflow'] == 'research':
        if inputs.curve is None:
            raise ValueError('연구용 농도 반응 자료가 준비되지 않았습니다.')
    elif inputs.capss is None or inputs.edges is None or inputs.capss.empty or inputs.edges.empty:
        raise ValueError('지역 배출자료와 공간 연결 자료가 필요합니다.')
    from .capss_inventory import validate_request as validate_inventory_request
    inventory_notices = validate_inventory_request(draft, inputs.capss)
    from .policy_readiness import validate_automatic_claims
    validate_automatic_claims(draft, inputs.capss, inputs.target_context)
    if draft.get('project_kind') in ('short_term', 'long_term'):
        from .multi_species import check_policy_inventory
        check_policy_inventory(draft, inputs.capss)
    from .industrial_shutdown import active_shutdowns, check_inventory
    for _, policy in active_shutdowns(draft):
        check_inventory(policy, inputs.capss, draft['base_year'])
    if decision_evidence is not None:
        from .decision_evidence import validate_evidence
        decision_evidence = validate_evidence(decision_evidence, draft)
    result = compute(draft, inputs, progress)
    conditions = list(result.conditions)
    conditions.extend(inventory_notices)
    from .policy_actions import industrial_target_notices
    conditions.extend(industrial_target_notices(draft, inputs.capss))
    if draft['workflow'] == 'emissions' and comparison_basis(draft) == '목표 달성 가정 포함':
        conditions.append(GOAL_CONDITION)
    if active_shutdowns(draft):
        from clicomap.scenarios.industrial_shutdown import CONDITION
        conditions.append(CONDITION)
    calculation = snapshot(draft, inputs.versions, result.records, conditions, result.series,
                           decision_evidence=decision_evidence)
    if result.emission_analysis is not None:
        from copy import deepcopy
        from .documents import fingerprint
        from .multi_species import validate_saved
        calculation['emission_analysis'] = deepcopy(result.emission_analysis)
        calculation['emission_analysis_hash'] = fingerprint(calculation['emission_analysis'])
        validate_saved(calculation)
    if result.compound_analysis is not None:
        from copy import deepcopy
        from .documents import fingerprint
        from .compound_comparison import validate_saved_analysis as validate_compound_analysis
        calculation['compound_analysis'] = deepcopy(result.compound_analysis)
        calculation['compound_analysis_hash'] = fingerprint(calculation['compound_analysis'])
        validate_compound_analysis(calculation)
    if result.road_analysis is not None:
        from copy import deepcopy
        from .documents import fingerprint
        from .road_comparison import validate_saved_analysis
        calculation['road_analysis'] = deepcopy(result.road_analysis)
        calculation['road_analysis_hash'] = fingerprint(calculation['road_analysis'])
        validate_saved_analysis(calculation)
    if 'assessment' in draft:
        from .impact import evaluate_impact
        from .documents import fingerprint
        calculation['impact'] = evaluate_impact(calculation)
        calculation['impact_hash'] = fingerprint(calculation['impact'])
        if draft['workflow'] == 'emissions' and calculation['impact']['concentration']:
            representative = 'representative' in draft['assessment']
            calculation['conditions'] = [
                ('대표 가정으로 산정한 조건부 농도·건강·비용 결과입니다. 선택 지역의 가정 인구에만 적용하며 실제 정책 효과 검증이 아닙니다.'
                 if representative else '기본 배출 엔진의 농도 열은 미산출입니다. 연결한 외부 모형의 농도 결과·기간·범위는 통합평가 결과를 따릅니다.')
                if condition == EMISSION_CONDITIONS[-1] else condition for condition in calculation['conditions']]
    if 'decision_review' in draft:
        from .decision_review import evaluate_review, validate_saved_review
        from .documents import fingerprint
        calculation['decision_review_result'] = evaluate_review(calculation)
        calculation['decision_review_hash'] = fingerprint(calculation['decision_review_result'])
        validate_saved_review(calculation)
    if 'acute_health' in draft:
        from .acute_health import from_calculation, validate_saved
        from .documents import fingerprint
        calculation['acute_health_result'] = from_calculation(calculation)
        calculation['acute_health_hash'] = fingerprint(calculation['acute_health_result'])
        validate_saved(calculation)
    return calculation
