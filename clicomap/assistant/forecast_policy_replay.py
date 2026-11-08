"""Collect explicit inputs for a hypothetical response against archived PM forecasts."""
from copy import deepcopy
import re

from clicomap.planning import forecast_decision as decision, forecast_input_clock as clock
from clicomap.planning import forecast_review_focus as focus
from clicomap.planning.regional_forecast_focus import METHODS
from .extraction_grounding import find_money, MONEY_NUM
from .forecast_review_intake import period
from .regional_forecast_intake import resolve_region


REPLAY = r'(?:보관|과거|당시|후향)\s*(?:(?:PM\s*2[.]5|농도)\s*)?(?:예측|예보|경보)'
RESPONSE = r'시행|집행|대응|가동\s*조정|운행\s*(?:제한|규제)|통행\s*규제|살수|증편'
RULES = {
    'point': r'점\s*예측|예측\s*(?:중심값|평균값)',
    'upper': r'(?:예측(?:\s*범위)?|구간|범위)\s*의?\s*상한|상한\s*(?:기준|과|이랑|으로|과의)',
    'lower': r'(?:예측(?:\s*범위)?|구간|범위)\s*의?\s*하한|하한\s*(?:기준|과|이랑|으로|과의)',
}
ACTION_TEXT = {
    'traffic': r'(?:차량\s*)?(?:운행|통행)\s*(?:제한|규제)',
    'industry': r'사업장\s*(?:가동|운영)\s*(?:조정|제한)',
    'water': r'(?:도로\s*)?살수',
    'transit': r'(?:대중교통|버스)\s*증편',
}
SIMPLIFY = '단일 조치를 하루 단위로만 비교'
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
    'action': '하루 단위로 검토할 조치 하나를 알려주세요. 차량 운행제한, 사업장 가동조정, 도로 살수, 대중교통 증편 중 선택할 수 있습니다.',
    'threshold': '어떤 농도에서 대응할까요? 예를 들어 PM2.5 35µg/m³ 초과와 같이 기준값과 방향을 알려주세요.',
    'rules': '예상값과 예측 범위의 상한·하한 중 어떤 값을 경보 기준으로 쓸까요?',
    'clock': '당일 판단에 전날 관측까지 사용할지, 하루 지연을 가정해 이틀 전 관측까지 사용할지 알려주세요.',
    'budget_krw': '비교 기간 전체의 대응 예산 상한을 알려주세요. 예를 들어 예산 5억원으로 적어주세요.',
    'daily_cost_krw': '하루 운영비로 가정할 금액을 알려주세요. 예를 들어 일당 2천만원으로 적어주세요.',
}
CHOICES = {
    'rules': ['점예측 기준', '예측 상한 기준', '점예측과 예측 상한 비교'],
    'clock': ['전날 관측까지 사용할게', '하루 지연으로 볼게'],
    'constraint': [SIMPLIFY],
    'trigger_source': [FORECAST_TRIGGER],
    'effect_constraint': [COST_SCOPE],
}
MONEY_LABELS = {
    'budget_krw': r'(?:총\s*)?예산(?:\s*(?:상한|한도))?|총\s*지출\s*한도',
    'daily_cost_krw': r'(?:1\s*일당|일당|하루(?:에)?|일일|1\s*일)\s*(?:(?:대응|운영|시행)\s*)?(?:비용|운영비)?',
}


def recognizes(text):
    return bool(re.search(REPLAY,text,re.I) and re.search(RESPONSE,text) and
                re.search(r'예산|비용|경보|때만|날만|때마다|넘으면|초과|이상',text))


def followup(text):
    return not re.search(r'새\s*질문|처음부터|다른\s*정책|(?:내일|오늘|모레).{0,20}(?:농도|예측|미세먼지)|예측\s*(?:정확도|오차|모델 비교)',text)


