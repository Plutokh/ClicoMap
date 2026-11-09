"""Compare advance cash commitments with a same-information service-day control."""
from clicomap.planning.forecast_advance_commitment import Service, Terms, replay
from clicomap.planning.forecast_budget_frontier import MAX_PLATEAUS, Outcome
from clicomap.planning.forecast_decision import flags

from .forecast_action_rule_replay import CUSTOM
from .forecast_vote_budget import budget_domain
from .forecast_vote_budget_trace import adjusted_releases
from .forecast_vote_replay import _saved_frames


ON_DAY = '시행일에 결정'
ADVANCE = '사전 확정'


def _revision(doc, actions, variant, dates):
    frames = _saved_frames(doc, tuple(dict.fromkeys(variant['action_models'].values())), horizon=1)
    output = {}
    for action in actions:
        key = action['action']
        source = frames[variant['action_models'][key]]
        if source['date'].dt.strftime('%Y-%m-%d').tolist() != dates:
            raise ValueError('시행일 재확인에 사용할 같은 날짜의 전날 관측 예보가 필요합니다.')
        condition = dict(doc['decision'], **(action['trigger'] or {}))
        _, alarms, _ = flags(source, condition, variant['rules'][key])
        output[key] = dict(zip(dates, map(bool, alarms), strict=True))
    return output


def _services(doc, comparison, *, recheck):
    variant = comparison['variants'][CUSTOM]
    if 'action_models' not in variant:
        raise ValueError('사전 확정에는 조치마다 보관 예보 한 개를 지정해 주세요.')
    rows = variant['daily']
    actions = comparison['budget_request']['actions']
    dates = [row['date'] for row in rows]
    revised = _revision(doc, actions, variant, dates) if recheck else {}
    return [Service(row['date'], key, row['observed_event'], row['actions'][key] != 'rule',
                    row['actions'][key] != 'calendar',
                    row.get('action_observation_dates', {}).get(key, row['latest_observation_date']),
                    key in revised and not revised[key][row['date']])
            for row in rows for key in comparison['actions']]


def _goal_profile(run, lower, cap, target, ordinary, final):
    amount, spans = lower, []
    for _ in range(MAX_PLATEAUS):
        result = run(amount, final)
        breakpoint = result['next_budget_krw']
        upper = cap if breakpoint is None else min(cap, breakpoint - 1)
        outcome = Outcome(result['high'], result['ordinary'], result['spent_krw'])
        if outcome.events >= target and (ordinary is None or outcome.ordinary <= ordinary):
            if spans and spans[-1][1] + 1 == amount:
                spans[-1] = (spans[-1][0], upper)
            else:
                spans.append((amount, upper))
        if upper == cap:
            return spans
        amount = upper + 1
    raise ValueError('예산에 따라 확정과 집행이 바뀌는 지점이 너무 많습니다. 더 좁은 범위에서 비교해 주세요.')


def compare(doc, comparison, terms, *, recheck, amount=None, target=None, max_ordinary=None):
    if type(recheck) is not bool:
        raise ValueError('시행일에 전날 관측 예보로 다시 확인할지 알려주세요.')
    if target is not None and (type(target) is not int or not 0 <= target <= 999
            or max_ordinary is not None and (type(max_ordinary) is not int or not 0 <= max_ordinary <= 999)):
        raise ValueError('고농도일 최소 대응과 평상시 대응 상한을 확인해 주세요.')
    request = comparison['budget_request']
    lower, cap, final = budget_domain(request)
    current = cap if amount is None else amount
    installments = adjusted_releases(request, current)
    costs = {item['action']: item['daily_cost_krw'] for item in request['actions']}
    services = _services(doc, comparison, recheck=recheck)
    if not services:
        raise ValueError('사전 확정을 비교할 시행일이 없습니다.')
    day_control = dict.fromkeys(costs, Terms(0, 0, 0))

    def compare_method(method_terms):
        def run(budget, flexible=None):
            releases = installments if budget == current else adjusted_releases(request, budget)
            return replay(services, method_terms, costs, budget, funding=request.get('funding'), releases=releases,
                          exclusive=request['allocation'] == 'exclusive', flexible_after=flexible)

        current_result = run(current)
        if target is not None:
            current_result['intervals'] = _goal_profile(run, lower, cap, target, max_ordinary, final or services[0].day)
        return current_result

    return dict(amount=current, lower=lower, cap=cap, recheck=recheck, target=target, max_ordinary=max_ordinary,
                terms=terms, methods={ON_DAY: compare_method(day_control), ADVANCE: compare_method(terms)})
