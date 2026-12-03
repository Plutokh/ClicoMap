"""Ground questions about a policy result and an independent cargo-handling change."""

from copy import deepcopy
import re

from clicomap.planning.policy_scope_review import COST, HARBOR, can_review
from clicomap.reporting.policy_scope_review import KIND, build, empty

from .conversation_state import archive_result, result_revision
from .extraction_grounding import ALIASES, MONEY_NUM, NEG, NUM, number_value, positive_species
from .meeting_brief_question import RECORD, find_record
from .provider import ProviderError
from .region_intake import is_region_reply, resolve
from .source_selection import select


REVIEW = re.compile(r'(?:어느|어떤)\s*배출원.{0,26}(?:평가|반영|포함)|(?:배출원|배출\s*범위).{0,20}(?:대상\s*)?물질.{0,12}기간')
FOCI = {
    'funding':r'공공\s*(?:집행\s*)?(?:비용|집행비|부담).{0,24}민간\s*(?:순부담|부담|비용)|민간\s*(?:순부담|부담|비용).{0,24}공공',
    'change':r'항만\s*(?:의\s*)?하역(?:장비)?(?:\s*전동화)?(?:만|을|도)?\s*(?:추가|넣|반영)|하역.{0,20}(?:무엇을|어떤\s*단계).{0,12}다시\s*계산',
    'sources':r'과거\s*관측.{0,32}(?:정책\s*)?예상.{0,23}(?:출처|근거)',
    'ranking':r'(?:누락|빠진).{0,16}제약.{0,24}(?:순위|추천)|(?:순위|추천).{0,16}(?:결정|판정)\s*전.{0,14}제약',
    'scope':REVIEW.pattern,
}
FIXED = re.compile(r'발전소(?:\s*(?:시행|정책|실행안))?(?:는|를|가)?\s*(?:그대로|고정|유지)')
SAME = re.compile(r'(?:같은|동일한)\s*하역\s*(?:작업량|물량)|하역\s*(?:작업량|물량)(?:은|이|을)?\s*(?:같|동일|그대로)')
CHANGED_WORK = re.compile(r'하역\s*(?:작업량|물량)(?:도|이|은|을)?\s*(?:달라|다르|변경|바꿔)')
NEW = re.compile(r'새\s*(?:대화|질문)|처음부터')
DAY = r'20\d{2}-\d{2}-\d{2}'
DATES = re.compile(rf'(?P<start>{DAY})\s*(?:~|∼|부터)\s*(?P<end>{DAY})')
YEAR = re.compile(r'(?:가격\s*(?:기준\s*)?연도|불변가격\s*기준)(?:는|은|:)?\s*(20\d{2})\s*년?')
PARTICLE = r'(?:만|을|를|은|는|이|가|:)?'
UNIT_END = r'(?![A-Za-z0-9/]|당|\s*/)'
SPECIES = '|'.join(f'(?:{pattern})' for name,pattern in ALIASES.items() if name not in ('O3','CO2'))
AMOUNTS = {
    'fuel_l':re.compile(rf'(?:하역\s*)?(?:경유\s*(?:절감|감소)량|줄어드는\s*경유(?:량)?)\s*{PARTICLE}\s*({NUM})\s*L{UNIT_END}',re.I),
    'grid_kwh':re.compile(rf'(?:하역\s*)?(?:추가\s*(?:소비단\s*)?(?:전력|전기)(?:량)?|늘어나는\s*(?:전력|전기)(?:량)?)\s*{PARTICLE}\s*({NUM})\s*kWh{UNIT_END}',re.I),
    'fuel_factor':re.compile(rf'경유\s*(?P<species>{SPECIES})\s*(?:배출\s*)?계수\s*(?:은|는|:)?\s*(?P<value>{NUM})\s*g\s*/\s*L{UNIT_END}',re.I),
    'grid_factor':re.compile(rf'(?:소비단\s*)?(?:전력|전기)\s*(?P<species>{SPECIES})\s*(?:배출\s*)?계수\s*(?:은|는|:)?\s*(?P<value>{NUM})\s*g\s*/\s*kWh{UNIT_END}',re.I),
}
FUNDING_VALUES = {
    'public':rf'공공\s*(?:집행\s*)?(?:비용|집행비|부담)\s*(?:은|는|:)?\s*({MONEY_NUM})\s*원',
    'private':rf'민간\s*(?:순\s*부담|비용)\s*(?:은|는|:)?\s*({MONEY_NUM})\s*원',
}


