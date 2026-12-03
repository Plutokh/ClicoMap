"""Ground each response action, rate, trigger and priority in its own clause."""
import re

from clicomap.planning import forecast_review_focus as focus
from clicomap.planning.forecast_decision import RESPONSE_ACTIONS
from .extraction_grounding import MONEY_NUM,find_money


ACTION_TEXT = {
    'traffic': r'(?:차량\s*)?(?:운행|통행)\s*(?:제한|규제)',
    'industry': r'(?:사업장|공장)\s*(?:가동|운영)\s*(?:조정|제한)',
    'water': r'(?:도로\s*)?살수',
    'transit': r'(?:대중교통|버스)\s*증편',
}
ACTION_PATTERN=re.compile('|'.join(f'(?P<{key}>{pattern})' for key,pattern in ACTION_TEXT.items()))
DAILY_LABEL=r'(?:1\s*일당|일당|하루(?:에)?|일일|1\s*일)\s*(?:(?:대응|운영|시행)\s*)?(?:비용|운영비)?'
ALLOCATION_OPTIONS=['같은 날 여러 조치 시행','하루 최대 한 조치 시행','각 조치를 독립 비교']
TRIGGER=r'발동\s*(?:기준|조건)'
BREAK=r'\n|[.!?](?=\s|$)|(?:공통|전체)\s*(?:평가\s*)?(?:농도\s*)?기준'


def _cost_prefix(label):
    return r'(?:'+label+r')\s*(?:은|는|을|를|:)?\s*'


def read_cost(text,label):
    prefix=_cost_prefix(label)
    amounts=list(re.finditer(prefix+r'('+MONEY_NUM+r')\s*(?:원|억)',text))
    if not amounts:
        needs_unit=re.search(prefix+MONEY_NUM+r'\s*(?=[,.!?]|$)',text)
        explicitly_unknown=re.search(prefix+r'(?:미정|모름|모르|아직\s*없)',text)
        return None,'금액과 원 단위를 함께 알려주세요.' if needs_unit or explicitly_unknown else None
    tail=text[amounts[0].end():]
    target=MONEY_NUM+r'\s*(?:원|억)'
    replacing=re.match(r'\s*에서\s*'+target+r'\s*(?:으로|로)',tail)
    if (len(amounts)>1 or re.match(r'\s*(?:[~∼～–—]|부터|또는|혹은|내지|이나|/)\s*'+MONEY_NUM,tail)
            or re.match(r'\s*에서\s*'+target,tail) and not replacing):
        return None,'범위나 복수 금액이 적혀 있습니다. 해당 항목의 금액을 하나로 확인해 주세요.'
    if (re.match(r'\s*(?:이|가|은|는|을|를)?\s*(?:아니|말고|제외|취소)',tail)
            and not re.match(r'\s*(?:이|가|은|는)?\s*(?:아니라|말고)\s*'+target,tail)):
        return None,'사용할 금액을 긍정문으로 다시 알려주세요.'
    try:
        value=find_money(text,'(?:'+label+')')
        won=None if value is None else round(value*1_000_000)
        if won is None or not 0<=won<=10**14 or abs(won-value*1_000_000)>0.001:raise ValueError
    except (ValueError,OverflowError):
        return None,'금액은 0원 이상의 정수 원 단위로 알려주세요.'
    return won,None


def cost_source(text,label,value):
    """Return a literal labelled cost that agrees with the resolved input."""
    amount=MONEY_NUM+r'\s*(?:원|억)'
    correction=rf'\s*(?:에서\s*{amount}\s*(?:으로|로)|(?:이|가|은|는)?\s*(?:아니라|말고)\s*{amount})'
    match=re.search(_cost_prefix(label)+amount+rf'(?:{correction})?',text)
    return match[0] if match and read_cost(match[0],label)==(value,None) else None


