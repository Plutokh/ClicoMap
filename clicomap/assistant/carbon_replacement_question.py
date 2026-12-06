"""Ground a coating facility's replacement and VOC review in the user record."""

from copy import deepcopy
import re

from clicomap.planning.carbon_replacement import INPUTS, KIND, assess, checked
from clicomap.reporting.carbon_replacement import build
from .conversation_state import archive_result, result_revision
from .extraction_grounding import number_value
from .provider import ProviderError
from .region_intake import city_label, is_region_reply, resolve
from .source_selection import select


OPEN=re.compile(r'활성탄|탄소\s*흡착제')
RESET=re.compile(r'새\s*(?:질문|대화)|처음부터|다른\s*(?:정책|사업|지역)')
INTENT={
    'saturation':re.compile(r'포화.{0,45}(?:원래\s*수준|순감축|손실|감축량|배출이\s*늘)'),
    'efficiency':re.compile(r'(?:신품|연말\s*실측|첫\s*달|첫\s*달에\s*잰).{0,35}(?:효율|제거율).{0,32}(?:연간|연말|그대로|써야|써도)'),
    'balance':re.compile(r'(?:배출|방출)분율.{0,16}(?:제거율|포집률).{0,26}(?:중복|과정|순서)'),
    'cost':re.compile(r'(?:교체|분기|반기).{0,38}(?:운영비|비용|교체비)'),
}
NUM=r'[+−-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?'
SEP=r'\s*(?:(?:은|는|이|가|을|를|:|=)\s*)?'
MONEY=r'(?:억\s*원|만\s*원|원)'
NUMBER_UNIT={
    'months':(r'평가\s*기간|계산\s*기간|검토\s*기간',r'개월|년'),
    'delay':(r'설치\s*전\s*기간|(?:설치\s*)?준비\s*기간|설치\s*지연',r'개월'),
    'cycle_a':(r'A\s*안\s*교체\s*주기',r'개월'),
    'cycle_b':(r'B\s*안\s*교체\s*주기',r'개월'),
    'replacement':(r'(?:1회|한\s*번|회당)\s*(?:교체(?:비|\s*비용))|교체\s*단가|교체비',MONEY),
    'initial':(r'초기\s*(?:여재\s*)?충전\s*(?:비용|비)',MONEY),
    'monthly':(r'(?:가동\s*)?월\s*(?:고정\s*)?운영\s*(?:비용|비)',MONEY),
    'days':(r'(?:평가\s*기간\s*(?:의\s*)?|평가한\s*)?(?:전체|연간|정상\s*포화\s*포함|실제)\s*(?:실제\s*)?가동\s*일(?:수)?',r'일'),
    'saturated_days':(r'포화\s*(?:상태\s*)?(?:가동|된|기간)(?:일수|일)?',r'일'),
    'contained':(r'(?:평가\s*기간\s*)?도료\s*(?:에\s*든|내)\s*(?:총\s*)?VOC|총\s*함유\s*VOC',r'kg'),
    'saturated_mass':(r'포화\s*(?:상태|기간|구간)(?:의|에|동안)?\s*(?:도료\s*(?:에\s*든|내)\s*VOC|함유\s*VOC)',r'kg'),
    'release':(r'(?:공기\s*)?(?:방출|배출)\s*분율',r'%'),
    'capture':(r'(?:VOC\s*)?포집\s*률',r'%'),
    'efficiency':(r'(?:정상\s*(?:(?:운전|상태)의?\s*)?|신품\s*)(?:장치\s*(?:자체\s*)?)?(?:흡착\s*효율|제거율)|장치\s*(?:자체\s*)?제거율',r'%'),
    'saturated_efficiency':(r'포화\s*(?:상태|기간|구간)(?:의|에)?\s*(?:장치\s*)?제거율',r'%'),
}
PERIOD_PAIR=re.compile(rf'(?:장치\s*)?유입\s*(?:VOC\s*)?(?:질량|량)?{SEP}(?P<mass>{NUM})\s*kg\s*[,·]?\s*'
                       rf'(?:실측\s*)?제거\s*율{SEP}(?P<rate>{NUM})\s*%',re.I)
DELAY_PREFIX=re.compile(rf'(?:첫해\s*|첫\s*)(?P<value>{NUM})\s*개월(?:은|는|이)?\s*(?:흡착기\s*)?설치\s*전')
PERIOD=re.compile(rf'(?P<n>{NUM})\s*개월\s*(?:마다|주기)')
RANGE=re.compile(r'\s*(?:~|∼|이상|이하|미만|초과|또는)')
REPLAY='확인한 활성탄 조건으로 다시 계산'
EXAMPLE='김포 도장업체 1회 교체비 예시 적용'
UNIFORM='가동일마다 같은 VOC량 가정 적용'
COST_REFERENCE=re.compile(r'(?:김포.{0,25}(?:예시|참고|회의록).{0,15}(?:적용|써|비교|사용)|'+EXAMPLE+')')
MODES={'cost':('months','delay','cycle_a','cycle_b','replacement','initial','monthly'),
       'efficiency':(), 'balance':('contained','release','capture','efficiency'),
       'saturation':('saturated_mass','saturated_efficiency','contained','release','capture','efficiency','days','saturated_days')}


