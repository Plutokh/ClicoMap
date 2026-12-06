"""Read the active forecast comparison using the result screen's own resolvers."""
from copy import deepcopy

from clicomap.planning.forecast_decision import RESPONSE_ACTIONS, RESPONSE_RULES
from clicomap.planning.forecast_input_clock import label as clock_label
from clicomap.planning.forecast_operating_days import describe as operating_label

from .forecast_action_rule_replay import CUSTOM, review as review_actions, rule_label
from .forecast_vote_budget import AGREEMENT
from .forecast_vote_budget_trace import adjusted_releases, replay_budget_amounts
from .worked_model import EquationValue


def scenario_label(case):
    return ' · '.join(part for part in (case['label'], RESPONSE_RULES[case['rule']], case.get('plan'),
        '시작일 전액' if case.get('release_profile') == 'upfront' else '',
        '운영일 제한 해제' if case.get('calendar_profile') == 'open' else '') if part)


def default_scenario_index(doc):
    from .regional_forecast import replay_reference_case

    replay = doc['policy_replay']
    if 'per_alert_budget_krw' in replay['request']:
        reference = replay_reference_case(replay)
        return replay['scenarios'].index(reference) if reference else 0
    return 0


def scenario(doc, index):
    """Use exactly the case selected in the implementation screen's dropdown."""
    from .regional_forecast import _response_plans

    replay = doc['policy_replay']
    if type(index) is not int or not 0 <= index < len(replay['scenarios']):
        raise ValueError('계산 기록의 대응 시나리오를 확인해 주세요.')
    case = replay['scenarios'][index]
    original = replay['request']
    request = dict(budget_krw=original['budget_krw'], rules=[case['rule']], models=[case['model']])
    conditions = [('관측 시점', clock_label(doc['input_clock']))]
    if 'actions' in original:
        plan = next(plan for plan in _response_plans(original, doc['start'], doc['end']) if plan[0] == case['plan_id'])
        _, _, actions, mode, funding, releases, _, availability, _ = plan
        allocation = 'alternatives' if len(actions) == 1 else mode
        request.update(actions=deepcopy(actions), allocation=allocation)
        if funding and funding['reserves_krw']:
            request['funding'] = deepcopy(funding)
        if releases is not None:
            request['releases'] = deepcopy(releases)
        if availability:
            selected = {action['action'] for action in actions}
            active_days = {key: value for key, value in availability.items() if key in selected}
            if active_days:
                request['availability'] = deepcopy(active_days)
        applied = []
        if 'funding' in original:
            if 'funding' in request:
                reserves = request['funding']['reserves_krw']
                names = [f'{RESPONSE_ACTIONS[key]} 전용 {amount:,}원' for key, amount in reserves.items()]
                shared = request['budget_krw'] - sum(reserves.values())
                top_up = '전용 조치 부족분 공통 보충' if funding['top_up'] == 'shared' else '전용 조치는 전용액만 사용'
                applied.append(' / '.join([*names, f'공통 {shared:,}원', top_up]))
            else:
                applied.append('전체 공통 예산')
        if releases is not None:
            timing = '시작일 전액 지급' if case['release_profile'] == 'upfront' else '지정일별 지급'
            accounts = {'shared': '공통', **{key: value+' 전용' for key, value in RESPONSE_ACTIONS.items()}}
            amounts = ' / '.join(f"{row['date']} {accounts[row['account']]} {row['amount_krw']:,}원" for row in releases)
            applied.append(timing+' '+amounts)
        if availability is not None:
            if 'availability' in request:
                days = ' / '.join(f"{RESPONSE_ACTIONS[key]} {operating_label(value)}"
                                  for key, value in request['availability'].items())
                applied.append('지정 운영일 '+days)
            else:
                applied.append('기간 내 매일 운영')
        if applied:
            conditions.append(('적용한 집행 조건', ' · '.join(applied)))
    else:
        request.update(action=original['action'], daily_cost_krw=original['daily_cost_krw'])
    if 'per_alert_budget_krw' in original:
        request['per_alert_budget_krw'] = original['per_alert_budget_krw']
    daily = [row for row in replay['daily'] if (row['model'], row['rule'], row.get('plan_id')) ==
             (case['model'], case['rule'], case.get('plan_id'))]
    return dict(label=scenario_label(case), request=request, stats=case, daily=daily, conditions=conditions, checks=[])