def _money(text,label):
    # The cost label must lead directly into a monetary value. “하루 지연”
    # cannot select the separately written budget as a per-day cost.
    prefix=r'(?:'+label+r')\s*(?:은|는|을|를|:)?\s*'
    amounts=list(re.finditer(prefix+r'('+MONEY_NUM+r')\s*(?:원|억)',text))
    if not amounts:
        needs_unit=re.search(prefix+MONEY_NUM+r'\s*(?=[,.!?]|$)',text)
        explicitly_unknown=re.search(prefix+r'(?:미정|모름|모르|아직\s*없)',text)
        return None,'금액과 원 단위를 함께 알려주세요.' if needs_unit or explicitly_unknown else None
    if len(amounts)>1 or any(re.match(r'\s*(?:~|부터|에서)(?=\s*[-\d가-힣])',text[m.end():]) for m in amounts):
        return None,'범위나 복수 금액이 적혀 있습니다. 해당 항목의 금액을 하나로 확인해 주세요.'
    try:
        value=find_money(text,'(?:'+label+')')
        won=None if value is None else round(value*1_000_000)
        if won is None or not 0<=won<=10**14 or abs(won-value*1_000_000)>0.001:raise ValueError
    except (ValueError,OverflowError):
        return None,'금액은 0원 이상의 정수 원 단위로 알려주세요.'
    return won,None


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


