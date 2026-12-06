"""Verify offered input choices and report which text inputs were applied."""

import re

from . import provider
from .conversation_state import calculation_source,retain_turn


PROVIDER_RETRY_ACTION = '같은 입력으로 AI 다시 확인'
_PROVIDER_RETRY_PROMPTS = {
    'connection':'AI에 연결하지 못했어요. 입력을 보관했으니 같은 입력으로 다시 확인할 수 있어요.',
    'timeout':'AI 응답 대기시간을 초과했어요. 입력을 보관했으니 같은 입력으로 다시 확인할 수 있어요.',
    'http_rate_limit':'AI 요청 한도에 도달했어요. 입력을 보관했으니 잠시 뒤 같은 입력으로 다시 확인할 수 있어요.',
    'http_unavailable':'AI 서버가 잠시 응답하지 못했어요. 입력을 보관했으니 같은 입력으로 다시 확인할 수 있어요.',
}
_SELECTION_RETRY_CODES = {'schema_mismatch','output_format','output_incomplete'}

_AFFIRM = re.compile(
    r'\s*(?:(?:네|예|응|좋아요|좋습니다)(?:[,.! ]+|$))?'
    r'(?:(?:그럼|그러면)[, ]*)?'
    r'(?:(?:그대로|그걸로|이대로|그렇게|그|위|같은|앞서\s*(?:말한|확인한)|말씀하신)\s*)?'
    r'(?:(?:가정|조건|범위|기준|대용값|자료)(?:을|를|으로|로|에서)?\s*(?:사용해|써서|적용해|적용해서)?\s*)?'
    r'(?:(?:계산|비교|검토|진행|적용)\s*(?:해\s*(?:줘요?|주세요|주십시오)|할게요|하죠)|해\s*(?:줘요?|주세요))?[.!]?\s*'
)
_PATHWAY_AFFIRM = re.compile(
    r'(?:(?:네|예|좋아요)\s*[,，.]?\s*)?'
    r'공개\s*(?:참고\s*(?:근거|값)|근거|자료|단가|기준)'
    r'(?:\s*(?:의\s*)?단가)?(?:\s*(?:와|과|및|·)\s*효과(?:\s*계수)?)?'
    r'\s*(?:을|를|으로|로)\s*(?:사용해|써서|적용해서)?\s*'
    r'(?:(?:바로\s*)?계산\s*해|계획(?:을)?\s*(?:만들어|세워))\s*(?:줘요?|주세요|주십시오)[.!]?'
)
_ORDINAL_WORDS = {word: i for i, word in enumerate(('첫', '두', '세', '네', '다섯', '여섯', '일곱', '여덟', '아홉', '열',
                                                   '열한', '열두', '열세', '열네', '열다섯', '열여섯', '열일곱', '열여덟', '열아홉', '스무'), 1)}
_ORDINAL = re.compile(
    r'\s*(?:(?:네|예|그럼|그러면)[, ]+)?'
    rf'(?:(?P<word>{"|".join(_ORDINAL_WORDS)})\s*번째|(?P<number>[1-9]\d?)\s*번(?:째)?(?:\s*선택지)?)'
    r'\s*(?:요|이요|입니다|(?:로|으로)(?:\s*(?:요|할게요|하고|하되|해\s*(?:줘요?|주세요)|진행해\s*주세요|볼게요))?)?[.!]?\s*'
)
_REFERENCE_ROLES = {'예산':'budget','금액':'budget','기간':'years','연수':'years','목표':'target','감축량':'target'}
_REFERENCE_ROLE = '|'.join(_REFERENCE_ROLES)
_TYPED_ORDINAL = re.compile(rf'(?<=번)\s+(?P<short>{_REFERENCE_ROLE})|(?<=번째)\s+(?P<long>{_REFERENCE_ROLE})')
_EDGE_CHOICE = re.compile(
    r'(?:맨\s*)?(?P<edge>앞(?:쪽|서의)?|뒤(?:쪽)?|마지막|나중)\s*(?:에\s*(?:말한|적은|쓴)\s*)?'
    rf'(?P<role>{_REFERENCE_ROLE}|값|수치|안|것|거)?\s*(?:(?:으?로)\s*)?'
    r'(?:요|이요|하고|하되|할게요|해\s*(?:줘요?|주세요)|적용해\s*(?:줘요?|주세요))?[.!?]?'
)
_ALL_CHOICES = re.compile(
    r'(?P<pair>둘\s*다|두\s*(?:안|금액|경우)\s*(?:다|모두))|(?P<all>모두|전부|각각)')


