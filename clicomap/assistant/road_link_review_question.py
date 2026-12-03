"""Choose grounded link geometry, observation dates and traffic scenario inputs."""

from copy import deepcopy
from datetime import date
import re

from clicomap.planning.road_link_review import ALIGNMENT, AP42, COMMON_AXIS, CORRIDORS, DATE_FIELDS, MATCHED_MASS, MODE_KEYS, SILT_FIXED, SPECS, missing
from clicomap.reporting.road_link_review import KIND, build

from .conversation_state import archive_result, result_revision
from .extraction_grounding import NEG, number_value
from .provider import ProviderError
from .region_intake import is_region_reply
from .road_distance_range_question import _place
from .source_selection import select
from .sweeping_service_question import ATTACH, NO, RESET, SCALAR, YES
from .sweeping_trial_question import _values


CORRIDOR_RE = {'a':r'통근\s*로', 'b':r'화물(?:차)?(?:\s*통행)?\s*로'}
ALL_LANES = r'(?:회당\s*)?(?:해당\s*방향\s*)?전체\s*차로\s*(?:를|를\s*모두)?\s*청소|청소\s*(?:범위\s*)?(?:모든|전체)\s*차로'
SAME_DATE = r'(?:공통|동일(?:한)?|같은)\s*(?:관측\s*)?날짜[^.?!]{0,22}(?:맞춰|비교|써|사용|선택|적용|만)|날짜를\s*맞춰'
MODE = {
    'alignment':r'(?:청소\s*(?:구간|경로).{0,35}센서|센서.{0,35}청소\s*(?:구간|경로)).{0,30}(?:겹치|거리표|겹침|거리.*맞)',
    'lane':r'화물차(?:\s*통행)?(?:을|를)?[^.!?]{0,18}(?:한|1개|특정)\s*차로|차로[^.!?]{0,15}화물차\s*집중',
    'decompose':r'청소(?:로|와|의)?[^.!?]{0,36}통행량\s*변화|(?:청소|실트)\s*(?:효과|기여).{0,26}교통\s*(?:효과|기여)',
    'compare':r'청소(?:\s*(?:횟수|회차)|\s*작업량)|두\s*도로\s*(?:비교|청소)',
}
POINT = rf'(?P<lo>{SCALAR})\s*(?:m\s*)?(?:[~～∼–—-]|에서|부터)\s*(?P<hi>{SCALAR})\s*m(?![A-Za-z²])'
DAY = r'\d{4}-\d{2}-\d{2}'
DAY_LIST = rf'{DAY}(?:\s*(?:[,·/]|와|과|및)\s*{DAY})*'
PHRASES = {
    'axis':r'(?:같은|동일한)\s*도로\s*[·,/와]\s*(?:같은\s*)?방향\s*[·,/과]\s*(?:같은\s*)?거리표\s*원점',
    'matched_mass':r'공통\s*날짜\s*[·,/와]\s*청소\s*작업\s*범위의\s*직접\s*PM\s*10\s*질량',
    'ap42':r'건조\s*포장\s*도로[^.!?]{0,22}AP\s*-?\s*42[^.!?]{0,20}적용|AP\s*-?\s*42[^.!?]{0,22}건조\s*포장\s*도로[^.!?]{0,20}적용',
    'same_silt':r'(?:노면\s*)?실트(?:부하)?[^.!?]{0,14}(?:같은\s*값으로\s*)?(?:고정|동일하게\s*유지)|청소\s*없이\s*실트\s*유지',
}
COMPARE_LABELS = {'length':r'(?:도로\s*)?길이','lanes':r'(?:대상\s*방향\s*)?전체\s*차로(?:\s*수)?',
                  'clean_lanes':r'(?:회당\s*같은\s*길이를\s*)?청소(?:할|한)?\s*차로(?:\s*수)?',
                  'mass':r'(?:공통\s*날짜\s*)?(?:직접\s*)?PM\s*10\s*감축(?:량)?'}
