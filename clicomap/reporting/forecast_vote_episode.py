"""Compare one agreement and one saved single forecast on the same amount."""
from clicomap.planning.forecast_budget_review import intersect_intervals

from .forecast_episode_response import MEASURES, build
from .forecast_vote_budget import AGREEMENT, agreement_label, review_vote_budgets
from .forecast_vote_budget_trace import replay_budget_amounts


def compare(doc, vote, reference, budget=None):
    amount = vote['budget'] if budget is None else budget['amount']
    names = {AGREEMENT: agreement_label(vote), reference: vote['baselines'][reference]['label'].split('·', 1)[0].strip()}
    if amount is None:
        raise ValueError('고농도 흐름은 비교할 예산 한 금액을 정한 뒤 확인할 수 있습니다.')
    if amount == vote['budget']:
        days = {AGREEMENT: vote['daily'], reference: vote['baselines'][reference]['daily']}
    else:
        days = {method: replay_budget_amounts(doc, vote, budget['comparison'], method, [amount])[0][1]
                for method in names}
    observed = _observations(days[AGREEMENT])
    if observed != _observations(days[reference]) or any(len(rows) != len(observed) for rows in days.values()):
        raise ValueError('두 방식에 공통인 날짜와 관측값을 확인할 수 없습니다.')
    responded = {method: {row['date'] for row in rows if row['responded']} for method, rows in days.items()}
    return build(doc, observed, responded), names, amount


def _observations(rows):
    return {row['date']: (row['observed'], row['observed_event']) for row in rows}


def _cohorts(report, measure):
    cohort = {}
    for row in report['rows']:
        day = row['day']
        if measure == row['state']:
            cohort[day] = day
        elif measure == 'within_two' and row['next_day'] is not None:
            cohort[day] = day
            if row['next_high']:
                cohort[row['next_day']] = day
    return cohort


def _minimum(profile, target, ordinary_limit):
    ranges = []
    best = None
    for low, high, outcome in profile:
        if ordinary_limit is not None and outcome.ordinary > ordinary_limit:
            continue
        if best is None or outcome.episodes > best[1].episodes:
            best = low, outcome
        if outcome.episodes < target:
            continue
        if ranges and ranges[-1][1] == low-1:
            ranges[-1] = (ranges[-1][0], high)
        else:
            ranges.append((low, high))
    return ranges, best


def minimum(doc, vote, reference, measure, target, max_ordinary=None):
    """Scan exact affordability intervals for one historical episode response goal."""
    if measure not in MEASURES or type(target) is not int or not 1 <= target <= 999:
        raise ValueError('대응 유형과 최소 대응 횟수를 확인해 주세요.')
    report, labels, _ = compare(doc, vote, reference)
    if issue := report.get('issue'):
        raise ValueError(issue)
    comparison = review_vote_budgets(vote, None, max_ordinary, response_cohorts=_cohorts(report, measure))
    cases = {}
    for key, label in labels.items():
        method = comparison['methods'][key]
        profile = method['profile']
        if profile[-1][2].episodes != report['cases'][key][measure]:
            raise ValueError('현재 예산의 고농도 대응 집계와 날짜별 원장이 일치하지 않습니다.')
        ranges, best = _minimum(profile, target, max_ordinary)
        cases[key] = dict(label=label, intervals=ranges, best=best, profile=profile)
    common = intersect_intervals(cases[AGREEMENT]['intervals'], cases[reference]['intervals'])
    return dict(cases=cases, common_intervals=common, measure=measure, target=target,
                max_ordinary=max_ordinary, observed=report['totals'][measure],
                lower=comparison['lower'], upper=comparison['upper'], final_payment=comparison['final_payment'])