def _num(key,number,unit):
    value=number_value(number.replace('−','-'))
    multiplier={'만원':10**4,'억원':10**8,'년':12}.get(unit.replace(' ',''),1)
    return checked(key,value*multiplier)


def _extract(text, old, mode, place):
    records={}

    def add(key,value,quote,label):
        if key in records and records[key]['value']!=value:
            raise ValueError(f'{label}에 적용할 값 하나를 알려주세요.')
        records[key]=dict(key=key,value=value,quote=quote,label=label)

    if place:
        add('place',place[0],place[1],'검토 지역')
    if mode and (match:=INTENT[mode].search(text)):
        add('mode',mode,match[0],'활성탄 '+{'cost':'교체비 비교','saturation':'포화 손실','efficiency':'가중 제거율','balance':'공기 배출 물질수지'}[mode])
    effective_mode=mode or old.get('mode')
    used=[]
    if effective_mode=='efficiency':
        matches=list(PERIOD_PAIR.finditer(text))
        if matches:
            if not 2<=len(matches)<=12:
                raise ValueError('한 번에 비교할 대표 구간 2~12개의 장치 유입량과 실측 제거율을 같이 알려주세요.')
            periods=[[_num('contained',m['mass'],'kg'),_num('efficiency',m['rate'],'%')] for m in matches]
            add('periods',periods,text[matches[0].start():matches[-1].end()],'기간별 입구 VOC 질량과 실측 제거율')
            used.extend(m.span() for m in matches)
    for key in MODES[effective_mode]:
        label,unit=NUMBER_UNIT[key]
        for m in re.finditer(rf'(?:{label}){SEP}(?P<number>{NUM})\s*(?P<unit>{unit})(?![A-Za-z\d])',text,re.I):
            if any(m.start()<end and m.end()>start for start,end in used):
                continue
            if RANGE.match(text[m.end():]):
                raise ValueError(f'{INPUTS[key][0]}에 적용할 값 하나를 알려주세요.')
            add(key,_num(key,m['number'],m['unit']),m[0],INPUTS[key][0])
            used.append(m.span())
    if effective_mode=='cost':
        for key,word,months in (('cycle_a','분기',3),('cycle_b','반기',6)):
            if match:=re.search(word+r'\s*(?:마다|별|교체)',text):
                add(key,months,match[0],INPUTS[key][0])
        unlabeled=[m for m in PERIOD.finditer(text) if not any(m.start()<end and m.end()>start for start,end in used)]
        if len(unlabeled)==2 and 'cycle_a' not in records and 'cycle_b' not in records:
            for key,m in zip(('cycle_a','cycle_b'),unlabeled,strict=True):
                add(key,_num(key,m['n'],'개월'),m[0],INPUTS[key][0])
        if match:=DELAY_PREFIX.search(text):
            add('delay',_num('delay',match['value'],'개월'),match[0],INPUTS['delay'][0])
        elif match:=re.search(r'(?:첫\s*달|첫\s*달부터|바로|즉시)\s*(?:흡착기\s*)?설치',text):
            add('delay',0,match[0],INPUTS['delay'][0])
        if match:=COST_REFERENCE.search(text):
            add('cost_reference',True,match[0],'김포 도장업체 참고 단가 적용')
    if effective_mode=='saturation':
        if match:=re.search(r'배출(?:이|량이)?\s*(?:원래|기준)\s*수준으로\s*돌아',text):
            add('saturated_efficiency',0,match[0],'포화 중 이 장치의 추가 제거 없음')
        if match:=re.search(r'(?:가동일마다\s*(?:같은\s*VOC량|똑같이)|일별\s*(?:도장량|VOC량)\s*(?:균등|동일)|'+UNIFORM+')',text):
            add('even_activity',True,match[0],'일별 VOC 활동량 균등 가정')
    return list(records.values())


def _pending(fields,work):
    mode=fields['mode']
    if mode=='cost':
        keys=('cycle_a','cycle_b','delay','replacement')
    elif mode=='efficiency':
        return (None,None,[]) if work else ('periods','대표 구간별 장치 유입 VOC 질량(kg)과 실측 제거율(%)을 두 구간 이상 알려주세요.',[])
    else:
        keys=('contained','release','capture','efficiency')
        if mode=='saturation':
            keys+=('saturated_mass','saturated_efficiency')
    for key in keys:
        if key in fields or key=='replacement' and work['price'] is not None or key=='saturated_mass' and work.get('saturated_mass') is not None:
            continue
        if key=='saturated_mass':
            if fields.get('even_activity') and 'days' not in fields:
                return 'days','평가 기간에 실제로 가동한 전체 일수를 알려주세요.',[]
            return key,'포화 기간의 도료 내 VOC(kg)를 알려주세요. 가동일마다 같은 양을 적용할 수도 있습니다.',[UNIFORM]
        if key=='replacement':
            if work.get('plans') and not any(plan['changes'] for plan in work['plans'].values()):
                continue
            return key,'여재·작업·폐기 범위가 같은 1회 교체비를 알려주세요. 김포 도장업체의 예시 단가로 비교할 수도 있습니다.',[EXAMPLE]
        label,unit,*_=INPUTS[key]
        return key,f'{label}({unit})을 알려주세요.',[]
    return None,None,[]