def hydrate(fields):
    """Read saved single-action and multi-action snapshots through the same intake."""
    if 'action_ids' in fields:return
    if 'actions' in fields:
        saved=fields.pop('actions')
        fields['action_ids']=[item['action'] for item in saved]
        fields['action_costs']={item['action']:item['daily_cost_krw'] for item in saved}
        fields['action_triggers']={item['action']:item['trigger'] for item in saved if item['trigger'] is not None}
        if fields.get('allocation')!='alternatives':fields['priority']=fields['action_ids'].copy()
    elif 'action' in fields:
        key=fields.pop('action')
        fields['action_ids']=[key]
        if 'daily_cost_krw' in fields:fields['action_costs']={key:fields.pop('daily_cost_krw')}


def _clauses(text):
    mentions=list(ACTION_PATTERN.finditer(text))
    for index,match in enumerate(mentions):
        end=mentions[index+1].start() if index+1<len(mentions) else len(text)
        section=text[match.end():end]
        stop=re.search(BREAK,section)
        if stop:section=section[:stop.start()]
        yield match.lastgroup,match.end(),section


def _action_set(text,known,mentions):
    keys=list(dict.fromkeys(key for key,_,_ in mentions))
    removed=[key for key,_,tail in mentions if re.match(r'\s*(?:은|는|을|를)?\s*(?:빼\s*줘|제외해\s*줘)',tail)]
    if removed:
        if re.search(r'말고|빼지\s*말|제외하지|취소',text):return known,'제외할 조치를 명확한 문장으로 확인해 주세요.'
        return [key for key in known if key not in removed],None
    only=[key for key,_,tail in mentions if re.match(r'\s*(?:만\s*(?:볼|시행|검토|비교|남겨)|만\s*[.!]?$)',tail)]
    if only:
        if re.search(r'만\s*(?:시행|검토|비교)(?:하지|하는\s*건)\s*(?:않|말|아니)',text):
            return known,'검토할 조치를 다시 확인해 주세요. 제외 표현만으로 기존 조치를 바꾸지 않습니다.'
        return only,None
    if not known or not keys:return keys or known,None
    if set(keys)<=set(known):return known,None
    if re.search(r'추가|포함해|함께|같이|병행|동시|둘\s*다',text):return list(dict.fromkeys(known+keys)),None
    if len(known)==len(keys)==1:return keys,None
    return known,'새 조치를 기존 조치에 추가할까요, 아니면 새 조치만 검토할까요? 추가할 조치 또는 남길 조치를 알려주세요.'


def _allocation(text):
    named=[mode for mode,pattern in (
        ('exclusive',r'하루\s*(?:최대\s*)?한\s*(?:가지\s*)?조치|하루에\s*하나|하나씩만'),
        ('parallel',r'같은\s*날.{0,12}(?:여러|둘\s*다|동시|함께)|(?:동시(?:에)?|함께|같이|병행|둘\s*다)\s*(?:시행|실행|집행|적용|실시)'),
        ('alternatives',r'각\s*조치를\s*독립|각각\s*(?:단독|독립|별도|비교)|따로\s*비교')) if re.search(pattern,text)]
    if len(named)>1 or named and re.search(r'(?:동시|하루\s*한\s*조치|독립).{0,9}(?:하지\s*말|제외|아니라)',text):
        return None,'조치를 같은 날 함께 시행할지, 하루에 하나만 시행할지, 각각 따로 비교할지 골라주세요.'
    return next(iter(named),None),None


def _priority(text,selected,mentions,prior):
    if re.search(r'우선순위.{0,8}(?:뒤집|반대로|역순)',text) and prior:
        return prior[::-1],None
    if not re.search(r'우선|먼저|→|->',text):return None,None
    if re.search(r'(?:우선|먼저).{0,9}(?:하지\s*말|아니라|말고|제외|취소)',text):
        return None,'우선할 조치부터 다시 알려주세요.'
    if re.search(r'우선순위|→|->',text):
        span=re.split(r'\s*(?:우선순위|집행\s*순서)\s*(?:는|:)?\s*',text,maxsplit=1)[-1]
        if '→' not in span and '->' not in span:span=re.split(BREAK,span,maxsplit=1)[0]
        keys=[m.lastgroup for m in ACTION_PATTERN.finditer(span)]
        if len(keys)==len(selected) and set(keys)==set(selected):return keys,None
    first=[key for key,_,tail in mentions if re.match(r'\s*(?:은|는|을|를|이|가)?\s*(?:우선|먼저)',tail)]
    if len(selected)==2 and len(first)==1 and first[0] in selected:
        return [first[0],next(key for key in selected if key!=first[0])],None
    return None,'집행 순서를 조치 이름으로 알려주세요. 예를 들어 “우선순위는 차량 운행제한 → 사업장 가동조정”으로 적어주세요.'


