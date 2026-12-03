"""Retrospective threshold decisions. Interval bounds are not probabilities."""
from copy import deepcopy
from datetime import timedelta
import math
import re

import numpy as np

from .forecast_funding_schedule import planned_accounts, validate_releases
from .forecast_operating_days import is_open, validate_operating_days

DEFAULT = dict(event='absolute', threshold=35., operator='gt', rule='point', view='summary', basis='default')
REQUEST = r'미탐|오탐|놓쳤|놓친|놓치|경보|재현율|적중률|포착률'


def recognizes(text): return bool(re.search(REQUEST, text))


def validate(value):
    if not isinstance(value, dict) or set(value) != set(DEFAULT): raise ValueError('경보 조건의 형식을 확인하세요.')
    f = deepcopy(value)
    if (f['event'] not in ('absolute', 'P80') or f['operator'] not in ('gt', 'ge', 'lt', 'le')
            or f['rule'] not in ('point', 'upper', 'lower') or f['view'] not in ('summary', 'misses', 'false_alarms')
            or f['basis'] not in ('default', 'condition')): raise ValueError('지원하는 관측·경보·보기 조건을 확인하세요.')
    if f['event'] == 'P80':
        if f['threshold'] is not None: raise ValueError('P80 경보에 절대 농도를 섞지 않습니다.')
    elif type(f['threshold']) not in (int, float) or not math.isfinite(f['threshold']) or not 0 <= f['threshold'] <= 1000:
        raise ValueError('경보 농도는0~1000µg/m³의 유한한 값이어야 합니다.')
    else: f['threshold'] = float(f['threshold'])
    return f


def label(value):
    f = validate(value)
    threshold = '지역별 과거P80' if f['event'] == 'P80' else f"{f['threshold']:g}µg/m³"
    direction = {'gt': '초과', 'ge': '이상', 'lt': '미만', 'le': '이하'}[f['operator']]
    return threshold+' '+direction


def interpret(text, previous=None, *, focus=None, criteria_stated=False):
    f = validate(previous) if previous else deepcopy(DEFAULT); stated = False; issue = None
    if criteria_stated and focus and focus['subset'] != 'all':
        f.update(event='P80' if focus['subset'] == 'P80' else 'absolute', threshold=focus['threshold'], operator=focus['operator'], basis='condition')
    if re.search(r'경보\s*기준\s*초기화', text): f = deepcopy(DEFAULT); stated = True
    named = [rule for rule, pattern in (
        ('point', r'점\s*예측|(?:예측|예상)\s*중심값'),
        ('upper', r'(?<![가-힣])상한|(?:예측|구간|범위)(?:값)?\s*상한'),
        ('lower', r'(?<![가-힣])하한|(?:예측|구간|범위)(?:값)?\s*하한'),
    ) if re.search(pattern, text)]
    if len(named) == 1:
        f['rule'] = named[0]; stated = True
    elif len(named) > 1 and not re.search(r'비교|모두', text): issue = '경보로 삼을 점예측·상한·하한 중 하나를 알려주세요.'
    if re.search(r'오탐\s*(?:날짜|날|일자)|잘못\s*경보', text): f['view'] = 'false_alarms'; stated = True
    elif re.search(r'놓친\s*(?:날짜|날|일자)|미탐\s*(?:날짜|날|일자)', text): f['view'] = 'misses'; stated = True
    elif recognizes(text): f['view'] = 'summary'
    if re.search(r'확률', text) and not re.search(r'확률\s*(?:대신|말고|아닌)', text):
        issue = '예측범위의 상한은 고농도 확률이 아닙니다. 검증된 초과확률 원장이 없어 확률 경보로 계산하지 않습니다. 점예측·상한·하한 중 비교할 규칙을 알려주세요.'; stated = False
    if len(named) == 1 and re.search(r'(?:상한|하한|점\s*예측).{0,8}(?:말고|아니|제외|않)', text):
        issue = '부정 표현의 경보 규칙을 확인해 주세요. 사용할 점예측·상한·하한을 직접 알려주세요.'; stated = False
    return validate(f), stated, issue


