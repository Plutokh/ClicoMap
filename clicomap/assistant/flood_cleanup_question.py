"""Ground flood cleanup alternatives and per-day follow-ups in the current turn."""

from copy import deepcopy
from datetime import date
import re

from clicomap.planning.flood_cleanup import CLOCKS, MATCHED, MODE_KEYS, OBSERVATION, SPECS, missing
from clicomap.reporting.flood_cleanup import KIND, build

from .conversation_state import archive_result, result_revision
from .extraction_grounding import MONEY_NUM, NEG, number_value
from .provider import ProviderError
from .region_intake import is_region_reply
from .road_distance_range_question import _place
from .source_selection import select
from .sweeping_service_question import ATTACH, CONCENTRATION, NO, RESET, SCALAR, YES
from .sweeping_trial_question import _values


FLOOD=r'침수(?:된|가|로|의)?|물에\s*잠긴|호우\s*뒤'
ROAD=r'도로|가로\s*청소|노면'
MODE={
    'weekly':r'(?:주간|주|일주일)\s*(?:일?평균|유효\s*일수)|결측일[^.!?]{0,18}(?:평균|유효)',
    'adjustment':r'강수[^.?!]{0,25}통행량|(?:배경|대조)[^.?!]{0,20}차감|기상[^.?!]{0,25}교통량',
    'collection':r'수거량[^.?!]{0,25}(?:첫날|추가|비례|늘리)|일별\s*수거',
    'cost':r'소요\s*비용|작업비|청소비|긴급\s*청소[^.?!]{0,40}비용|비용(?:을|도)?\s*(?:비교|다시|보여)',
}
PLAN_PAIR=(rf'(?P<a>{SCALAR})\s*일\s*(?:동안\s*)?(?:하는\s*)?(?:안\s*(?:과|와|대|/|,)|(?:대|vs|/))\s*'
           rf'(?P<b>{SCALAR})\s*일\s*(?:동안\s*)?(?:하는\s*)?(?:안|비교)')
CLOCK=(r'(?:(?P<meridiem>오전|오후)\s*)?(?P<h>[0-9]{1,2})(?:\s*시(?:\s*(?P<m>[0-9]{1,2})\s*분)?|:(?P<mm>[0-9]{2}))')
TIME_LABELS = {'reading_min':r'(?:첫날\s*)?(?:측정기|측정소|센서)\s*(?:측정\s*)?(?:시각|시간)',
               'work_min':r'(?:첫날\s*)?(?:실제\s*)?청소\s*(?:실제\s*)?시작\s*(?:시각|시간)'}
DATE=r'20\d{2}-\d{2}-\d{2}'
INDEX=re.compile(rf'(?<![\d.])(?:(?P<date>{DATE})(?![\d-])\s*[:：]?|(?P<day>[1-9][0-9]{{0,2}})\s*일차\s*[:：]?)')
WEEK_START=r'(?:주간?\s*집계\s*시작일|주\s*시작일)'
CONFIRM=r'같은\s*입경\s*[·,/]\s*평균시간과\s*동시간\s*대조'
LABELS = {
    'short':r'단기안\s*(?:작업일수|청소일수)?', 'long':r'연장안\s*(?:작업일수|청소일수)?',
    'day_cost':r'(?:두\s*안\s*공통\s*)?(?:하루|일당|1일)\s*(?:비용|작업비|운영비|청소비|청소\s*비용|작업\s*비용)',
    'fixed':r'(?:공통\s*)?(?:1회\s*)?출동\s*(?:비용|비)',
    'collection_days':r'수거량\s*(?:관측|집계)\s*(?:예정일|일수|기간)',
    'min_hours':r'(?:일평균\s*)?최소\s*유효시간', 'rain_max':r'강수(?:량)?\s*허용\s*(?:상한|기준)',
    'traffic_max':r'교통량\s*변화\s*허용(?:률|\s*기준)',
    'rain_pre':r'청소\s*전\s*강수량', 'rain_post':r'청소\s*후\s*강수량',
    **{f'{site}_{when}_{kind}':rf'(?:{name})\s*{side}\s*{measure}'
       for site,name in (('treated',r'청소\s*구간'),('control',r'대조\s*구간'))
       for when,side in (('pre','전'),('post','후'))
       for kind,measure in (('pm',r'PM\s*10(?:\s*농도)?'),('traffic',r'(?:교통|통행)\s*량'))},
}


def _minutes(m):
    hour=int(m['h'])
    minute=int(m['m'] or m['mm'] or 0)
    if minute>=60 or (not 1<=hour<=12 if m['meridiem'] else not 0<=hour<=23):
        raise ValueError('시각을 00:00–23:59 또는 오전·오후 시각으로 알려주세요.')
    if m['meridiem']:
        hour=hour%12+(12 if m['meridiem']=='오후' else 0)
    return hour*60+minute


