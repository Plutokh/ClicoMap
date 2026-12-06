"""Collect explicit inputs for a hypothetical response against archived PM forecasts."""
from copy import deepcopy
import re

from clicomap.planning import forecast_decision as decision, forecast_input_clock as clock
from clicomap.planning import forecast_review_focus as focus
from clicomap.planning.regional_forecast_focus import METHODS
from .forecast_replay_actions import ACTION_PATTERN, DAILY_LABEL, action_prompt, cost_source, read_cost, request_actions, update_actions
from .forecast_review_intake import period
from .forecast_replay_releases import release_prompt, update_releases
from .forecast_replay_calendar import calendar_prompt, extract_calendar, update_calendar
from .forecast_replay_pause import GUIDE as PAUSE_GUIDE
from .forecast_response_funding import funding_prompt, request_funding, update_funding
from .policy_dates import withdraw_window_edit
from .regional_forecast_intake import resolve_region
from .extraction_grounding import MONEY_NUM
from . import forecast_replay_window as replay_window, provider


REPLAY = r'(?:보관(?:된)?|과거|당시|후향)\s*(?:(?:하루\s*(?:앞|전)|1\s*일\s*(?:앞|전)|PM\s*2[.]5|농도)\s*)*(?:예측|예보|경보)'
RESPONSE = r'시행|집행|대응|가동\s*조정|운행\s*(?:제한|규제)|통행\s*규제|살수|증편'
RULES = {
    'point': r'점\s*예측|예측\s*(?:중심값|평균값)',
    'upper': r'(?:예측(?:\s*범위)?|구간|범위)\s*의?\s*상한|상한\s*(?:기준|과|이랑|으로|과의)',
    'lower': r'(?:예측(?:\s*범위)?|구간|범위)\s*의?\s*하한|하한\s*(?:기준|과|이랑|으로|과의)',
}
SIMPLIFY = '단일 조치를 하루 단위로만 비교'
SIMPLIFY_MULTI = '선택한 조치들을 하루 단위로 비교'
FORECAST_TRIGGER = '예측값으로 대응하고 관측값으로 채점'
COST_SCOPE = '효과 제약을 빼고 일정과 비용만 비교'
MODEL_TEXT = {
    'timestral_pm': r'Timestral(?:\s*PM)?', 'boosted_pm': r'비선형(?:\s*분위수)?\s*회귀',
    'ridge_pm': r'(?<!비)선형\s*회귀|Ridge', 'persistence': r'최신\s*관측\s*유지|지속\s*모형',
    'selected_weather': r'기존\s*기상(?:\s*선택)?|기상\s*선택\s*(?:모델|모형)',
}
PROMPTS = {
    'region': '대응 일정을 볼 시도와 시군구를 알려주세요. 비교 자료가 연결된 여섯 지역 중 한 곳을 선택할 수 있습니다.',
    'window': '비교할 과거 기간을 알려주세요. 예를 들어 2026년 1월부터 4월까지로 지정할 수 있습니다.',
    'threshold': '어떤 농도에서 대응할까요? 예를 들어 PM2.5 35µg/m³ 초과와 같이 기준값과 방향을 알려주세요.',
    'rules': '예상값과 예측 범위의 상한·하한 중 어떤 값을 경보 기준으로 쓸까요?',
    'clock': '당일 판단에 전날 관측까지 사용할지, 하루 지연을 가정해 이틀 전 관측까지 사용할지 알려주세요.',
    'budget_krw': '비교 기간 전체의 대응 예산 상한을 알려주세요. 예를 들어 예산 5억원으로 적어주세요.',
}
CHOICES = {
    'rules': ['점예측 기준', '예측 상한 기준', '점예측과 예측 상한 비교'],
    'clock': ['전날 관측까지 사용할게', '하루 지연으로 볼게'],
    'constraint': [SIMPLIFY],
    'trigger_source': [FORECAST_TRIGGER],
    'effect_constraint': [COST_SCOPE],
}
BUDGET_LABEL = r'(?:총\s*)?예산(?:\s*(?:상한|한도))?|총\s*지출\s*한도'
DAILY_BUDGET_LABEL = (r'예산(?:\s*(?:상한|한도))?\s*[은는]?\s*(?:발령일|대응일|시행일)\s*마다|'
                      r'(?:발령일|대응일|시행일)\s*(?:당|마다|별)\s*예산(?:\s*(?:상한|한도))?|'
                      r'(?:일별|일일|하루)\s*(?:대응\s*)?예산(?:\s*(?:상한|한도))?')