LABELS = {
    'passes':r'(?:두\s*도로\s*)?(?:공통\s*)?청소\s*(?:횟수|회차)|각각|둘\s*다',
    **{f'{side}_{key}': f'(?:{road})\\s*(?:{pattern})' for side,road in CORRIDOR_RE.items() for key,pattern in COMPARE_LABELS.items()},
    'length':r'(?:대상\s*)?차로\s*길이', 'light_weight':r'경량차\s*평균\s*(?:운행)?\s*중량',
    'heavy_weight':r'화물차\s*평균\s*(?:운행)?\s*중량',
    **{f'{side}_{key}': f'(?:{when})\\s*(?:{pattern})' for side,when in (('before',r'기준|변경\s*전(?!체)'),('after',r'변경(?!\s*전(?!체))|적용\s*후'))
       for key,pattern in (
           ('light',r'(?:차로\s*)?경량차\s*(?:통과(?:\s*대수)?)?'),('heavy',r'(?:차로\s*)?화물차\s*(?:통과(?:\s*대수)?)?'),
           ('silt',r'(?:노면\s*)?(?:실트부하|실트)'),('speed',r'평균\s*속도'),
           ('weight',r'(?:전체\s*)?(?:차군\s*)?평균(?:운행)?\s*중량'),('vkt',r'(?:교통\s*)?주행량|VKT'))},
}
EXTRA = {
    'clean_span':r'청소\s*(?:구간|경로)(?:\s*거리표)?', 'sensor_span':r'(?:교통량\s*)?센서\s*(?:대표\s*)?구간(?:\s*거리표)?',
    'a_dates':CORRIDOR_RE['a']+r'\s*(?:관측|측정)\s*(?:일|날짜)',
    'b_dates':CORRIDOR_RE['b']+r'\s*(?:관측|측정)\s*(?:일|날짜)',
}
UNITS = {'차로':r'차로|개\s*차로', 'g/m²':r'g\s*/\s*(?:m[²2]|㎡)', 'km/h':r'km\s*/\s*(?:h|시간)|kmh',
         '톤':r'톤|t(?![A-Za-z])', '대·km':r'대\s*[·ㆍ⋅*·-]?\s*km|VKT'}


def _collect(text,mode,pending,place,location_quote):
    changes = {}

    def set_value(key,value,quote,label):
        if key in changes and changes[key]['value']!=value:
            raise ValueError(f'{label}에 적용할 값을 하나로 알려주세요.')
        changes[key] = dict(key=key,value=value,quote=quote,label=label)

    if place:
        set_value('place',place,location_quote,'대상 지역')
    for key in MODE_KEYS[mode]:
        label,unit = SPECS[key]
        for value,word in _values(text,LABELS[key],UNITS.get(unit,re.escape(unit)),bare=pending==(key,)):
            set_value(key,value,word,label)
    for key in {'alignment':('axis',),'compare':('matched_mass',),'decompose':('ap42',),'lane':('ap42','same_silt')}[mode]:
        if match:=re.search(PHRASES[key],text,re.I):
            if re.match(r'\s*(?:인가요|인지|맞나요|일까요|할\s*수\s*있|\?)',text[match.end():]):
                continue
            neg = re.match(rf'{NEG}|\s*(?:하지\s*(?:마|않)|확인\s*전|아직)',text[match.end():])
            set_value(key,not bool(neg),match[0]+(neg[0] if neg else ''),key)
        elif pending==(key,) and (re.fullmatch(YES,text) or re.fullmatch(NO,text)):
            set_value(key,bool(re.fullmatch(YES,text)),text,key)
    if mode=='compare':
        if word:=re.search(SAME_DATE,text):
            set_value('same_dates',True,word[0],'공통 관측 날짜만 비교')
        for side,road in CORRIDOR_RE.items():
            if (m:=re.search(rf'(?:{road})\s*{ALL_LANES}',text)) and not re.match(NEG,text[m.end():]):
                set_value(side+'_all_lanes',True,m[0],CORRIDORS[side]+' 회당 해당 방향 전체 청소')
        for key,label in DATE_FIELDS.items():
            for order in re.finditer(rf'(?:{EXTRA[key]}){ATTACH}(?P<dates>{DAY_LIST})',text):
                if re.match(r'\s*(?:부터|까지|[~–]|에서\s*\d{4})',text[order.end():]):
                    raise ValueError('기간의 모든 날을 관측했다고 가정할 수 없습니다. 실제 관측일을 구분해서 알려주세요.')
                try:
                    parsed = sorted({date.fromisoformat(day).isoformat() for day in re.findall(DAY,order['dates'])})
                except ValueError as error:
                    raise ValueError(label+'에 실제 달력 날짜를 입력해 주세요.') from error
                set_value(key,parsed,order[0],label)
    if mode=='alignment':
        for key,label in ALIGNMENT.items():
            matched = list(re.finditer(rf'(?:{EXTRA[key]}){ATTACH}{POINT}',text))
            if not matched and pending==(key,) and (bare:=re.fullmatch(POINT+r'\s*(?:입니다|이요|요)?[.?!]?',text)):
                matched = [bare]
            for m in matched:
                if not re.match(NEG,text[m.end():]):
                    set_value(key,[number_value(m['lo']),number_value(m['hi'])],m[0],label)
    if mode in ('lane','decompose'):
        species = list(re.finditer(r'(?<![A-Za-z])PM\s*(?:2\.5|10)(?![\d.])',text,re.I))
        if len({re.sub(r'\s','',m[0]).upper() for m in species})==1:
            last = species[-1]
            if not re.match(NEG,text[last.end():]):
                set_value('species',re.sub(r'\s','',last[0]).upper(),last[0],'입경')
    return list(changes.values())