def respond(state,text,resources,say):
    from clicomap.data_access.regional_forecast import REGIONS
    context=state['forecast_context']
    if context.get('topic')!='policy_replay':
        for key in ('replay_fields','replay_issues','requested_effects'):context.pop(key,None)
    context['topic']='policy_replay'
    context.pop('navigate',None)
    fields=deepcopy(context.get('replay_fields',{}))
    issues=deepcopy(context.get('replay_issues',{}))
    changed=False

    def update(key,value=None,error=None):
        nonlocal changed
        if error:
            issues[key]=str(error)
        elif value is not None:
            fields[key]=value;issues.pop(key,None);changed=True

    region,region_issue=resolve_region(text,resources.get('regions',[]))
    if region and region not in REGIONS:
        region_issue='이 일정 재현은 보관 예측이 연결된 여섯 지역 중 한 시군구를 대상으로 합니다.'
    update('region',region,region_issue)
    window,date_issue=period(text,fields.get('window'))
    if not window and not date_issue and re.search(r'올해|금년|작년|지난해|재작년|내년|내후년|지난\s*(?:주|달)|다음\s*(?:주|달)',text):
        date_issue='대응을 다시 계산할 과거 기간의 연도와 월을 알려주세요.'
    update('window',list(window) if window else None,date_issue)
    if re.search(r'격일|격주|요일|주말|평일|공휴일|연속|이틀\s*동안|며칠씩|매월.{0,10}일씩|시간대|연차별|분기별|매칭|전용\s*재원|유지관리|고정비|자동\s*최적|발령\s*기록|동시에',text):
        issues['constraint']='현재 비교는 한 조치를 하루씩 시행하고 예산은 날짜 순서대로 쓰는 방식입니다. 추가 일정이나 재원 조건을 유지하려면 별도 실행 모형이 필요합니다.'
    if text==SIMPLIFY:
        issues.pop('constraint',None);changed=True
    if re.search(r'(?:당일|실제|실측)\s*(?:관측\s*)?(?:농도|관측).{0,28}(?:넘|초과|이상|미만|이하).{0,8}(?:날만|때만|시행|대응)',text):
        issues['trigger_source']='당일 실제값을 미리 알았다고 가정하면 예측 비교가 달라집니다. 예측으로 대응을 결정하고 관측은 채점에만 사용할까요?'
    if text==FORECAST_TRIGGER:
        issues.pop('trigger_source',None);changed=True
    if re.search(r'(?:NOx|SOx|VOC|NH3|오존|배출|건강).{0,22}(?:증가하지|늘지|비증가|최소\s*\d|이상\s*감축)',text,re.I):
        issues['effect_constraint']='이 일정은 예측 농도와 비용만 비교합니다. 배출·건강 제약 충족을 판정하려면 조치별 효과 자료가 필요합니다.'
    if text==COST_SCOPE:
        issues.pop('effect_constraint',None);changed=True
    actions=[key for key,pattern in ACTION_TEXT.items() if re.search(pattern,text)]
    if len(actions)==1:
        if fields.get('action') and fields['action']!=actions[0]:
            fields.pop('daily_cost_krw',None);issues.pop('daily_cost_krw',None)
        update('action',actions[0])
    if len(actions)>1:update('action',error='여러 조치의 동시 시행은 하루 비용과 우선순위가 별도로 필요합니다. 이번에 비교할 조치 하나를 알려주세요.')
    try:
        condition,stated=focus.interpret(text,allow_clock=True,parse_reference=False)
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
    models=[key for key in METHODS if re.search(MODEL_TEXT[key],text,re.I)]
    if re.search(r'Chronos|TimesFM|ARIMA|LSTM|Prophet|Timestral.{0,10}가스',text,re.I):
        update('models',error='요청한 예측 방법의 대응 일정 원장이 없습니다. 연결된 방법으로 비교할지 알려주세요.')
    elif re.search(r'(?:모든|전체|연결된)\s*(?:예측\s*)?(?:모델|모형|방법)',text):
        fields.pop('models',None);issues.pop('models',None);changed=True
    elif models:
        if re.search(r'(?:Timestral|회귀|기상|관측\s*유지).{0,8}(?:말고|제외|빼고)',text,re.I):
            update('models',error='비교에 포함할 예측 방법을 긍정문으로 확인해 주세요.')
        else:update('models',models)
    setting,clock_issue=_clock(text,fields.get('clock'))
    update('clock',setting,clock_issue)
    for key,label in MONEY_LABELS.items():
        value,money_issue=_money(text,label)
        update(key,value,money_issue)
    asks_effects=re.search(r'건강\s*편익|농도\s*감축\s*효과|감축량|조기\s*사망',text)
    if asks_effects:
        context['requested_effects']=True
    context.update(replay_fields=fields,replay_issues=issues)
    for key in ('constraint','trigger_source','effect_constraint',*PROMPTS,'models'):
        if key in issues:return say(state,issues[key],CHOICES.get(key,[]))
        if key not in fields and key in PROMPTS:return say(state,PROMPTS[key],CHOICES.get(key,[]))
    if asks_effects and not changed:
        return say(state,'현재 계산은 대응 날짜와 비용을 비교합니다. 조치로 줄어드는 배출·농도·건강 피해를 보려면 지역과 조치별 실제 감축 근거가 필요합니다.')
    if not changed and not re.search(r'비교|다시\s*계산|결과',text):
        return say(state,'현재 조건을 유지했습니다. 예산·하루 운영비·경보 기준 중 바꿀 항목을 알려주세요.')
    request={k:fields[k] for k in ('action','budget_krw','daily_cost_krw','rules')}
    if 'models' in fields:request['models']=fields['models']
    event=dict(decision.DEFAULT,**fields['threshold'],basis='condition',rule=fields['rules'][0])
    from clicomap.reporting.regional_forecast import build
    try:
        result=build(fields['region'],*fields['window'],text,input_clock=fields['clock'],
                     decision=event,display_intent='policy_replay',policy_replay=request)
    except (OSError,ValueError,KeyError,TypeError) as exc:
        return say(state,str(exc))
    state.update(result=result,clarification=None)
    content=result['summary']
    if context.get('requested_effects'):
        content='정책으로 줄어드는 농도·건강편익은 별도 검증이 필요합니다. 요청한 대응 일정과 비용을 계산했습니다.\n\n'+content
    state['messages']=(state['messages']+[dict(role='assistant',content=content)])[-40:]
    return state