def flags(frame, value, rule=None):
    f = validate(value)
    threshold = frame.training_p80.to_numpy(float) if f['event'] == 'P80' else f['threshold']
    compare = {'gt': np.greater, 'ge': np.greater_equal, 'lt': np.less, 'le': np.less_equal}[f['operator']]
    actual = compare(frame.observed.to_numpy(float), threshold)
    previous = compare(frame.previous.to_numpy(float), threshold)
    field = {'point': 'predicted', 'upper': 'upper', 'lower': 'lower'}[rule or f['rule']]
    issued = compare(frame[field].to_numpy(float), threshold)
    return actual, issued, actual & ~previous


def score(frame, value, rule=None):
    actual, issued, onset = flags(frame, value, rule)
    tp = int((actual & issued).sum()); fn = int((actual & ~issued).sum())
    fp = int((~actual & issued).sum()); tn = int((~actual & ~issued).sum())
    return dict(n=len(frame), dates=int(frame.date.nunique()), tp=tp, fn=fn, fp=fp, tn=tn,
        events=tp+fn, issued=tp+fp, event_dates=int(frame.loc[actual, 'date'].nunique()),
        recall=tp/(tp+fn) if tp+fn else None, precision=tp/(tp+fp) if tp+fp else None,
        false_positive_rate=fp/(fp+tn) if fp+tn else None, onset_n=int(onset.sum()),
        onset_dates=int(frame.loc[onset, 'date'].nunique()), onset_misses=int((onset & ~issued).sum()))


RESPONSE_ACTIONS = {'traffic': '차량 운행제한', 'industry': '사업장 가동조정',
                    'water': '도로 살수', 'transit': '대중교통 증편'}
RESPONSE_RULES = {'point': '점예측', 'upper': '예측 상한', 'lower': '예측 하한'}


def validate_replay(request):
    if not isinstance(request,dict):raise ValueError('대응 일정 조건을 확인해 주세요.')
    request=deepcopy(request)
    common={'budget_krw','rules'}
    keys=set(request)-{'models','releases','availability','model_comparison','schedule_comparison','clock_comparison','per_alert_budget_krw'}
    if 'clock_comparison' in request and request['clock_comparison']!='paired':
        raise ValueError('같은 시행안의 자료 시점 비교를 선택해 주세요.')
    if keys in (common|{'actions','allocation'},common|{'actions','allocation','funding'}):
        _validate_actions(request)
    elif not {'releases','availability'} & request.keys() and keys==common|{'action','daily_cost_krw'} and isinstance(request['action'],str) and request['action'] in RESPONSE_ACTIONS:
        _validate_won(request['daily_cost_krw'])
    else:raise ValueError('대응 조치와 경보 기준을 확인해 주세요.')
    _validate_won(request['budget_krw'])
    if 'per_alert_budget_krw' in request:
        _validate_won(request['per_alert_budget_krw'])
    if 'schedule_comparison' in request and (
            request['schedule_comparison']!='combined' or not {'releases','availability'}<=request.keys()):
        raise ValueError('지급 일정과 조치별 운영일을 먼저 지정해 주세요.')
    if 'funding' in request:_validate_funding(request)
    if 'releases' in request:request['releases']=validate_releases(request['releases'],planned_accounts(request))
    if 'availability' in request:
        actions=[row['action'] for row in request['actions']]
        request['availability']=validate_operating_days(request['availability'],actions)
    rules=request['rules']
    if not isinstance(rules,list) or not rules or rules!=[rule for rule in RESPONSE_RULES if rule in rules]:
        raise ValueError('점예측·상한·하한 중 비교할 기준을 선택해 주세요.')
    if 'model_comparison' in request and request['model_comparison'] not in ('decision','accuracy','runtime'):
        raise ValueError('같은 운영안에서 비교할 예보 지표를 지정해 주세요.')
    if 'models' in request:
        from .regional_forecast_focus import METHODS
        models=request['models']
        if not isinstance(models,list) or not models or models!=[model for model in METHODS if model in models]:
            raise ValueError('비교할 보관 예측 방법을 확인해 주세요.')
        if request.get('model_comparison') and len(models)<2:
            raise ValueError('같은 운영안을 비교하려면 예보 방법을 두 가지 이상 선택해 주세요.')
    return request