def _collect(text,mode,pending,retained,place,quote):
    items={}
    if mode in ('weekly','adjustment') and re.search(r'PM\s*2\.5\s*(?:농도\s*)?(?:은|는|만|로|:|\d)',text,re.I):
        raise ValueError('이 검토의 관측 입력은 PM10입니다. 사용할 입경과 자료를 확인해 주세요.')

    def put(key,value,word,label):
        if key in items and items[key]['value']!=value:
            raise ValueError(label+'에 적용할 값을 하나로 확인해 주세요.')
        items[key]=dict(key=key,value=value,quote=word,label=label)

    if place:
        put('place',place,quote,'대상 지역')
    for key in MODE_KEYS[mode]:
        label,unit=SPECS[key]
        token={'µg/m³':CONCENTRATION}.get(unit,re.escape(unit))
        for value,word in _values(text,LABELS[key],token,MONEY_NUM if unit=='원' else SCALAR,bare=pending==(key,)):
            put(key,value,word,label)
    if mode in ('cost','collection'):
        for m in re.finditer(PLAN_PAIR,text):
            for key,value in zip(('short','long'),sorted((number_value(m['a']),number_value(m['b']))),strict=True):
                put(key,value,m[0],SPECS[key][0])
    if mode=='cost':
        if (m:=re.search(r'(?:별도\s*)?출동비(?:는|가|도)?\s*(?:하루\s*작업비에\s*)?(?:포함됐|포함되어\s*있|없)',text)) and not re.match(r'(?:지\s*않|지도\s*않)',text[m.end():]):
            put('fixed',0,m[0],SPECS['fixed'][0])
        for key,label in CLOCKS.items():
            matches=list(re.finditer(rf'(?:{TIME_LABELS[key]}){ATTACH}{CLOCK}',text))
            if not matches and pending==(key,) and (m:=re.fullmatch(CLOCK+r'\s*(?:입니다|이요|예요|요)?[.?!]?',text)):
                matches=[m]
            for m in matches:
                if not re.match(NEG,text[m.end():]):
                    put(key,_minutes(m),m[0],label)
    if mode=='adjustment':
        if (m:=re.search(CONFIRM,text)) and not re.match(NEG,text[m.end():]):
            if not re.match(r'\s*(?:인가요|인가|맞나요|\?)',text[m.end():]):
                put('matched',True,m[0],MATCHED)
        elif pending==('matched',) and (re.fullmatch(YES,text) or re.fullmatch(NO,text)):
            put('matched',bool(re.fullmatch(YES,text)),text,MATCHED)
    if mode not in ('collection','weekly'):
        return list(items.values())
    try:
        week=retained.get('week_start')
        start_token=None
        if mode=='weekly' and (m:=re.search(rf'(?:{WEEK_START}){ATTACH}(?P<day>{DATE})',text)):
            week=date.fromisoformat(m['day']).isoformat()
            start_token=m.start('day')
            put('week_start',week,m[0],'주간 집계 시작일')
        marks=[m for m in INDEX.finditer(text) if m.start()!=start_token and
               (m['day'] is not None or mode=='weekly')]
        for i,mark in enumerate(marks):
            end=marks[i+1].start() if i+1<len(marks) else len(text)
            part=text[mark.end():end]
            event=text[mark.start():end].strip()
            if mark['date'] and not week:
                raise ValueError('날짜로 입력하려면 같은 주의 시작일도 알려주세요.')
            day=int(mark['day']) if mark['day'] else (date.fromisoformat(mark['date'])-date.fromisoformat(week)).days+1
            if mode=='collection':
                for value,_ in _values(part.strip(),r'수거\s*(?:량|질량)',r'kg|㎏',bare=True):
                    put(f'collected.{day}',value,event,f'{day}일차 수거량')
            else:
                for field,expr,unit in (('pm',r'(?:일평균\s*)?PM\s*10',CONCENTRATION),('hours',r'유효시간','시간')):
                    for value,_ in _values(part,expr,unit):
                        put(f'daily.{day}.{field}',value,event,f'{day}일차 '+OBSERVATION[field][0])
            if re.match(r'\s*(?:관측|수거량)?\s*(?:결측|누락|자료\s*없)',part):
                put(f'clear.{day}',True,event,f'{day}일차 결측')
    except ValueError as error:
        if 'day is out of range' in str(error) or 'month must be' in str(error):
            raise ValueError('실제 달력 날짜인지 확인해 주세요.') from error
        raise
    return list(items.values())


def _apply(fields,updates,mode):
    if 'week_start' in updates and fields.get('week_start') not in (None,updates['week_start']):
        fields.pop('daily',None)
    if 'matched' not in updates and any(key.startswith(('treated_','control_','rain_pre','rain_post')) for key in updates):
        fields.pop('matched',None)
    for key,value in updates.items():
        parts=key.split('.')
        if parts[0]=='clear':
            group='collected' if mode=='collection' else 'daily'
            if any(k==f'{group}.{parts[1]}' or k.startswith(f'{group}.{parts[1]}.') for k in updates):
                raise ValueError('같은 일차의 관측값과 결측 표기 중 하나를 선택해 주세요.')
            fields.get(group,{}).pop(parts[1],None)
        elif parts[0]=='collected':
            fields.setdefault('collected',{})[parts[1]]=value
        elif parts[0]=='daily':
            fields.setdefault('daily',{}).setdefault(parts[1],{})[parts[2]]=value
        else:
            fields[key]=value
    fields['mode']=mode
    return fields