def limit_reference(text,size,field):
    """Return a one-based ordinal or 'all' only for an explicit reference."""
    if position:=choice_position(text):
        return position
    text=text.strip().rstrip('.!?。！？').strip()
    family='budget' if field in ('budget','budget_million') else 'years' if field=='years' else 'target'
    if named:=_TYPED_ORDINAL.search(text):
        if position:=choice_position(text[:named.start()]+text[named.end():]):
            return position if _REFERENCE_ROLES[named['short'] or named['long']]==family else 0
    if edge:=_EDGE_CHOICE.fullmatch(text):
        if _REFERENCE_ROLES.get(edge['role'],family)!=family:
            return 0
        return 1 if edge['edge'].startswith('앞') else size
    if all_cases:=_ALL_CHOICES.match(text):
        tail=text[all_cases.end():].strip()
        if re.fullmatch(r'(?:(?:나란히\s*)?(?:비교|계산|평가)\s*(?:해\s*(?:줘요?|주세요)|하고|하되|할래요)?)?|요',tail):
            return 'all' if not all_cases['pair'] or size==2 else 0
    return None
_UNKNOWN_REPLY = re.compile(
    r'(?:(?:아직|지금(?:은)?|당장은|정확히는|확실히는|잘)\s*)*'
    r'(?:확인\s*중(?:입니다|이에요|이예요)?'
    r'|모르겠(?:어요|습니다|네요)|몰라(?:요)?|아는\s*게\s*없어요'
    r'|확인(?:을)?\s*(?:못\s*했(?:어요|습니다)|안\s*했(?:어요|습니다)|되지\s*않았(?:어요|습니다))'
    r'|(?:자료|기록|측정값|수치|값)(?:이|가|는|은)?\s*(?:아직\s*|지금\s*)?(?:없(?:어요|습니다|네요)|모르겠(?:어요|습니다)))'
)
_NEW_REVIEW = re.compile(r'새\s*질문|처음부터|(?:다른|새(?:로운)?)\s*(?:정책|사업|시설)')
_SHOW_CURRENT = re.compile(r'(?:지금|현재|이미|아까|기존)[^.!?\n]{0,35}(?:결과|비용|계산|수치|값)'
                           r'[^.!?\n]{0,14}(?:먼저|까지만|만)\s*(?:보|볼|확인)')
_OPEN_RESULT = re.compile(
    r'(?:(?:그럼|그러면|일단|우선)[,\s]+)?(?:지금까지|현재|직전|마지막|아까|기존)\s*'
    r'(?:(?:확정(?:한)?|계산한|저장한)\s*)?(?:계산|분석)?\s*(?:결과|기록|수치)\s*'
    r'(?:만|을|를)?\s*(?:먼저\s*)?(?:볼래요|볼게요|보고\s*싶어요|보여\s*(?:줘요?|주세요)|'
    r'(?:열어|확인해)\s*(?:줘요?|주세요)|확인할게요)[.!?]?'
)


def read_saved_result(state, text):
    """Open a completed calculation without replacing a pending review."""
    if not state.get('input_disambiguation') or not _OPEN_RESULT.fullmatch(text):
        return None
    from .conversation_state import result_revision

    current = state.get('result')
    candidates = list(reversed(state.get('history',())))
    if current:
        candidates.insert(0,dict(revision=result_revision(state),result=current))
    for candidate in candidates:
        result = candidate['result']
        adapter = result.get('adapter_request',{})
        recorded = adapter.get('fields',{})
        scope = state['fields']
        if (result['kind']!=(current or {}).get('kind',state['route']) or not result['metrics']
                or adapter.get('pending') or result['document'].get('scope_pending')
                or any(scope[key]!=recorded[key] for key in ('region','region_name','mode','place')
                       if key in scope and key in recorded)):
            continue
        revision = candidate['revision']
        reply = retain_turn(state,text,f'직전 확정 계산 기록 #{revision}을 열었어요. 미확정 변경은 대화에 남겨 뒀어요.')
        reply['extraction']['saved_result_view'] = dict(revision=revision,seal=result['seal'])
        reply['view_request'] = '결과'
        return reply
    return retain_turn(state,text,'현재 검토에서 확정된 계산 기록을 아직 찾을 수 없어요. '
                       '앞서 확인한 입력과 대기 중인 변경은 대화에 남겨 뒀어요.')


