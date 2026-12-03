"""Ground user-declared lineage fields before comparing reports."""

from copy import deepcopy
import re

from clicomap.planning.policy_lineage import CHANGES, SIDES
from clicomap.reporting.policy_lineage import KIND, build, empty

from .conversation_state import archive_result, result_revision
from .extraction_grounding import ALIASES, NEG, NUM, number_value
from .provider import ProviderError
from .region_intake import city_label, is_region_reply, resolve
from .source_selection import select


FOCI = {
    'download':r'내려\s*받|다운로드|(?:조건|판단\s*경계).{0,30}(?:저장|내보내)',
    'transfer':r'외부\s*연구|다른\s*지역.{0,30}(?:효과\s*범위|적용)|전용\s*적합성',
    'refresh':r'다시\s*계산|재계산|최근\s*자료로\s*바뀌|입력.{0,8}(?:갱신|업데이트)',
    'match':r'같은\s*(?:정책|사업)의?\s*(?:결과|효과)?|동일\s*(?:정책|사업)|자료\s*(?:연결|계보)\s*대조',
}
CHANGE_TERMS = {
    'fuel':r'(?:연료|가스)\s*사용량|활동량', 'factor':r'배출\s*계수',
    'weather':r'기상(?:\s*자료)?|대기\s*화학', 'population':r'인구(?:\s*자료)?',
    'incidence':r'기저\s*(?:발생률|사망률)|건강\s*반응', 'price':r'(?:(?:연료|가스|사업)\s*)?단가',
    'valuation':r'할인율|편익\s*화폐가치',
}
CHANGE = r'(?:만\s*)?(?:새로|더\s*최근으로|최근\s*자료로)?\s*(?:바뀌|바꿔|갱신|교체|수정|변경|달라)'
DATE = r'20\d{2}-\d{2}-\d{2}'
TOKEN = r'(?:[A-Za-z0-9][A-Za-z0-9_.-]{0,63}(?<![.-])|“[^”\r\n]{1,64}”|"[^"\r\n]{1,64}")'
SIDE = r'(?P<side>공통|연료|대기|농도\s*모형)'
SEPARATOR = r'(?:\s*[:=]\s*|(?:은|는|을|이|가)\s+|\s+)'
LABEL = {
    'project':r'사업\s*ID', 'baseline':r'미시행\s*(?:시나리오\s*)?ID',
    'policy':r'시행\s*(?:시나리오\s*)?ID', 'period':r'(?:평가\s*)?기간',
    'version':r'(?:연료\s*)?(?:활동량\s*)?(?:입력\s*)?(?:자료\s*)?버전',
}
FIELD = {
    name:re.compile(rf'(?<!\w){SIDE}\s+{label}{SEPARATOR}(?P<value>'
                    + (rf'{DATE}\s*(?:~|∼|부터)\s*{DATE}' if name=='period' else TOKEN) + r')',re.I)
    for name,label in LABEL.items()
}
FROZEN = r'(?:실행안|시행\s*물량)(?:은|이|을)?\s*(?:고정|그대로)'
REOPTIMIZE = r'(?:단가.{0,18})?(?:물량|실행안)(?:도|을|이)?\s*(?:다시\s*최적화|재최적화|재선택|다시\s*선택)'
PHASE = re.compile(r'(?:(?P<side>연료|대기|농도)\s*(?:자료|결과|변화)?\s*(?:은|는|이|:)?\s*)?'
                   r'시행\s*(?:(?P<before>전)(?:에)?\s*(?:작성한\s*)?(?:예상|전망|추정|모의)'
                   r'|후(?:에)?\s*(?:현장\s*)?(?:관측|실측))(?:값|자료)?')