def replay_schedule(frame,event,request,rule):
    """Spend the common budget in calendar order. Score only after dispatch."""
    inputs=validate_replay(request)
    if rule not in inputs['rules']:
        raise ValueError('요청에 포함된 경보 기준을 사용해 주세요.')
    budget=inputs['budget_krw'];daily_cost=inputs['daily_cost_krw']
    ordered=frame.sort_values('date')
    actual,issued,_=flags(ordered,event,rule)
    daily_limit=inputs.get('per_alert_budget_krw')
    within_daily_limit=daily_limit is None or daily_cost<=daily_limit
    eligible=issued & within_daily_limit
    max_days=budget//daily_cost if daily_cost else len(ordered)
    served=eligible & (np.cumsum(eligible)<=max_days)
    spend=np.cumsum(served)*daily_cost
    forecast_field={'point':'predicted','upper':'upper','lower':'lower'}[rule]
    daily=[]
    for i,row in enumerate(ordered.itertuples()):
        target=row.date.date()
        spent=daily_cost if served[i] else 0
        daily.append(dict(date=target.isoformat(),latest_observation_date=(target-timedelta(days=row.horizon)).isoformat(),
            forecast=float(getattr(row,forecast_field)),observed=float(row.observed),observed_event=bool(actual[i]),
            triggered=bool(issued[i]),responded=bool(served[i]),spent_krw=spent,
            remaining_krw=budget-int(spend[i]),
            reason='responded' if served[i] else 'budget' if eligible[i] else 'daily_limit' if issued[i] else 'rule'))
        if daily_limit is not None:
            daily[-1]['daily_budget_remaining_krw']=daily_limit-spent
    stats=dict(days=len(daily),trigger_days=int(issued.sum()),response_days=int(served.sum()),
        budget_blocked=int((eligible & ~served).sum()),spent_krw=int(served.sum())*daily_cost,
        observed_events=int(actual.sum()),events_served=int((actual & served).sum()),
        events_missed_by_rule=int((actual & ~issued).sum()),events_missed_by_budget=int((actual & eligible & ~served).sum()),
        non_events_served=int((~actual & served).sum()))
    if daily_limit is not None:
        blocked=issued & ~eligible
        stats.update(daily_limit_blocked=int(blocked.sum()),events_missed_by_daily_limit=int((actual & blocked).sum()))
    return stats,daily


ALLOCATION_LABELS = {
    'alternatives':'각 조치를 독립 비교', 'parallel':'같은 날 여러 조치', 'exclusive':'하루 최대 한 조치',
}


def _validate_actions(request):
    actions=request['actions']
    if (not isinstance(actions,list) or not 1<=len(actions)<=len(RESPONSE_ACTIONS)
            or not isinstance(request['allocation'],str) or request['allocation'] not in ALLOCATION_LABELS
            or len(actions)==1 and request['allocation']!='alternatives'):
        raise ValueError('복수 조치의 구성과 예산 배분 방식을 확인해 주세요.')
    seen=set()
    for action in actions:
        if not isinstance(action,dict) or set(action)!={'action','daily_cost_krw','trigger'}:
            raise ValueError('조치마다 하루 비용과 발동 기준을 확인해 주세요.')
        key=action['action']
        if not isinstance(key,str) or key not in RESPONSE_ACTIONS or key in seen:
            raise ValueError('중복 없이 연결된 대응 조치를 선택해 주세요.')
        seen.add(key)
        _validate_won(action['daily_cost_krw'])
        trigger=action['trigger']
        if trigger is not None:
            if not isinstance(trigger,dict) or set(trigger)!={'threshold','operator'}:
                raise ValueError('조치별 발동 기준은 농도와 비교 방향으로 알려주세요.')
            condition=validate(dict(DEFAULT,**trigger))
            action['trigger']={key:condition[key] for key in ('threshold','operator')}
    if request['allocation']=='alternatives':
        # Independent alternatives have no execution priority.
        request['actions']=sorted(actions,key=lambda item:list(RESPONSE_ACTIONS).index(item['action']))


