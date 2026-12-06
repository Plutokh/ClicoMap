"""Keep notice candidates that trade off response, ordinary days and net spending."""
import csv
from io import StringIO

from .forecast_action_rule_replay import short_model


LABELS = {'high': '고농도 대응 우선', 'ordinary': '평상시 시행 최소', 'cost': '순집행액 최소'}


def model_label(model):
    return short_model(model) if model else '저장된 예보 조합'


def _dominates(left, right):
    # All three quantities are minimized within every matched forecast.
    return left != right and all(a <= b for a, b in zip(left, right, strict=True))


def _goal_failures(forecasts, total, settings):
    failures = {}
    for model, item in forecasts.items():
        high, ordinary = total - item['missed'], item['ordinary']
        messages = []
        if settings.min_high is not None and high < settings.min_high:
            messages.append(f'고농도 대응 {high}일 (목표 {settings.min_high}일 이상)')
        if settings.max_ordinary is not None and ordinary > settings.max_ordinary:
            messages.append(f'평상시 시행 {ordinary}일 (목표 {settings.max_ordinary}일 이하)')
        if messages:
            failures[model] = tuple(messages)
    return failures


def build(report, model=None, priority=None):
    if priority is not None and priority not in LABELS:
        raise ValueError('비교에서 우선할 기준을 골라 주세요.')
    available = tuple(report['models'] or (None,))
    if model is not None and model not in available:
        raise ValueError('이 공지일 비교에 계산된 예보를 선택해 주세요.')
    models = available if model is None else (model,)
    rows, profiles, traces = {}, {}, {}
    for case in report['cases']:
        forecasts = case['forecasts']
        keyed = {item['model']: item for item in forecasts}
        if len(keyed) != len(forecasts) or keyed.keys() != set(available) or case['index'] in rows:
            raise ValueError('모든 공지일 후보에 같은 예보의 비교 기록이 필요합니다.')
        values = {key: dict(high=report['high'] - keyed[key]['missed'], ordinary=keyed[key]['ordinary'],
                            cost=keyed[key]['spending']) for key in models}
        vector = tuple(value for key in models for value in (keyed[key]['missed'], values[key]['ordinary'], values[key]['cost']))
        if case['feasible']:
            profiles.setdefault(vector, []).append(case['index'])
            if all('trace' in keyed[key] for key in models):
                traces[case['index']] = tuple(keyed[key]['trace'] for key in models)
        bounds = {field: (min(item[field] for item in values.values()), max(item[field] for item in values.values()))
                  for field in LABELS}
        failures = _goal_failures(keyed, report['high'], report['settings']) if report['settings'] is not None else {}
        rows[case['index']] = dict(index=case['index'], dates=case['dates'], feasible=case['feasible'], failures=failures,
                                   by_model=values, bounds=bounds, profile=vector)
    frontier = [profile for profile in profiles if not any(_dominates(other, profile) for other in profiles)]
    for row in rows.values():
        row['dominators'] = tuple(sorted(index for profile in frontier if _dominates(profile, row['profile'])
                                         for index in profiles[profile])) if row['feasible'] else ()
        row['frontier'] = row['feasible'] and not row['dominators']
    candidates = sorted(index for profile in frontier for index in profiles[profile])
    same_records = None
    if len(candidates) > 1 and all(index in traces for index in candidates):
        same_records = all(traces[index] == traces[candidates[0]] for index in candidates)
    best = []
    if candidates and priority is not None:
        def objective(index):
            lo, hi = rows[index]['bounds'][priority]
            return -lo if priority == 'high' else hi

        candidates.sort(key=objective)
        best = [index for index in candidates if objective(index) == objective(candidates[0])]
    return dict(budget=report['budget'], high=report['high'], rows=rows, frontier=candidates, best=best,
                models=models, available=available, priority=priority, profile_count=len(frontier), same_records=same_records,
                notices=report['notices'], settings=report['settings'])


def evidence(result, number):
    row = result['rows'][number]
    if not row['dominators']:
        return row['by_model']
    other = result['rows'][row['dominators'][0]]
    return {model: {field: other['by_model'][model][field] - values[field] for field in LABELS}
            for model, values in row['by_model'].items()}


def failure_label(row):
    if not row['failures']:
        return ''
    model, reasons = next(iter(row['failures'].items()))
    extra = f' 외 {len(row["failures"]) - 1}개 예보' if len(row['failures']) > 1 else ''
    return f'{model_label(model)}에서 ' + ' · '.join(reasons) + extra


def export(result, context):
    stream = StringIO(newline='')
    writer = csv.writer(stream)
    writer.writerow(['비교 조건', '총예산(원)', '후보', '공지일 조합', '기존 목표 충족', '절충 후보', '우선 기준', '우선 기준 동률',
                     '대체 후보', '예보', '고농도 대응일', '평상시 시행일', '순집행액(원)'])
    for row in result['rows'].values():
        for model, metrics in row['by_model'].items():
            writer.writerow([context, result['budget'], row['index'], ' / '.join(row['dates']), int(row['feasible']),
                             int(row['frontier']), LABELS.get(result['priority'], ''), int(row['index'] in result['best']),
                             ' / '.join(map(str, row['dominators'])), model_label(model),
                             metrics['high'], metrics['ordinary'], metrics['cost']])
    return stream.getvalue().encode('utf-8-sig')