def saved_result_projection(state):
    from .meeting_brief_question import find_record

    found = None
    if selection := turn_extraction(state).get('saved_result_view'):
        candidate = find_record(state,selection['revision'])
        if candidate and candidate[1]['seal']==selection['seal']:
            found = candidate
    elif prior := period_recheck_record(state):
        found = prior['revision'], prior['result']
    if found:
        revision,result=found
        return dict(state,result=result,result_revision=revision,clarification=None,extraction={},
                    calculation_input=calculation_source(state,result,revision=revision),
                    pending_recheck=None,input_questions=[],forecast_context={},
                    fields=result.get('adapter_request',{}).get('fields',{}))
    return None


def budget_period_recheck(state):
    """Identify a budget review with a usable amount and only the time window outstanding."""
    keys = set((state.get('pending_recheck') or {}).get('keys', ()))
    return (state.get('route') in ('portfolio','comparison') and not state.get('result')
            and state.get('fields',{}).get('budget_million') is not None
            and bool(keys) and keys <= {'period_months','calendar_end','years','start','start_month','days'})


def period_recheck_record(state):
    if not budget_period_recheck(state):
        return None
    from .conversation_state import REPORT_KINDS

    question = state.get('question','')
    region = state['fields'].get('region')
    for entry in reversed(state.get('history', ())):
        result = entry['result']
        adapter = result.get('adapter_request') or {}
        recorded = adapter.get('question')
        if (result['kind'] in REPORT_KINDS and result.get('metrics') and recorded
                and not adapter.get('pending') and not result['document'].get('scope_pending')
                and region and region == adapter.get('fields',{}).get('region')
                and (question==recorded or question.startswith(recorded+'\n'))):
            return entry
    return None


def unanswered_confirmation(state, text):
    """A reply without the requested input leaves the same issue open."""
    topic = re.sub(r'^(?:(?:아직|그건|그건요|그\s*(?:건|자료|값|수치)(?:은|는|이|가)?|그\s*부분(?:은|이)?)'
                   r'\s*[,，]?\s+)+','',text.strip().rstrip('.!?。！？'))
    if not _UNKNOWN_REPLY.fullmatch(topic):
        return None
    prompt = confirmation_prompt(state)
    if not prompt:
        return None
    body = '지금까지 확인한 값은 입력표에 남겨 뒀어요.'
    if prompt.get('choices'):
        body += ' 검토할 조건이 정해지면 이어갈 수 있어요.\n\n'+prompt['prompt']
    else:
        body += ' 필요한 자료를 확인한 뒤 이 대화에 값을 입력하면 이어서 검토할 수 있어요.'
    return retain_turn(state,text,body)


def retain_unbound_confirmation(previous, answer, text):
    """An unbound turn cannot erase a suspended calculation or select a new one."""
    prompt = previous.get('clarification')
    if (not (prompt and previous.get('route')) or _NEW_REVIEW.search(text)
            or any(answer.get(key) for key in ('route','fields','result','explanation'))):
        return answer
    if previous.get('result') and _SHOW_CURRENT.search(text):
        held = retain_turn(previous,text,'현재까지 계산한 결과를 열었어요. 이어서 검토하는 데 필요한 입력은 조건표에 표시됩니다.')
        held['view_request'] = '결과'
    else:
        held = retain_turn(previous,text,'이번 답변에서 입력표에 적용할 값을 확인하지 못했어요. '
                           '기존 조건은 유지했어요.\n\n'+prompt['prompt'])
    extraction = answer.get('extraction') or {}
    if code := extraction.get('failure_code'):
        held['extraction'].update(failure_code=code,interpreter=extraction['interpreter'])
        held['interpreter'] = extraction['interpreter']
    return held


def confirmation_prompt(state):
    state = state or {}
    if prompt := state.get('clarification'):
        return prompt
    doc = (state.get('result') or {}).get('document', {})
    choice = (state.get('forecast_context') or {}).get('replay_choice') or {}
    if not doc.get('policy_replay'):
        return {}
    if any(choice.get(key) for key in ('frontier_scope', 'clock_scope', 'notice_scope', 'forecast_operation_pair')):
        from clicomap.reporting.forecast_comparison_record import resolve

        pending = resolve(doc, state.get('forecast_context') or {})
        return dict(prompt=pending['prompt'], choices=pending.get('prompt_choices', [])) if pending and 'prompt' in pending else {}
    if choice.get('response_weight'):
        from clicomap.reporting.forecast_weight_record import resolve

        pending = resolve(doc, choice)
        return dict(prompt=pending['prompt'], choices=pending.get('prompt_choices', [])) if 'prompt' in pending else {}
    if choice.get('action_rule_review'):
        from .forecast_action_rule_question import resolve
    elif choice.get('forecast_vote'):
        from .forecast_vote_question import resolve
    else:
        return {}
    status, text, options = resolve(doc, choice)
    return dict(prompt=text, choices=list(options)) if status == 'prompt' else {}