def try_respond(previous,text,regions,*,config=None):
    old=previous or {}
    active=old.get('route')==KIND and not re.search(RESET,text)
    detected=next((key for key,pattern in MODE.items() if re.search(pattern,text,re.I)),None)
    opening=detected and re.search(FLOOD,text) and re.search(ROAD,text)
    if not (active or opening):
        return None
    fields=deepcopy(old['fields']) if active else {}
    prior_mode=fields.get('mode')
    switch=detected and re.search(r'따로|다시|돌아가|비용을\s*보|수거량.*(?:보|얼마|알려)|주\s*평균|판단하려|강수.*감안|비교해',text)
    mode=detected if opening or switch else prior_mode
    pending=tuple((old.get('pending_recheck') or {}).get('keys',())) if active and mode==prior_mode else ()
    if active and not opening and re.search(r'보일러|경유버스|육상전력|발전소|산업\s*방지시설',text):
        return None
    place,quote,issue=_place(text,regions)
    region_reply=place and (place.get('code') and is_region_reply(text,place['code'],regions) or
                  re.fullmatch(rf'(?:(?:대상\s*)?지역은\s*)?{re.escape(quote)}\s*(?:입니다|로\s*변경)?[.!]?',text))
    relevant=opening or detected or region_reply or INDEX.search(text) or re.search(rf'{CONFIRM}|{WEEK_START}|{PLAN_PAIR}',text)
    if not (relevant or pending and (re.match(SCALAR,text) or re.fullmatch(CLOCK+r'[.?!]?',text) or re.fullmatch(YES,text) or re.fullmatch(NO,text))
            or any(re.search(expr,text) for expr in (*LABELS.values(),*TIME_LABELS.values()))):
        return None
    if not (opening or region_reply):
        place,quote,issue=None,None,None

    from .conversation import new_state

    saved=deepcopy(old or new_state())
    archive_result(saved)
    question=((saved['question']+'\n추가 조건: ' if active else '')+text)[-4000:]
    state=new_state()
    state.update(route=KIND,fields=fields or {'mode':mode},revision=saved['revision']+1,history=saved['history'],question=question,
                 messages=[*saved['messages'][-38:],dict(role='user',content=text)])

    def finish(summary,keys=(),prompt=''):
        if prompt:
            state['clarification']=dict(prompt=prompt,choices=[MATCHED] if keys==('matched',) else [],reason='날짜·시각과 같은 범위의 비용·관측을 확인합니다.')
            if keys:
                state['pending_recheck']=dict(keys=list(keys),prompt=prompt,origin=KIND)
        state['messages'].append(dict(role='assistant',content='\n\n'.join(filter(None,(summary,prompt)))))
        return state

    def hold(prompt):
        if active and old.get('result'):
            state.update(result=old['result'],result_revision=result_revision(old))
        return finish('기존 적용값을 유지했습니다.' if active else '',pending,prompt)

    try:
        if issue:
            return hold(str(issue))
        moved=place and fields.get('place') not in (None,place)
        drafts=deepcopy(fields.get('flood_modes',{})) if not moved else {}
        if prior_mode and not moved:
            drafts[prior_mode]={key:value for key,value in fields.items() if key not in ('place','mode','flood_modes')}
        retained=drafts.pop(mode,{})
        if 'place' in fields and not moved:
            retained['place']=fields['place']
        if mode=='collection' and 'cost' in drafts:
            for key in ('short','long'):
                if key in drafts['cost']:
                    retained.setdefault(key,drafts['cost'][key])
        candidates=_collect(text,mode,pending,retained,place,quote)
        if not candidates and not (opening or mode!=prior_mode):
            return hold((old.get('clarification') or {}).get('prompt') or '일차 또는 작업비와 단위를 입력해 주세요.')
        updates={r['key']:r['value'] for r in candidates}
        proposed=_apply(retained,updates,mode)
        if drafts:
            proposed['flood_modes']=drafts
        confirmed=select(text,candidates,'긴급 청소의 별개 작업안, 측정/청소 시각, 일차와 측정 단위 및 강수·교통 범위를 원문 그대로 대조하세요.',
                         config) if config and candidates else []
        result=build(proposed,question)
    except ProviderError as error:
        state['extraction']=dict(message=text,interpreter='llm_rejected',failure_code=error.code,ai_updates={},applied_fields={})
        return hold('입력을 AI에서 확인하지 못했습니다. 적용할 값과 단위를 다시 알려주세요.')
    except (ValueError,OverflowError) as error:
        return hold(str(error))

    state.update(fields=proposed,result=result)
    if confirmed:
        state['extraction']=dict(message=text,interpreter='compatible_llm',ai_updates=updates,applied_fields=updates,
            proposals=[dict(key=r['key'],value=r['value'],quote=r['quote'],status='accepted',reason='원문과 단위 확인') for r in confirmed])
    return finish(result['summary'],*missing(proposed,result['document']['work']))
