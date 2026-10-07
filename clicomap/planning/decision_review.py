"""Optional declared decision constraints, independent of physical model fitting."""
from copy import deepcopy
from datetime import date
import math

import pandas as pd

from .drafts import evaluation_window
from .economics import compare_costs
from .impact_contract import number
from clicomap.scenarios.regional import PolicyScenario


def defaults():
    return dict(version=1, budget_million_krw=None, budget_outlay={'A': None, 'B': None},
        minimum_reduction_tonnes=None, max_restriction_days=None, decision_difference_tonnes=None,
        constraint_source='', nonmonetary={'A': '', 'B': ''}, nonmonetary_source='')


def validate_review(draft):
    config = draft['decision_review']
    if (draft.get('project_kind') not in ('long_term', 'short_term')
            or not isinstance(config, dict) or set(config) != set(defaults())
            or type(config['version']) is not int or config['version'] != 1):
        raise ValueError('판단 조건은 장기·단기 계획의 지원 버전으로 입력하세요.')
    for key in ('budget_million_krw', 'minimum_reduction_tonnes', 'decision_difference_tonnes'):
        if config[key] is not None:
            number(config[key], '판단 조건', 0, 1e12)
    limit = config['max_restriction_days']
    if limit is not None and (type(limit) is not int or not 0 <= limit <= 36600):
        raise ValueError('운행제한 예정일 한도는 0~36600의 정수로 입력하세요.')
    for key in ('budget_outlay', 'nonmonetary'):
        if not isinstance(config[key], dict) or set(config[key]) != {'A', 'B'}:
            raise ValueError('A/B 판단 자료가 모두 필요합니다.')
    for amount in config['budget_outlay'].values():
        if amount is not None:
            number(amount, '추가 공공 지출', 0, 1e12)
    for value in (*config['nonmonetary'].values(), config['constraint_source'], config['nonmonetary_source']):
        if not isinstance(value, str) or len(value) > 4000:
            raise ValueError('판단 근거·비금전 효과는 4000자 이내의 문장으로 입력하세요.')
    if (any(config[k] is not None for k in ('budget_million_krw', 'minimum_reduction_tonnes',
            'max_restriction_days', 'decision_difference_tonnes')) or any(v is not None for v in config['budget_outlay'].values())) and not config['constraint_source'].strip():
        raise ValueError('판단 조건의 출처·적용 범위를 입력하세요.')
    if any(v.strip() for v in config['nonmonetary'].values()) and not config['nonmonetary_source'].strip():
        raise ValueError('비금전 효과 메모의 근거를 입력하세요.')


def restriction_days(draft, plan):
    start, end = map(date.fromisoformat, evaluation_window(draft))
    days = set()
    for raw in draft['plans'][plan]:
        if raw['policy_type'] != 'vehicle_restriction' or draft['region'] not in raw['targets']:
            continue
        policy = PolicyScenario(**raw)
        first, last = max(start, policy.effective_start().date()), min(end, date.fromisoformat(policy.end_date))
        if first > last:
            continue
        available = {d.date().isoformat() for d in pd.date_range(first, last)}
        days.update(available if policy.active_dates is None else available.intersection(policy.active_dates))
    return len(days)


def _check(name, actual, limit, minimum=False):
    if limit is None:
        return dict(constraint=name, actual=actual, limit=None, status='not_set')
    status = 'unknown' if actual is None else 'pass' if (actual >= limit if minimum else actual <= limit) else 'fail'
    return dict(constraint=name, actual=actual, limit=limit, status=status)


def evaluate_review(calculation):
    draft = calculation['input']
    config = draft['decision_review']
    costs = {r['plan']: r for r in compare_costs(draft, calculation)}
    results = []
    for plan in ('A', 'B') if draft['b_enabled'] else ('A',):
        local = next(r for r in calculation['records'] if r['plan'] == plan and r['region'] == draft['region'])
        reduction = local.get('reduction_tonnes')
        cost = costs.get(plan, {})
        outlay = config['budget_outlay'][plan]
        basis = 'declared_public_outlay' if outlay is not None else 'unavailable'
        if outlay is None and cost.get('complete') and cost.get('cost_perspective') == 'fiscal':
            outlay, basis = cost['total_cost'], 'fiscal_cost_assumptions'
        scheduled = restriction_days(draft, plan)
        checks = [_check('budget', outlay, config['budget_million_krw']),
                  _check('minimum_reduction', reduction, config['minimum_reduction_tonnes'], minimum=True),
                  _check('restriction_days', scheduled, config['max_restriction_days'])]
        active = [r for r in checks if r['status'] != 'not_set']
        status = ('not_set' if not active else 'fail' if any(r['status'] == 'fail' for r in active)
                  else 'unknown' if any(r['status'] == 'unknown' for r in active) else 'pass')
        health = [r['avoided_cases'] for r in calculation.get('impact', {}).get('health_totals', [])
                  if r['case'] == 'central' and r['plan'] == plan]
        results.append(dict(plan=plan, reduction_tonnes=reduction,
            avoided_cases=math.fsum(health) if health else None,
            budget_outlay_million_krw=outlay, budget_basis=basis,
            gross_cost_million_krw=cost.get('total_cost') if cost.get('complete') else None,
            restriction_days=scheduled, checks=checks, status=status, nonmonetary=config['nonmonetary'][plan]))
    difference = None
    if len(results) == 2 and all(r['reduction_tonnes'] is not None for r in results):
        difference = results[1]['reduction_tonnes'] - results[0]['reduction_tonnes']
    threshold = config['decision_difference_tonnes']
    distinction = ('not_set' if threshold is None else 'unknown' if difference is None
                   else 'within_threshold' if abs(difference) <= threshold else 'above_threshold')
    return dict(version=1, region=draft['region'], period=list(evaluation_window(draft)), pollutant=draft['pollutant'],
        config=deepcopy(config), plans=results, difference_b_minus_a_tonnes=difference, distinction=distinction,
        interpretation='declared_constraints_not_legal_or_accuracy_certification')


def validate_saved_review(calculation):
    from .documents import fingerprint
    if 'decision_review' not in calculation['input']:
        if 'decision_review_result' in calculation or 'decision_review_hash' in calculation:
            raise ValueError('판단 결과에 대응하는 입력이 없습니다.')
        return
    result = calculation.get('decision_review_result')
    if (not isinstance(result, dict) or calculation.get('decision_review_hash') != fingerprint(result)
            or fingerprint(result) != fingerprint(evaluate_review(calculation))):
        raise ValueError('저장된 판단 조건·결과가 계산 기록과 다릅니다.')