def choice_position(text):
    ordinal = _ORDINAL.fullmatch(text.strip())
    if ordinal:
        return int(ordinal['number']) if ordinal['number'] else _ORDINAL_WORDS[ordinal['word']]
    return None


def confirmed_choice(previous, text, config):
    """Return the offered choice, False for an unresolved check, or None if inapplicable."""
    previous = previous or {}
    if not isinstance(config, provider.Connection) or not isinstance(text, str):
        return None
    text = text.strip()
    public_pathway = previous.get('route') == 'pathway' and _PATHWAY_AFFIRM.fullmatch(text)
    if not (_ORDINAL.fullmatch(text) or _AFFIRM.fullmatch(text) or public_pathway):
        return None
    prompt = confirmation_prompt(previous)
    choices = prompt.get('choices', ())
    if not choices:
        return None
    messages = previous.get('messages', ())
    if not messages or prompt['prompt'] not in messages[-1]['content']:
        return None
    if text in choices:
        return None
    if number := choice_position(text):
        if number > len(choices):
            return False
        options = [dict(number=i, label=item) for i, item in enumerate(choices, 1)]
        schema = dict(type='object', additionalProperties=False, required=['choice_number'],
                      properties={'choice_number': {'type': 'integer', 'enum': list(range(1, len(choices)+1))}})
        reply = provider.request_json('직전에 제시한 선택지에서 사용자가 순서로 고른 번호를 반환하세요. '
                                     '첫 번째는 1, 두 번째는 2입니다. 번호와 선택지 순서를 바꾸지 마세요.',
                                     dict(question=text, options=options), schema, config=config, timeout_seconds=15)
        return choices[number-1] if reply.get('choice_number') == number else False
    if not public_pathway and (not _AFFIRM.fullmatch(text) or not re.search(
            r'네|예|응|좋|계산|비교|검토|진행|적용|해\s*(?:줘|주세요)', text)):
        return None
    from .portfolio_parse import CONFIRM as UNITS
    from .sector_portfolio_question import CONFIRM as SECTOR, PUBLIC_CONFIRM
    from .shore_intake import CONFIRM as SHORE
    from .forecast_policy_budget_question import CONFIRM_LAST, CONFIRM_SHARED
    from .pathway_edits import PUBLIC as PATHWAY_PUBLIC
    from .pathway_horizon import CANCEL, KEEP_PUBLIC_TOTAL, REPEAT_MONTHS

    horizon_options = (KEEP_PUBLIC_TOTAL, REPEAT_MONTHS)
    offered_pathway = previous.get('route') == 'pathway' and list(choices) == [PATHWAY_PUBLIC]
    if public_pathway and not offered_pathway:
        return None
    eligible = [PATHWAY_PUBLIC] if offered_pathway else [
        choice for choice in choices
        if choice in (UNITS, SECTOR, PUBLIC_CONFIRM, SHORE, CONFIRM_LAST, CONFIRM_SHARED, *horizon_options)]
    if len(eligible) != 1:
        return None
    optional = CANCEL if eligible[0] in horizon_options else '현장 물량을 입력할게요'
    if set(choices)-{eligible[0], optional}:
        return None
    choice = eligible[0]
    schema = dict(type='object', additionalProperties=False, required=['accepted'],
                  properties={'accepted': {'type': 'boolean'}})
    payload = dict(question=text, offered_option=choice, confirmation_prompt=prompt['prompt'][-2600:])
    selected = provider.request_json('직전에 제시한 계산을 그대로 진행하겠다는 뜻인지 판정하세요. '
                                     '“네”, “좋아요, 앞선 조건으로 계산해 주세요”, “그 조건으로 진행해 주세요”는 동의입니다. '
                                     '동의하면 accepted=true, 다른 조건을 요구하거나 동의하지 않으면 accepted=false입니다.',
                                     payload, schema, config=config, timeout_seconds=15)
    return choice if selected.get('accepted') is True else False


def turn_extraction(state):
    extraction = state.get('extraction') or {}
    question = next((turn['content'] for turn in reversed(state.get('messages', ())) if turn['role'] == 'user'), None)
    delivered = extraction.get('retry_action',extraction.get('calendar_effect_trigger',extraction.get('message',question)))
    return extraction if delivered==question else {}


