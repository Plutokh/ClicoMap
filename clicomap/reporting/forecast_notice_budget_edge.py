"""Explain a real change in eligibility at a checked, exact won boundary."""
from dataclasses import replace

from .forecast_action_rule_replay import short_model


def boundaries(case, budget):
    """List only boundaries with both amounts inside the assessed range."""
    for interval, (first, last) in enumerate(case['intervals'], 1):
        if budget['lower'] < first:
            yield dict(interval=interval, direction='entry', amounts=(first - 1, first))
        if last < budget['upper']:
            yield dict(interval=interval, direction='exit', amounts=(last, last + 1))


def _select(budget, request):
    if request.get('case') is not None:
        cases = [case for case in budget['cases'] if case['index'] == request['case']]
    else:
        cases = sorted(budget['cases'], key=lambda case: (not case['intervals'], case['intervals'][:1], case['index']))
        if request['direction'] == 'entry':
            cases = [case for case in cases if case['intervals'] and case['intervals'][0][0] == budget['minimum']]
            request = dict(request, interval=1)
    for case in cases:
        for edge in boundaries(case, budget):
            if edge['direction'] == request['direction'] and request.get('interval', edge['interval']) == edge['interval']:
                return case, edge
    raise ValueError('검토한 예산 범위 안에서 이 경계의 앞뒤 금액을 함께 확인할 수 없습니다. 다른 공지 조합이나 구간을 골라 주세요.')


def _metrics(ledger, settings):
    high, ordinary = ledger['high'], ledger['ordinary']
    return dict(high=high, ordinary=ordinary, spent_krw=ledger['spent_krw'],
                feasible=(settings.min_high is None or high >= settings.min_high)
                and (settings.max_ordinary is None or ordinary <= settings.max_ordinary))


def _changed(before, after, observations):
    rows = []
    for old, new in zip(before['rows'], after['rows'], strict=True):
        identity = 'day', 'action', 'observed_high', 'as_of', 'decision_day'
        if any(old[key] != new[key] for key in identity):
            raise ValueError('두 금액의 일별 관측·조치·확정일이 일치해야 비교할 수 있습니다.')
        if old['status'] == new['status']:
            continue
        day = old['day']
        rows.append(dict(day=day, action=old['action'], high=old['observed_high'], observed=observations[day],
                         changed_service=(old['status'] == 'responded') != (new['status'] == 'responded'),
                         before=old, after=new))
    return sorted(rows, key=lambda row: (not row['changed_service'], row['day']))


def build(review, request, evaluate):
    budget, settings = review['budget_review'], review['settings']
    case, edge = _select(budget, request)
    notices = tuple(replace(notice, announced=day) for notice, day in zip(review['notices'], case['dates'], strict=True))
    comparisons = []
    for model, before, after, observations in evaluate(notices, edge['amounts']):
        old, new = _metrics(before, settings), _metrics(after, settings)
        comparisons.append(dict(model=model, label=short_model(model) if model else '기준 예보',
                                before=old, after=new, rows=_changed(before, after, observations),
                                limiting=old['feasible'] != new['feasible']))
    change = tuple(all(row[key]['feasible'] for row in comparisons) for key in ('before', 'after'))
    if not comparisons or change != ((False, True) if edge['direction'] == 'entry' else (True, False)):
        raise ValueError('예산 구간과 경계의 일별 재계산 결과가 일치하는지 확인해 주세요.')
    return dict(edge, case=case['index'], dates=case['dates'], comparisons=comparisons)


def summary(result):
    lower, upper = result['amounts']
    before, after = ('미충족', '충족') if result['direction'] == 'entry' else ('충족', '미충족')
    labels = ' · '.join(row['label'] for row in result['comparisons'] if row['limiting'])
    return (f'공지 후보 {result["case"]}번의 총예산을 {lower:,}원에서 {upper:,}원으로 높이면 '
            f'목표 판정이 {before}에서 {after}로 바뀝니다. {labels}의 바뀐 시행일과 잔액을 결과에서 확인할 수 있습니다.')
