"""Keep a response action's protected funds separate from the common cap."""
import re

from clicomap.planning.forecast_decision import RESPONSE_ACTIONS
from .extraction_grounding import MONEY_NUM
from .forecast_replay_actions import ACTION_PATTERN, read_cost


WITHIN='현재 총예산 안에서 떼어두기'
ADDITIONAL='추가분을 포함한 최종 총예산 입력'
TOP_UP='부족하면 공통 예산에서 보태기'
DEDICATED='전용 재원만 사용하고 공통 예산은 보태지 않기'
CLEAR='모든 전용 재원을 공통 예산으로 돌리기'
LABEL=r'전용\s*(?:예산|재원|교부액|몫)|별도\s*(?:예산|재원)|보호\s*예산'
AMOUNT=r'(?P<amount>'+MONEY_NUM+r')\s*(?P<unit>원|억)'
DESIGNATED_AMOUNT=r'(?:'+LABEL+r')\s*(?:은|는|을|를|:)?\s*'+AMOUNT
IN_TOTAL=r'(?:총\s*예산|기존\s*예산|공통\s*예산)[^.!?\n]{0,26}(?:중(?!간)|안에서|안에|범위\s*내|한도\s*내)'
IS_EXTRA=r'총\s*예산\s*(?:외에|외로|에\s*더)|별도\s*추가|별도로\s*더|추가분'
RELEASE=r'(?:공통\s*(?:예산|재원)(?:으로)?\s*돌려|해제(?!하지)|없애(?!지))'
RELEASE_ALL=r'(?:^|[.!?\n]\s*)(?:(?:모든|전체)\s*)?전용\s*(?:재원|예산)\s*(?:을|를|은|는)?\s*(?:(?:다|모두|전부)\s*)?'+RELEASE
SHARED=r'공통\s*(?:예산|재원)[^,.!?\n]{0,10}?(?:보태(?!지)|보충(?!하지)|충당(?!하지))'
NO_SHARED=r'공통\s*(?:예산|재원)[^,.!?\n]{0,10}?(?:보태지|쓰지|사용하지|보충하지|충당하지)|전용(?:\s*(?:재원|예산)|액)만\s*(?:사용|쓰)'


def _declarations(text):
    actions=list(ACTION_PATTERN.finditer(text))
    for index,action in enumerate(actions):
        end=actions[index+1].start() if index+1<len(actions) else len(text)
        tail=text[action.end():end]
        boundary=re.search(r'\n|[.!?](?=\s|$)',tail)
        if boundary:tail=tail[:boundary.start()]
        prefix=r'\s*(?:(?:에는|에|용으로|은|는|을|를)\s*)?'
        role=re.match(prefix+r'(?P<label>'+LABEL+r')',tail)
        if role:
            release=re.match(r'\s*(?:을|를|은|는)?\s*'+RELEASE,tail[role.end():])
            if release:
                yield action.lastgroup,action.start(),action.end()+role.end()+release.end(),0,None
                continue
            clause=tail[role.start('label'):]
            value,issue=read_cost(clause,LABEL)
            literal=re.search(AMOUNT,tail[role.end():])
            if literal and re.match(r'\s*(?:은|는|이|가)?\s*(?:아니|말고|남기지|두지|배정하지|취소|필요\s*없)',tail[role.end()+literal.end():]):
                value=None;issue='전용 금액을 다시 확인해 주세요.'
            # Drop the designated-money clause before general budget parsing.
            # Keep subsequent explicitly labelled total and action-cost clauses.
            stop=re.search(r'(?:[,，]|\s)(?=\s*(?:최종\s*)?총\s*예산|\s*(?:일당|하루\s*비용))',tail[role.end():])
            length=role.end()+stop.start() if stop else len(tail)
            if literal and value is not None and not issue:length=role.end()+literal.end()
            yield action.lastgroup,action.start(),action.end()+length,value,issue
            continue
        reverse=re.match(prefix+AMOUNT+r'\s*(?:을|를)?\s*(?:따로|별도로|전용으로)\s*(?:남겨|떼어|배정|확보)(?:줘|두|하)?',tail)
        if reverse:
            amount='전용 예산 '+reverse['amount']+reverse['unit']
            value,issue=read_cost(amount,LABEL)
            yield action.lastgroup,action.start(),action.end()+reverse.end(),value,issue