DAILY_BUDGET = re.compile(rf'(?:{DAILY_BUDGET_LABEL})')
DAILY_BUDGET_MAXIMUM = re.compile(rf'((?:{DAILY_BUDGET_LABEL})\s*(?:은|는|을|를|:)?\s*)최대\s*(?={MONEY_NUM})')
DAILY_BUDGET_FOLLOWUP = re.compile(
    rf'(?:그럼\s*)?(?:발령될\s*때마다|경보가\s*나는\s*날마다|대응하는\s*날엔|대응하는\s*날에는|조치하는\s*날마다)\s*'
    rf'(?:아무리\s*많이\s*써도\s*|많아도\s*|최대\s*)?(?P<amount>{MONEY_NUM}\s*(?:원|억))\s*'
    r'(?:까지(?:만)?\s*(?:쓰고\s*싶어요|쓰게\s*해\s*줘요?|쓰면\s*돼요|써\s*줘요?|잡아\s*줘요?)|이하로\s*(?:제한해\s*줘요?|잡아\s*줘요?))[.!]?',
)
IGNORE_DAILY_BUDGET = '일별 예산 한도를 제외하고 비교'
COMPARE_REPLAY = '같은 운영안에서 예보 방법 비교'
COMPARE_ALL = '연결된 예보 방법 모두 비교'
STOP_COMPARE = '예보 비교 닫기'
COMPARISON_QUERY = (r'예보(?:\s*방법)?\s*별.{0,16}(?:운영|집행|대응)|'
    r'예보\s*(?:방법|모델)\s*(?:을|를|도)?\s*비교|'
    r'(?:같은|현재|이)\s*(?:운영안|시행안|대응\s*조건).{0,24}(?:예보|모델|예측\s*방법).{0,24}(?:비교|차이)|'
    r'(?:어떤|어느)\s*(?:예보|모델).{0,26}(?:빠르|빠른|정확|오차|대응|유리)|'
    r'예측\s*(?:정확도|오차|범위).{0,24}(?:추론|계산)\s*(?:시간|비용).{0,12}(?:도|함께|같이|비교)')
COMPARISON_OFF = r'예보\s*비교(?:는|를|\s*탭)?\s*(?:빼|끄|닫)'


def _wants_comparison(text):
    if re.search(r'비교(?:는|를)?\s*(?:하지|말고|제외|아니)',text):
        return False
    return (text==COMPARE_ALL or bool(re.search(COMPARISON_QUERY,text)) or
            ('비교' in text and sum(bool(re.search(pattern,text,re.I)) for pattern in MODEL_TEXT.values())>=2))


def _comparison_view(text):
    runtime=bool(re.search(r'(?:추론|계산)\s*(?:시간|비용)|빠르|빠른|속도',text))
    accuracy=bool(re.search(r'정확|오차|예측\s*범위|구간점수|포함률',text))
    operations=bool(re.search(r'대응일|집행비|집행액|운영비|비용\s*대비|고농도일\s*대응',text))
    if operations or runtime==accuracy:return 'decision'
    return 'runtime' if runtime else 'accuracy'


def recognizes(text):
    archived_response = re.search(REPLAY,text,re.I) and re.search(RESPONSE,text) and re.search(
        r'예산|비용|경보|때만|날만|때마다|넘으면|초과|이상',text)
    policy_context = re.search(r'조치|대응|차량|운행|가동|청소|미세먼지|고농도|대기질|PM\s*2\.5', text, re.I)
    reservation = policy_context and re.search(r'예보|예측', text) and re.search(r'예약|사전\s*확정', text) and re.search(r'취소|예약금|비용|지출', text)
    rule_window = re.search(r'하루\s*기준|1\s*일\s*기준', text) and re.search(
        r'연속\s*(?:이틀|2\s*일)\s*기준', text) and re.search(r'실행일|시행일|대응일|규칙|비용', text)
    rest_days = re.search(r'고농도|PM\s*2\.5', text, re.I) and re.search(r'연속.{0,24}(?:할\s*수\s*없|금지)|쉬어야', text) and re.search(r'조치|대응', text)
    return bool(archived_response or reservation or policy_context and rule_window or rest_days)


def followup(text):
    if re.search(r'새\s*질문|처음부터|다른\s*정책|(?:내일|오늘|모레).{0,20}(?:농도|예측|미세먼지)',text):
        return False
    from .forecast_clock_replay_question import requests_comparison as requests_clock
    return requests_clock(text) or _wants_comparison(text) or not re.search(r'예측\s*(?:정확도|오차|모델 비교)',text)


def independent_policy_request(text):
    """A new policy's own quantities and outcome end replay intake."""
    from .capacity_intake import extract as capacity_inputs
    from .extraction_grounding import ALIASES
    from .forecast_replay_actions import ACTION_PATTERN
    from .policy_navigation import TOPICS
    from .traffic_intake import short_period

    if re.search(rf'{REPLAY}|예보|경보|발령|보관\s*전망|고농도일\s*(?:대응|조치)|'
                 r'예측\s*(?:상한|하한|으로\s*대응)|(?:같은|그|아까|앞선|이)\s*(?:분석|시나리오|대응\s*일정)',text):
        return False
    _,quantity = capacity_inputs(text)
    if quantity['count_purpose'] or quantity['joint_request']:
        return True
    outcome = re.search(r'배출|감축|저감|편익|지원\s*(?:물량|가구|대수)|교체\s*(?:비용|대상)',text)
    asks = re.search(r'얼마|몇\s*(?:대|번|일|가구|곳)|비교|계산|분석|평가|검토|추정|예측|가능|알려|보여',text)
    if not (outcome and asks):
        return False
    if ACTION_PATTERN.search(text):
        days,_ = short_period(text)
        return days is not None or bool(re.search(r'\d+\s*(?:개월|년간)',text))
    species = '|'.join(f'(?:{alias})' for alias in ALIASES.values())
    scope = re.sub(rf'(?<![A-Za-z])(?:{species})(?![A-Za-z\d])',' ',text,flags=re.I)
    return any(re.search(pattern,scope,re.I) for _,pattern,_,_ in TOPICS)


