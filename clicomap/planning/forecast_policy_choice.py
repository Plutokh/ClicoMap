"""Screen archived replay plans against all selected forecast methods."""
from collections import defaultdict


def describe(row):
    labels = [row['plan']]
    if 'release_profile' in row:
        labels.append('시작일 전액' if row['release_profile']=='upfront' else '지정 지급')
    if 'calendar_profile' in row:
        labels.append('기간 내 매일' if row['calendar_profile']=='open' else '지정 운영일')
    return ' · '.join(labels)


def _dominates(a,b):
    comparisons = [(left,right) for v,w in zip(a,b,strict=True) for left,right in zip(v,w,strict=True)]
    return all(left<=right for left,right in comparisons) and any(left<right for left,right in comparisons)


def _bounds(values):
    return min(values),max(values)


def review(replay, rule, minimum=None):
    """Rank only under shared dates, forecast methods, fixed alert and common budget."""
    if minimum is not None and (type(minimum) is not int or minimum<0):
        raise ValueError('최소 대응 일수는 0 이상의 정수로 알려주세요.')
    if rule not in replay['request']['rules']:
        raise ValueError('현재 계산의 경보 기준을 선택해 주세요.')
    scenarios = [row for row in replay['scenarios'] if row['rule']==rule]
    by_plan = defaultdict(dict)
    forecast = {}
    coverage = set()
    for row in scenarios:
        plan,model = row.get('plan_id'),row['model']
        if model in by_plan[plan]:
            raise ValueError('같은 시행안에 예보 방법이 중복됐습니다.')
        if not 0<=row['events_served']<=row['observed_events']<=row['days']:
            raise ValueError('대응일과 관측일이 일치하지 않습니다.')
        if not 0<=row['non_events_served']<=row['days']-row['observed_events']:
            raise ValueError('관측 기준 밖 대응일과 관측일이 일치하지 않습니다.')
        if not 0<=row['spent_krw']<=replay['request']['budget_krw']:
            raise ValueError('예산을 넘는 시행안은 비교할 수 없습니다.')
        by_plan[plan][model] = row
        forecast[model] = row['label']
        coverage.add((row['days'],row['observed_events']))
    if len(forecast)<2:
        raise ValueError('같은 조건으로 예보 방법 두 가지 이상을 계산해 주세요.')
    if len(by_plan)<2:
        raise ValueError('같은 조건으로 계산한 시행안이 두 가지 이상 필요합니다.')
    if len(coverage)!=1 or any(set(rows)!=set(forecast) for rows in by_plan.values()):
        raise ValueError('공통 예보와 관측 날짜가 모두 일치하는 시행안을 비교해 주세요.')
    days,observed = next(iter(coverage))
    records = []
    vectors = {}
    for key,rows in by_plan.items():
        result = [rows[m] for m in forecast]
        served = [row['events_served'] for row in result]
        ordinary = [row['non_events_served'] for row in result]
        cost = [row['spent_krw'] for row in result]
        vectors[key] = list(zip((-value for value in served),ordinary,cost,strict=True))
        records.append(dict(id=key,label=describe(result[0]),served=_bounds(served),ordinary=_bounds(ordinary),
            cost=_bounds(cost),models_meeting=sum(value>=minimum for value in served) if minimum is not None else None,
            method_served=dict(zip(forecast,served,strict=True))))
    for row in records:
        key = row['id']
        row['frontier'] = not any(_dominates(other,vectors[key]) for other_key,other in vectors.items() if other_key!=key)
    highest = {model:max(row['method_served'][model] for row in records) for model in forecast}
    common_best = [row['id'] for row in records if row['method_served']==highest]
    eligible = [row for row in records if row['models_meeting']==len(forecast)]
    lowest = min((row['cost'][1] for row in eligible),default=None)
    leaders = [row['id'] for row in eligible if row['cost'][1]==lowest]
    return dict(rule=rule,days=days,observed=observed,methods=forecast,minimum=minimum,
                records=records,common_best_response=common_best,eligible_count=len(eligible),
                lowest_max_spending=lowest,leaders=leaders)
