"""Summarize missed observed events from a saved daily response trace."""
from collections import Counter
from copy import deepcopy
import re

from clicomap.planning.forecast_decision import RESPONSE_RULES


MISSED_REASONS = {
    'rule': '경보 기준 미충족',
    'calendar': '조치 운영일 제외',
    'release': '지급 전 집행 가능액 부족',
    'daily_limit': '발령일별 예산 한도 초과',
    'budget': '남은 총예산 부족',
}
FILTERS = {'missed': '놓친 날 전체', **MISSED_REASONS}
CAUSES = {
    'rule': r'(?:예보|예측|경보)\s*(?:기준\s*)?(?:미충족|미탐|때문|탓)',
    'calendar': r'운영\s*(?:일|요일)(?:\s*(?:제외|제한))?',
    'release': r'지급\s*(?:전|지연)',
    'daily_limit': r'(?:발령일별|발령일마다|일별|하루)\s*(?:예산\s*)?(?:한도|상한)(?:\s*초과)?',
    'budget': r'(?:총)?예산\s*(?:부족|소진)',
}
CAUSE = '|'.join(f'(?P<{reason}>{pattern})' for reason, pattern in CAUSES.items())
MISSED = r'놓친|미대응(?:한)?|대응(?:을)?\s*(?:못한|하지\s*못한)'


def requested_filter(text):
    """Recognize read-only questions without accepting a change as a display request."""
    if re.fullmatch(r'(?:왜\s*)?(?:고농도일에?\s*)?(?:대응(?:을)?\s*(?:못했|하지\s*못했)|놓쳤)(?:나요|어(?:요)?|습니까|는지\s*알려줘)[?!.]?', text):
        return 'missed'
    match = re.fullmatch(
        rf'(?:그럼\s+|이번에\s+)?(?:(?:{CAUSE})(?:\s*(?:때문에|으로|로|이라|이어서|에))?\s*)?'
        rf'(?:(?:고농도|기준\s*해당)\s*일?\s*(?:중\s*)?)?(?:{MISSED})\s*(?:날(?:짜|들)?|고농도일)'
        r'(?:만|을|를|은|는|이|가|의)?\s*(?:(?:과|와)\s*이유\s*)?'
        r'(?:보기|보여\s*줘(?:요)?|알려\s*줘(?:요)?|어떤\s*날이야|이유가\s*뭐야)?[?!.]?',
        text,
    )
    return (match.lastgroup or 'missed') if match else None


def missed_rows(rows, reason='missed'):
    return [row for row in rows if row['observed_event'] and not row['responded']
            and (reason == 'missed' or row['reason'] == reason)]


def summarize(rows):
    counts = Counter(row['reason'] for row in missed_rows(rows))
    return ' · '.join(f'{label} {counts[key]}일' for key, label in MISSED_REASONS.items() if counts[key])