def is_provider_retry_action(text):
    return isinstance(text,str) and text.strip().rstrip('.!?。！？')==PROVIDER_RETRY_ACTION


def extraction_question(extraction):
    """Recover the source sentence from saved retry records."""
    message = extraction.get('message','')
    if is_provider_retry_action(message) and isinstance(extraction.get('retried_question'),str):
        return extraction['retried_question'] or message
    return message


def provider_retry(state, text=PROVIDER_RETRY_ACTION):
    if not is_provider_retry_action(text):
        return None
    retry = (state.get('extraction') or {}).get('provider_retry')
    if retry:
        if 'available_revision' not in retry:
            return turn_extraction(state).get('provider_retry')
        if retry['available_revision']==state['revision']:
            return retry
    return None


def retry_context(state, retry):
    """Resume the inputs and last prompt that preceded the rejected turn."""
    messages = retry.get('previous_messages')
    if messages is None:
        # Older saved retries predate the transcript snapshot.
        withdrawn = 2*(state['revision']-retry['start_revision'])
        messages = state['messages'][:max(0,len(state['messages'])-withdrawn)]
    return {**state,'messages':[turn.copy() for turn in messages],
            'extraction':retry['previous_extraction']}


def carry_provider_retry(previous, answer):
    """Retain the current retry only across turns that leave the policy untouched."""
    if retry := provider_retry(previous):
        saved = {**retry,'available_revision':answer['revision']}
        if 'previous_messages' not in saved:
            saved['previous_messages'] = retry_context(previous,retry)['messages']
        answer.setdefault('extraction',{})['provider_retry'] = saved
    return answer


def reply_to_provider_retry(state, text, retry, body):
    held = retain_turn(state,text.strip(),body)
    held['interpreter'] = 'llm_rejected'
    saved = {**retry,'available_revision':held['revision']}
    held['extraction'].update(interpreter='llm_rejected',failure_code=retry['failure_code'],provider_retry=saved)
    return held


def rejected_provider_input(previous, answer, text, *, retry=None, today=None):
    """Hold a rejected turn with no committed change for user-triggered retry."""
    extraction = turn_extraction(answer)
    code = extraction.get('failure_code')
    body = _PROVIDER_RETRY_PROMPTS.get(code)
    if extraction.get('retryable_source_selection') and code in _SELECTION_RETRY_CODES:
        body = 'AI가 선택한 항목을 검증하지 못했어요. 확인한 조건과 답변을 보관했으니 같은 입력으로 다시 확인할 수 있어요.'
    if (extraction.get('interpreter')!='llm_rejected' or not body
            or extraction.get('applied_fields')
            or (answer.get('input_disambiguation') or {}).get('refinement')=='retry'
            or answer.get('result') not in (None,previous.get('result'))):
        return None
    # Many policy-specific handlers preserve the calculation without an explicit read_only flag.
    # Keep their confirmed conditions and replay only the uncommitted user turn.
    before, held = previous.get('fields'),answer.get('fields')
    if not extraction.get('read_only') and before and held and before!=held:
        return None
    if retry is None:
        old_extraction = {key:value for key,value in (previous.get('extraction') or {}).items()
                          if key not in ('provider_retry','prior_steps')}
        retry = dict(question=text.strip(),question_today=today,start_revision=previous['revision'],previous_extraction=old_extraction,
                     previous_messages=[turn.copy() for turn in previous['messages'][-40:]])
    saved = reply_to_provider_retry(previous,text,{**retry,'failure_code':code},body)
    choice = (saved.get('forecast_context') or {}).get('replay_choice') or {}
    proposed = (answer.get('forecast_context') or {}).get('replay_choice') or {}
    if choice.get('response_weight') and proposed.get('input_pending'):
        from .forecast_weight_command import clean

        if clean(choice) == clean(proposed):
            choice['input_pending'] = proposed['input_pending']
    return saved


def applied_ai_inputs(state):
    extraction = turn_extraction(state)
    if extraction.get('confirmed_choice'):
        return 1
    if extraction.get('interpreter') != 'compatible_llm':
        return 0
    updates, actual = extraction.get('ai_updates') or {}, extraction.get('applied_fields') or {}
    if isinstance(updates, list):
        return sum(row['quote'] in actual.get(row['kind'], ()) for row in updates)
    controls = extraction.get('window_edit',{}).get('controls',{})
    return sum((key in actual and actual[key]==value) or (key in controls and controls[key]==value)
               for key,value in updates.items())
