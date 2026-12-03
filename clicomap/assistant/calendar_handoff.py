"""Carry confirmed calendar conditions to a compatible policy calculation."""

import re

from clicomap.planning.integrated_policy import DATED_DAY_LIMIT

from .conversation_state import retain_turn
from .region_intake import resolve
from .traffic_compliance_question import OTHER_POLICY, PAIR, try_respond as compliance
from .vehicle_policy_intake import explicit_restriction


SAME_SCHEDULE = re.compile(
    r'(?:그|같은|해당|(?:앞서|방금|아까)\s*(?:정한|계산한|확인한)?)\s*(?:일정|기간|날짜|조건)'
    r'|(?:일정|시행\s*기간|날짜)\s*(?:은|는|을|를)?\s*그대로'
)
EFFECT = re.compile(r'감축(?:량|률|\s*효과|\s*차이)|저감(?:량|률|\s*효과)|'
                    r'배출량|배출.{0,20}줄|활동.{0,12}감소|준수율|2부제',re.I)
FRESH = re.compile(r'새\s*(?:대화|질문)|처음부터|별개로|다른\s*정책')
CANCEL = re.compile(r'(?:그\s*)?(?:감축|배출)\s*(?:계산|비교|요청)(?:은|는|을|를)?\s*'
                    r'(?:취소|보류|그만)(?:할게요|해\s*(?:줘|주세요)|합니다|해주세요)?[.!?]?')
RETRY = '보관한 감축 계산 다시 확인'
LIMIT = re.compile(r'제한\s*(?:율|비중)|규제\s*비율|준수율')
TARGET_COSTS = ('investment','operating','savings','budget_million')
WEEKDAYS = {tuple(range(5)):'weekdays',tuple(range(7)):'all'}
CLAUSE_ENDING = re.compile(
    r'^\s*(?:(?:(?:으로|로)(?:\s*(?:(?:정|확정|변경)\s*)?하)?\s*고|(?:이고|이며|입니다|이에요|예요))'
    r'(?=\s|[.,!?;。]|$))?\s*[.,!?;。]*\s*'
)


def combined_parts(text, pending):
    """Identify a dated clause and the contiguous effect request next to it."""
    from .calendar_count_question import NAMED, RANGE, YEAR
    from .policy_dates import without_source_dates

    cleaned, conflict = without_source_dates(text)
    if conflict:
        return None
    candidates = list(RANGE.finditer(cleaned)) or list(NAMED.finditer(cleaned))
    if pending in ('start_year','end_year'):
        for clause in re.finditer(r'[^.!?;\n]+[.!?;]?',cleaned):
            if YEAR.fullmatch(clause[0].strip().rstrip(';')):
                candidates.append(clause)
    if len(candidates)!=1:
        return None
    match = candidates[0]
    tail = match.end()+CLAUSE_ENDING.match(text[match.end():]).end()
    before = text[:match.start()].strip(' \t\n.,!?;。')
    after = text[tail:].strip()
    if after.startswith('그리고 '):
        after = after.removeprefix('그리고 ').lstrip()
    if before.startswith('그리고 '):
        before = before.removeprefix('그리고 ').lstrip()
    effect = before or after
    original = None
    if before and after:
        effect = text[:match.start()]+' '*(tail-match.start())+text[tail:]
        original = text
    if EFFECT.search(effect):
        return text[match.start():match.end()].strip().rstrip(';'),effect,original
    return None


def scope_for(text, regions, earlier=None):
    scope = dict(earlier or {})
    if explicit_restriction(text):
        scope['policy'] = 'vehicle_restriction'
    region, issue = resolve(text,regions)
    if region:
        scope['region'] = region
    elif issue:
        scope.pop('region',None)
    return scope


def transferable(result):
    """Translate only dates that the receiving model can reproduce exactly."""
    work = result['document']['work']
    fields = result['adapter_request']['fields']
    values = {'start':work['start']}
    if work['total'] <= DATED_DAY_LIMIT:
        values['days'] = work['total']
    week = WEEKDAYS.get(tuple(fields['weekdays']))
    if week and not work['excluded_days'] and work['active']:
        values['traffic_week'] = week
    elif 'days' in values:
        values['traffic_calendar'] = dict(weekdays=list(fields['weekdays']),excluded=list(work['excluded_days']))
    return values


def _hold(state, text, prompt, costs=None):
    held = retain_turn(state,text,prompt)
    held['clarification'] = dict(prompt=prompt,choices=[],reason='이전 시행일수와 일정 조건을 보관했습니다.')
    if costs is not None:
        held['calendar_effect_draft'] = costs
    return held