def try_respond(previous,text,regions,*,config=None):
    from .conversation import new_state

    old=previous or new_state()
    active=old.get('route')==KIND and not RESET.search(text)
    mode=next((key for key,pattern in INTENT.items() if (active or OPEN.search(text)) and pattern.search(text)),None)
    if not (active or mode):
        return None
    draft=deepcopy(old['fields']) if active else {}
    state=deepcopy(old)
    code,issue=resolve(text,regions)
    place=city_label(text,regions) if code is None else None
    if code:
        name=next(row['name'] for row in regions if row['code']==code)
        if (active and is_region_reply(text,code,regions) or OPEN.search(text) or re.search(r'대상\s*지역|검토\s*지역',text)) and (
                quote:=next((word for word in reversed(name.split()) if word in text),None)):
            place=(name,quote)
    if active and COST_REFERENCE.search(text) and not re.search(r'대상\s*지역|검토\s*지역',text):
        place=None
    try:
        records=_extract(text,draft,mode,place)
        if not records and active:
            key=(old.get('clarification') or {}).get('field')
            if key in NUMBER_UNIT:
                unit=NUMBER_UNIT[key][1]
                if value:=re.fullmatch(rf'(?P<number>{NUM})\s*(?P<unit>{unit})(?:입니다|이요|이에요|요)?[.!]?',text,re.I):
                    records=[dict(key=key,value=_num(key,value['number'],value['unit']),quote=value[0],label=INPUTS[key][0])]
        if not records and not (active and text.startswith(REPLAY)):
            return None
        if issue and not place and not draft.get('place'):
            raise ValueError(str(issue))
        changes={row['key']:row['value'] for row in records}
        if place and draft.get('place') and place[0]!=draft['place']:
            draft={k:v for k,v in draft.items() if k in ('mode','cycle_a','cycle_b','months')}
        for reference,value,description in (('cost_reference','replacement','교체 단가'),('even_activity','saturated_mass','포화 기간 질량')):
            if reference in changes and value in changes:
                raise ValueError(f'{description}에 적용할 현장 입력이나 참고 조건 중 한 가지를 알려주세요.')
            if reference in changes:
                draft.pop(value,None)
            elif value in changes:
                draft.pop(reference,None)
        fields=draft|changes
        approved=select(text,records,'활성탄의 교체 일정·비용과 방출, 포집, 제거의 각 조건을 원문에서 확인하세요.',config) if config and records else []
        work=assess(fields)
        key,prompt,choices=_pending(fields,work)
        question=(((old.get('question') or '')+'\n추가 조건: ' if active else '')+text)[-4000:]
        result=build(fields,question,prompt)
    except (ProviderError, ValueError) as error:
        rejected=isinstance(error,ProviderError)
        note='활성탄 분석에 적용할 항목·수치·단위를 다시 확인해 주세요.' if rejected else str(error)
        extraction=dict(message=text,interpreter='llm_rejected' if rejected else 'local',read_only=True,applied_fields={})
        if rejected:
            extraction['failure_code']=error.code
        if state.get('result'):
            state['result_revision']=result_revision(old)
        state.update(revision=old['revision']+1,interpreter=extraction['interpreter'],extraction=extraction,
                     view_request='대화',clarification=dict(prompt=note,choices=[],reason='활성탄 입력 재확인'),
                     messages=[*old['messages'][-38:],dict(role='user',content=text),dict(role='assistant',content=note)])
        return state
    archive_result(state)
    interpreter='compatible_llm' if approved else 'local'
    extraction=dict(message=text,interpreter=interpreter,applied_fields=changes)
    if approved:
        extraction.update(ai_updates=changes,proposals=[dict(key=r['label'],value=r['value'],quote=r['quote'],status='accepted',
                                                            reason='원문·단위·적용 범위 대조') for r in approved])
    else:
        extraction['local_updates']=changes
    for drop in ('view_request','pending_recheck','input_disambiguation'):
        state.pop(drop,None)
    state.update(route=KIND,revision=old['revision']+1,fields=fields,question=question,result=result,interpreter=interpreter,
                 extraction=extraction,clarification=dict(field=key,prompt=prompt,choices=choices,reason='다음 산정에 필요한 값') if prompt else None,
                 messages=[*old['messages'][-38:],dict(role='user',content=text),
                           dict(role='assistant',content='\n\n'.join(filter(None,(result['summary'],prompt))))])
    return state
