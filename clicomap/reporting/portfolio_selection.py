"""Explain a saved budget optimization without solving a different problem."""

from math import fsum, isclose, ulp

from .fiscal_ledger import LABELS

_CAPACITY_FIELDS = {'bus_pm_nox': 'bus_capacity', 'lng_boiler': 'boiler_capacity'}
_FISCAL_POLICY = {'bus_pm_nox': 'vehicle', 'lng_boiler': 'boiler'}


def explain(result):
    """Use one common limiting scenario to reconcile the chosen plan's contributions."""
    if result['kind'] not in ('portfolio', 'calendar'):
        return None
    doc = result['document']
    request = doc['request']
    budget = request.get('budget_krw')
    if (request['mode'] != 'max_reduction' or budget is None or request['goal'] == 'tradeoffs'
            or doc.get('model') == 'fixed_execution_effects_v1'):
        return None
    selected = doc.get('best_ids', ()) if result['kind'] == 'portfolio' else (doc.get('best_id'),)
    plan = next((row for row in doc['candidates'] if row['id'] in selected), None)
    if plan is None:
        return None

    primary = doc.get('primary_pollutant', request['goal'])
    cases = doc['unit_response']['scenarios']
    effects = plan['scenario_effects_kg']
    case = min(cases, key=lambda row: effects[row['id']][primary])
    actions = doc['unit_response']['actions']
    rows = []
    for action, quantity in zip(actions, plan['quantities'], strict=True):
        cost = action['public_cost_krw']
        effect = action['effects_kg'][case['id']].get(primary)
        # The solver's upper bound can already include the total or earmarked budget.
        # Keep the declared site limit independent so a funding cap is attributed once.
        site_cap = action.get('declared_site_capacity', request.get(_CAPACITY_FIELDS.get(action['id'])))
        rows.append(dict(id=action['id'], name=action['name'], quantity=quantity, cap=site_cap,
                         unit_cost=cost, cost=quantity * cost, unit_kg=effect,
                         contribution_kg=quantity * effect if quantity else 0.0))

    spent = sum(row['cost'] for row in rows)
    remaining = budget - spent
    total_kg = fsum(row['contribution_kg'] for row in rows)
    saved_kg = plan['minimum_reductions'][primary] * 1000
    if (remaining < 0 or spent != plan['public_cost_krw']
            or remaining != plan.get('remaining_budget_krw', budget - plan['public_cost_krw'])
            or not isclose(total_kg, saved_kg, abs_tol=1e-7, rel_tol=1e-9)):
        raise ValueError('선택안의 정책별 기여 합계가 분석 기록과 다릅니다.')

    constraints = []
    limits = {item['id']: item for item in doc.get('resource_limits', ())}
    resources = {item['id']: item for item in plan.get('resource_ledger', ())}
    required = set(request['minimum_tonnes']) | {primary}
    for index, (row, action) in enumerate(zip(rows, actions, strict=True)):
        reasons = []
        if request.get('policy_focus') not in (None, 'both', _FISCAL_POLICY.get(row['id'])):
            reasons.append('검토 정책 범위에서 제외')
        if row['cap'] is not None and row['quantity'] >= row['cap']:
            reasons.append('물량 상한 도달')
        if row['unit_cost'] > remaining:
            reasons.append('총예산 잔액 부족')
        for key, limit in limits.items():
            fund = resources[key]
            if limit['coefficients'][index] > fund['limit'] - fund['amount']:
                reasons.append(f'{LABELS[key]} 잔액 부족')
        if any(action['effects_kg'][exam['id']].get(s) is None for exam in cases for s in required):
            reasons.append('필수 물질 효과 근거 부족')
        for pollutant, minimum in request['minimum_tonnes'].items():
            for exam in cases:
                exam_id = exam['id']
                effect = action['effects_kg'][exam_id].get(pollutant)
                if effect is not None and effect < 0:
                    limit = minimum * 1000
                    after = effects[exam_id][pollutant] + effect
                    if after < limit - 64 * ulp(max(abs(after), abs(limit))):
                        reasons.append(f'{pollutant} 최소 목표 미달')
                        break
        if not request['allow_mix'] and not row['quantity'] and any(plan['quantities']):
            reasons.append('단일 정책 제한')
        constraints.append((row['id'], tuple(reasons)))

    names = {row['id']: row['name'] for row in rows}
    alternatives = []
    for candidate in doc['candidates']:
        if candidate['id'] == plan['id'] or candidate['kind'] == 'baseline':
            continue
        score = candidate['minimum_reductions'][primary]
        label = ' + '.join(f"{row['name']} {amount:,}대" for row, amount in zip(rows, candidate['quantities'], strict=True) if amount)
        alternatives.append(dict(name=label, cost=candidate['public_cost_krw'], score_kg=None if score is None else score * 1000,
                                 difference_kg=None if score is None else saved_kg - score * 1000,
                                 feasible=candidate.get('feasible', candidate.get('conditional_constraints_satisfied'))))
    failed = []
    for trial in doc.get('comparison_trials', doc.get('trials', ())):
        role = trial['role']
        outcome = trial.get('outcome', trial)
        if outcome['feasible'] or not role.startswith(('single_', '단일 정책 · ', 'combination', '복합 실행')):
            continue
        single_id = role.removeprefix('single_') if role.startswith('single_') else next(
            (key for key, name in names.items() if role == '단일 정책 · '+name), None)
        label = '단일 · '+names[single_id] if single_id in names else '복합 실행안'
        relevant = [(names.get(entry['id'], entry['id']), ', '.join(entry['species'])) for entry in outcome.get('excluded', ())
                    if single_id is None or entry['id'] == single_id]
        reason = ' · '.join(f'{name} {species} 효과 근거 부족' for name, species in relevant)
        failed.append((label, reason or '입력된 한도와 목표를 모두 만족하는 실행량 없음'))

    return dict(rows=rows, case=case, case_count=len(cases), primary=primary, cost=spent,
                budget=budget, remaining=remaining, total_kg=total_kg, allow_mix=request['allow_mix'],
                quantities=plan['quantities'], constraints=dict(constraints), resources=tuple(resources.values()),
                goals=[(pollutant, limit * 1000, plan['minimum_reductions'][pollutant] * 1000)
                       for pollutant, limit in request['minimum_tonnes'].items()], alternatives=alternatives, failed=failed)
