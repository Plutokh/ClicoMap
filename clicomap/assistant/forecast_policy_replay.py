"""Collect explicit inputs for a hypothetical response against archived PM forecasts."""
from copy import deepcopy
import re

from clicomap.planning import forecast_decision as decision, forecast_input_clock as clock
from clicomap.planning import forecast_review_focus as focus
from clicomap.planning.regional_forecast_focus import METHODS
from .forecast_replay_actions import action_prompt, read_cost, request_actions, update_actions
from .forecast_review_intake import period
from .forecast_replay_releases import release_prompt, update_releases
from .forecast_replay_calendar import calendar_prompt, extract_calendar, update_calendar
from .forecast_replay_pause import GUIDE as PAUSE_GUIDE
from .forecast_response_funding import funding_prompt, request_funding, update_funding
from .regional_forecast_intake import resolve_region


REPLAY = r'(?:보관|과거|당시|후향)\s*(?:(?:PM\s*2[.]5|농도)\s*)?(?:예측|예보|경보)'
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
    return bool(re.search(REPLAY,text,re.I) and re.search(RESPONSE,text) and
                re.search(r'예산|비용|경보|때만|날만|때마다|넘으면|초과|이상',text))


def followup(text):
    if re.search(r'새\s*질문|처음부터|다른\s*정책|(?:내일|오늘|모레).{0,20}(?:농도|예측|미세먼지)',text):
        return False
    from .forecast_clock_replay_question import requests_comparison as requests_clock
    return requests_clock(text) or _wants_comparison(text) or not re.search(r'예측\s*(?:정확도|오차|모델 비교)',text)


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


def respond(state,text,resources,say,*,opening_budget=None,opening_vote=None,opening_action=None,
            operating_text=None,budget_choices=()):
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
    fields=deepcopy(context.get('replay_fields',{}))
    issues=deepcopy(context.get('replay_issues',{}))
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
        region_issue='이 일정 재현은 보관 예측이 연결된 여섯 지역 중 한 시군구를 대상으로 합니다.'
    update('region',region,region_issue)
    release_text,release_changed=update_releases(text,fields,issues)
    changed=changed or release_changed
    calendar_text,calendar_edits,calendar_issue=extract_calendar(release_text)
    window,date_issue=(None,None) if calendar_issue == PAUSE_GUIDE else period(calendar_text,fields.get('window'))
    if not window and not date_issue and re.search(r'올해|금년|작년|지난해|재작년|내년|내후년|지난\s*(?:주|달)|다음\s*(?:주|달)',text):
        date_issue='대응을 다시 계산할 과거 기간의 연도와 월을 알려주세요.'
    update('window',list(window) if window else None,date_issue)
    unsupported=re.search(r'격일|격주|공휴일|연속|이틀\s*동안|며칠씩|매월.{0,10}일씩|시간대|연차별|분기별|매칭|유지관리|고정비|자동\s*최적|발령\s*기록|동시에만|모두.{0,10}가능한 날만|묶어서만',calendar_text)
    if unsupported:
        issues['constraint']='현재 비교는 날짜별로 조치를 검토하고 예산을 날짜 순서대로 씁니다. 추가 일정이나 재원 조건을 유지하려면 별도 실행 모형이 필요합니다.'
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
    common_threshold,actions_changed=update_actions(budget_text,fields,issues)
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
            fields.get(key) != old_fields.get(key) for key in ('budget_krw', 'releases', 'funding_draft', 'window')):
        goal = {key: value for key, value in pending_vote['vote_episode_goal'].items()
                if key not in ('confirm_last', 'confirm_funding')}
        context['replay_vote_draft'] = {**pending_vote, 'vote_episode_goal': goal}
    context.update(replay_fields=fields,replay_issues=issues)
    if 'budget_goal' in issues:
        return say(state, issues['budget_goal'], context['replay_budget_choices'])
    for key in ('constraint','trigger_source','effect_constraint',*PROMPTS,'models'):
        if key in issues:
            options=[SIMPLIFY_MULTI] if key=='constraint' and len(fields['action_ids'])>1 else CHOICES.get(key,[])
            return say(state,issues[key],options)
        if key not in fields and key in PROMPTS:return say(state,PROMPTS[key],CHOICES.get(key,[]))
    prompt,choices=action_prompt(fields,issues)
    if prompt:return say(state,prompt,choices)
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
    for key in ('releases','availability'):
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