def _request(original, amount):
    request = deepcopy(original)
    releases = adjusted_releases(original, amount)
    request['budget_krw'] = amount
    if releases is not None:
        request['releases'] = releases
    return request


def _day_scope(run, day):
    selected = [row for row in run['daily'] if row['date'] == day]
    if len(selected) != 1:
        raise ValueError('선택한 날짜의 조치 원장이 하나여야 합니다.')
    row, = selected
    actions = run['request'].get('actions') or [dict(action=run['request']['action'], daily_cost_krw=run['request']['daily_cost_krw'])]
    outcomes = row.get('actions') or {actions[0]['action']: row['reason']}
    counts = [dict(action=action['action'], response_days=int(outcomes[action['action']] == 'responded'))
              for action in actions]
    stats = dict(observed_events=int(row['observed_event']), events_served=int(row['observed_event'] and row['responded']),
                 response_days=int(row['responded']), spent_krw=row['spent_krw'], action_counts=counts)
    if 'per_alert_budget_krw' in run['request']:
        stats['events_missed_by_daily_limit'] = int(row['observed_event'] and row['reason'] == 'daily_limit')
    return {**run, 'daily': selected, 'stats': stats, 'focus_date': day}


def _action_record(doc, choice, resolver, selection=None):
    status, value, _ = resolver(doc, choice)
    if status == 'prompt':
        return {'prompt': value}
    if status == 'advance':
        from .forecast_advance_record import build

        base = value.get('implementation_base')
        if base is None:
            base_choice = deepcopy(choice)
            base_choice['action_rule_review']['view'] = 'summary'
            _, base, _ = resolver(doc, base_choice)
        return build(doc, choice, value, base, method=(selection or {}).get('method'), scenario_selection=selection)
    if status not in ('summary', 'dates', 'budget', 'skill', 'accuracy'):
        return None
    result = value if status == 'summary' else value['result']
    budget_conditions = []
    if status == 'budget':
        amount = value['current']
        if amount is None:
            intervals = value['budget']['methods'][CUSTOM]['intervals']
            if not intervals:
                return {'prompt': '현재 예산 범위에서 지정한 조치별 기준이 목표를 충족하는 구간이 없습니다.'}
            amount = intervals[0][0]
        target = value['budget']['target']
        if target is not None:
            goal = f'고농도일 {target}일 이상'
            if value['budget']['max_ordinary'] is not None:
                goal += f" · 평상시 {value['budget']['max_ordinary']}일 이하"
            budget_conditions.append(('예산 비교의 대응 목표', goal))
        if amount != result['budget']:
            variant = result['variants'][CUSTOM]
            result = review_actions(doc, models=result['models'], required=result['required'], rules=variant['rules'],
                                    plan=result['plan_id'], amount=amount, action_models=result['action_models'],
                                    action_clocks=result['action_clocks'])
    variant = result['variants'][CUSTOM]
    conditions = [('조치별 경보 기준', rule_label(variant['rules']))]
    conditions.extend(budget_conditions)
    if result['action_clocks']:
        conditions.append(('조치별 관측 시점', ' · '.join(
            f'{RESPONSE_ACTIONS[action]} {days}일 전까지' for action, days in result['action_clocks'].items())))
    else:
        conditions.append(('관측 시점', clock_label(doc['input_clock'])))
    run = dict(label=f"{result['plan']} · {result['selected']}",
               request=_request(result['budget_request'], result['budget']), stats=variant['stats'],
               daily=variant['daily'], conditions=conditions, checks=[])
    if status == 'dates' and value.get('focus'):
        run = _day_scope(run, value['focus']['date'])
    actions = run['request']['actions']
    reference = result['clock_reference'] or result['base_rule']
    if reference not in result['variants']:
        reference = next(key for key in result['variants'] if key != CUSTOM)
    changed = [after for before, after in zip(result['variants'][reference]['daily'], variant['daily'], strict=True)
               if {key for key, status in before['actions'].items() if status == 'responded'} !=
                  {key for key, status in after['actions'].items() if status == 'responded'}]
    sample = changed[0] if changed else run['daily'][0]
    if run.get('focus_date'):
        sample = run['daily'][0]
    symbols = {'gt': '>', 'ge': '≥', 'lt': '<', 'le': '≤'}
    for action in actions:
        key = action['action']
        forecast = sample.get('action_forecasts', {}).get(key)
        if forecast is not None:
            threshold = action['trigger'] or doc['decision']
            signal = '충족' if sample['actions'][key] != 'rule' else '미충족'
            run['checks'].append(EquationValue(sample['date']+' '+RESPONSE_ACTIONS[key]+' 발동 조건',
                f"{forecast:,} {symbols[threshold['operator']]} {threshold['threshold']:g} µg/m³ · {signal}"))
        elif 'votes' in sample:
            count = sample['votes'][key]
            symbol = '≥' if count >= result['required'] else '<'
            run['checks'].append(EquationValue(sample['date']+' '+RESPONSE_ACTIONS[key]+' 동의 예보 수',
                f"{count}개 {symbol} 필요 {result['required']}개"))
    return run


