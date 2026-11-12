"""Find exact budget intervals for a forecast agreement and its individual forecasts."""
from bisect import bisect_left

from clicomap.planning.forecast_budget_review import compare_forecasts
from clicomap.planning.forecast_funding_schedule import SHARED_ACCOUNT, planned_accounts


AGREEMENT = 'agreement'


def agreement_label(result):
    return f'예보 {len(result["models"])}개 중 {result["required"]}개 이상'


def budget_domain(request):
    accounts = planned_accounts(request)
    releases = request.get('releases', [])
    shared = [row for row in releases if row['account'] == SHARED_ACCOUNT]
    cap = request['budget_krw']
    floor = cap - accounts[SHARED_ACCOUNT] + sum(row['amount_krw'] for row in shared[:-1])
    final = shared[-1]['date'] if shared else None
    return floor, cap, final


def review_vote_budgets(result, target, max_ordinary, *, response_cohorts=None):
    """Apply the existing cash ledger to vote eligibility and each individual eligibility trace."""
    rule = result['rule']
    request = result['budget_request']
    methods = [(AGREEMENT, agreement_label(result), result['stats'], result['daily'])]
    methods.extend((key, item['label'], item['stats'], item['daily']) for key, item in result['baselines'].items())
    identity = dict(rule=rule, plan_id=result['plan_id'])
    replay = dict(request=request, scenarios=[], daily=[])
    for method, label, stats, daily in methods:
        replay['scenarios'].append(dict(stats, **identity, model=method, label=label, plan=result['plan']))
        replay['daily'].extend(dict(row, **identity, model=method) for row in daily)
    comparison = compare_forecasts(replay, rule, target if target is not None else 0, max_ordinary,
                                   response_cohorts=response_cohorts)
    base, = comparison['cases']
    plan, = comparison['common']
    if (base['lower'], base['upper'], base['final_payment']) != budget_domain(request):
        raise ValueError('예산 범위와 지급 일정이 같은 계산 조건을 사용했는지 확인해 주세요.')
    return dict(lower=base['lower'], upper=base['upper'], target=target, max_ordinary=max_ordinary,
                final_payment=base['final_payment'], fixed_releases=base['fixed_releases'], reserved=base['reserved'],
                methods={row['model']: row for row in plan['tradeoff']['by_forecast']})


def resolve_amount(comparison, request):
    if request.get('reference') == 'cap':
        return comparison['upper']
    if request.get('reference') == 'agreement_minimum':
        intervals = comparison['methods'][AGREEMENT]['intervals']
        if not intervals:
            raise ValueError('합의 방식이 두 목표를 충족하는 예산이 현재 범위에 없습니다. 비교할 금액을 직접 알려주세요.')
        return intervals[0][0]
    amount = request.get('amount')
    if type(amount) is not int or not comparison['lower'] <= amount <= comparison['upper']:
        raise ValueError(f'같은 지급 조건에서 {comparison["lower"]:,}원부터 {comparison["upper"]:,}원까지 비교할 수 있습니다.')
    return amount


def outcome_at_budget(method, amount):
    intervals = method['profile']
    index = bisect_left(intervals, amount, key=lambda interval: interval[1])
    if index == len(intervals) or amount < intervals[index][0]:
        raise ValueError('선택한 예산의 집행 결과가 없습니다.')
    return intervals[index][2]


def outcome_status(outcome, target, max_ordinary):
    if target is None:
        return '대응일 비교'
    reasons = []
    if outcome.events < target:
        reasons.append('고농도 대응 부족')
    if max_ordinary is not None and outcome.ordinary > max_ordinary:
        reasons.append('평상시 대응 초과')
    return ' · '.join(reasons) if reasons else '충족'
