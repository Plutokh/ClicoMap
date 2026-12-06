"""Collect verifiable road-cleaning trial inputs across follow-up turns."""

from copy import deepcopy
import re

from clicomap.planning.sweeping_trial import (
    COMMON_SCOPE, EVENT, MATCHED, MONITOR, WATER, WATER_CHOICE, WATER_PRICE_CHOICE, WINTER, missing, seoul_water_scope,
)
from clicomap.reporting.sweeping_trial import KIND, build

from .conversation_state import archive_result, result_revision
from .extraction_grounding import MONEY_NUM, NEG, number_value
from .provider import ProviderError
from .region_intake import is_region_reply
from .road_distance_range_question import _place
from .source_selection import select
from .sweeping_service_question import ATTACH, CONCENTRATION, NO, RANGE, RESET, SCALAR, YES


VACUUM = r'분진\s*흡입(?:차|\s*청소)?|진공\s*(?:청소|흡입)(?:차)?'
WATER_VEHICLE = r'물\s*청소(?:차)?|고압\s*살수(?:차)?'
MODE = {
    'winter':r'결빙|동파|대체\s*(?:운행|배차)|중지일',
    'monitor':r'청소\s*직후|지연\s*(?:관측|측정)|몇\s*시간.*(?:성과|지속)|대조\s*(?:구간|관측)',
    'compare':r'비교|운영비|재비산|감축|자체\s*배출',
}
USE_NET = r'(?:차량\s*운행에서\s*새로\s*생긴\s*배출[^.?!]{0,32}반영|(?:순\s*감축|자체\s*배출)[^.?!]{0,15}(?:포함|반영|계산|보여|보고|알려))'
WATER_REF = (r'(?:서울시|서울특별시)[^.?!]{0,18}매뉴얼[^.?!]{0,14}용수[^.?!]{0,18}'
             r'(?:적용|계산|써|사용|반영)')
WATER_REJECT = r'\s*(?:을|를)?\s*(?:하지\s*(?:마|않)|안\s*할|빼|제외|취소)'
WATER_PRICE_REF = (r'(?:서울(?:시|특별시)?\s*)?일반용\s*(?:유료\s*)?(?:상수도|아리수)'
                   r'[^.?!]{0,24}?(?:적용|계산|써|사용|반영|빼|제외|취소)')