def try_respond(state, text, resources, compare, *, today, config, linked=False, wording=None):
    """Use the new turn for policy inputs and the saved result for the previous schedule."""
    from .conversation_parse import RATE_FIELDS, local
    from .traffic_intake import PARAMS

    draft = state.get('calendar_effect_draft')
    if not EFFECT.search(text) or FRESH.search(text) or OTHER_POLICY.search(text):
        return None
    pending_key = next(iter((state.get('pending_recheck') or {}).get('keys',())),None)
    combined = combined_parts(text,pending_key) if not linked else None
    if not (linked or combined or SAME_SCHEDULE.search(text) or draft is not None):
        return None
    regions = resources['regions']
    scope = state.get('calendar_scope')
    if scope is None:  # Calendars saved before the scope was stored.
        scope = scope_for(state['question'].split('\n',1)[0],regions)
    if not (scope.get('policy')=='vehicle_restriction' or explicit_restriction(text)):
        return None
    if combined:
        from .calendar_count_question import try_respond as count

        dated, effect, original = combined
        if confirmed := count(state,dated,regions=regions,config=config):
            display = wording or text
            confirmed['messages'][-2]['content'] = display
            if confirmed.get('result') and not confirmed.get('clarification'):
                return _finish(confirmed,effect,display,resources,compare,today=today,config=config,original=original)
            confirmed['calendar_pending_effect'] = dict(question=effect,retry=False)
            if original is not None:
                confirmed['calendar_pending_effect']['original'] = original
            if confirmed.get('extraction'):
                confirmed['extraction']['calendar_effect_trigger'] = display
            return confirmed
    result = state.get('result') or {}
    if result.get('kind')!='calendar_count' or state.get('pending_recheck'):
        prompt = ((state.get('pending_recheck') or {}).get('prompt')
                  or (state.get('clarification') or {}).get('prompt')
                  or '앞서 검토하던 시행 시작일과 기간을 알려주세요.')
        note = '기존 감축 요청을 이번 내용으로 바꿨어요.' if state.get('calendar_pending_effect') else '감축 계산 요청을 보관했어요.'
        held = _hold(state,text,note+' '+prompt)
        held['clarification']['choices'] = list((state.get('clarification') or {}).get('choices',()))
        held['calendar_pending_effect'] = dict(question=text, retry=False)
        return held

    from .calendar_count_question import NAMED, RANGE

    if RANGE.search(text) or any(m['name']!='시작' for m in NAMED.finditer(text)):
        return _hold(state,text,'시행 범위와 감축 조건을 각각 확인해 주세요. 앞서 확정한 시행 일정은 유지했어요.')
    pair = bool(PAIR.search(text))
    inherited = transferable(result)
    if region := next((row for row in regions if row['code']==scope.get('region')),None):
        inherited['region'] = region['code']
        if pair:
            inherited['region_name'] = region['name']
    if pair:
        return _duration_notice(compliance(state,text,resources,config=config,inherited=inherited),result)

    route, parsed, _ = local(text,regions,today=today,traffic_context=True)
    if route not in (None,'comparison') or parsed.get('policy','vehicle_restriction')!='vehicle_restriction':
        return None
    explicit_effect = RATE_FIELDS & parsed.keys() or 'vehicle_activity_pct' in parsed or (
        'reduction_pct' in parsed and not LIMIT.search(text))
    if not (explicit_effect or parsed.get('traffic_scheme')):
        costs = {**(draft or {}),**{key:parsed[key] for key in TARGET_COSTS if key in parsed}}
        scope_note = '앞선 차량 운행제한 일정과 확인된 지역을 이어서 사용합니다. ' if scope.get('region') else '앞선 차량 운행제한 일정을 이어서 사용합니다. '
        prompt = (scope_note+'시행일 기준에서 평가할 물질의 순감축률이나 '
                  '도로 교통 활동 감소율을 알려주세요. 2부제 방식이면 그 방식을 지정해 주세요.')
        if LIMIT.search(text):
            prompt += ' 말씀하신 제한 비중과 준수율은 배출 순감축률과 다른 조건입니다.'
        if re.search(r'(?<!운영)비용(?:은|는|이|가)?\s*\d',text) and not costs:
            prompt += ' 비용도 함께 보려면 전체 집행비인지 일 운영비인지 알려주세요.'
        return _hold(state,text,prompt,costs)

    context = {**state,'route':'comparison','clarification':None,
               'read_calendar_effect_input':True,
               'fields':{**inherited,**(draft or {}),'group':'short','policy':'vehicle_restriction'}}
    if explicit_effect and LIMIT.search(text) and PARAMS.keys() & parsed.keys() and not parsed.get('traffic_scheme'):
        return _hold(state,text,'배출 순감축 가정과 준수율을 함께 주셨습니다. 이번 계산에서 적용할 기준 하나를 알려주세요.',draft or {})
    context.pop('calendar_effect_draft',None)
    context.pop('calendar_pending_effect',None)
    answer = compare(context,text)
    if answer.get('route')=='comparison':
        overrides = {key for key in parsed if key in inherited}
        answer['carried_calendar'] = {key:value for key,value in inherited.items()
                                      if key not in overrides and answer['fields'].get(key)==value}
    return _duration_notice(answer,result)