FUEL = r'LNG|도시가스|천연가스'
VOLUME = r'Nm[³3](?![\d/]|\s*/)'
CONC = r'(?:µ|μ|u)g\s*/\s*m[³3](?![\d/]|\s*/)'
NUMBERS = {
    **{f'fuel_{side}':re.compile(rf'(?<!\w){tag}\s*(?:전\s*|후\s*)?(?:{FUEL})\s*사용량\s*(?:은|이|:)?\s*({NUM})\s*{VOLUME}',re.I)
       for side,tag in [('before','미시행'),('after','시행')]},
    **{f'air_{side}':re.compile(rf'(?<!\w){tag}\s*(?:전\s*|후\s*)?PM2\.5\s*농도\s*(?:은|는|:)?\s*({NUM})\s*{CONC}',re.I)
       for side,tag in [('before','미시행'),('after','시행')]},
    'factor':re.compile(rf'공통\s*(?P<species>{ALIASES["NOx"]}|{ALIASES["PM2.5"]})\s*배출\s*계수\s*(?:은|는|:)?\s*(?P<value>{NUM})\s*g\s*/\s*{VOLUME}',re.I),
}


def _not_negated(match,text):
    return not re.match(NEG,text[match.end():])


def _put(updates,items,key,value,quote,label):
    if key in updates and updates[key]!=value:
        raise ValueError(f'{label}에 값이 두 개 있습니다. 적용할 값을 하나 알려주세요.')
    if key not in updates:
        updates[key] = value
        items.append(dict(key=key,value=value,quote=quote,label=label))


def parse(text,base,focus):
    fields = deepcopy(base)
    updates,items = {},[]
    put = lambda key,value,quote,label: _put(updates,items,key,value,quote,label)
    if focus:
        put('intent',focus[0],focus[1],'검토할 항목')
    for match in PHASE.finditer(text):
        if _not_negated(match,text):
            phase = 'projected' if match['before'] else 'observed'
            sides = SIDES if not match['side'] else ('fuel' if match['side']=='연료' else 'air',)
            for side in sides:
                put(side+'_phase',phase,match[0],('연료' if side=='fuel' else '대기')+' 자료의 성격')
    for name,pattern in FIELD.items():
        for match in pattern.finditer(text):
            if not _not_negated(match,text):
                continue
            side = match['side']
            sides = SIDES if side=='공통' else ('fuel' if side=='연료' else 'air',)
            value = match['value']
            value = re.findall(DATE,value) if name=='period' else value.strip('“”"')
            for key in sides:
                put(f'{key}_{name}',value,match[0],f'{side} 자료 {name}')
    changes = []
    for name,pattern in CHANGE_TERMS.items():
        match = re.search(rf'(?:{pattern})(?:은|이|가|을)?\s*{CHANGE}',text)
        if match is None and (base['intent']=='refresh' or focus and focus[0]=='refresh'):
            match = re.fullmatch(rf'\s*(?:{pattern})\s*(?:만)?(?:이요|요|입니다)?[.!?]?',text)
        if match:
            if _not_negated(match,text):
                changes.append(name)
                put('change_'+name,name,match[0],CHANGES[name][0]+' 갱신')
    for pattern,value in [(FROZEN,True),(REOPTIMIZE,False)]:
        if (match:=re.search(pattern,text)) and _not_negated(match,text):
            put('fixed_plan',value,match[0],'실행안 고정 여부')
    for name,pattern in NUMBERS.items():
        for match in pattern.finditer(text):
            if not _not_negated(match,text):
                continue
            if name=='factor':
                species = 'NOx' if re.fullmatch(ALIASES['NOx'],match['species'],re.I) else 'PM2.5'
                put('species',species,match['species'],'직접 배출 물질')
            put(name,number_value(match['value'] if name=='factor' else match[1]),match[0],name)
    for side in SIDES:
        previous = fields['identity'][side]
        edits = {key:updates[f'{side}_{key}'] for key in LABEL if f'{side}_{key}' in updates}
        scope_changed = any(previous.get(key) not in (None,value) for key,value in edits.items())
        phase = updates.get(side+'_phase',fields['phase'][side])
        if scope_changed or fields['phase'][side] not in (None,phase):
            for key in ('before','after'):
                fields['numbers'].pop(f'{side}_{key}',None)
            if side=='fuel':
                fields['numbers'].pop('factor',None)
                fields['species'] = None
        fields['phase'][side] = phase
        fields['identity'][side].update(edits)
    for key in ('intent','fixed_plan','species'):
        if key in updates:
            fields[key] = updates[key]
    fields['numbers'].update({key:value for key,value in updates.items() if key in NUMBERS})
    if changes or 'fixed_plan' in updates and fields['change']:
        changes = changes or fields['change']
        fields.update(intent='refresh',change=changes)
    elif focus and focus[0]=='refresh':
        fields['change'] = []
    return fields,items