WATER_LABELS = {'wash_km':r'물\s*청소\s*(?:실제\s*)?작업거리','wash_price':r'용수\s*(?:공급\s*)?단가'}
RAIN = r'비(?:가)?\s*그친\s*직후|강우\s*직후|강우\s*후\s*(?:제외|경과시간)'
RAIN_SWITCH = rf'(?:{RAIN})[^.?!]{{0,24}}(?:빼|제외)'
RAIN_CLEAR = rf'(?:{RAIN})[^.?!]{{0,24}}(?:포함|제외\s*(?:취소|하지\s*마)|빼지\s*마)'
RAIN_LABEL = r'강우\s*(?:직후\s*)?(?:제외\s*시간|제외\s*기준)|비가\s*그친\s*후'
PAIR_ID = re.compile(r'(?:비교\s*쌍|쌍|짝)\s*(?P<id>\d{4}-\d{2}-\d{2}|[1-9]\d{0,3})(?![\d.-])\s*(?:번)?\s*[:：]?')
MEASURES = {'air':'이동측정 배경 차감 PM10 농도','surface':'노면 침적 PM10 면적당 질량'}
MEASURE_LABELS = {
    'air':r'이동\s*측정(?:\s*(?:배경\s*차감|재비산))*\s*(?:PM\s*10)?\s*농도|배경\s*차감\s*PM\s*10',
    'surface':r'노면\s*(?:침적|퇴적)\s*(?:PM\s*10)?\s*(?:면적당\s*)?질량',
}
SURFACE = r'(?:g\s*/\s*m[²2]|g\s*/\s*㎡)'
SCOPE = r'같은\s*(?:노선\s*[·,、/]\s*거리\s*[·,、/]\s*작업\s*범위|노선과\s*거리\s*(?:및|와|과)\s*작업\s*범위)'
MATCH = r'같은\s*입경\s*[·,、/]\s*측정법\s*[·,、/]\s*시각\s*기준'
LATE = r'(?:지연\s*(?:관측|측정)\s*(?:시간)?|청소\s*후\s*지연\s*관측)'
WINTER_LABELS = {
    'planned':r'(?:계획|예정)\s*물\s*청소\s*일(?:수)?|물\s*청소\s*(?:계획|예정)\s*일(?:수)?',
    'blocked':r'(?:결빙\s*)?(?:물\s*청소\s*)?중지일(?:수)?|결빙\s*제한일(?:수)?',
    'dry':r'(?:중지일\s*중\s*)?흡입\s*(?:운행\s*)?가능(?:한\s*노면)?\s*일(?:수)?',
    'available':r'(?:중지일\s*중\s*)?대체\s*배차\s*가능일(?:수)?|배차\s*가능\s*일(?:수)?',
    'overlap':r'흡입\s*가능\s*[·,、/]\s*배차\s*동시\s*충족일|동시\s*(?:충족|가능|해당)\s*일(?:수)?|겹치는\s*날짜',
}
EVENT_LABELS = {
    f'{arm}_{key}':rf'(?:{prefix})\s*{word}'
    for arm,prefix in (('a',r'(?:분진\s*)?(?:흡입|진공)(?:\s*단독)?\s*안|A\s*안'),('b',r'(?:물\s*청소\s*)?병행\s*안|B\s*안'))
    for key,word in (('cost',r'(?:운영|운행)\s*비'),('mass',r'(?:직접\s*)?재비산\s*(?:PM\s*10\s*)?감축(?:량)?'),
                     ('rain',r'(?:강우\s*후\s*경과(?:시간)?|비가\s*그친\s*뒤)'),('extra',r'자체\s*PM\s*10\s*배출(?:량)?'))
}
MONITOR_LABELS = {
    key:re.escape(label).replace(r'\ ',r'\s*') for key,(label,_) in MONITOR.items()
}


def _values(text,label,unit,number=SCALAR,*,bare=False,tails=''):
    amount = rf'(?P<n>{number})\s*(?:{unit})(?![A-Za-z/])'
    matches = list(re.finditer(rf'(?:{label}){ATTACH}{amount}',text,re.I))
    if not matches and bare and (match:=re.fullmatch(amount+r'\s*(?:입니다|이요|예요|요)?[.?!]?',text,re.I)):
        matches.append(match)
    for match in matches:
        tail = text[match.end():]
        if re.match(NEG,tail):
            continue
        if re.match(RANGE,tail) and not (tails and re.match(tails,tail)):
            raise ValueError('한 항목에 적용할 값 하나를 알려주세요.')
        yield number_value(match['n']),match[0]