def _vote_record(doc, choice):
    from clicomap.assistant.forecast_vote_question import baseline, resolve

    status, value, _ = resolve(doc, choice)
    if status == 'prompt':
        return {'prompt': value}
    if status not in ('result', 'budget'):
        return None
    vote = value if status == 'result' else value['vote']
    stats, daily = vote['stats'], vote['daily']
    amount = vote['budget']
    qualifier = ''
    if status == 'budget':
        amount = value['amount']
        if amount is None:
            intervals = value['comparison']['methods'][AGREEMENT]['intervals']
            if not intervals:
                return {'prompt': '현재 예산 범위에서 합의 방식이 목표를 충족하는 구간이 없습니다.'}
            amount = intervals[0][0]
            qualifier = ' · 합의 방식 최소예산'
        (stats, daily), = replay_budget_amounts(doc, vote, value['comparison'], AGREEMENT, [amount])
    run = dict(label=f"{vote['plan']} · {RESPONSE_RULES[vote['rule']]}{qualifier}",
               request=_request(vote['budget_request'], amount), stats=stats, daily=daily,
               conditions=[('예보 합의', f"{len(vote['models'])}개 중 {vote['required']}개 이상"),
                           ('관측 시점', clock_label(doc['input_clock']))], checks=[])
    sample = next((row for row in daily if row['triggered']), daily[0])
    action = next((key for key, count in sample['votes'].items() if count >= vote['required']), vote['actions'][0])
    count = sample['votes'][action]
    symbol, outcome = ('≥', '충족') if count >= vote['required'] else ('<', '미충족')
    run['checks'].append(EquationValue(sample['date']+' '+RESPONSE_ACTIONS[action]+' 예보 합의',
        f"{count}개 {symbol} 필요 {vote['required']}개 · {outcome}"))
    if choice.get('vote_episode') and (status == 'result' or value['amount'] is not None):
        from .forecast_vote_episode import compare

        report, _, _ = compare(doc, vote, baseline(vote, choice.get('reference_model')), value if status == 'budget' else None)
        if 'issue' in report:
            return {'prompt': report['issue']}
        run['extra_outputs'] = [EquationValue(title, f"{report['cases'][AGREEMENT][key]} / {report['totals'][key]}{unit}")
                                for key, title, unit in (('first', '고농도 첫날 대응', '건'),
                                    ('within_two', '이틀 안 대응', '건'), ('continued', '지속일 대응', '일'))]
    return run


def resolve(doc, context, *, action_resolver=None, selection=None):
    """Return the displayed comparison's actual trace, or its outstanding question."""
    choice = context.get('replay_choice') or {}
    if any(choice.get(key) for key in ('frontier_scope', 'clock_scope', 'notice_scope', 'forecast_operation_pair')):
        from .forecast_comparison_detail import resolve as resolve_detail

        return resolve_detail(doc, choice, action_resolver, selection)
    if choice.get('response_weight'):
        from .forecast_weight_record import resolve as weight_record

        return weight_record(doc, choice, action_resolver, selection)
    if choice.get('action_rule_review'):
        if action_resolver is None:
            from clicomap.assistant.forecast_action_rule_question import resolve as action_resolver

        return _action_record(doc, choice, action_resolver, selection)
    if choice.get('forecast_vote'):
        return _vote_record(doc, choice)
    return None


def select(doc, run, **selection):
    if 'detail_source' in run:
        from .forecast_comparison_detail import select as choose
    elif 'weight_source' in run:
        from .forecast_weight_record import select as choose
    else:
        from .forecast_advance_scenarios import select as choose
    return choose(doc, run, **selection)
