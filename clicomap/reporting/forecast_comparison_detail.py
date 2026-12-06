"""Project a comparison's own resolved evidence instead of its base scenario."""
from itertools import combinations

from .forecast_action_rule_replay import short_model


KINDS = (('frontier_scope', 'frontier', 'frontier_review'), ('clock_scope', 'clock', 'clock_review'),
         ('notice_scope', 'notice_operation', 'operation_review'))


def pending(value, *, kind):
    if 'candidates' in value:
        rows = sorted(value['candidates'], key=lambda row: (not row['feasible'], row['index']))
        choices = [f'후보 {row["index"]}번' for row in rows]
    elif value.get('commands') or value.get('choices'):
        choices = list(value.get('commands') or value['choices'])
    elif kind == 'clock' and value.get('pair_options'):
        from clicomap.assistant.forecast_notice_clock_question import pair_command
        choices = [pair_command(pair) for pair in combinations(value['pair_options'], 2)]
    elif kind == 'clock':
        from clicomap.assistant.forecast_notice_clock_question import model_command
        choices = [model_command(model) for model in value.get('options', ())]
    elif kind == 'frontier':
        from clicomap.assistant.forecast_notice_frontier_question import ALL_MODELS
        choices = [ALL_MODELS, *[f'{short_model(model)} 기준으로 비교' for model in value.get('available', ()) if model]]
    elif value.get('options'):
        choices = ['과 '.join(map(short_model, pair)) for pair in combinations(value['options'], 2)]
    elif value.get('groups'):
        choices = [f'시행안 {i}번' for i in range(1, len(value['groups'])+1)]
    else:
        choices = []
    return dict(prompt=value['prompt'], prompt_choices=choices)


def _project(doc, kind, scope, report, detail, selection):
    if 'prompt' in detail:
        if kind == 'frontier' and 'result' in detail:
            detail = dict(detail, candidates=list(detail['result']['rows'].values()))
        return pending(detail, kind=kind)
    if kind == 'frontier':
        from .forecast_frontier_record import build
    elif kind == 'clock':
        from .forecast_clock_record import build
    else:
        from .forecast_operation_record import build
    run = build(doc, scope, report, detail, selection)
    if 'prompt' not in run:
        run['detail_source'] = dict(kind=kind, scope=scope, report=report, detail=detail)
    return run


def resolve(doc, choice, resolver=None, selection=None):
    if resolver is None:
        from clicomap.assistant.forecast_action_rule_question import resolve as resolver
    for field, kind, key in KINDS:
        if field not in choice:
            continue
        from clicomap.assistant.forecast_notice_response_weight_input import resolve as resolve_notice
        scope = choice[field]
        status, report, choices = resolve_notice(doc, scope, resolver)
        if status == 'prompt':
            return dict(prompt=report, prompt_choices=list(choices))
        return _project(doc, kind, scope, report, report[key], selection or {})
    if choice.get('forecast_operation_pair'):
        from clicomap.assistant.forecast_operation_question import review
        scope = choice['forecast_operation_pair']
        report = review(doc, scope)
        if 'prompt' in report:
            return pending(report, kind='operation')
        return _project(doc, 'operation', scope, report, report, selection or {})
    return None


def select(doc, run, **selection):
    return _project(doc, **run['detail_source'], selection=dict(run['scenario_selection'], **selection))


def goal(report):
    settings = report.get('settings')
    parts = []
    if settings and settings.min_high is not None:
        parts.append(f'고농도 대응 ≥ {settings.min_high}일')
    if settings and settings.max_ordinary is not None:
        parts.append(f'평상시 대응 ≤ {settings.max_ordinary}일')
    return ' · '.join(parts) or '별도 대응일 제약 없음'