def _validate_won(value):
    if type(value) is not int or not 0<=value<=10**14:
        raise ValueError('예산과 하루 비용은 0원 이상의 정수 원 단위로 알려주세요.')


def _validate_funding(request):
    funding=request['funding']
    if (not isinstance(funding,dict) or set(funding)!={'reserves_krw','top_up'} or
            funding['top_up'] not in ('shared','dedicated') or request['allocation']=='alternatives'):
        raise ValueError('조합에 적용할 전용 재원과 공통 예산 보충 방식을 확인해 주세요.')
    reserves=funding['reserves_krw'];actions={a['action'] for a in request['actions']}
    if not isinstance(reserves,dict) or not reserves or not set(reserves)<=actions:
        raise ValueError('전용 재원은 조합에 포함된 조치에만 배정할 수 있습니다.')
    for value in reserves.values():
        _validate_won(value)
        if value==0:raise ValueError('전용 재원을 해제할 때는 해당 계정을 제외해 주세요.')
    if sum(reserves.values())>request['budget_krw']:
        raise ValueError('떼어둘 전용 재원의 합이 총예산보다 큽니다.')
    funding['reserves_krw']={key:reserves[key] for key in RESPONSE_ACTIONS if key in reserves}


def response_plans(request):
    actions=request['actions'];mode=request['allocation']
    plans=[(a['action'],RESPONSE_ACTIONS[a['action']]+' 단독',[a],'parallel') for a in actions]
    if 'funding' in request:
        plans[:0]=[('joint_reserved','조합 · 전용 재원 적용',actions,mode),
                   ('joint','조합 · 공통 예산만',actions,mode)]
    elif mode!='alternatives':
        plans.insert(0,('joint','조합 · '+ALLOCATION_LABELS[mode],actions,mode))
    return plans


def response_trigger_label(event,action):
    return label(dict(event,**(action['trigger'] or {})))


def _aligned_forecasts(ordered, others, *, shared_clock=True):
    frames = [ordered, *(frame.sort_values('date') for frame in others)]
    fields = ['date', 'observed', 'previous']
    if shared_clock:
        fields.append('horizon')
    elif 'training_p80' in ordered:
        fields.append('training_p80')
    dates = ordered[fields].reset_index(drop=True)
    if ordered['date'].duplicated().any() or any(
            not set(fields) <= set(frame) or not frame[fields].reset_index(drop=True).equals(dates) for frame in frames[1:]):
        raise ValueError('예보 비교에는 같은 날짜·관측값·자료 시점의 보관 기록이 필요합니다.')
    return frames


def _agreement_flags(ordered, event, actions, agreement, rules):
    others, required = agreement
    if not others or type(required) is not int or not 1 <= required <= len(others) + 1:
        raise ValueError('합의에 참여하는 예보와 필요한 개수를 확인해 주세요.')
    frames = _aligned_forecasts(ordered, others)
    return [
        np.count_nonzero([flags(frame, dict(event, **(action['trigger'] or {})), selected)[1]
                          for frame in frames], axis=0)
        for action, selected in zip(actions, rules, strict=True)
    ]