def _affirmed(match,text):
    return not re.match(NEG,text[match.end():])


def _put(values,proposals,key,value,match,label):
    if key in values and values[key]!=value:
        raise ValueError(f'{label}의 조건이 둘 이상입니다. 하나만 알려주세요.')
    if key not in values:
        values[key]=value
        proposals.append(dict(key=key,value=value,quote=match[0],label=label))


_SPECIES_INPUT = re.compile(rf'^(?:물질(?:은|:)?\s*)?(?P<species>{SPECIES})\s*(?:만|이요|요|입니다)?[.!?]?$',re.I)


def parse(text,base,focus,old_window=None):
    fields = deepcopy(base)
    updates,items = {},[]
    put = lambda key,value,match,label: _put(updates,items,key,value,match,label)
    if focus:
        put('intent',focus[0],focus[1],'검토할 항목')
    for match in DATES.finditer(text):
        if _affirmed(match,text):
            put('window',[match['start'],match['end']],match,'평가 기간')
    if match:=YEAR.search(text):
        put('price_year',int(match[1]),match,'가격연도')
    if match:=_SPECIES_INPUT.fullmatch(text):
        choices = positive_species(match['species'])
        if len(choices)==1:
            put('species',next(iter(choices)),match,'평가 물질')
    if focus and focus[0]=='change':
        put('harbor_added',True,focus[1],'하역장비 추가 검토')
    if (match:=FIXED.search(text)) and _affirmed(match,text):
        put('fixed_power',True,match,'기존 발전소 실행 유지')
    if base['harbor_added'] or updates.get('harbor_added'):
        for pattern,value in [(SAME,True),(CHANGED_WORK,False)]:
            if (match:=pattern.search(text)) and _affirmed(match,text):
                put('same_work',value,match,'하역 작업량 동일 여부')
        for key,pattern in AMOUNTS.items():
            for match in pattern.finditer(text):
                if not _affirmed(match,text):
                    continue
                if 'factor' in key:
                    named = positive_species(match['species'])
                    if len(named)!=1:
                        raise ValueError('경유와 전력에 적용할 배출계수의 물질을 명시해 주세요.')
                    put('harbor_species',next(iter(named)),match,'경유와 전력 배출계수 물질')
                    raw = match['value']
                else:
                    raw = match[1]
                put(key,number_value(raw),match,HARBOR[key][0])
    for key,pattern in FUNDING_VALUES.items():
        for match in re.finditer(pattern,text):
            if _affirmed(match,text):
                put('cost_'+key,number_value(match[1]),match,COST[key][0])
    if any(key.startswith('cost_') for key in updates):
        fields['intent']='funding'
    elif set(updates)&({'same_work','harbor_species','fixed_power'}|HARBOR.keys()) and (base['harbor_added'] or updates.get('harbor_added')):
        fields['intent']='change'
    elif 'intent' in updates:
        fields['intent']=updates['intent']

    if updates.get('window',old_window)!=old_window and old_window is not None:
        fields['harbor'].clear()
        fields['cost'].clear()
    if base['harbor_species'] not in (None,updates.get('harbor_species',base['harbor_species'])):
        for key in ('fuel_factor','grid_factor'):
            fields['harbor'].pop(key,None)
    if base['price_year'] not in (None,updates.get('price_year',base['price_year'])):
        fields['cost'].clear()
    for key in set(fields)-{'intent','harbor','cost','region'}:
        if key in updates:
            fields[key]=updates[key]
    fields['harbor'].update({key:value for key,value in updates.items() if key in HARBOR})
    fields['cost'].update({key:updates['cost_'+key] for key in COST if 'cost_'+key in updates})
    return fields,items


def _saved(previous,active,number):
    if number is None and active:
        return (previous.get('result') or {}).get('adapter_request',{}).get('record')
    if (saved:=find_record(previous,number)) and can_review(saved[1]):
        return dict(revision=saved[0],result=saved[1])
    return None