def _collect(text,mode,pending,fields,place,quote):
    rows = {}

    def put(key,value,word,label):
        if key in rows and rows[key]['value']!=value:
            raise ValueError(f'{label}에 적용할 값을 하나로 알려주세요.')
        rows[key] = dict(key=key,value=value,quote=word,label=label)

    def collect(key,label,pattern,unit,*,number=SCALAR,allow_tail=''):
        for value,word in _values(text,pattern,unit,number,bare=pending==(key,),tails=allow_tail):
            put(key,value,word,label)

    if place:
        put('place',place,quote,'대상 지역')
    if mode=='winter':
        for key,(label,unit) in WINTER.items():
            collect(key,label,WINTER_LABELS[key],unit)
    if mode=='monitor':
        for key,pattern in MEASURE_LABELS.items():
            if (m:=re.search(pattern,text,re.I)) and not re.match(NEG,text[m.end():]):
                put('measure',key,m[0],'관측 지표')
        collect('late_hours','청소 후 지연 관측 시간',LATE,'시간')
        if 'late_hours' not in rows and (m:=re.search(rf'(?P<n>{SCALAR})\s*시간\s*(?:뒤|후)',text)):
            if not re.match(NEG,text[m.end():]):
                put('late_hours',number_value(m['n']),m[0],'청소 후 지연 관측 시간')
        if (m:=re.search(MATCH,text)) and not re.match(NEG,text[m.end():]):
            put('matched',True,m[0],'전·직후·지연 관측 비교 조건')
        elif pending==('matched',) and (re.fullmatch(YES,text) or re.fullmatch(NO,text)):
            put('matched',bool(re.fullmatch(YES,text)),text,'전·직후·지연 관측 비교 조건')
        entered = set()
        for dimension,unit in (('air',CONCENTRATION),('surface',SURFACE)):
            for key,(label,_) in MONITOR.items():
                for value,word in _values(text,MONITOR_LABELS[key],unit,bare=pending==(key,) and fields.get('measure')==dimension):
                    put(key,value,word,label)
                    entered.add(dimension)
        measure = rows.get('measure',{}).get('value',fields.get('measure'))
        if len(entered)>1 or entered and measure not in (None,*entered):
            raise ValueError('농도와 면적당 질량은 단위가 다릅니다. 사용할 지표와 그 관측값을 각각 맞춰 주세요.')
        if entered and measure is None:
            raise ValueError('관측값을 적용하려면 이동측정 배경 차감 PM10 농도인지 노면 침적 PM10 질량인지 먼저 알려주세요.')
    if mode=='compare':
        if m:=re.search(WATER_REF,text):
            tail = re.match(rf'{WATER_REJECT}|{NEG}',text[m.end():])
            put('water_reference',not bool(tail),m[0]+(tail[0] if tail else ''),'서울시 과거 매뉴얼 용수 시나리오 이용')
        if m:=re.search(WATER_PRICE_REF,text):
            tail = re.match(rf'{WATER_REJECT}|{NEG}',text[m.end():])
            use_price = not (tail or m[0].endswith(('빼','제외','취소')))
            if use_price and not seoul_water_scope({'place':place or fields.get('place',{})}):
                raise ValueError('서울시 일반용 상수도 요율을 쓰려면 서울의 대상 자치구를 확인해 주세요.')
            put('water_price_reference',use_price,m[0]+(tail[0] if tail else ''),'서울시 일반용 상수도 참고 단가')
        if rows.get('water_reference',{}).get('value',fields.get('water_reference')):
            for key,(label,_) in WATER.items():
                cost = key=='wash_price'
                collect(key,label,WATER_LABELS[key],r'원\s*/\s*톤' if cost else 'km',number=MONEY_NUM if cost else SCALAR)
        for key,pattern,label in (('scope',SCOPE,COMMON_SCOPE),('net',USE_NET,'청소 차량 자체 PM10 차감')):
            if (m:=re.search(pattern,text)) and not re.match(NEG,text[m.end():]):
                put(key,True,m[0],label)
        if pending==('scope',) and (re.fullmatch(YES,text) or re.fullmatch(NO,text)):
            put('scope',bool(re.fullmatch(YES,text)),text,COMMON_SCOPE)
        if m:=re.search(RAIN_CLEAR,text):
            put('exclude_rain',False,m[0],'강우 직후 비교쌍 포함')
        elif m:=re.search(RAIN_SWITCH,text):
            put('exclude_rain',True,m[0],'강우 직후 비교쌍 제외')
        collect('rain_hours','강우 직후 제외시간',RAIN_LABEL,'시간',allow_tail=r'\s*미만')
        if 'rain_hours' in rows and 'exclude_rain' not in rows:
            put('exclude_rain',True,rows['rain_hours']['quote'],'강우 직후 비교쌍 제외')
        ids = list(PAIR_ID.finditer(text))
        if ids:
            portions = [(m['id'],text[m.end():end],text[m.start():end].strip()) for i,m in enumerate(ids)
                        for end in (ids[i+1].start() if i+1<len(ids) else len(text),)]
        elif any(re.search(label,text,re.I) for label in EVENT_LABELS.values()):
            existing = tuple(fields.get('events',{}))
            if len(existing)>1:
                raise ValueError('바꿀 짝의 번호를 붙여 주세요. 예를 들어 “짝 2 병행안 강우 후 경과 30시간”입니다.')
            portions = [(existing[0] if existing else '1',text,None)]
        else:
            portions = []
        for event,part,clause in portions:
            if '-' in event:
                from datetime import date

                try:
                    date.fromisoformat(event)
                except ValueError as error:
                    raise ValueError('비교쌍의 날짜는 실제 달력 날짜로 입력해 주세요.') from error
            for key,(label,unit) in EVENT.items():
                token = '(?:kg|㎏)' if unit=='kg' else unit
                for value,word in _values(part,EVENT_LABELS[key],token,MONEY_NUM if unit=='원' else SCALAR):
                    # The pair ID and any measured value must come from the entire original clause.
                    put(f'events.{event}.{key}',value,clause or word,f'짝 {event} {label}')
    return list(rows.values())