def _clock(text,previous):
    # Keep a separate emissions negation out of the input-clock clause.
    clauses=re.split(r'[,;\n]|(?<=[.!?])\s+|\s+(?:그리고|또한|및)\s+|(?<=하고)\s+|(?<=하되)\s+|(?<=이고)\s+',text)
    settings={}
    for clause in clauses:
        setting,stated,issue=clock.interpret(clause.strip(),previous)
        if issue:return None,issue
        if stated:settings[setting['horizon']]=setting
    if len(settings)>1:
        return None,'전날과 이틀 전이 함께 적혀 있습니다. 사용할 마지막 관측 시점 하나를 알려주세요.'
    return next(iter(settings.values()),None),None


def _daily_followup(state, text, quote, config):
    value, issue = read_cost('일별 예산 '+quote, DAILY_BUDGET_LABEL)
    if value is None or not isinstance(config, provider.Connection):
        return value, issue
    key = 'per_alert_budget_krw'
    schema = dict(type='object', additionalProperties=False, required=['field', 'quote'], properties={
        'field': {'type': 'string', 'enum': [key, 'unknown']}, 'quote': {'type': 'string'},
    })
    try:
        answer = provider.request_json(
            '보관 예보로 날짜별 정책을 검토하던 사용자의 후속 변경입니다. 발령이나 대응이 있는 하루에 쓰는 최대 조치비이면 '
            '필드는 per_alert_budget_krw이고 quote에는 금액과 단위를 원문 그대로 인용하세요. '
            '총예산이나 조치별 일당을 변경하는 것이면 unknown으로 답하세요.',
            {'question': text, 'scope': '기존 지역과 기간의 예보 대응 일정'}, schema, config=config, timeout_seconds=15)
        if answer.get('field') != key or answer.get('quote') != quote:
            raise ValueError('unverified daily cap')
    except (ValueError, OSError, TypeError, KeyError) as error:
        code = error.code if isinstance(error, provider.ProviderError) else 'grounding_mismatch'
        state['extraction'] = dict(message=text, interpreter='local_fallback', failure_code=code)
        return None, 'AI가 해석한 일별 상한을 원문과 대조하지 못했습니다. 일별 예산 한도를 한 금액으로 다시 알려주세요.'
    else:
        applied = {key: value}
        state['interpreter'] = 'compatible_llm'
        state['extraction'] = dict(message=text, interpreter='compatible_llm', ai_updates=applied, applied_fields=applied,
            proposals=[dict(key=key, value=value, quote=quote, status='accepted', reason='당일 지출의 원문 금액과 단위를 대조')])
    return value, issue