def _apply(fields,updates,mode):
    if mode=='compare':
        changed = {key for key,value in updates.items() if fields.get(key) not in (None,value)}
        if changed&{*DATE_FIELDS,'passes'}:
            for side in CORRIDORS:
                fields.pop(side+'_mass',None)
            fields.pop('matched_mass',None)
        for side in CORRIDORS:
            switch_scope = bool(updates.get(side+'_all_lanes') and side+'_clean_lanes' in fields
                                or side+'_clean_lanes' in updates and fields.get(side+'_all_lanes'))
            if changed&{f'{side}_{key}' for key in ('length','lanes','clean_lanes','all_lanes')} or switch_scope:
                fields.pop(side+'_mass',None)
                fields.pop('matched_mass',None)
            if side+'_clean_lanes' in updates and side+'_all_lanes' not in updates:
                fields.pop(side+'_all_lanes',None)
            if side+'_all_lanes' in updates:
                if side+'_clean_lanes' in updates:
                    raise ValueError('실제 청소 차로 수와 전체 차로 청소 중 한 방식을 선택해 주세요.')
                fields.pop(side+'_clean_lanes',None)
    if mode=='lane':
        if updates.get('same_silt') and 'after_silt' in updates:
            raise ValueError('실트부하 고정과 변경 실트 입력 중 하나를 선택해 주세요.')
        if updates.get('same_silt'):
            fields.pop('after_silt',None)
        if 'after_silt' in updates:
            fields.pop('same_silt',None)
    return {**fields,**updates,'mode':mode}