def update_funding(text,fields,issues):
    if 'funding_draft' not in fields and fields.get('funding'):
        fields['funding_draft']=dict(fields.pop('funding'),scope='within')
    entries=list(_declarations(text))
    previous=fields.get('funding_draft',{})
    if not entries and not previous and not re.search(LABEL,text):return text,False
    release=re.search(RELEASE_ALL,text)
    if release and (entries or re.search(DESIGNATED_AMOUNT,text)):
        masked=list(text)
        spans=[(start,end) for _,start,end,_,_ in entries]
        spans.extend((match.start(),match.end()) for match in re.finditer(DESIGNATED_AMOUNT,text))
        for start,end in spans:masked[start:end]=' '*(end-start)
        issues['reserve:reset']='전용 재원을 모두 해제할지, 새로 남겨둘 금액을 지정할지 한 가지로 알려주세요.'
        return ''.join(masked),False
    if text==CLEAR or release:
        fields.pop('funding_draft',None)
        for key in list(issues):
            if key.startswith('reserve:'):issues.pop(key)
        return text,True
    draft=fields.setdefault('funding_draft',{});amounts=draft.setdefault('reserves_krw',{})
    changed=False;masked=list(text);seen={}
    for key,start,end,value,issue in entries:
        masked[start:end]=' '*(end-start)
        if value is None or issue:
            issues['reserve:'+key]=RESPONSE_ACTIONS[key]+'에 떼어둘 금액을 하나로 알려주세요.'
            continue
        if key in seen and value!=seen[key]:
            issues['reserve:'+key]=RESPONSE_ACTIONS[key]+'의 전용 금액이 서로 다릅니다. 한 금액을 알려주세요.'
            continue
        seen[key]=value
        if value:amounts[key]=value
        else:amounts.pop(key,None)
        issues.pop('reserve:'+key,None);changed=True
    if entries:
        issues.pop('reserve:amount',None)
        issues.pop('reserve:reset',None)
    shared=text==TOP_UP or bool(re.search(SHARED,text))
    dedicated=text==DEDICATED or bool(re.search(NO_SHARED,text))
    unmatched=[span for span in re.finditer(r'(?:'+LABEL+r')\s*(?:은|는|을|를|:)?\s*(?:'+AMOUNT+r')?', ''.join(masked))
               if span['amount'] or not (shared or dedicated)]
    if unmatched:
        for span in unmatched:masked[span.start():span.end()]=' '*(span.end()-span.start())
        issues['reserve:amount']='어느 조치에 얼마를 남겨둘까요? 예를 들어 “사업장 가동조정 전용 재원 1억원”이라고 적어주세요.'
    within=text==WITHIN or bool(re.search(IN_TOTAL,text))
    extra=text==ADDITIONAL or bool(re.search(IS_EXTRA,text))
    if (entries or text in (WITHIN,ADDITIONAL)) and within and extra:
        issues['reserve:scope']='전용 금액이 총예산에 포함되는지 확인해 주세요.'
    elif within or extra:
        draft['scope']='final_total' if extra else 'within'
        issues.pop('reserve:scope',None);changed=True
    if text not in (TOP_UP,DEDICATED) and shared and dedicated:
        issues['reserve:top_up']='전용 재원이 부족할 때 공통 예산을 보탤지 한 가지로 골라주세요.'
    elif shared or dedicated:
        draft['top_up']='dedicated' if dedicated else 'shared'
        issues.pop('reserve:top_up',None);changed=True
    return ''.join(masked),changed


def funding_prompt(fields,issues):
    draft=fields.get('funding_draft',{});amounts=draft.get('reserves_krw',{})
    if issues.get('reserve:scope'):return issues['reserve:scope'],[WITHIN,ADDITIONAL]
    if issues.get('reserve:top_up'):return issues['reserve:top_up'],[TOP_UP,DEDICATED]
    if issues.get('reserve:reset'):return issues['reserve:reset'],[CLEAR]
    for key,message in issues.items():
        if key.startswith('reserve:'):return message,[]
    if not amounts:return None,[]
    if not draft.get('scope'):return '전용 금액을 현재 총예산에 포함할까요, 추가 재원까지 포함해 새 총예산을 입력할까요?',[WITHIN,ADDITIONAL]
    if draft['scope']=='final_total':return '추가분을 포함한 최종 총예산을 알려주세요. 예를 들어 “최종 총예산 6억2500만원”으로 적어주세요.',[]
    if any(key not in fields['action_ids'] for key in amounts):
        return '전용 재원을 배정한 조치가 시행안에 빠져 있습니다. 그 조치를 추가하거나 전용 금액을 0원으로 바꿔주세요.',[]
    if len(fields['action_ids'])<2 or fields.get('allocation')=='alternatives':
        return '전용 재원은 공통 예산을 나누는 조합안에 적용합니다. 여러 조치를 같은 날 시행하거나 하루에 하나씩 시행하는 조합을 선택해 주세요.', ['같은 날 여러 조치 시행','하루 최대 한 조치 시행',CLEAR]
    if sum(amounts.values())>fields['budget_krw']:
        return '떼어둘 전용 재원의 합이 총예산보다 큽니다. 총예산이나 조치별 전용 금액을 확인해 주세요.',[]
    if not draft.get('top_up'):
        return '전용 재원이 부족하면 해당 조치에 공통 예산을 보탤까요? 남은 전용 재원은 지정한 조치에만 씁니다.',[TOP_UP,DEDICATED]
    return None,[]


def request_funding(fields):
    draft=fields.get('funding_draft',{})
    if not draft.get('reserves_krw'):return {}
    return {'funding':{key:draft[key] for key in ('reserves_krw','top_up')}}