def update_actions(text,fields,issues):
    hydrate(fields)
    before=dict(ids=list(fields.get('action_ids',[])),allocation=fields.get('allocation'),priority=fields.get('priority'))
    mentions=list(_clauses(text));selected,error=_action_set(text,before['ids'],mentions)
    if error:issues['action']=error
    elif mentions:issues.pop('action',None)
    fields['action_ids']=selected
    costs=fields.setdefault('action_costs',{});triggers=fields.setdefault('action_triggers',{})
    removed=set(before['ids'])-set(selected)
    for key in removed:
        costs.pop(key,None);triggers.pop(key,None)
        issues.pop('cost:'+key,None);issues.pop('trigger:'+key,None)
    if before['ids']!=selected:
        retained=[key for key in before['priority'] or [] if key in selected]
        fields['priority']=retained if set(retained)==set(selected) else None
        issues.pop('priority',None);issues.pop('daily_cost_krw',None)
    if len(selected)<2:
        fields.pop('allocation',None);fields.pop('priority',None)
        issues.pop('allocation',None);issues.pop('priority',None)
    else:
        allocation,error=_allocation(text)
        if error:issues['allocation']=error
        elif allocation:
            fields['allocation']=allocation;issues.pop('allocation',None)
        priority,error=_priority(text,selected,mentions,fields.get('priority'))
        if error:issues['priority']=error
        elif priority:
            fields['priority']=priority;issues.pop('priority',None)
        if fields.get('allocation')=='alternatives':issues.pop('priority',None)
    changed=(before['ids']!=selected or before['allocation']!=fields.get('allocation') or before['priority']!=fields.get('priority'))
    if len(selected)==1:
        value,error=read_cost(text,DAILY_LABEL)
        if error:issues['daily_cost_krw']=error
        elif value is not None:
            costs[selected[0]]=value;issues.pop('daily_cost_krw',None);changed=True
    elif selected:
        values={key:[] for key in selected}
        explicit_common=re.search(r'(?:각각|각\s*조치(?:마다)?|둘\s*다|모든\s*조치)\s*(?:일당|하루|일일)',text)
        all_rate,all_issue=read_cost(text,DAILY_LABEL)
        if explicit_common:
            if all_issue:issues['daily_cost_krw']=all_issue
            elif all_rate is not None:
                for key in selected:values[key].append(all_rate)
        elif (all_rate is not None or all_issue) and not mentions:
            issues['daily_cost_krw']='어느 조치의 하루 비용인가요? 조치 이름과 일당을 함께 알려주세요.'
        for index,(key,_,tail) in enumerate(mentions):
            if key not in values:continue
            value,error=read_cost(tail,DAILY_LABEL)
            preceding=mentions[index-1][2] if index else ''
            if value is not None and not explicit_common and re.fullmatch(r'\s*(?:과|와|랑|및|하고)\s*',preceding) and not re.match(r'\s*(?:은|는)',tail):
                value=None;error='두 조치에 금액 하나가 붙어 있습니다. 각 조치의 하루 비용을 이름과 함께 알려주세요.'
            if error:issues['cost:'+key]=error
            elif value is not None:values[key].append(value)
        for key,prices in values.items():
            if len(set(prices))>1:issues['cost:'+key]='같은 조치에 금액이 여러 개입니다. '+RESPONSE_ACTIONS[key]+'의 일당 하나를 알려주세요.'
            elif prices:
                costs[key]=prices[0];issues.pop('cost:'+key,None);changed=True
                if not explicit_common or not all_issue:issues.pop('daily_cost_krw',None)
    common=list(text)
    explicit_scope=re.search(r'(?:공통|전체)\s*(?:평가\s*)?(?:농도\s*)?기준',text)
    if explicit_scope:issues.pop('trigger_scope',None)
    for key,start,tail in mentions:
        marker=re.search(TRIGGER,tail)
        if key not in selected:continue
        if not marker:
            if len(selected)>1 and not explicit_scope and re.search(r'\d+(?:\.\d+)?\s*(?:(?:µg|μg|ug)\s*/\s*m[³3])?\s*(?:을|를)?\s*(?:초과|이상|넘|미만|이하)',tail):
                common[start:start+len(tail)]=' '*len(tail)
                issues['trigger_scope']='조치 이름 옆에 농도가 있습니다. 조치별 발동 기준인지, 공통 평가 기준인지 이름을 붙여 확인해 주세요.'
            continue
        common[start+marker.start():start+len(tail)]=' '*len(tail[marker.start():])
        trigger_text=tail[marker.end():]
        if re.search(r'공통과\s*(?:같게|동일)|공통\s*적용',trigger_text):
            triggers.pop(key,None);issues.pop('trigger:'+key,None);changed=True
            continue
        try:
            condition,stated=focus.interpret(trigger_text,allow_clock=True,parse_reference=False)
            if condition['subset']!='absolute' or 'threshold' not in stated:raise ValueError
        except ValueError:
            issues['trigger:'+key]=RESPONSE_ACTIONS[key]+'의 발동 기준에 농도값과 비교 방향을 함께 알려주세요.'
        else:
            triggers[key]={k:condition[k] for k in ('threshold','operator')}
            issues.pop('trigger:'+key,None);issues.pop('trigger_scope',None);changed=True
    return ''.join(common),changed


