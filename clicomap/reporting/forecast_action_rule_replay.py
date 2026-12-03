"""Replay alternative forecast fields with the same saved policy and forecast set."""
import numpy as np

from clicomap.planning.forecast_budget_review import compare_forecasts
from clicomap.planning.forecast_decision import (
    RESPONSE_ACTIONS, RESPONSE_RULES, flags, label as decision_label, replay_portfolio, response_trigger_label,
)
from clicomap.planning.forecast_operating_days import is_open
from clicomap.planning.regional_forecast_focus import METHODS

from .forecast_review import score
from .forecast_vote_budget_trace import adjusted_releases
from .forecast_vote_replay import _plan, _saved_frames


CUSTOM = 'custom'
COMMON = ('point', 'upper')
CLOCK_REFERENCE = {1: 'clock_1', 2: 'clock_2'}
CLOCK_LABELS = {1: '전날 관측', 2: '이틀 전 관측'}


def action_keys(doc, plan=None):
    selected = _plan(doc, plan)[2]
    return tuple(row['action'] for row in selected)


def selection_label(models, required):
    if len(models) == 1:
        return METHODS[models[0]]
    return f'예보 {len(models)}개 중 {required}개 이상'


def rule_label(mapping):
    return ' · '.join(f'{RESPONSE_ACTIONS[action]} {RESPONSE_RULES[rule]}' for action, rule in mapping.items())


def available_models(doc, plan):
    return tuple(dict.fromkeys(row['model'] for row in doc['policy_replay']['scenarios'] if row.get('plan_id') == plan))


def available_clock_models(doc, plan):
    pairs = {(row['model'], row['horizon']) for row in doc['daily'] if row['region'] == doc['region']}
    return tuple(model for model in available_models(doc, plan) if all((model, h) in pairs for h in CLOCK_REFERENCE))


def archived_clock_models(doc, horizons):
    pairs = {(row['model'], row['horizon']) for row in doc['daily'] if row['region'] == doc['region']}
    return tuple(model for model in METHODS if all((model, h) in pairs for h in horizons))


def short_model(key):
    return METHODS[key].split('·', 1)[0].strip().removeprefix('지역별 PM ').removeprefix('6지역 PM ')


def source_label(mapping):
    return ' · '.join(f'{RESPONSE_ACTIONS[action]} {short_model(model)}' for action, model in mapping.items())


def _timings(doc):
    return {(row['model'], row['horizon']): row['single_median_ms'] for row in doc.get('cost', {}).get('records', ())}


def _variant_details(event, actions, fields, mapping, frames, availability, timings, *, quality=False):
    evidence = {}
    for action in actions:
        key = action['action']
        model, horizon = mapping[key]
        frame = frames[model, horizon]
        actual, alarm, _ = flags(frame, dict(event, **(action['trigger'] or {})), fields[key])
        allowed = np.array([is_open((availability or {}).get(key, {}), date) for date in frame.date.dt.date])
        evidence[key] = dict(model=model, horizon=horizon, rule=fields[key], high=int(np.count_nonzero(actual & allowed)),
            caught=int(np.count_nonzero(actual & alarm & allowed)), ordinary=int(np.count_nonzero(~actual & allowed)),
            false_alarms=int(np.count_nonzero(~actual & alarm & allowed)))
        if quality:
            metrics = score(frame, allowed)
            evidence[key].update(mae=metrics['mae'], interval_score=metrics['interval_score'])
    measured = [timings.get(model) for model in dict.fromkeys(mapping.values())]
    return dict(action_models={key: pair[0] for key, pair in mapping.items()}, threshold_evidence=evidence,
                compute_ms=sum(measured) if all(value is not None for value in measured) else None)