def try_respond(state, text, resources, *, action_review_resolver=None, config=None):
    result = (state or {}).get('result') or {}
    replay = result.get('document', {}).get('policy_replay')
    if not replay or state.get('clarification'):
        return None
    context = state['forecast_context']
    prior_choice = context.get('replay_choice')
    from . import forecast_action_rule_question as action_rule
    from . import forecast_notice_operation_question as notice_operation
    from . import forecast_notice_response_weight_input as notice_weights
    from . import forecast_operation_question as operation
    from . import forecast_notice_frontier_question as frontier
    from . import forecast_notice_day_question as notice_day

    from . import forecast_notice_clock_question as notice_clock

    clock_view = (prior_choice or {}).get('clock_scope')
    fixed = notice_weights.budget_reply(text, clock_view) if clock_view else None
    timing = dict(prior_choice, clock_scope=fixed) if fixed else notice_clock.requested(text, prior_choice)
    if timing:
        if timing.get('back'):
            return _view(state, text, '같은 공지 후보의 예보와 대응 비교를 다시 표시합니다.', choice=prior_choice['clock_origin'])
        resolver = action_rule.resolve if action_review_resolver is None else action_review_resolver
        scope = timing['clock_scope']
        document = result['document']
        if scope.get('notice_clock', {}).get('episode_view'):
            from .regional_forecast_intake import resolve_region

            region, issue = resolve_region(text, resources.get('regions', []))
            if issue or region and region != document['region']:
                return None
        scope = notice_weights.prepare(document, scope, scope['previous_choice'], scope, resolver)
        answer = notice_weights.summarize(document, scope, resolver)
        return _view(state, text, answer, choice=dict(timing, clock_scope=scope))
    if clock_view:
        prior_choice = prior_choice['clock_origin']

    frontier_view = (prior_choice or {}).get('frontier_scope')
    reply = notice_weights.budget_reply(text, frontier_view) if frontier_view else None
    ranking = dict(frontier_view['frontier']) if reply else frontier.requested(text, prior_choice)
    if ranking is not None:
        from .regional_forecast_intake import resolve_region

        document = result['document']
        region, issue = resolve_region(text, resources.get('regions', []))
        if issue or region and region != document['region']:
            return None
        previous = prior_choice['return_view'] if frontier_view else dict(
            choice=prior_choice, comparison=context.get('replay_comparison'),
            clock=context.get('replay_clock'), filter_name=context.get('replay_diagnostics'))
        if ranking.get('back'):
            return _view(state, text, '절충 비교 전 결과를 다시 표시합니다.', **previous)
        resolver = action_rule.resolve if action_review_resolver is None else action_review_resolver
        scope = frontier.prepare(document, prior_choice, ranking, resolver, reply)
        answer = notice_weights.summarize(document, scope, resolver)
        return _view(state, text, answer, choice=dict(frontier_scope=scope, return_view=previous))
    if frontier_view:
        prior_choice = prior_choice['return_view']['choice']

    if (prior_choice or {}).get('forecast_vote'):
        from . import forecast_vote_question as vote_question

        episode_budget = vote_question.wants_episode_budget(text)
        if episode_budget or prior_choice.get('vote_episode_goal') or prior_choice.get('vote_episode') or vote_question.wants_episodes(text):
            vote = vote_question.requested(text, prior_choice)
            if vote is not None:
                from .regional_forecast_intake import resolve_region

                document = result['document']
                region, issue = resolve_region(text, resources.get('regions', []))
                if issue or region and region != document['region']:
                    return None
                return _view(state, text, vote_question.summarize(document, vote), choice=vote)

    operation_view = prior_choice if (prior_choice or {}).get('forecast_operation_pair') else None
    notice_scope = (operation_view or {}).get('notice_scope')
    if text == notice_day.BACK and (prior_choice or {}).get('notice_return'):
        return _view(state, text, '같은 공지 후보의 예보 비교를 다시 표시합니다.', choice=prior_choice['notice_return'])
    if detail := notice_day.from_operation(text, operation_view):
        resolver = action_rule.resolve if action_review_resolver is None else action_review_resolver
        return _notice_day_view(state, text, result['document'], detail, resolver)
    budget = notice_weights.budget_reply(text, notice_scope) if notice_scope else None
    scope = (dict(operation_view['forecast_operation_pair']) if budget else
             notice_operation.requested(text, operation_view, prior_choice) or operation.requested(text, operation_view))
    if scope:
        from .regional_forecast_intake import resolve_region

        document = result['document']
        region, issue = resolve_region(text, resources.get('regions', []))
        if issue or region and region != document['region']:
            return None
        previous = operation_view['return_view'] if operation_view else dict(
            choice=context['replay_choice'] if frontier_view else prior_choice, comparison=context.get('replay_comparison'),
            clock=context.get('replay_clock'), filter_name=context.get('replay_diagnostics'))
        if scope.get('back'):
            return _view(state, text, '이전 대응 결과를 다시 표시합니다.', **previous)
        if not scope['from_base']:
            resolver = action_rule.resolve if action_review_resolver is None else action_review_resolver
            fixed_notice = notice_operation.prepare(document, scope, frontier_view or previous['choice'], operation_view, resolver, budget)
            if fixed_notice:
                answer = notice_weights.summarize(document, fixed_notice, resolver)
                return _view(state, text, answer, choice=dict(forecast_operation_pair=scope, return_view=previous,
                                                            notice_scope=fixed_notice))
        if not operation_view and not scope['from_base']:
            extra = previous['choice'] or {}
            if (any(extra.get(key) for key in ('action_rule_review', 'forecast_vote', 'budget_goal', 'notice_weight'))
                    or previous['clock'] or previous['comparison']):
                return _view(state, text, '현재 결과에는 별도로 설정한 비교 조건이 있습니다. 기본 시행안에서 확인하려면 '
                             '“저장된 시행안으로 예보 정확도와 대응 차이 비교”라고 알려주세요.', **previous)
        return _view(state, text, operation.summarize(document, scope),
                     choice=dict(forecast_operation_pair=scope, return_view=previous))
    if operation_view:
        prior_choice = operation_view['return_view']['choice']
    from . import forecast_missed_day_question as missed_day
    from . import forecast_response_weight_question as weights
    previous_weight = prior_choice if (prior_choice or {}).get('response_weight') else None
    if previous_weight:
        previous_weight = dict(previous_weight)
        # Failed edits are pending for that utterance; later views use the last accepted values.
        previous_weight.pop('combined_issue', None)
        previous_weight.pop('edit_evidence', None)
        previous_weight.pop('input_pending', None)
        previous_weight.pop('input_transformations', None)
    if previous_weight and text == weights.BACK:
        return _view(state, text, '이전 대응 결과를 다시 표시합니다.', choice=previous_weight.get('previous_choice'))
    if (previous_weight or {}).get('notice_weight'):
        if detail := notice_day.requested(text, previous_weight):
            resolver = action_rule.resolve if action_review_resolver is None else action_review_resolver
            return _notice_day_view(state, text, result['document'], detail, resolver)
    if detail := missed_day.requested(text, previous_weight):
        if focus := detail.get('missed_day'):
            from fractions import Fraction
            from clicomap.planning.forecast_response_weight import review

            ratio = Fraction(detail['ratio']) if detail['ratio'] is not None else None
            try:
                report = review(replay, ratio, rules=detail.get('rules'))
                evidence = missed_day.review(result['document'], report['groups'][0], focus)
            except ValueError as exc:
                evidence = dict(prompt=str(exc))
            focus['resolved'] = evidence.get('day')
            return _view(state, text, missed_day.summarize(evidence), choice=detail)
        return _view(state, text, weights.summary(replay, detail), choice=detail)
    from . import forecast_weight_edit as weight_edit

    combined = weight_edit.requested(text, previous_weight)
    weight = (combined or weights.requested(text, previous_weight) or notice_weights.budget_reply(text, previous_weight)
              or notice_weights.date_reply(text, previous_weight))
    # Existing explicit commands stay cheap. Free wording is interpreted as
    # typed model operations before the generic forecast path can drop its view.
    direct_weight=(context.get('replay_choice') or {}).get('response_weight')
    incomplete=weight and (weight.get('combined_issue') or weight.get('ratio') is None and not weight.get('missed_peak'))
    if direct_weight and (weight is None or incomplete):
        from . import provider
        from .regional_forecast_intake import resolve_region

        region,issue=resolve_region(text,resources.get('regions',[]))
        if isinstance(config,provider.Connection) and not issue and (not region or region==result['document']['region']):
            from .forecast_weight_command import attempt

            resolver=action_rule.resolve if action_review_resolver is None else action_review_resolver
            command=attempt(text,previous_weight,result['document'],config,resolver)
            if command is not None:
                updated=_view(state,text,command['answer'],choice=command['scope'])
                updated['extraction']=command['extraction']
                return updated
    if weight:
        from .regional_forecast_intake import resolve_region

        region, issue = resolve_region(text, resources.get('regions', []))
        if issue or region and region != result['document']['region']:
            return None
        original = previous_weight.get('previous_choice') if previous_weight else prior_choice
        if text != weights.FROM_BASE and notice_weights.supports(original):
            resolver = action_rule.resolve if action_review_resolver is None else action_review_resolver
            extraction = None
            if combined and not combined.get('combined_issue') and config is not None:
                from .provider import ProviderError

                try:
                    extraction = weight_edit.interpret(text, combined, config)
                except (ValueError, OSError, TypeError, KeyError) as error:
                    failure = error if isinstance(error, ProviderError) else ProviderError('schema_mismatch')
                    weight = dict(previous_weight, combined_issue=str(failure)+' 두 조건 모두 아직 바꾸지 않았습니다. '+weight_edit.ASK)
                    extraction = dict(message=text, interpreter='llm_rejected', failure_code=failure.code)
            weight = notice_weights.prepare(result['document'], weight, original, previous_weight, resolver)
            updated = _view(state, text, notice_weights.summarize(result['document'], weight, resolver), choice=weight)
            if extraction:
                updated['extraction'] = extraction
            return updated
        if text != weights.FROM_BASE and not previous_weight and (
                (original and not (original.get('rule_comparison') and original.get('rules'))) or context.get('replay_clock')
                or context.get('replay_comparison')):
            return _view(state, text, '현재 화면에서 따로 설정한 조건이 있습니다. 기존에 저장한 시행안으로 '
                         '비교하려면 “기존 일정에서 부담 비교”라고 알려주세요.', choice=prior_choice,
                         clock=context.get('replay_clock'), comparison=context.get('replay_comparison'))
        if text == weights.FROM_BASE:
            original = None
        weight['previous_choice'] = original
        if original and original.get('rule_comparison'):
            weight['rules'] = original['rules']
        return _view(state, text, weights.summary(replay, weight), choice=weight)
    if previous_weight:
        prior_choice = previous_weight.get('previous_choice')
    if text == action_rule.BACK and (prior_choice or {}).get('action_rule_review'):
        return _view(state, text, '이전 대응 결과를 다시 표시합니다.', choice=prior_choice.get('previous_choice'))
    if action_choice := action_rule.requested(text, prior_choice):
        answer = action_rule.summarize(result['document'], action_choice, resolver=action_review_resolver)
        return _view(state, text, answer, choice=action_choice)
    from .forecast_clock_replay_question import MISSING, requests_comparison as requests_clock
    if requests_clock(text):
        from .forecast_policy_replay import MODEL_TEXT, RULES
        from .regional_forecast_intake import resolve_region
        from clicomap.reporting.forecast_replay_clock import available_models, summarize as summarize_clock
        region,issue = resolve_region(text,resources.get('regions',[]))
        explicit=any(re.search(pattern,text,re.I) for pattern in (*MODEL_TEXT.values(),*RULES.values()))
        if not explicit and not issue and (region is None or region==result['document']['region']):
            if 'clock_review' in replay:
                return _view(state,text,summarize_clock(replay['clock_review']),clock='paired')
            if not available_models(replay):
                return _view(state,text,MISSING,clock='missing')
    from .forecast_policy_choice_question import requested_choice, summarize as summarize_choice
    from .forecast_policy_rank_question import requested_evidence
    from .forecast_vote_question import BACK as VOTE_BACK, requested as requested_vote, summarize as summarize_vote
    if text == VOTE_BACK and (prior_choice or {}).get('forecast_vote'):
        return _view(state, text, '저장된 개별 예보의 대응 결과를 다시 표시합니다.')
    vote = requested_vote(text, prior_choice)
    if vote is not None and not re.search(r'새\s*질문|처음부터|다른\s*정책', text):
        return _view(state, text, summarize_vote(result['document'], vote), choice=vote)
    from .forecast_replay_rule_question import BACK_RULES, requested_rules, summarize as summarize_rules
    rules = requested_rules(text, prior_choice)
    if rules:
        return _view(state, text, summarize_rules(replay, rules), choice=rules)
    if text == BACK_RULES and (prior_choice or {}).get('rule_comparison'):
        return _view(state, text, '기존 대응 결과를 다시 표시합니다.')
    from .forecast_policy_budget_question import BACK, looks_like_budget_target, requested_budget, split_combined_budget, summarize as summarize_budget
    budget = requested_budget(text, prior_choice)
    if budget:
        return _view(state, text, summarize_budget(replay, budget), choice=budget)
    if text == BACK and (prior_choice or {}).get('budget_goal'):
        if prior_choice.get('budget_rules'):
            settings = {key: prior_choice[key] for key in ('target', 'max_ordinary', 'models', 'all_methods',
                        'confirm_last', 'confirm_funding') if key in prior_choice}
            scope = dict(rule_comparison=True, rules=prior_choice['budget_rules'], **settings)
            return _view(state, text, '경보 기준별 대응 결과를 다시 표시합니다.', choice=scope)
        return _view(state, text, '기존 대응 일정과 비용을 다시 표시합니다.')
    combined, _, choices = split_combined_budget(text, prior_choice)
    if combined or choices:
        return None
    if looks_like_budget_target(text):
        return _view(state, text, '비교할 조건을 먼저 저장한 뒤 목표를 따로 알려주세요. 예를 들어 “고농도일 5일 이상 대응하고 평상시 대응 12일 이하라면 최소 예산이 얼마야?”라고 물을 수 있습니다.')
    choice = requested_evidence(text, prior_choice) or requested_choice(text)
    if choice:
        from .regional_forecast_intake import resolve_region
        region,issue = resolve_region(text,resources.get('regions',[]))
        if issue or region and region!=result['document']['region']:
            return None
        return _view(state,text,summarize_choice(replay,choice),choice=choice)
    from .forecast_replay_date_question import interaction_scope, reply, requested_comparison, requests_combined, scoped_pairs
    previous = state['forecast_context'].get('replay_comparison',{})
    if requests_combined(text,previous):
        comparison = {**previous,'axis':'combined'}
        available = all(scoped_pairs(replay,axis,comparison) for axis in ('payment','calendar'))
        if available and not scoped_pairs(replay,'combined',comparison):
            return None
        return _view(state,text,reply(replay,comparison),comparison=comparison)
    interaction = interaction_scope(text,previous) if replay['request'].get('schedule_comparison')=='combined' else None
    comparison = interaction or requested_comparison(text)
    if comparison:
        from .regional_forecast_intake import resolve_region
        region,issue = resolve_region(text,resources.get('regions',[]))
        if issue or region and region!=result['document']['region']:
            return None
        return _view(state,text,reply(replay,comparison),comparison=comparison)
    selected = requested_filter(text)
    if selected is None:
        return None
    scenario = replay['scenarios'][0]
    key = (scenario['model'], scenario['rule'], scenario.get('plan_id'))
    rows = [row for row in replay['daily'] if (row['model'], row['rule'], row.get('plan_id')) == key]
    n = len(missed_rows(rows, selected))
    scope = ' · '.join(filter(None, (scenario.get('plan'), scenario['label'], RESPONSE_RULES[scenario['rule']])))
    outcome = f'놓친 날은 {n}일입니다.' if selected == 'missed' else f'{FILTERS[selected]}으로 놓친 날은 {n}일입니다.'
    if selected == 'missed' and n:
        outcome += f' {summarize(rows)}.'
    answer = f'{scope}에서 관측 기준에 해당한 날은 {scenario["observed_events"]}일입니다. {outcome} 날짜별 일정에서 다른 비교안도 선택할 수 있습니다.'
    return _view(state,text,answer,filter_name=selected)


