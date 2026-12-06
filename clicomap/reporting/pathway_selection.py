"""Attribute a saved monthly optimum using its original cohort coefficients."""

from math import fsum, isclose

import numpy as np

from clicomap.planning import policy_pathways as planning
from .pathway_audit import monthly_audit


UNIT_LABELS = {'industry_control': '개소', 'road_dust': '구간', 'road_rental': '일', 'road_extra': '일'}


def explain_pathway(doc, *, include_local_comparison=True):
    request = doc['request']
    reference = request['provenance'].get('sector_reference')
    if (request['schema'] != 1 or request['mode'] != 'max_reduction'
            or doc['status'] != 'conditional_plan' or doc['solver']['status'] != 'optimal_within_declared_model'):
        return None
    primary = request['goal']
    result = doc['totals'][primary]['low_kg']
    if result is None:
        return None
    matrix = planning._matrices(request)
    cases = matrix['cases']
    case = min(cases, key=lambda name: doc['scenario_totals'][name][primary])
    ci, si = cases.index(case), planning.SPECIES.index(primary)
    n = request['months']
    quantities = np.array([q for policy in request['policies'] for q in doc['orders'][policy['id']]])
    budget = np.array([month['budget_krw'] for month in doc['monthly']])
    coefficients, lower, upper = planning._constraints(request, matrix, budget)
    coefficients = np.array(coefficients)
    current = coefficients @ quantities
    stock_end = n + len(request['policies'])
    target_end = stock_end + len(request['targets']) * len(cases)
    reason_groups = ((slice(0, n), '월별 가용 예산 부족'), (slice(n, stock_end), '총 물량 상한 도달'),
                     (slice(stock_end, target_end), '물질별 감축 목표 제약'),
                     (slice(target_end, None), '공동 배출원 감축 상한'))
    rows = []
    for index, policy in enumerate(request['policies']):
        start = index*n
        slots = slice(start, start+n)
        orders = quantities[slots]
        cost = matrix['costs'][:, slots] @ orders
        operations = matrix['op'][:, slots] @ orders
        effects = matrix['effects'][ci, si, :, slots] @ orders
        for existing in policy['existing']:
            old_cost, old_op, old_effect, _ = planning._cohort(policy, 0, n, matrix['clock'], cases, existing)
            cost += old_cost * existing['quantity']
            operations += old_op * existing['quantity']
            effects += old_effect[ci, si] * existing['quantity']

        selected = int(orders.sum())
        if selected >= policy['stock']:
            reason = '총 물량 상한 도달'
        else:
            free = [j for j in range(start, start+n) if quantities[j]+1 <= matrix['bounds'][j][1]]
            effective = [j for j in free if np.any(matrix['effects'][:, si, :, j].sum(axis=1) > 1e-8)]
            if not free:
                reason = '월별 설치·참여 한도 또는 확정 발주'
            elif not effective:
                reason = '남은 발주 월에서 평가기간 내 추가 감축 없음'
            else:
                one_more = current[:, None] + coefficients[:, effective]
                fails = (one_more < np.asarray(lower)[:, None]-1e-5) | (one_more > np.asarray(upper)[:, None]+1e-5)
                if not np.all(np.any(fails, axis=0)):
                    reason = '한도상 추가 가능 · 최소 경우 효과와 지출로 순위 비교'
                else:
                    blocking = [label for area, label in reason_groups if np.all(np.any(fails[area], axis=0))]
                    reason = ' · '.join(blocking) if blocking else '발주 월마다 서로 다른 예산·효과 제약이 적용됨'
        unit = UNIT_LABELS.get(policy['id'], '단위')
        annual_rate = policy['effects_annual_kg'][case].get(primary) if unit != '일' and 'monthly_effects_kg' not in policy else None
        rows.append(dict(id=policy['id'], name=policy['name'], quantity=selected, cap=policy['stock'],
                         unit=unit, annual_rate=annual_rate,
                         installation=float((cost-operations).sum()), operation=float(operations.sum()),
                         monthly_operation=operations.tolist(), monthly_contribution=effects.tolist(),
                         cost=float(cost.sum()), contribution_kg=float(effects.sum()), lead=policy['lead_months'],
                         orders=[(month, int(q)) for month, q in zip(matrix['clock'], orders, strict=True) if q],
                         reason=reason, basis=policy['effect_basis'],
                         first_effect=next((m for m, effect in zip(matrix['clock'], effects, strict=True)
                                            if abs(effect) > 1e-8), None)))

    spend = fsum(row['cost'] for row in rows)
    total = fsum(row['contribution_kg'] for row in rows)
    if (not isclose(spend, doc['nominal_spend_krw'], abs_tol=.01, rel_tol=0)
            or not isclose(total, result, abs_tol=1e-6, rel_tol=1e-9)):
        raise ValueError('정책별 지출·감축 기여 합계와 월별 분석 값이 다릅니다.')
    context = {}
    labels = reference['case_labels'] if reference else {}
    if reference and primary == 'PM10':
        from clicomap.planning.sector_public_reference import screened_candidate

        context = dict(reference=reference, screened=screened_candidate(request),
                       applied_cases=[(labels.get(name, name), doc['scenario_totals'][name][primary]) for name in cases])
        case = labels.get(case, case)
        if operations := reference.get('road_operations'):
            industry = next((row for row in rows if row['id'] == 'industry_control'), None)
            context['road_operations'] = operations
            context['industry_commitment'] = industry['cost'] if industry else 0
            if local := reference.get('local_review'):
                from clicomap.planning.ulsan_namgu_road_reference import compare_available_roads

                context['local_review'] = local
                comparison = compare_available_roads(request) if include_local_comparison else None
                if comparison:
                    alternate = explain_pathway(comparison.pop('document'), include_local_comparison=False)
                    context['local_comparison'] = dict(comparison, trace=alternate)
            else:
                from clicomap.planning.road_cleaning_operations import one_day_rental

                context['one_day_rental'] = one_day_rental(request)
    return dict(rows=rows, primary=primary, case=case, cases=len(cases), start=matrix['clock'][0],
                end=matrix['clock'][-1], region=request['region_name'], budget=float(budget.sum()), spend=spend,
                cash=doc['monthly'][-1]['cash_krw'], expired=doc['monthly'][-1]['expired_krw'], total=total,
                scope=request['cost_scope'], declared=request['provenance']['kind']=='user_declared',
                goals=[(item['species'], item['minimum_kg'], item['value_kg']) for item in doc['targets']],
                audit=monthly_audit(doc, matrix, quantities, si, ci, labels), **context)
