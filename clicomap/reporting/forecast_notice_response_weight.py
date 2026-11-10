"""Rank announcement candidates by worst matched forecast at one fixed budget."""
from fractions import Fraction
from itertools import combinations

from clicomap.planning.forecast_response_weight import MAX_WEIGHT, highest_missed


def _upper_lines(records):
    """Retain lines that can attain the maximum for a positive weight."""
    best = -1
    lines = []
    for missed, ordinary in sorted({(row['missed'], row['ordinary']) for row in records}, reverse=True):
        if ordinary > best:
            lines.append((missed, ordinary))
            best = ordinary
    return tuple(lines)


def _turns(cases):
    profiles = {case['index']: _upper_lines(case['forecasts']) for case in cases}
    if len(set(profiles.values())) < 2:
        return
    lines = set(line for profile in profiles.values() for line in profile)
    points = {Fraction(b[1] - a[1], a[0] - b[0]) for a, b in combinations(lines, 2) if a[0] != b[0]}
    for point in sorted(x for x in points if 0 < x < MAX_WEIGHT):
        numerators = {(m, n): m * point.numerator + n * point.denominator for m, n in lines}
        maxima = {case: max(numerators[line] for line in profile) for case, profile in profiles.items()}
        best = min(maxima.values())
        tied = {case: [line[0] for line in profiles[case] if numerators[line] == best]
                for case, value in maxima.items() if value == best}
        if len(tied) < 2:
            continue
        left = {case: min(slopes) for case, slopes in tied.items()}
        right = {case: max(slopes) for case, slopes in tied.items()}
        lower = sorted(case for case, slope in left.items() if slope == max(left.values()))
        higher = sorted(case for case, slope in right.items() if slope == min(right.values()))
        if lower != higher:
            yield dict(weight=point, below=lower, above=higher)


def review(search, observed_high, budget, weight):
    if weight is not None and (not isinstance(weight, Fraction) or not 0 <= weight <= MAX_WEIGHT):
        raise ValueError(f'기준일 미대응 부담을 0~{MAX_WEIGHT:,}배 사이로 알려주세요.')
    models = search.get('models')
    settings = search['settings']
    observations = search.get('observations') or {}
    events = {day: value for day, (value, high) in observations.items() if high}
    cases = []
    for index, row in enumerate(sorted(search['rows'], key=lambda row: row['dates']), 1):
        sources = {model: row['by_model'][model] for model in models} if models else {None: row}
        forecasts = []
        meets = []
        for model, value in sources.items():
            missed = observed_high - value['high']
            ordinary, spending = value['ordinary'], value['spent_krw']
            if not 0 <= missed <= observed_high or ordinary < 0 or not 0 <= spending <= budget:
                raise ValueError('해당 예산과 관측 기간에서 계산한 대응 결과를 확인해 주세요.')
            meets.append((settings.min_high is None or value['high'] >= settings.min_high)
                         and (settings.max_ordinary is None or ordinary <= settings.max_ordinary))
            forecast = dict(model=model, missed=missed, ordinary=ordinary, spending=spending,
                            score=missed * weight + ordinary if weight is not None else None)
            if 'trace' in value:
                trace = value['trace']
                forecast['trace'] = trace
                if observations:
                    served = {day for day, _, status, *_ in trace if status == 'responded'}
                    missing = [(day, obs) for day, obs in events.items() if day not in served]
                    if len(missing) != missed:
                        raise ValueError('미대응일의 농도와 일수가 일치하지 않습니다.')
                    forecast['peak'] = highest_missed(missing)
            forecasts.append(forecast)
        if row['feasible'] != all(meets):
            raise ValueError('공지일 후보의 목표 판정과 예보별 일수가 일치하지 않습니다.')
        worst = max(value['score'] for value in forecasts) if weight is not None else None
        cases.append(dict(index=index, dates=row['dates'], feasible=all(meets), forecasts=forecasts,
                          score=worst, limiting=[value for value in forecasts if worst is not None and value['score'] == worst]))
    eligible = sorted((case for case in cases if case['feasible']),
                      key=lambda case: (case['score'] if weight is not None else 0, case['index']))
    floor = eligible[0]['score'] if eligible else None
    return dict(budget=budget, weight=weight, high=observed_high, models=models, notices=search['notices'],
                settings=settings, cases=cases, eligible=eligible, observations=search.get('observations'),
                leaders=[case for case in eligible if floor is not None and case['score'] == floor],
                crossings=list(_turns(eligible)) if weight is not None and len(eligible) > 1 else [])