def try_respond(previous,text,regions,*,config=None):
    old = previous or {}
    active = old.get('route')==KIND and not re.search(RESET,text)
    detected = next((key for key,pattern in MODE.items() if re.search(pattern,text)),None)
    opening = bool(detected and re.search(VACUUM,text) and re.search(WATER_VEHICLE,text) and
                   re.search(r'시범\s*노선|번갈아|단독.{0,22}병행|흡입\s*안|청소만\s*하는\s*안',text))
    if not (active or opening):
        return None
    fields = deepcopy(old['fields']) if active else {}
    pending = tuple((old.get('pending_recheck') or {}).get('keys',())) if active else ()
    place,quote,issue = _place(text,regions)
    region_reply = place and (place.get('code') and is_region_reply(text,place['code'],regions)
                              or re.fullmatch(rf'(?:(?:대상\s*)?지역은\s*)?{re.escape(quote)}(?:입니다|로\s*변경)?[.!]?',text))
    winter_switch = re.search(r'결빙.*대체|물\s*청소.*못\s*하는.*(?:대체|겨울)',text)
    monitor_switch = re.search(r'(?:청소|측정)\s*직후.*(?:시간|성과|지연)|대조\s*구간.*(?:성과|지속)',text)
    if active and not opening and re.search(r'보일러|경유버스|산업\s*방지시설|육상전력|소각장',text):
        return None
    proposed_mode = detected if opening else ('winter' if winter_switch else 'monitor' if monitor_switch else
                                               'compare' if re.search(rf'{USE_NET}|{WATER_REF}|{WATER_PRICE_REF}',text) else fields['mode'])
    if proposed_mode!=fields.get('mode'):
        pending = ()
    if not (opening or region_reply or winter_switch or monitor_switch or re.search(rf'{USE_NET}|{WATER_REF}|{WATER_PRICE_REF}|{RAIN}|{RAIN_LABEL}|{SCOPE}|{MATCH}|{LATE}|{SCALAR}\s*시간\s*(?:뒤|후)',text)
            or PAIR_ID.search(text) or pending and (re.match(SCALAR,text) or re.fullmatch(YES,text) or re.fullmatch(NO,text))
            or any(re.search(pattern,text,re.I) for group in (WINTER_LABELS,EVENT_LABELS,MONITOR_LABELS,MEASURE_LABELS,WATER_LABELS) for pattern in group.values())):
        return None
    if not (opening or region_reply):
        place,quote,issue = None,None,None

    from .conversation import new_state

    saved = deepcopy(old or new_state())
    archive_result(saved)
    question = ((saved['question']+'\n추가 조건: ' if active else '')+text)[-4000:]
    state = new_state()
    state.update(route=KIND,fields=fields or {'mode':proposed_mode},revision=saved['revision']+1,history=saved['history'],
                 question=question,messages=[*saved['messages'][-38:],dict(role='user',content=text)])

    def finish(summary,keys=(),prompt=''):
        if prompt:
            choices = list(MEASURES.values()) if keys==('measure',) else ['네','아니요'] if keys in (('matched',),('scope',)) else []
            if keys==('events',) and not state['fields'].get('events') and not state['fields'].get('net'):
                choices.append(WATER_CHOICE)
            if keys==('wash_price',) and seoul_water_scope(state['fields']):
                choices.append(WATER_PRICE_CHOICE)
            state['clarification'] = dict(prompt=prompt,choices=choices,reason='비교쌍과 각 지표의 측정 범위를 확인합니다.')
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
        mode = fields.get('mode')
        saved_modes = deepcopy(fields.get('saved_modes',{})) if not changed_place else {}
        if mode and not changed_place:
            saved_modes[mode] = {key:value for key,value in fields.items() if key not in ('mode','place','saved_modes')}
        kept = saved_modes.pop(proposed_mode,{})
        if not changed_place and 'place' in fields:
            kept['place'] = fields['place']
        candidates = _collect(text,proposed_mode,pending,kept,place,quote)
        if not candidates and not (opening or proposed_mode!=fields.get('mode')):
            return hold((old.get('clarification') or {}).get('prompt') or '바꿀 항목, 값과 단위를 알려주세요.')
        updates = {r['key']:r['value'] for r in candidates}
        if 'measure' in updates and kept.get('measure') not in (None,updates['measure']):
            for key in MONITOR:
                kept.pop(key,None)
            kept.pop('matched',None)
        if proposed_mode=='monitor' and 'matched' not in updates and updates.keys()&{'late_hours',*MONITOR}:
            kept.pop('matched',None)
        if 'late_hours' in updates and kept.get('late_hours') not in (None,updates['late_hours']):
            kept.pop('treated_later',None)
            kept.pop('control_later',None)
        if proposed_mode=='winter' and 'overlap' not in updates and updates.keys()&{'blocked','dry','available'}:
            kept.pop('overlap',None)
        if 'wash_price' in updates or updates.get('water_reference') is False:
            updates.pop('water_price_reference',None)
            kept.pop('water_price_reference',None)
        elif updates.get('water_price_reference'):
            if not updates.get('water_reference',kept.get('water_reference')):
                raise ValueError('먼저 물청소 용수 참고량을 선택해 주세요. 현장에 적용할 단가만 별도로 넣을 수도 있습니다.')
            kept.pop('wash_price',None)
        for key,value in updates.items():
            if key.startswith('events.'):
                _,event,field = key.split('.')
                kept.setdefault('events',{}).setdefault(event,{})[field] = value
            else:
                kept[key] = value
        kept['mode'] = proposed_mode
        if saved_modes:
            kept['saved_modes'] = saved_modes
        confirmed = select(text,candidates,'도로청소의 쌍 번호, 물청소 결빙과 대체일, PM10 관측·질량 단위 및 강우 기준을 이번 원문에서 확인하세요.',
                           config) if config and candidates else []
        result = build(kept,question)
    except ProviderError as error:
        state['extraction'] = dict(message=text,interpreter='llm_rejected',failure_code=error.code,ai_updates={},applied_fields={})
        return hold('이번 입력의 AI 확인에 실패했습니다. 변경할 항목과 단위를 다시 알려주세요.')
    except (ValueError,OverflowError) as error:
        return hold(str(error))
    state.update(fields=kept,result=result)
    if confirmed:
        state['extraction'] = dict(message=text,interpreter='compatible_llm',ai_updates=updates,applied_fields=updates,
            proposals=[dict(key=r['key'],value=r['value'],quote=r['quote'],status='accepted',reason='원문과 단위 확인') for r in confirmed])
    return finish(result['summary'],*missing(kept,result['document']['work']))