def try_respond(previous,text,resources,*,config=None):
    from .conversation import new_state

    previous = previous or {}
    active = previous.get('route')==KIND and not NEW.search(text)
    focus = next(((key,match) for key,pattern in FOCI.items() if (match:=re.search(pattern,text))),None)
    opening = bool(REVIEW.search(text) or focus and can_review(previous.get('result')) and
                   re.search(r'이\s*(?:계산|분석|결과)|기존|기록',text))
    if not (active or opening):
        return None
    old = deepcopy(previous or new_state())
    archive_result(old)
    base = deepcopy(previous['fields']) if active else empty()
    state = new_state()
    state.update(route=KIND,fields=deepcopy(base),revision=old['revision']+1,history=old['history'],
                 question=((old['question']+'\n' if active else '')+text)[-4000:],
                 messages=[*old['messages'][-38:],dict(role='user',content=text)])

    def reply(message,pending=False):
        if pending:
            state['clarification']=dict(prompt=message,choices=[],reason='원래 기록과 이번 요청의 배출 범위를 확인합니다.')
            state['view_request']='대화'
            if last:=previous.get('result'):
                state.update(result=last,result_revision=result_revision(previous))
        state['messages'].append(dict(role='assistant',content=message))
        return state

    try:
        numbers = {int(match[1] or match[2]):match[0] for match in RECORD.finditer(text)}
        if len(numbers)>1:
            return reply('배출 범위를 확인할 계산 기록을 한 건 골라 주세요.',True)
        number = next(iter(numbers),None)
        record = _saved(previous,active,number)
        if number is not None and record is None:
            return reply(f'이 대화에서 배출 범위를 확인할 계산 기록 #{number}을 찾지 못했습니다. 기록에서 해당 분석을 열어 주세요.',True)
        source = record['result']['document']['request'] if record else None
        if active and number is not None and record != _saved(previous,True,None):
            base = empty()
        regions = resources.get('regions',[])
        code,issue = resolve(text,regions)
        region_item = None
        if opening or code and is_region_reply(text,code,regions):
            if issue:
                return reply(str(issue),True)
            if code:
                if source and source['region']!=code:
                    return reply('열린 계산과 질문의 지역이 다릅니다. 해당 지역의 계산 기록을 열어 주세요.',True)
                if base['region'] and base['region']['code']!=code:
                    base=empty()
                name = next(row['name'] for row in regions if row['code']==code)
                base['region']=dict(code=code,name=name)
                region_item=dict(key='region',value=name,quote=text,label='검토 지역')
        if source:
            base['region']=dict(code=source['region'],name=source['region_name'])
        old_work = (previous.get('result') or {}).get('document',{}).get('work',{}) if active else {}
        fields,items = parse(text,base,focus,old_work.get('window'))
        if number is not None:
            items.append(dict(key='record',value=number,quote=numbers[number],label='열 대상 계산 기록'))
        if region_item:
            items.append(region_item)
        if not items:
            return None
        if config is not None:
            approved = select(text,items,'정책 후보의 범위, 배출계수 물질, 하역 작업량 조건, 원래 기록과 이번 변경을 구분하세요. 질문에 있는 입력만 확인하세요.',config)
            values = {row['key']:row['value'] for row in approved}
            state['interpreter']='compatible_llm'
            state['extraction']=dict(message=text,interpreter='compatible_llm',ai_updates=values,applied_fields=values,
                proposals=[dict(key=row['label'],value=row['value'],quote=row['quote'],status='accepted',
                                reason='자료 범위와 이번 입력을 원문에서 확인') for row in approved])
        result = build(fields,state['question'],record)
    except ProviderError as error:
        state['extraction']=dict(message=text,interpreter='llm_rejected',failure_code=error.code,ai_updates={},applied_fields={})
        return reply('이번 요청의 범위 또는 추가 입력을 확인하지 못했습니다. 바꾸려는 항목만 다시 알려주세요.',True)
    except ValueError as error:
        return reply(str(error),True)
    state.update(fields=fields,result=result,result_revision=state['revision'])
    return reply(result['summary'])