def replay_portfolio(frame, event, budget, rule, actions, mode, *, funding=None, releases=None,
                     availability=None, agreement=None, record_cash=False, action_rules=None, action_frames=None,
                     action_horizons=None, per_alert_budget_krw=None):
    """Dispatch from the forecast and released balances, then score against observations."""
    ordered = frame.sort_values('date')
    actual, _, _ = flags(ordered, event, rule)
    keys = [action['action'] for action in actions]
    rules = [rule] * len(actions)
    if action_rules is not None:
        if (not isinstance(action_rules, dict) or set(action_rules) != set(keys)
                or any(value not in RESPONSE_RULES for value in action_rules.values())):
            raise ValueError('각 조치의 경보 기준을 확인해 주세요.')
        rules = [action_rules[key] for key in keys]
    if action_horizons is not None and (action_frames is None or not isinstance(action_horizons, dict)
            or set(action_horizons) != set(keys) or any(type(h) is not int or h not in (1, 2) for h in action_horizons.values())):
        raise ValueError('모든 조치의 마지막 관측을 전날 또는 이틀 전으로 지정해 주세요.')
    if action_frames is None:
        signals = [ordered] * len(keys)
    else:
        if agreement is not None or not isinstance(action_frames, dict) or set(action_frames) != set(keys):
            raise ValueError('합의 방식과 조치별 단독 예보 중 하나를 사용하고 각 조치에 예보를 지정해 주세요.')
        signals = _aligned_forecasts(ordered, [action_frames[key] for key in keys],
                                     shared_clock=action_horizons is None)[1:]
        if action_horizons is not None and any(
                not source['horizon'].eq(action_horizons[key]).all()
                for key, source in zip(keys, signals, strict=True)):
            raise ValueError('조치에 지정한 마지막 관측일과 보관 예보가 다릅니다.')
    votes = None
    if agreement is None:
        issued = [flags(source, dict(event, **(action['trigger'] or {})), selected)[1]
                  for action, selected, source in zip(actions, rules, signals, strict=True)]
    else:
        votes = _agreement_flags(ordered, event, actions, agreement, rules)
        issued = [count >= agreement[1] for count in votes]
    by_action = {action['action']: dict(action=action['action'], eligible_days=0, response_days=0,
        budget_blocked=0, priority_blocked=0, spent_krw=0) for action in actions}
    schedule = releases is not None
    planned = planned_accounts(dict(budget_krw=budget, funding=funding or {}))
    balances = dict.fromkeys(planned, 0) if schedule else planned.copy()
    unreleased = planned.copy() if schedule else dict.fromkeys(planned, 0)
    releases_by_date = {}
    for release in releases or ():
        releases_by_date.setdefault(release['date'], []).append(release)
    if schedule:
        for stats in by_action.values():
            stats['release_blocked'] = 0
    if availability is not None:
        for stats in by_action.values():
            stats['calendar_blocked'] = 0
    if per_alert_budget_krw is not None:
        _validate_won(per_alert_budget_krw)
        for stats in by_action.values():
            stats['daily_limit_blocked'] = 0
    top_up = funding is None or funding['top_up'] == 'shared'
    remaining = budget
    cumulative_release = 0
    daily = []
    field_for = {'point': 'predicted', 'upper': 'upper', 'lower': 'lower'}
    forecast_field = field_for[rule]
    trace_signals = action_rules is not None or action_frames is not None
    action_values = {key: source[field_for[selected]].to_numpy(float)
                     for key, selected, source in zip(keys, rules, signals, strict=True)} if trace_signals and votes is None else None
    for i, row in enumerate(ordered.itertuples()):
        target = row.date.date()
        day = target.isoformat()
        day_release = 0
        for release in releases_by_date.get(day, ()):
            account, amount = release['account'], release['amount_krw']
            balances[account] += amount
            unreleased[account] -= amount
            day_release += amount
        cumulative_release += day_release
        before = remaining
        outcomes = {}
        action_cash = {} if record_cash else None
        for action, active in zip(actions, issued, strict=True):
            key, cost = action['action'], action['daily_cost_krw']
            stats = by_action[key]
            if not active[i]:
                outcomes[key] = 'rule'
                continue
            stats['eligible_days'] += 1
            if availability is not None and not is_open(availability.get(key,{}),target):
                outcomes[key] = 'calendar'
                stats['calendar_blocked'] += 1
                continue
            own = balances.get(key, 0)
            can_draw_shared = key not in balances or top_up
            available = own + (balances['shared'] if can_draw_shared else 0)
            if action_cash is not None:
                action_cash[key] = dict(cost_krw=cost, available_krw=available,
                                        shared_krw=available-own, dedicated_krw=own)
                if per_alert_budget_krw is not None:
                    action_cash[key]['daily_budget_remaining_krw'] = per_alert_budget_krw-(before-remaining)
            if mode == 'exclusive' and 'responded' in outcomes.values():
                outcomes[key] = 'priority'
                stats['priority_blocked'] += 1
            elif per_alert_budget_krw is not None and before-remaining+cost > per_alert_budget_krw:
                outcomes[key] = 'daily_limit'
                stats['daily_limit_blocked'] += 1
            elif cost > available:
                later = unreleased.get(key, 0) + (unreleased['shared'] if can_draw_shared else 0)
                reason = 'release' if cost <= available+later else 'budget'
                outcomes[key] = reason
                stats[reason+'_blocked'] += 1
            else:
                own_debit = min(own, cost)
                if key in balances:
                    balances[key] -= own_debit
                balances['shared'] -= cost-own_debit
                outcomes[key] = 'responded'
                remaining -= cost
                stats['response_days'] += 1
                stats['spent_krw'] += cost
        triggered = any(value != 'rule' for value in outcomes.values())
        responded = 'responded' in outcomes.values()
        if responded:
            reason = 'responded'
        else:
            reason = next((reason for reason in ('daily_limit','release','budget','calendar') if reason in outcomes.values()),'rule')
        record = dict(date=day, latest_observation_date=(target-timedelta(days=row.horizon)).isoformat(),
            forecast=float(getattr(row,forecast_field)), observed=float(row.observed), observed_event=bool(actual[i]),
            triggered=triggered, responded=responded, spent_krw=before-remaining, remaining_krw=remaining,
            reason=reason, actions=outcomes)
        if per_alert_budget_krw is not None:
            record['daily_budget_remaining_krw'] = per_alert_budget_krw-(before-remaining)
        if action_cash is not None:
            record['action_cash'] = action_cash
        if action_values is not None:
            record.pop('forecast')
            record['action_forecasts'] = {key: float(values[i]) for key, values in action_values.items()}
        if action_horizons is not None:
            record['action_observation_dates'] = {key: (target-timedelta(days=h)).isoformat()
                                                  for key, h in action_horizons.items()}
        if votes is not None:
            record.pop('forecast')
            record['votes'] = {action['action']: int(count[i]) for action, count in zip(actions, votes, strict=True)}
        if funding is not None:
            record.update(shared_remaining_krw=balances['shared'],
                          reserved_remaining_krw={key: amount for key, amount in balances.items() if key != 'shared'})
        if schedule:
            available = sum(balances.values())
            record.update(released_today_krw=day_release, cumulative_release_krw=cumulative_release,
                          available_krw=available, unreleased_krw=remaining-available)
        daily.append(record)
    stats = dict(days=len(daily), trigger_days=sum(row['triggered'] for row in daily),
        response_days=sum(row['responded'] for row in daily), budget_blocked=sum(row['reason']=='budget' for row in daily),
        spent_krw=budget-remaining, observed_events=int(actual.sum()),
        events_served=sum(row['observed_event'] and row['responded'] for row in daily),
        events_missed_by_rule=sum(row['observed_event'] and row['reason']=='rule' for row in daily),
        events_missed_by_budget=sum(row['observed_event'] and row['reason']=='budget' for row in daily),
        non_events_served=sum(not row['observed_event'] and row['responded'] for row in daily),
        same_day_actions=sum(list(row['actions'].values()).count('responded') > 1 for row in daily),
        action_counts=list(by_action.values()))
    if schedule:
        stats.update(release_blocked=sum(row['reason']=='release' for row in daily),
                     events_missed_by_release=sum(row['observed_event'] and row['reason']=='release' for row in daily))
    if availability is not None:
        stats.update(calendar_blocked=sum(row['reason']=='calendar' for row in daily),
                     events_missed_by_calendar=sum(row['observed_event'] and row['reason']=='calendar' for row in daily))
    if per_alert_budget_krw is not None:
        stats.update(daily_limit_blocked=sum(row['reason']=='daily_limit' for row in daily),
                     events_missed_by_daily_limit=sum(row['observed_event'] and row['reason']=='daily_limit' for row in daily))
    if funding is not None:
        stats['funding_accounts'] = [dict(account=key, initial_krw=amount,
            spent_krw=amount-balances[key], remaining_krw=balances[key]) for key, amount in planned.items()]
    return stats, daily