def review(doc, *, models, required, rules, plan=None, amount=None, action_models=None, action_clocks=None, archive_horizons=()):
    request = doc['policy_replay']['request']
    plan_id, label, actions, mode, funding, releases, availability = _plan(doc, plan)
    keys = tuple(row['action'] for row in actions)
    if len(keys) < 2 or set(rules) != set(keys) or any(value not in COMMON for value in rules.values()):
        raise ValueError('같은 시행안의 조치 두 개 이상에 점예측 또는 예측 상한을 각각 지정해 주세요.')
    eligible = archived_clock_models(doc, archive_horizons) if archive_horizons else available_models(doc, plan_id)
    if (not models or len(set(models)) != len(models) or type(required) is not int or not 1 <= required <= len(models)
            or not set(models) <= set(eligible)):
        raise ValueError('같은 시행안에 저장된 예보와 합의 개수를 확인해 주세요.')
    if action_models is not None and (not isinstance(action_models, dict) or required != 1 or set(action_models) != set(keys)
                                      or set(action_models.values()) != set(models)):
        raise ValueError('각 조치에 저장된 단독 예보를 하나씩 지정해 주세요.')
    horizon = doc['input_clock']['horizon']
    if archive_horizons and horizon not in archive_horizons:
        horizon = min(archive_horizons)
    by_horizon = {horizon: _saved_frames(doc, models, horizon=horizon)}
    lead, *others = by_horizon[horizon].values()
    if action_clocks is not None:
        if (action_models is None or not isinstance(action_clocks, dict) or set(action_clocks) != set(keys)
                or any(type(h) is not int or h not in CLOCK_REFERENCE for h in action_clocks.values())):
            raise ValueError('모든 조치에 사용할 예보와 마지막 관측일을 지정해 주세요.')
        horizons = archive_horizons or CLOCK_REFERENCE
        if not set(action_clocks.values()) <= set(horizons):
            raise ValueError('조치가 사용하는 관측 시점의 보관 예보가 필요합니다.')
        if not archive_horizons and not set(models) <= set(available_clock_models(doc, plan_id)):
            raise ValueError('전날과 이틀 전 관측을 모두 보관한 예보를 선택해 주세요.')
        for other in horizons:
            if other != horizon:
                by_horizon[other] = _saved_frames(doc, models, horizon=other)
        options = {key: (rules, {action: (model, h) for action, model in action_models.items()})
                   for h, key in CLOCK_REFERENCE.items() if h in horizons}
        options[CUSTOM] = (rules, {action: (action_models[action], action_clocks[action]) for action in keys})
    elif action_models is None:
        options = {key: (dict.fromkeys(keys, key), None) for key in COMMON}
        options[CUSTOM] = (rules, None)
    else:
        options = {model: (rules, dict.fromkeys(keys, (model, horizon))) for model in models}
        options[CUSTOM] = (rules, {key: (action_models[key], horizon) for key in keys})
    frames = {(model, h): frame for h, group in by_horizon.items() for model, frame in group.items()}
    budget = request['budget_krw']
    allocation = 'exclusive' if mode == 'exclusive' else 'parallel'
    base_rule = doc['decision']['rule']
    budget_request = dict(rules=[base_rule], actions=actions, allocation=allocation, budget_krw=budget)
    if 'per_alert_budget_krw' in request:
        budget_request['per_alert_budget_krw'] = request['per_alert_budget_krw']
    if releases is not None:
        budget_request['releases'] = releases
    if funding and funding['reserves_krw']:
        budget_request['funding'] = funding
    if amount is not None:
        releases = adjusted_releases(budget_request, amount)
        budget = amount
    ledger = {}
    timings = _timings(doc) if action_models is not None else {}
    for key, (mapping, sources) in options.items():
        assigned = {action: frames[model] for action, model in sources.items()} if sources else None
        clocks = {action: pair[1] for action, pair in sources.items()} if action_clocks is not None else None
        stats, daily = replay_portfolio(lead, doc['decision'], budget, base_rule, actions, allocation,
            funding=funding, releases=releases, availability=availability,
            agreement=(others, required) if others and sources is None else None,
            action_rules=mapping, record_cash=True, action_frames=assigned, action_horizons=clocks,
            per_alert_budget_krw=request.get('per_alert_budget_krw'))
        if sources is None:
            title = rule_label(mapping) if key == CUSTOM else f'모두 {RESPONSE_RULES[key]}'
            evidence = {}
        else:
            evidence = _variant_details(doc['decision'], actions, mapping, sources, frames, availability, timings,
                                        quality=clocks is not None)
            if clocks is None:
                title = source_label(evidence['action_models']) if key == CUSTOM else f'모두 {short_model(key)}'
            else:
                title = (' · '.join(f'{RESPONSE_ACTIONS[action]} {CLOCK_LABELS[h]}' for action, h in clocks.items())
                         if key == CUSTOM else f'모두 {CLOCK_LABELS[next(iter(clocks.values()))]}')
        ledger[key] = dict(label=title, rules=mapping, stats=stats, daily=daily, **evidence)
    selected = '조치마다 지정한 예보' if action_models is not None else selection_label(models, required)
    return dict(plan=label, plan_id=plan_id, selected=selected, action_models=action_models, action_clocks=action_clocks,
                clock_reference=CLOCK_REFERENCE[horizon] if action_clocks is not None else None,
                threshold_reference_horizon=horizon,
                models=models, required=required, variants=ledger, budget=budget, budget_request=budget_request,
                base_rule=base_rule, actions=keys, event_label=decision_label(doc['decision']),
                action_triggers={row['action']: response_trigger_label(doc['decision'], row) for row in actions})