def respond(state,text,resources,say,*,opening_budget=None,opening_vote=None,opening_action=None,
            operating_text=None,budget_choices=(),previous_review=None,config=None,previous=None):
    from clicomap.data_access.regional_forecast import REGIONS
    context=state['forecast_context']
    had_policy = context.get('topic') == 'policy_replay' and 'replay_fields' in context
    if context.get('topic')!='policy_replay':
        for key in ('replay_fields','replay_issues','requested_effects','replay_budget_draft','replay_budget_choices','replay_vote_draft','replay_vote_question','replay_action_rule_draft','pending_pause_review'):context.pop(key,None)
    if opening_budget is not None:
        context['replay_budget_draft'] = opening_budget
    if opening_vote is not None:
        context['replay_vote_draft'] = opening_vote
        if 'vote_episode_goal' in opening_vote and operating_text:
            context['replay_vote_question'] = text
        elif 'vote_episode_goal' not in opening_vote:
            context.pop('replay_vote_question', None)
    if opening_action is not None:
        if isinstance(config, provider.Connection) and 'advance' in opening_action:
            from .forecast_advance_input import booking_sources
            from .source_selection import select

            old_advance = context.get('replay_action_rule_draft', {}).get('advance', {'terms': {}})
            source = booking_sources(text, opening_action['advance'], old_advance)
            if source:
                try:
                    confirmed = select(text, source, '예약일·취소일은 각 시행일 기준으로 확인합니다. '
                                       '예약금은 시행비나 환급액과 구분합니다.', config)
                except provider.ProviderError as error:
                    state['extraction'] = dict(message=text, interpreter='local_fallback', failure_code=error.code)
                    return say(state, '예약 조건의 원문 확인이 중단됐습니다. 같은 조건으로 다시 확인할 수 있습니다.')
                applied = {item['key']: item['value'] for item in confirmed}
                state['interpreter'] = 'compatible_llm'
                state['extraction'] = dict(message=text, interpreter='compatible_llm', ai_updates=applied,
                                           applied_fields=applied)
        context['replay_action_rule_draft'] = opening_action
    action_draft = context.get('replay_action_rule_draft')
    context['topic']='policy_replay'
    context.pop('navigate',None)
    context.pop('replay_diagnostics',None)
    previous_view=context.pop('replay_comparison',{})
    previous_choice=context.pop('replay_choice',None)
    while (previous_choice or {}).get('forecast_operation_pair') or (previous_choice or {}).get('frontier_scope'):
        return_view = previous_choice['return_view']
        previous_view = return_view['comparison'] or previous_view
        previous_choice = return_view['choice']
    context.pop('replay_clock',None)
    from .forecast_clock_replay_question import MISSING, requests_comparison as requests_clock
    compare_clock=requests_clock(text)
    from .forecast_policy_choice_question import CONFIRM_METHODS, summarize as summarize_choice
    expand_methods=text==CONFIRM_METHODS and previous_choice is not None
    from .forecast_replay_rule_question import CONFIRM_RULES, summarize as summarize_rules
    choice = previous_choice or {}
    pair = choice.get('rules') or choice.get('budget_rules') or []
    expand_rules = text == CONFIRM_RULES and len(pair) == 2
    from .forecast_replay_date_question import reply, requests_combined
    joint_comparison=requests_combined(text,previous_view)
    original_question=text
    if joint_comparison or expand_rules:
        text=''
    elif opening_budget is not None or opening_vote is not None or opening_action is not None or budget_choices:
        text = operating_text or ''
    elif expand_methods:
        text=COMPARE_ALL
    fields=deepcopy(context.get('replay_fields', previous_review or {}))
    issues=deepcopy(context.get('replay_issues',{}))
    stored_window = context.get('replay_window_draft') if had_policy else None
    stored_result = (previous or {}).get('result') or {}
    withdrawal = withdraw_window_edit(text) if stored_window and stored_result.get('document',{}).get('policy_replay') else None
    if withdrawal:
        scope,offset,one_change = withdrawal
        text = text[offset:]
        confirmed = replay_window.confirmed_inputs(stored_result)
        if one_change or not text:
            fields,issues = confirmed,{}
        else:
            fields['window'] = confirmed['window']
            issues.pop('window',None)
            if scope=='일정':
                fields.pop('availability',None)
                if 'availability' in confirmed:
                    fields['availability'] = confirmed['availability']
                issues.pop('availability',None)
                issues.pop('calendar_exception',None)
        if not text:
            from .conversation_state import result_revision

            context.update(replay_fields=fields,replay_issues=issues)
            context.pop('replay_window_draft',None)
            state.update(result=stored_result,result_revision=result_revision(previous),view_request='대화',clarification=None)
            state['messages'].append(dict(role='assistant',content='보류 중인 기간 변경을 취소했어요. 이전 분석 조건을 유지했습니다.'))
            state['messages'] = state['messages'][-40:]
            return state
    if budget_choices:
        context['replay_budget_choices'] = list(budget_choices)
        issues['budget_goal'] = '최소 예산을 구할 목표가 두 가지 이상입니다. 어떤 목표로 계산할까요?'
    elif opening_budget is not None:
        context.pop('replay_budget_choices', None)
        issues.pop('budget_goal', None)
    changed=False

    def update(key,value=None,error=None):
        nonlocal changed
        if error:
            issues[key]=str(error)
        elif value is not None:
            fields[key]=value;issues.pop(key,None);changed=True

    if opening_budget is not None:
        update('rules', [rule for rule in RULES if rule in opening_budget['budget_rules']])
    if (action_draft and 'rules' not in fields
            and (not {'action_models', 'action_clocks'} & action_draft.keys() or action_draft['rules'] or action_draft['blocked'])):
        # The common point comparison is a reference for the signed replay.
        # The actual action choices are applied only after their own checks.
        update('rules', ['point'])
    if joint_comparison:
        update('schedule_comparison','combined')
    if compare_clock:
        update('clock_comparison','paired')
    if expand_rules:
        known = set(fields.get('rules', ())) | set(pair)
        update('rules', [rule for rule in RULES if rule in known])
    region,region_issue=resolve_region(text,resources.get('regions',[]))
    if region and region not in REGIONS:
        name = next((row['name'] for row in resources.get('regions', []) if row['code'] == region), region)
        region_issue=f'{name}의 날짜별 대응을 재현할 보관 자료가 아직 필요합니다. 연결된 지역은 {", ".join(REGIONS.values())}입니다.'
    update('region',region,region_issue)
    release_text,release_changed=update_releases(text,fields,issues)
    changed=changed or release_changed
    calendar_text,calendar_edits,calendar_issue=extract_calendar(release_text)
    window_draft=context.get('replay_window_draft',{}) if had_policy and not withdrawal and not (
        region and region!=context['replay_fields'].get('region')) else {}
    window,date_issue,window_request = replay_window.read_window(calendar_text,fields.get('window'),window_draft)
    if window_request is None and calendar_issue != PAUSE_GUIDE:
        window,date_issue=period(calendar_text,fields.get('window'))
    if withdrawal:
        if window or date_issue or window_request is not None:
            state.update(result=stored_result,result_revision=previous.get('result_revision',previous['revision']),view_request='대화')
            return say(state,'기존 기간을 유지할지 새 기간을 적용할지 하나로 알려주세요.')
        retained = {} if one_change else {key:row for key,row in stored_window.get('rows',{}).items()
                    if key not in ('replay_start','replay_end') and not (scope=='일정' and key.startswith('weekdays_'))}
        window_request = dict(bounds=[],rows=retained,year_quote='')
        changed = bool(retained)
    if window_request is not None and previous and (previous.get('result') or {}).get('document',{}).get('policy_replay'):
        from .conversation_state import result_revision

        say_unconfirmed = say

        def say(state,prompt,choices=(),**kwargs):
            state.update(result=previous['result'],result_revision=result_revision(previous),view_request='대화')
            return say_unconfirmed(state,prompt,choices,**kwargs)
    if not window and not date_issue and re.search(r'올해|금년|작년|지난해|재작년|내년|내후년|지난\s*(?:주|달)|다음\s*(?:주|달)',text):
        date_issue='대응을 다시 계산할 과거 기간의 연도와 월을 알려주세요.'
    update('window',list(window) if window else None,date_issue)
    unsupported=re.search(r'격일|격주|공휴일|연속|이틀\s*동안|며칠씩|매월.{0,10}일씩|시간대|연차별|분기별|매칭|유지관리|고정비|자동\s*최적|발령\s*기록|동시에만|모두.{0,10}가능한 날만|묶어서만',calendar_text)
    if unsupported:
        issues['constraint']='현재 비교는 날짜별로 조치를 검토하고 예산을 날짜 순서대로 씁니다. 추가 일정이나 재원 조건을 유지하려면 별도 실행 모형이 필요합니다.'
        if unsupported[0] == '연속' and re.search(r'일|이틀', calendar_text):
            issues['constraint'] = ('연속 고농도 기준이나 의무 휴식은 앞선 날짜의 판단과 시행 여부가 다음 날에 영향을 주는 조건입니다. '
                                    '이 조건을 적용한 시행일을 계산하려면 연속 횟수와 휴식 뒤 다시 시작할 조건을 확인해야 합니다.')
    if text in (SIMPLIFY,SIMPLIFY_MULTI):
        issues.pop('constraint',None);changed=True
    if re.search(r'(?:당일|실제|실측)\s*(?:관측\s*)?(?:농도|관측).{0,28}(?:넘|초과|이상|미만|이하).{0,8}(?:날만|때만|시행|대응)',text):
        issues['trigger_source']='당일 실제값을 미리 알았다고 가정하면 예측 비교가 달라집니다. 예측으로 대응을 결정하고 관측은 채점에만 사용할까요?'
    if text==FORECAST_TRIGGER:
        issues.pop('trigger_source',None);changed=True
    if re.search(r'(?:NOx|SOx|VOC|NH3|오존|배출|건강).{0,22}(?:증가하지|늘지|비증가|최소\s*\d|이상\s*감축)',text,re.I):
        issues['effect_constraint']='이 일정은 예측 농도와 비용만 비교합니다. 배출·건강 제약 충족을 판정하려면 조치별 효과 자료가 필요합니다.'
    if text==COST_SCOPE:
        issues.pop('effect_constraint',None);changed=True
    prior_scope=fields.get('funding_draft',{}).get('scope')
    budget_text,funding_changed=update_funding(calendar_text,fields,issues)
    daily_limit_prompt = ''
    cap_followup = DAILY_BUDGET_FOLLOWUP.fullmatch(text) if had_policy else None
    if cap_followup or DAILY_BUDGET.search(budget_text):
        if cap_followup:
            limit, lim_issue = _daily_followup(state, text, cap_followup['amount'], config)
            budget_text = ''
        else:
            known_limit = DAILY_BUDGET_MAXIMUM.sub(r'\1', budget_text)
            limit, lim_issue = read_cost(known_limit, DAILY_BUDGET_LABEL)
            budget_text = DAILY_BUDGET.sub(lambda match: ' ' * len(match[0]), budget_text)
        if limit is not None:
            update('per_alert_budget_krw', limit)
            daily_limit_prompt = f'발령일마다 쓸 수 있는 예산은 {limit:,}원으로 기록했습니다. '
        else:
            update('per_alert_budget_krw', error=lim_issue or '발령일 한 번에 쓸 수 있는 예산 상한을 한 금액으로 알려주세요.')
    if text == IGNORE_DAILY_BUDGET:
        fields.pop('per_alert_budget_krw', None)
        issues.pop('per_alert_budget_krw', None)
        changed = True
    common_threshold,actions_changed=update_actions(budget_text,fields,issues)
    advance = action_draft.get('advance') if action_draft else None
    if advance and advance.get('unassigned_booking'):
        selected = {match.lastgroup for match in ACTION_PATTERN.finditer(budget_text)}
        if len(selected) == 1 and selected <= set(fields['action_ids']) and 'action' not in issues:
            from .forecast_advance_input import assign_booking

            action_draft['advance'] = assign_booking(advance, next(iter(selected)))
            advance = action_draft['advance']
    calendar_changed=update_calendar(fields,issues,calendar_edits,calendar_issue) if not unsupported else False
    changed_pauses = calendar_changed and any(field in ('pause', 'resume') for _, field, _ in calendar_edits)
    if changed_pauses and had_policy:
        context['pending_pause_review'] = True
    changed=changed or actions_changed or funding_changed or calendar_changed
    try:
        condition,stated=focus.interpret(common_threshold,allow_clock=True,parse_reference=False)
        if condition['subset'] in ('P80','onset'):
            update('threshold',error='하루 농도가 고정 기준을 넘는 경우를 비교합니다. 절대 농도와 방향을 알려주세요.')
        elif 'threshold' in stated:
            update('threshold',dict(threshold=condition['threshold'],operator=condition['operator']))
    except focus.FocusIssue as exc:
        if set(exc.keys)&{'threshold','operator'}:update('threshold',error=exc)
    named=[key for key,pattern in RULES.items() if re.search(pattern,text)]
    if not named and re.fullmatch(r'\s*(?:상한|하한)(?:으로|이요|입니다)?[.!]?\s*',text):
        named=['upper' if '상한' in text else 'lower']
    probability=re.search(r'확률',text) and not re.search(r'확률\s*(?:대신|말고|아닌)',text)
    if probability:
        update('rules',error='이 원장은 고농도 초과확률을 제공하지 않습니다. 예상값·상한·하한 중 사용할 기준을 알려주세요.')
    elif named:
        if (len(named)>1 and not re.search(r'비교|각각|둘\s*다',text)) or re.search(r'(?:상한|하한|점\s*예측).{0,8}(?:말고|아니라|제외|빼고)',text):
            update('rules',error='서로 다른 경보 조건이 있습니다. 비교할 기준을 긍정문으로 확인해 주세요.')
        else:update('rules',named)
    comparison_requested=_wants_comparison(text)
    comparison_closed=bool(re.search(COMPARISON_OFF,text))
    if comparison_closed:
        fields.pop('model_comparison',None);changed=True
    elif comparison_requested:
        view=fields.get('model_comparison','decision') if text==COMPARE_ALL else _comparison_view(text)
        update('model_comparison',view)
    models=[key for key in METHODS if re.search(MODEL_TEXT[key],text,re.I)]
    if re.search(r'Chronos|TimesFM|ARIMA|LSTM|Prophet|Timestral.{0,10}가스',text,re.I):
        update('models',error='요청한 예측 방법의 대응 일정 원장이 없습니다. 연결된 방법으로 비교할지 알려주세요.')
    elif re.search(r'(?:모든|전체|연결된)\s*(?:(?:예측|예보)\s*)?(?:모델|모형|방법)',text):
        fields.pop('models',None);issues.pop('models',None);changed=True
    elif models:
        if re.search(r'(?:Timestral|회귀|기상|관측\s*유지).{0,8}(?:말고|제외|빼고)',text,re.I):
            update('models',error='비교에 포함할 예측 방법을 긍정문으로 확인해 주세요.')
        else:
            update('models',models)
            if len(models)==1 and not comparison_requested and re.search(r'만\s*(?:볼|보여|봐|비교|써|사용|선택)|만[.!?]?$',text):
                fields.pop('model_comparison',None)
    setting,clock_issue=(None,None) if compare_clock else _clock(release_text,fields.get('clock'))
    if (not setting and not clock_issue and action_draft and 'clock' not in fields
            and (action_draft.get('action_clocks') or 'advance' in action_draft)):
        from clicomap.planning.forecast_input_clock import DEFAULT as CLOCK_DEFAULT
        setting = dict(CLOCK_DEFAULT, horizon=1)
    update('clock',setting,clock_issue)
    budget,budget_issue=read_cost(budget_text,BUDGET_LABEL)
    update('budget_krw',budget,budget_issue)
    draft=fields.get('funding_draft',{})
    if draft.get('scope')=='final_total' and budget is not None and not budget_issue and (
            prior_scope=='final_total' or re.search(r'최종\s*총\s*예산',budget_text)):
        draft['scope']='within'
    asks_effects=re.search(r'건강\s*편익|농도\s*감축\s*효과|감축량|조기\s*사망',text)
    if asks_effects:
        context['requested_effects']=True
    if (action_draft is None and choice.get('action_rule_review') and (changed or issues)
            and not (opening_budget or opening_vote or compare_clock or joint_comparison or expand_rules or expand_methods)):
        from .forecast_action_rule_opening import resume as resume_action
        action_draft = resume_action(choice, fields, original_question, model_changed=bool(models and 'models' not in issues))
        if action_draft:
            context['replay_action_rule_draft'] = action_draft
    if ('vote_episode_goal' in choice and (changed or issues) and not (
            opening_budget or opening_vote or opening_action or budget_choices or compare_clock
            or joint_comparison or expand_rules or expand_methods)):
        context['replay_vote_draft'] = choice
    pending_vote = context.get('replay_vote_draft')
    old_fields = context.get('replay_fields', {})
    if pending_vote and 'vote_episode_goal' in pending_vote and any(
            fields.get(key) != old_fields.get(key) for key in ('budget_krw', 'per_alert_budget_krw', 'releases', 'funding_draft', 'window')):
        goal = {key: value for key, value in pending_vote['vote_episode_goal'].items()
                if key not in ('confirm_last', 'confirm_funding')}
        context['replay_vote_draft'] = {**pending_vote, 'vote_episode_goal': goal}
    if window_request is not None:
        window_request['prompt'] = date_issue or ''
        rows = replay_window.inputs(window,window_request,fields,
            common_threshold if 'threshold' not in issues else '',release_text,calendar_edits,calendar_changed)
        costs = [('budget_krw','평가 기간 전체 예산 (원)',BUDGET_LABEL,fields.get('budget_krw'))]
        if len(fields['action_ids'])==1:
            action = fields['action_ids'][0]
            costs.append(('daily_cost_krw','해당 조치의 하루 운영비 (원)',DAILY_LABEL,fields['action_costs'].get(action)))
        else:
            rows.pop('daily_cost_krw',None)
        for key,label,pattern,value in costs:
            if key in issues or value is None or rows.get(key,{}).get('value')!=value:
                rows.pop(key,None)
            if key not in issues and value is not None and (quote:=cost_source(budget_text,pattern,value)):
                rows[key] = dict(key=key,label=label,value=value,quote=quote)
        window_request['rows'] = rows
        evidence = stored_window if withdrawal and not one_change else window_draft
        replay_window.keep_sources(window_request,state['messages'],evidence.get('source_quotes',()))
        context['replay_window_draft'] = window_request
    else:
        context.pop('replay_window_draft',None)
    context.update(replay_fields=fields,replay_issues=issues)
    if advance and advance.get('unassigned_booking'):
        from .forecast_advance_input import booking_prompt

        prompt, choices = booking_prompt(advance, fields['action_ids'])
        return say(state, prompt, choices)
    if 'budget_goal' in issues:
        return say(state, issues['budget_goal'], context['replay_budget_choices'])
    for key in ('constraint','trigger_source','effect_constraint','per_alert_budget_krw',*PROMPTS,'models'):
        if key in issues:
            options=[SIMPLIFY_MULTI] if key=='constraint' and len(fields['action_ids'])>1 else CHOICES.get(key,[])
            return say(state,daily_limit_prompt+issues[key],options)
        if key not in fields and key in PROMPTS:return say(state,daily_limit_prompt+PROMPTS[key],CHOICES.get(key,[]))
    prompt,choices=action_prompt(fields,issues)
    if prompt:return say(state,daily_limit_prompt+prompt,choices)
    prompt,choices=funding_prompt(fields,issues)
    if prompt:return say(state,prompt,choices)
    prompt,choices=calendar_prompt(fields,issues)
    if prompt:return say(state,prompt,choices)
    funding=request_funding(fields)
    prompt,choices=release_prompt(fields,issues,funding)
    if prompt:return say(state,prompt,choices)
    if action_draft:
        from .forecast_action_rule_opening import prompt as action_rule_prompt
        action_prompt_text, options = action_rule_prompt(
            action_draft, fields['action_ids'], fields.get('allocation'), fields['rules'], fields.get('action_costs'), fields['window'])
        if action_prompt_text:
            return say(state, action_prompt_text, options)
    selected=fields.get('models')
    if fields.get('model_comparison') and selected is not None and len(selected)<2:
        return say(state,'현재 예보 방법이 하나입니다. 같은 운영안에서 비교할 다른 방법을 알려주거나 연결된 방법을 모두 비교할 수 있습니다.',
                   [COMPARE_ALL,STOP_COMPARE])
    if asks_effects and not changed:
        return say(state,'현재 계산은 대응 날짜와 비용을 비교합니다. 조치로 줄어드는 배출·농도·건강 피해를 보려면 지역과 조치별 실제 감축 근거가 필요합니다.')
    if not changed and opening_action is None and opening_vote is None and not re.search(r'비교|다시\s*계산|결과',text):
        return say(state,'현재 조건을 유지했습니다. 예산·하루 운영비·경보 기준 중 바꿀 항목을 알려주세요.')
    request=dict(request_actions(fields,structured=bool({'releases','availability'} & fields.keys())),budget_krw=fields['budget_krw'],rules=fields['rules'],**funding)
    for key in ('releases','availability','per_alert_budget_krw'):
        if key in fields:request[key]=fields[key]
    if fields.get('schedule_comparison') and {'releases','availability'}<=request.keys():
        if any(row['date']>fields['window'][0] for row in request['releases']):
            request['schedule_comparison']='combined'
    if joint_comparison and 'schedule_comparison' not in request:
        return say(state,'시작일 전액과 다른 지급 일정과 조치별 운영일을 먼저 지정해 주세요.')
    if 'schedule_comparison' not in request:
        fields.pop('schedule_comparison',None)
    if 'models' in fields:request['models']=fields['models']
    if fields.get('clock_comparison')=='paired':
        if set(request.get('models',[]))!={'selected_weather'}:
            request['clock_comparison']='paired'
        elif compare_clock:
            return say(state,MISSING)
        else:
            fields.pop('clock_comparison',None)
    if fields.get('model_comparison'):request['model_comparison']=fields['model_comparison']
    event=dict(decision.DEFAULT,**fields['threshold'],basis='condition',rule=fields['rules'][0])
    accepted = []
    if window_request is not None and config is not None and window_request['rows']:
        from .source_selection import select

        items = list(window_request['rows'].values())
        try:
            verification = replay_window.confirmation_text(original_question,items,window_request['year_quote'],
                                                           state['messages'],window_request['source_quotes'])
            accepted = select(verification,items,
                '보관 예보의 평가 시작·종료, 실제 조치 운영 요일, 공통 PM2.5 발령 기준, 전체 예산과 하루 운영비의 역할을 구분하세요. '
                '짧은 날짜 응답은 해당 날짜 라벨에 대한 확인입니다. 종료 연도의 다음 해는 시작 연도가 기준입니다. '
                '정정 표현에서 철회된 날짜를 적용하지 마세요. '
                '원문에 있는 조건을 확인하고 예보·관측·비용 수치를 생성하지 마세요.',config)
        except provider.ProviderError as error:
            if previous:
                state['forecast_context'] = deepcopy(previous.get('forecast_context',{}))
            state['extraction'] = dict(message=original_question,interpreter='llm_rejected',failure_code=error.code,
                                       read_only=True,ai_updates={},applied_fields={})
            return say(state,'AI가 바꿀 조건을 확인하지 못했습니다. 적용할 기간·운영 조건을 다시 알려주세요.')
        except ValueError as error:
            return say(state,str(error))
    from clicomap.reporting.forecast_replay_coverage import ReplayCoverageGap
    from clicomap.reporting.regional_forecast import build
    try:
        question = action_draft['question'] if action_draft else context.get('replay_vote_question', original_question)
        result=build(fields['region'],*fields['window'],question,input_clock=fields['clock'],
                     decision=event,display_intent='policy_replay',policy_replay=request)
    except ReplayCoverageGap as exc:
        from .forecast_replay_gap import explain

        prompt, options = explain(exc, request, action_draft, fields['window'])
        return say(state, prompt, options, reason='같은 날짜에 예보와 관측이 있는 구간을 확인했습니다.')
    except ValueError as exc:
        return say(state,str(exc))
    except (OSError,KeyError,TypeError):
        return say(state,'보관 예측 자료를 열지 못했습니다. 입력한 조건을 보존했습니다.')
    state.update(result=result,clarification=None)
    context.pop('replay_window_draft',None)
    if accepted:
        applied = {item['key']:item['value'] for item in accepted}
        state['interpreter'] = 'compatible_llm'
        state['extraction'] = dict(message=original_question,interpreter='compatible_llm',ai_updates=applied,applied_fields=applied,
            proposals=[dict(key=item['key'],value=item['value'],quote=item['quote'],status='accepted',
                            reason='평가·운영·발령·비용 조건을 입력 원문과 대조') for item in accepted])
    content=result['summary']
    if budget_draft := context.pop('replay_budget_draft', None):
        from .forecast_policy_budget_question import summarize as summarize_budget
        context['replay_choice'] = budget_draft
        content = summarize_budget(result['document']['policy_replay'], budget_draft)
    if vote_draft := context.pop('replay_vote_draft', None):
        from .forecast_vote_question import summarize as summarize_vote
        context['replay_choice'] = vote_draft
        content = summarize_vote(result['document'], vote_draft)
    context.pop('replay_vote_question', None)
    if compare_clock:
        from clicomap.reporting.forecast_replay_clock import summarize as summarize_clock
        context['replay_clock']='paired'
        content=summarize_clock(result['document']['policy_replay']['clock_review'])
    if joint_comparison:
        comparison={**previous_view,'axis':'combined'}
        context['replay_comparison']=comparison
        content=reply(result['document']['policy_replay'],comparison)
    if expand_rules:
        context['replay_choice'] = previous_choice
        summarize_pair = summarize_rules
        if choice.get('budget_goal'):
            from .forecast_policy_budget_question import summarize as summarize_pair
        content = summarize_pair(result['document']['policy_replay'], choice)
    if expand_methods:
        context['replay_choice']=previous_choice
        if previous_choice.get('forecast_vote'):
            from .forecast_vote_question import summarize as summarize_vote
            content=summarize_vote(result['document'],previous_choice)
        elif previous_choice.get('budget_goal'):
            from .forecast_policy_budget_question import summarize as summarize_budget
            content=summarize_budget(result['document']['policy_replay'],previous_choice)
        else:
            content=summarize_choice(result['document']['policy_replay'],previous_choice)
    pending_pause = context.pop('pending_pause_review', False)
    if action_draft:
        from .forecast_action_rule_opening import choice as make_choice
        from .forecast_action_rule_question import summarize as summarize_action
        context.pop('replay_action_rule_draft', None)
        reference = context.get('replay_choice') or action_draft.get('reference_choice')
        selected = make_choice(action_draft, reference, fields['rules'][0])
        if pending_pause and (advance := selected['action_rule_review'].get('advance')) and state.get('history'):
            from clicomap.reporting.forecast_pause_review import reference as pause_reference

            earlier = state['history'][-1]['result'].get('document', {})
            if comparison := pause_reference(earlier, result['document']):
                view = 'summary' if changed_pauses and re.search(r'비교|차이', original_question) else None
                selected['action_rule_review']['advance'] = {**advance, 'pause_reference': comparison, 'pause_view': view,
                                                              'model_review': False}
        context['replay_choice'] = selected
        content = summarize_action(result['document'], selected)
    if changed_pauses:
        content = ('운영 중단 일정을 바꿨습니다. 적용할 요일과 운영기간 조건은 결과에서 함께 확인할 수 있습니다.\n\n'
                   + content)
    if context.get('requested_effects'):
        content='정책으로 줄어드는 농도·건강편익은 별도 검증이 필요합니다. 요청한 대응 일정과 비용을 계산했습니다.\n\n'+content
    state['messages']=(state['messages']+[dict(role='assistant',content=content)])[-40:]
    return state