def _notice_day_view(state, text, doc, detail, resolver):
    from . import forecast_notice_day_question as day
    from . import forecast_notice_response_weight_input as weights

    status, proof, _ = weights.resolve(doc, detail, resolver)
    if status == 'result' and 'day_review' in proof:
        value, focus = proof['day_review'], detail['notice_day']
        focus.update(resolved=value.get('day'), case=(value.get('case') or {}).get('index', focus['case']))
        answer = day.summarize(value, proof['budget'])
    else:
        answer = proof if status == 'prompt' else weights.summarize(doc, detail, resolver)
    return _view(state, text, answer, choice=detail)


def _view(state,text,answer,*,filter_name=None,comparison=None,choice=None,clock=None):
    updated = deepcopy(state)
    updated.pop('extraction', None)
    updated.pop('ai_reply', None)
    context = updated['forecast_context']
    context.pop('replay_diagnostics',None)
    context.pop('replay_comparison',None)
    context.pop('replay_choice',None)
    context.pop('replay_clock',None)
    if clock:
        context['replay_clock'] = clock
    elif choice:
        context['replay_choice'] = choice
    elif comparison:
        context['replay_comparison'] = comparison
    else:
        context['replay_diagnostics'] = filter_name
    updated['messages'] = (updated['messages'] + [
        dict(role='user', content=text), dict(role='assistant', content=answer)
    ])[-40:]
    return updated