def action_prompt(fields,issues):
    selected=fields['action_ids']
    if issues.get('action'):return issues['action'],[]
    if not selected:return '검토할 조치를 알려주세요. 차량 운행제한, 사업장 가동조정, 도로 살수, 대중교통 증편을 선택할 수 있습니다.',[]
    if issues.get('trigger_scope'):return issues['trigger_scope'],[]
    if len(selected)>1:
        if issues.get('allocation') or not fields.get('allocation'):
            return issues.get('allocation') or '조치별로 같은 예산을 따로 쓸까요, 아니면 한 예산으로 조합할까요?',ALLOCATION_OPTIONS
        if fields['allocation']!='alternatives' and (issues.get('priority') or not fields.get('priority')):
            return issues.get('priority') or '예산이 부족할 때 어느 조치부터 시행할까요? 우선순위를 알려주세요.',[]
    for key in selected:
        issue=issues.get('trigger:'+key) or issues.get('cost:'+key)
        if issue:return issue,[]
    if issues.get('daily_cost_krw'):return issues['daily_cost_krw'],[]
    for key in selected:
        if key not in fields['action_costs']:
            if len(selected)==1:return '하루 운영비로 가정할 금액을 알려주세요. 예를 들어 일당 2천만원으로 적어주세요.',[]
            return RESPONSE_ACTIONS[key]+'의 하루 운영비를 알려주세요. 조치 이름과 일당을 함께 적어주세요.',[]
    return None,[]


def request_actions(fields, *, structured=False):
    selected=fields['action_ids'];costs=fields['action_costs'];triggers=fields['action_triggers']
    if not structured and len(selected)==1 and selected[0] not in triggers:
        return dict(action=selected[0],daily_cost_krw=costs[selected[0]])
    allocation=fields.get('allocation','alternatives')
    order=fields.get('priority') if allocation!='alternatives' else selected
    return dict(allocation=allocation,actions=[dict(action=key,daily_cost_krw=costs[key],trigger=triggers.get(key)) for key in order])