def budget_review(result, target, max_ordinary=None):
    rule = result['base_rule']
    if result['budget'] != result['budget_request']['budget_krw']:
        raise ValueError('저장된 예산 한도에서 전체 예산 구간을 계산해 주세요.')
    replay = dict(request=result['budget_request'], scenarios=[], daily=[])
    for key, variant in result['variants'].items():
        identity = dict(model=key, rule=rule, plan_id=result['plan_id'])
        replay['scenarios'].append(dict(variant['stats'], **identity, label=variant['label'], plan=result['plan']))
        replay['daily'].extend(dict(row, **identity) for row in variant['daily'])
    compared = compare_forecasts(replay, rule, target, max_ordinary)
    details, = compared['cases']
    plan, = compared['common']
    return dict(lower=details['lower'], upper=details['upper'], final_payment=details['final_payment'],
                fixed_releases=details['fixed_releases'], reserved=details['reserved'], target=target,
                max_ordinary=max_ordinary, methods={row['model']: row for row in plan['tradeoff']['by_forecast']})


def changed_dates(result, reference):
    if reference == CUSTOM or reference not in result['variants']:
        raise ValueError('날짜를 비교할 공통 기준 또는 예보를 확인해 주세요.')
    pairs = []
    before = result['variants'][reference]['daily']
    after = result['variants'][CUSTOM]['daily']
    for a, b in zip(before, after, strict=True):
        identity = ('date', 'observed', 'observed_event')
        if result.get('action_clocks') is None:
            identity += ('latest_observation_date',)
        if any(a[key] != b[key] for key in identity):
            raise ValueError('두 기준에 같은 관측 날짜와 자료 시점이 필요합니다.')
        left = tuple(key for key, value in a['actions'].items() if value == 'responded')
        right = tuple(key for key, value in b['actions'].items() if value == 'responded')
        if left != right:
            pairs.append(dict(date=a['date'], observed=a['observed'], event=a['observed_event'],
                              before=left, after=right, old=a, new=b))
    return pairs


def date_evidence(result, reference, row, action):
    """Return the values used in each decision and cash available at that action's turn."""
    required = result['required']
    variants = (result['variants'][reference], result['variants'][CUSTOM])
    sides = []
    for variant, ledger in zip(variants, (row['old'], row['new']), strict=True):
        votes = ledger.get('votes', {}).get(action)
        cash = ledger['action_cash'].get(action, {})
        sides.append(dict(status=ledger['actions'][action],
                          forecast=ledger.get('action_forecasts', {}).get(action),
                          field=variant['rules'][action], votes=votes,
                          required=required if votes is not None else None,
                          as_of=ledger.get('action_observation_dates', {}).get(action, ledger.get('latest_observation_date')),
                          available=cash.get('available_krw')))
        if 'daily_budget_remaining_krw' in cash:
            sides[-1]['daily_available'] = cash['daily_budget_remaining_krw']
    changed = (sides[0]['status'] == 'responded') != (sides[1]['status'] == 'responded')
    non_response = next((side['status'] for side in sides if side['status'] != 'responded'), None)
    return dict(trigger=result['action_triggers'][action], changed=changed,
                cost=next(item['daily_cost_krw'] for item in result['budget_request']['actions'] if item['action'] == action),
                cause=non_response if changed else None, before=sides[0], after=sides[1])