def try_respond(previous,text,resources,*,config=None):
    from .conversation import new_state

    previous = previous or {}
    active = previous.get('route')==KIND and not re.search(r'새\s*(?:대화|질문)|처음부터',text)
    focus = next(((key,match[0]) for key,pattern in FOCI.items() if (match:=re.search(pattern,text))),None)
    opening = bool(focus and re.search(r'연료\s*사용|가스\s*사용|난방\s*활동량',text) and re.search(r'농도\s*변화|대기\s*모형|대기\s*모델',text))
    if not (active or opening):
        return None
    regions = resources.get('regions',[])
    code,issue = resolve(text,regions)
    city = city_label(text,regions) if opening else None
    base = deepcopy(previous['fields']) if active else empty()
    old = deepcopy(previous or new_state())
    archive_result(old)
    state = new_state()
    state.update(route=KIND,fields=deepcopy(base),revision=old['revision']+1,history=old['history'],
                 question=((old['question']+'\n' if active else '')+text)[-4000:],
                 messages=[*old['messages'][-38:],dict(role='user',content=text)])

    def reply(message,*,pending=False):
        if pending:
            state['clarification']=dict(prompt=message,choices=[],reason='자료의 범위나 갱신하려는 항목을 확인합니다.')
            state['view_request']='대화'
            if last:=previous.get('result'):
                state.update(result=last,result_revision=result_revision(previous))
        state['messages'].append(dict(role='assistant',content=message))
        return state

    try:
        region_item = None
        if opening or code and is_region_reply(text,code,regions):
            if issue and not city:
                return reply(str(issue),pending=True)
            region = city[0] if city else next((row['name'] for row in regions if row['code']==code),None)
            if region:
                if base['region'] not in (None,region):
                    base = empty()
                base['region'] = region
                region_item = dict(key='region',value=region,quote=city[1] if city else text,label='검토 지역')
        fields,items = parse(text,base,focus)
        if region_item:
            items.append(region_item)
        if not items:
            return None
        if config is not None:
            approved = select(text,items,'연료 활동량 자료와 대기 모형이 참조한 연료 입력 버전·시행 조건을 구분하세요. 변경한 입력과 유지 요청을 분리하세요. 원문에 있는 값만 확인하세요.',config)
            applied = {row['key']:row['value'] for row in approved}
            state['interpreter']='compatible_llm'
            state['extraction']=dict(message=text,interpreter='compatible_llm',ai_updates=applied,applied_fields=applied,
                proposals=[dict(key=row['label'],value=row['value'],quote=row['quote'],status='accepted',
                                reason='자료 역할과 원문 적용값을 확인') for row in approved])
        result = build(fields,state['question'])
    except ProviderError as error:
        state['extraction']=dict(message=text,interpreter='llm_rejected',failure_code=error.code,ai_updates={},applied_fields={})
        return reply('이번 입력의 자료 범위나 바뀐 항목을 확인하지 못했습니다. 바꾸려는 항목만 다시 알려주세요.',pending=True)
    except ValueError as error:
        return reply(str(error),pending=True)
    state.update(fields=fields,result=result,result_revision=state['revision'])
    return reply(result['summary'])
