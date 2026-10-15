"""Direct incremental costs entered by a planner; no inferred health benefits."""
from copy import deepcopy
from datetime import date
import math

from .drafts import evaluation_window

FIELDS = ('investment', 'operating', 'savings', 'disruption')


def empty_economics():
    return {'enabled': False, 'discount_pct': 0., 'note': '',
            'plans': {plan: {field: None for field in FIELDS} for plan in ('A', 'B')}}


def validate_support(support):
    if not isinstance(support, dict) or set(support) - {'version', 'economics', 'baseline'} or type(support.get('version')) is not int or support.get('version') != 1:
        raise ValueError('판단 보조 입력의 버전을 확인해 주세요.')
    if 'economics' in support:
        value = support['economics']
        expected = {'enabled', 'discount_pct', 'note', 'plans'}
        if isinstance(value, dict) and 'activity' in value:
            from .activity_costs import validate_profile
            validate_profile(value['activity'])
            expected.add('activity')
            if 'representative' in value:
                raise ValueError('실행량과 감축량 비용 방식 중 하나만 선택해 주세요.')
        if isinstance(value, dict) and 'representative' in value:
            from .representative import validate_cost_profile
            validate_cost_profile(value['representative'])
            expected.add('representative')
        if not isinstance(value, dict) or set(value) != expected:
            raise ValueError('비용 비교 입력의 형식을 확인해 주세요.')
        if type(value['enabled']) is not bool or not isinstance(value['note'], str) or len(value['note']) > 4000:
            raise ValueError('비용 비교 상태와 입력 근거를 확인해 주세요.')
        _number(value['discount_pct'], 100, '할인율')
        if not isinstance(value['plans'], dict) or set(value['plans']) != {'A', 'B'}:
            raise ValueError('A/B 비용 입력이 모두 필요합니다.')
        for costs in value['plans'].values():
            if not isinstance(costs, dict) or set(costs) != set(FIELDS):
                raise ValueError('투자비·운영비·절감액·손실 입력을 확인해 주세요.')
            for amount in costs.values():
                if amount is not None:
                    _number(amount, 1e12, '금액(백만원)')
    if 'baseline' in support:
        baseline = support['baseline']
        if not isinstance(baseline, dict) or set(baseline) != {'pm25', 'date', 'source', 'region'}:
            raise ValueError('현재 농도의 값·날짜·출처·지역이 필요합니다.')
        if baseline['pm25'] is not None:
            _number(baseline['pm25'], 5000, '현재 PM2.5')
        if not isinstance(baseline['date'], str) or date.fromisoformat(baseline['date']).isoformat() != baseline['date']:
            raise ValueError('농도 기준일을 확인해 주세요.')
        if not isinstance(baseline['source'], str) or len(baseline['source']) > 500:
            raise ValueError('농도 출처는 500자 이내로 입력해 주세요.')
        if not isinstance(baseline['region'], str) or len(baseline['region']) != 5 or not baseline['region'].isdigit():
            raise ValueError('농도 기준 지역을 확인해 주세요.')
    return deepcopy(support)


def _number(value, maximum, label):
    if type(value) not in (int, float) or not math.isfinite(value) or not 0 <= value <= maximum:
        raise ValueError(f'{label}: 0~{maximum:g} 사이의 유한한 숫자가 필요합니다.')


def compare_costs(draft, calculation=None):
    """Return only complete alternatives; None is missing, zero is an explicit zero.

    Amounts are millions of KRW, incremental to the selected reference, for the
    entire policy package. Long-term investment is at t=0 and recurring amounts
    at each year-end. Short-term amounts are whole-window totals, undiscounted.
    """
    if 'compound_comparison' in draft:
        from .compound_costs import compare_compound_costs
        return compare_compound_costs(draft)
    support = validate_support(draft.get('decision_support', {'version': 1}))
    config = support.get('economics', empty_economics())
    if not config['enabled'] or draft.get('project_kind') not in ('long_term', 'short_term'):
        return []
    if 'activity' in config:
        from .activity_costs import compare_activity_costs
        return compare_activity_costs(draft, config)
    if 'representative' in config:
        from .representative import resolve_costs
        config = resolve_costs(draft, calculation)
    start, end = map(date.fromisoformat, evaluation_window(draft))
    annual = draft['project_kind'] == 'long_term'
    years = end.year - start.year + 1 if annual else 1
    if years < 1 or start > end:
        raise ValueError('비용 비교 기간을 확인해 주세요.')
    results = []
    for plan in ('A', 'B') if draft['b_enabled'] else ('A',):
        costs = config['plans'][plan]
        missing = [field for field in FIELDS if costs[field] is None]
        if missing:
            results.append({'plan': plan, 'complete': False, 'missing': missing})
            continue
        recurring = costs['operating'] + costs['disruption'] - costs['savings']
        cashflows = [{'period': '초기', 'net_cost': costs['investment'], 'present_cost': costs['investment']}]
        for offset in range(1, years + 1):
            factor = (1 + config['discount_pct'] / 100) ** offset if annual else 1
            cashflows.append({'period': str(start.year + offset - 1) if annual else f'{start} ~ {end}',
                              'net_cost': recurring, 'present_cost': recurring / factor})
        results.append({'plan': plan, 'complete': True,
                        'total_cost': costs['investment'] + years * (costs['operating'] + costs['disruption']),
                        'total_savings': years * costs['savings'],
                        'net_cost': sum(row['net_cost'] for row in cashflows),
                        'present_cost': sum(row['present_cost'] for row in cashflows),
                        'cashflows': cashflows, 'unit': '백만원', 'basis': 'incremental_to_reference',
                        **({'representative': True, 'amounts': deepcopy(costs)} if 'representative' in config else {})})
    return results
