"""Compare an explicit forecast vote to its constituent forecasts on one saved schedule."""
from collections import defaultdict

import pandas as pd

from clicomap.planning.forecast_decision import RESPONSE_ACTIONS, replay_portfolio
from clicomap.planning.regional_forecast_focus import METHODS

from .regional_forecast import _response_plans


def available_models(replay, rule):
    return list(dict.fromkeys(row['model'] for row in replay['scenarios'] if row['rule'] == rule))


def _saved_frames(doc, models, *, horizon=None):
    horizon = doc['input_clock']['horizon'] if horizon is None else horizon
    dates = pd.date_range(doc['start'], doc['end'])
    by_model = defaultdict(list)
    for row in doc['daily']:
        if row['horizon'] == horizon and row['model'] in models and row['region'] == doc['region']:
            by_model[row['model']].append(row)
    frames = {}
    for model in models:
        if not by_model[model]:
            raise ValueError('선택한 예보의 보관 기록이 없습니다.')
        frame = pd.DataFrame.from_records(by_model[model])
        frame['date'] = pd.to_datetime(frame['date'])
        frame = frame.sort_values('date')
        if not pd.DatetimeIndex(frame['date']).equals(dates):
            raise ValueError('예보별로 같은 날짜가 모두 있어야 합의 조건을 계산할 수 있습니다.')
        if not (frame['date'] - pd.to_timedelta(horizon, unit='D')).eq(pd.to_datetime(frame['latest_observation_date'])).all():
            raise ValueError('보관 예보가 같은 자료 시점을 사용했는지 확인해 주세요.')
        frames[model] = frame
    return frames


def _plan(doc, selected):
    request = doc['policy_replay']['request']
    if 'actions' not in request:
        key = request['action']
        if selected not in (None, key):
            raise ValueError('지정한 시행안이 저장된 대응 결과에 없습니다.')
        action = dict(action=key, daily_cost_krw=request['daily_cost_krw'], trigger=None)
        return None, RESPONSE_ACTIONS[key], [action], 'parallel', None, None, None
    plans = _response_plans(request, doc['start'], doc['end'])
    valid = [plan for plan in plans if plan[6] == 'dated' and plan[8] == 'specified']
    chosen = next((plan for plan in valid if plan[0] == selected), None) if selected is not None else valid[0]
    if chosen is None:
        raise ValueError('지정한 시행안의 예보 기록이 없습니다.')
    key, label, actions, mode, funding, releases, _, availability, _ = chosen
    return key, label, actions, mode, funding, releases, availability


def review(doc, *, models, required, rule, plan=None):
    replay = doc['policy_replay']
    request = replay['request']
    if (rule not in request['rules'] or len(models) < 2 or len(set(models)) != len(models)
            or type(required) is not int or not 1 <= required <= len(models)
            or not set(models) <= set(available_models(replay, rule))):
        raise ValueError('저장된 예보 두 개 이상과 경보 기준, 필요한 일치 개수를 확인해 주세요.')
    frames = _saved_frames(doc, models)
    plan_id, label, actions, mode, funding, releases, availability = _plan(doc, plan)
    budget = request['budget_krw']
    lead, *others = frames.values()
    stats, daily = replay_portfolio(lead, doc['decision'], budget, rule, actions, mode,
        funding=funding, releases=releases, availability=availability, agreement=(others, required),
        per_alert_budget_krw=request.get('per_alert_budget_krw'))
    timings = {row['model']: row['single_median_ms'] for row in doc['cost']['records']
               if row['horizon'] == doc['input_clock']['horizon']}
    timings = {model: timings.get(model) for model in models}
    saved = {}
    saved_daily = defaultdict(list)
    for row in replay['daily']:
        if row['rule'] == rule and row.get('plan_id') == plan_id and row['model'] in models:
            saved_daily[row['model']].append(row)
    for row in replay['scenarios']:
        if row['rule'] != rule or row.get('plan_id') != plan_id or row['model'] not in models:
            continue
        model = row['model']
        if model in saved:
            raise ValueError('한 예보의 같은 시행안이 중복되어 있습니다.')
        history = sorted(saved_daily[model], key=lambda item: item['date'])
        if [(row['date'], row['observed'], row['observed_event'], row['latest_observation_date']) for row in history] != [
                (row['date'], row['observed'], row['observed_event'], row['latest_observation_date']) for row in daily]:
            raise ValueError('단독 예보와 합의 조건을 비교할 같은 날짜의 기록을 확인해 주세요.')
        saved[model] = dict(label=METHODS[model], stats=row, daily=history, timing=timings[model])
    if saved.keys() != frames.keys():
        raise ValueError('합의에 포함한 예보 중 일부의 단독 시행 결과가 없습니다.')
    serial_ms = sum(timings.values()) if all(value is not None for value in timings.values()) else None
    budget_request = dict(actions=actions, allocation=mode, rules=[rule], budget_krw=budget)
    if 'per_alert_budget_krw' in request:
        budget_request['per_alert_budget_krw'] = request['per_alert_budget_krw']
    if releases is not None:
        budget_request['releases'] = releases
    if funding and funding['reserves_krw']:
        budget_request['funding'] = funding
    return dict(plan=label, plan_id=plan_id, rule=rule, required=required, models=models, budget=budget, stats=stats,
                daily=daily, baselines=saved, timing=serial_ms, actions=[action['action'] for action in actions],
                budget_request=budget_request)


def differences(result, model):
    """Show changed actions on matched observed dates."""
    differences = []
    for old, new in zip(result['baselines'][model]['daily'], result['daily'], strict=True):
        executed = tuple(key for key in result['actions'] if new['actions'].get(key) == 'responded')
        if 'actions' in old:
            prior = tuple(key for key in result['actions'] if old['actions'].get(key) == 'responded')
        else:
            prior = tuple(result['actions']) if old['responded'] else ()
        if prior != executed:
            differences.append(dict(date=new['date'], observed=new['observed'], event=new['observed_event'],
                prior=prior, executed=executed, votes=new['votes'], prior_reason=old['reason'], reason=new['reason']))
    return differences