def try_respond(previous,text,regions,*,config=None):
    old = previous or {}
    active = old.get('route')==KIND and not re.search(RESET,text)
    detected = next((key for key,pattern in MODE.items() if re.search(pattern,text,re.I|re.S)),None)
    opening = detected and all(re.search(road,text) for road in CORRIDOR_RE.values())
    if not (active or opening):
        return None
    fields = deepcopy(old['fields']) if active else {}
    switch = detected in ('alignment','lane','decompose') or detected=='compare' and re.search(r'다시|돌아가',text)
    mode = detected if opening or active and switch else fields['mode']
    pending = tuple((old.get('pending_recheck') or {}).get('keys',())) if active and fields.get('mode')==mode else ()
    place,quote,issue = _place(text,regions)
    region_reply = place and (place.get('code') and is_region_reply(text,place['code'],regions)
                  or re.fullmatch(rf'(?:(?:대상\s*)?지역은\s*)?{re.escape(quote)}\s*(?:입니다|로\s*변경)?[.!]?',text))
    if active and not opening and re.search(r'보일러|경유버스|육상전력|발전소|산업\s*방지시설',text):
        return None
    relevant = detected or re.search(SAME_DATE,text) or region_reply or (pending and (re.match(SCALAR,text) or re.fullmatch(YES,text) or re.fullmatch(NO,text)))
    if not relevant and not any(re.search(p,text,re.I) for p in (*LABELS.values(),*PHRASES.values(),*EXTRA.values(),r'전체\s*차로\s*청소|PM\s*(?:10|2\.5)')):
        return None
    if not (opening or region_reply):
        place,quote,issue = None,None,None

    from .conversation import new_state

    saved = deepcopy(old or new_state())
    archive_result(saved)
    question = ((saved['question']+'\n추가 조건: ' if active else '')+text)[-4000:]
    state = new_state()
    state.update(route=KIND,fields=fields or {'mode':mode},revision=saved['revision']+1,history=saved['history'],
                 question=question,messages=[*saved['messages'][-38:],dict(role='user',content=text)])

    def finish(summary,keys=(),prompt=''):
        if prompt:
            choices = {'axis':[COMMON_AXIS], 'matched_mass':[MATCHED_MASS], 'ap42':[AP42]}.get(keys[0],[]) if keys else []
            state['clarification'] = dict(prompt=prompt,choices=choices,reason='구간과 날짜가 확인된 입력만 해당 계산에 사용합니다.')
            if keys:
                state['pending_recheck'] = dict(keys=list(keys),prompt=prompt,origin=KIND)
        state['messages'].append(dict(role='assistant',content='\n\n'.join(filter(None,(summary,prompt)))))
        return state

    def hold(prompt):
        if active and old.get('result'):
            state.update(result=old['result'],result_revision=result_revision(old))
        return finish('기존 적용값을 유지했습니다.' if active else '',pending,prompt)

    try:
        if issue:
            return hold(str(issue))
        changed_place = place and fields.get('place') not in (None,place)
        drafts = deepcopy(fields.get('road_modes',{})) if not changed_place else {}
        if fields.get('mode') and not changed_place:
            drafts[fields['mode']]={key:value for key,value in fields.items() if key not in ('mode','place','road_modes')}
        retained = drafts.pop(mode,{})
        if 'place' in fields and not changed_place:
            retained['place'] = fields['place']
        items = _collect(text,mode,pending,place,quote)
        if not items and not (opening or mode!=fields.get('mode')):
            return hold((old.get('clarification') or {}).get('prompt') or '바꿀 조건과 단위를 알려주세요.')
        updates = {r['key']:r['value'] for r in items}
        proposed = _apply(retained,updates,mode)
        if drafts:
            proposed['road_modes'] = drafts
        evidence=(old.get('result') or {}).get('document',{}).get('source_snapshot',{}) if active and not changed_place else {}
        confirmed = select(text,items,'두 도로 또는 차로를 구분하고 거리·날짜·차로 수·주행량·중량·실트의 원문과 단위를 확인하세요.',
                           config) if config and items else []
        result = build(proposed,question,paved_reference=evidence.get('paved_reference'))
    except ProviderError as error:
        state['extraction'] = dict(message=text,interpreter='llm_rejected',failure_code=error.code,ai_updates={},applied_fields={})
        return hold('이번 입력의 AI 확인에 실패했습니다. 해당 도로와 적용할 값·단위를 다시 알려주세요.')
    except (ValueError,OverflowError) as error:
        return hold(str(error))
    state.update(fields=proposed,result=result)
    if confirmed:
        state['extraction'] = dict(message=text,interpreter='compatible_llm',ai_updates=updates,applied_fields=updates,
            proposals=[dict(key=p['key'],value=p['value'],quote=p['quote'],status='accepted',reason='원문과 단위 확인') for p in confirmed])
    return finish(result['summary'],*missing(proposed,result['document']['work']))