def _duration_notice(answer, calendar):
    if not answer or not answer.get('clarification') or 'days' in answer.get('fields',{}) or 'traffic_months' in answer.get('fields',{}):
        return answer
    total = calendar['document']['work']['total']
    if total>DATED_DAY_LIMIT:
        note = f'앞서 확인한 달력 기간은 {total:,}일입니다. 이 날짜별 배출 모형은 {DATED_DAY_LIMIT}일까지 계산합니다.'
        answer['messages'][-1]['content'] = note+' '+answer['messages'][-1]['content']
    return answer


def resume(state, text, wording, resources, compare, *, today, config):
    """Continue a saved effect request once its separate schedule answer is verified."""
    from .calendar_count_question import try_respond as count

    pending = state.get('calendar_pending_effect')
    if not pending or FRESH.search(text):
        return None
    if CANCEL.fullmatch(text):
        calendar_prompt = (state.get('pending_recheck') or {}).get('prompt','')
        answer = _hold(state,wording,'보관한 감축 계산 요청을 취소했어요. '+calendar_prompt)
        answer.pop('calendar_pending_effect')
        if calendar_prompt:
            answer['clarification']['choices'] = list((state.get('clarification') or {}).get('choices',()))
        else:
            answer['clarification'] = None
        return answer
    retry = pending['retry']
    if retry:
        if text.rstrip('.!?')!=RETRY:
            return None
        if config is None:
            answer = _hold(state,wording,'AI 연결을 켠 뒤 보관한 감축 계산을 다시 확인할 수 있어요.')
            answer['clarification']['choices'] = [RETRY]
            return answer
        resolved = retain_turn(state,wording,'')
    else:
        resolved = count(state,text,regions=resources['regions'],config=config)
        if not resolved:
            return None
        resolved['messages'][-2]['content'] = wording
        if not resolved.get('result') or resolved.get('clarification'):
            return resolved

    return _finish(resolved,pending['question'],wording,resources,compare,today=today,config=config,
                   retry=retry,original=pending.get('original'))


def _finish(resolved, effect, wording, resources, compare, *, today, config, retry=False, original=None):
    if not (answer:=try_respond(resolved,effect,resources,compare,today=today,config=config,linked=True)):
        resolved.pop('calendar_pending_effect',None)
        return resolved
    extraction = answer.get('extraction',{})
    if extraction.get('interpreter') in ('llm_rejected','local_fallback') and not answer.get('result'):
        resolved['calendar_pending_effect'] = dict(question=effect,retry=True)
        if original is not None:
            resolved['calendar_pending_effect']['original'] = original
        prompt = '일정은 확정했어요. AI가 감축 조건을 확인하지 못해 요청을 보관했습니다.'
        resolved.update(view_request='대화',clarification=dict(prompt=prompt,choices=[RETRY],
                        reason='확정한 날짜를 보존한 채 감축 조건만 다시 확인합니다.'))
        resolved['messages'][-1]['content'] = prompt
        return resolved

    answer.pop('calendar_pending_effect',None)
    if extraction:
        if original is not None:
            # The date was masked with equal-length spaces. Restore the actual
            # quoted span before persisting the calculation's input trace.
            for proposal in extraction.get('proposals',()):
                if quote:=proposal.get('quote'):
                    index = effect.find(quote)
                    if index>=0:
                        proposal['quote'] = original[index:index+len(quote)]
            extraction['message'] = original
        extraction['calendar_effect_trigger'] = wording
    effect_reply = answer['messages'][-1]['content']
    opening = '' if retry else resolved['messages'][-1]['content']+'\n\n'
    answer['messages'] = [*resolved['messages'][:-1],dict(role='assistant',content=opening+effect_reply)]
    return answer
