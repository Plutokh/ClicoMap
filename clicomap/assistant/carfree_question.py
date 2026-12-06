"""Ground car-free street comparisons and route-specific follow-up edits."""

from copy import deepcopy
import re

from clicomap.planning.carfree import KEYS, PERIODS, ROSTER, SCALARS
from clicomap.reporting.carfree import KIND, build, next_input

from .conversation_state import archive_result, result_revision
from .extraction_grounding import MONEY_NUM, NEG
from .flood_cleanup_question import _minutes
from .provider import ProviderError
from .region_intake import is_region_reply
from .road_distance_range_question import _place
from .source_selection import select
from .sweeping_service_question import ATTACH, CONCENTRATION, NO, RESET, YES
from .sweeping_trial_question import _values


POLICY = re.compile(r'차\s*없는\s*거리|차량\s*없는\s*거리|(?:주말|행사일)\s*보행전용')
MODES = {
    'monitor':r'상가\s*앞|구(?:\s*전체)?\s*측정소|관측\s*비교',
    'coverage':r'범위[^.?!]{0,18}(?:빠진|제외|도로\s*목록)|전체\s*도로|통제\s*도로\s*(?:목록|은|는|:)|우회\s*도로\s*(?:목록|은|는|:)',
    'bus':r'버스|(?:외곽|우회)[^.?!]{0,25}(?:정체|감속)',
    'schedule':r'일요일|토\s*[·・]\s*일|토요일|통제\s*시각|시범|운영\s*(?:일|시간)|통제비|준비비|예산|비용',
}
EXIT = re.compile(r'다른\s*정책|보일러|발전소|굴뚝|육상전력')
CHOICE = '2025년 8월 30일 대학로 공지의 시범 통제 시간 사용'
REFERENCE = re.compile(r'(?:대학로[^.?!]{0,32}(?:시범|통제|행사)\s*시간)[^.?!]{0,16}?(?:적용|사용|써|빼|제외|취소)')
REFERENCE_DAY = re.compile(r'(20\d{2})\s*년\s*(?:(\d{1,2})\s*월\s*(?:(\d{1,2})\s*일)?)?')
REFERENCE_REJECT = re.compile(r'\s*(?:을|를)?\s*(?:하지\s*(?:마|않)|안\s*할|빼|제외|취소)')
CONFIRM = '두 지점은 각각 같은 관측 위치를 유지했고, 입경·평균시간과 시행 전후 날짜·시간대를 맞췄습니다'
PAIRED = re.compile(r'(?:관측\s*위치(?:를)?\s*유지[^.?!]{0,50}(?:시행\s*전후|날짜|시간대)[^.?!]{0,30}맞|'
                    r'같은\s*지점\s*[·,/]\s*입경\s*[·,/]\s*평균시간\s*[·,/]\s*날짜\s*[·,/]\s*시간대\s*(?:확인|일치))')
NOT_PAIRED = re.compile(r'(?:관측\s*위치|평균\s*시간|날짜|시간대)(?:가|는|이)?\s*(?:다르|달랐|안\s*맞|맞지\s*않)')
CLOCK = r'(?:(?P<meridiem>오전|오후)\s*)?(?P<h>[0-9]{1,2})(?:\s*시(?:\s*(?P<m>[0-9]{1,2})\s*분)?|:(?P<mm>[0-9]{2}))'
DERIVED_CLOCK = {
    prefix:re.sub(r'\?P<(\w+)>',lambda m:'?P<'+prefix+'_'+m[1]+'>',CLOCK) for prefix in ('a','b')
}
SPAN = DERIVED_CLOCK['a']+r'\s*(?:~|∼|–|부터|에서)\s*'+DERIVED_CLOCK['b']
WINDOW_LABELS = {
    'pilot':r'시범(?:안|일)?(?:\s*(?:통제|운영))?(?:\s*시간)?',
    'sat':r'토요일(?:\s*(?:통제|운영))?(?:\s*시간)?',
    'sun':r'일요일(?:\s*(?:통제|운영))?(?:\s*시간)?',
    'both':r'(?:주말|토·일|토일|토·일\s*모두)(?:\s*(?:각각|공통))?(?:\s*(?:통제|운영))?(?:\s*시간)?',
}
LABELS = {
    'fixed':r'(?:공통\s*)?(?:1\s*회\s*)?준비비',
    'hour_cost':r'시간\s*당\s*(?:통제|운영)비',
    'hour_count':r'시간\s*당\s*(?:통제\s*)?대상\s*(?:통행|교통)량',
    'budget':r'예산(?:\s*(?:상한|한도))?',
    'bus_runs':r'(?:같은\s*비교\s*범위의\s*)?(?:공통\s*)?버스\s*(?:운행|통과)\s*횟수',
    **{f'bus_{phase}_{key}':rf'(?:버스\s*)?(?:통제|운영)\s*(?:{role})\s*{measure}'
       for phase,role in (('before',r'전'),('after',r'중|후'))
       for key,measure in (('km',r'(?:버스\s*)?(?:우회\s*)?(?:거리|길이)'),
           ('speed',r'(?:버스\s*)?(?:평균\s*)?속도'),('ef',r'(?:버스\s*)?NOx\s*(?:배출\s*)?계수'))},
    **{f'{site}_{phase}':rf'(?:{place})\s*(?:시행|통제|운영)?\s*(?:{role})\s*(?:PM\s*(?:2\.5|10)\s*)?(?:농도)?'
       for site,place in (('shop',r'상가\s*앞'),('district',r'구(?:\s*전체)?\s*측정소'))
       for phase,role in (('before',r'전'),('after',r'중|후'))},
}
UNITS = {'원/시간':r'원(?:\s*/\s*시간)?','대/시간':r'(?:대|건)(?:\s*/\s*시간)?',
         'km/h':r'(?:km\s*/\s*(?:h|시간)|킬로미터\s*/\s*시간)','km':r'km|킬로미터',
         'g/km':r'g\s*/\s*(?:대\s*[·⋅]?\s*)?km', 'µg/m³':CONCENTRATION, '회':r'회|번','원':'원'}


def _clock(values, prefix='', meridiem=None):
    group = {name:values[prefix+name] for name in ('h','m','mm','meridiem')}
    if meridiem and group['meridiem'] is None and group['mm'] is None and 1<=int(group['h'])<=11:
        group['meridiem'] = meridiem
    if group['h']=='24' and not group['meridiem'] and not int(group['m'] or group['mm'] or 0):
        return 1440
    return _minutes(group)


def _updates(text,mode,pending,place,quote,mode_match,opening):
    rows = {}

    def put(key,value,words,label):
        if key in rows and rows[key]['value']!=value:
            raise ValueError(label+'에 적용할 값을 하나로 알려주세요.')
        rows[key] = dict(key=key,value=value,quote=words,label=label)

    if place:
        put('place',place,quote,'대상 지역')
    if opening or mode_match:
        match = mode_match or opening
        put('mode',mode,match[0],'요청한 검토 범위')

    for key in KEYS[mode]:
        if key not in SCALARS:
            continue
        label,unit = SCALARS[key]
        kwargs = {'number':MONEY_NUM} if unit.startswith('원') else {}
        for value,words in _values(text,LABELS[key],UNITS[unit],bare=pending==(key,),**kwargs):
            put(key,value,words,label)

    if mode=='schedule':
        if match:=REFERENCE.search(text):
            tail = text[match.end():]
            rejection = REFERENCE_REJECT.match(tail) or re.match(NEG,tail)
            use = not (rejection or match[0].endswith(('빼','제외','취소')))
            left = max(text.rfind('.',0,match.start()),text.rfind('?',0,match.start()),text.rfind('\n',0,match.start()))+1
            dated = text[left:match.end()]
            if use and any(any(part is not None and int(part)!=correct
                               for part,correct in zip(stamp.groups(),(2025,8,30))) for stamp in REFERENCE_DAY.finditer(dated)):
                raise ValueError('연결한 대학로 행사 공지는 2025년 8월 30일입니다.')
            if not re.match(r'\s*(?:할까요|할\s*수\s*있|가능한|해도\s*되|\?)',tail):
                put('reference',use,dated+(rejection[0] if rejection else ''),'대학로 공지의 시범 운영 시간')
        for key,label in WINDOW_LABELS.items():
            match = re.search(rf'(?:{label}){ATTACH}{SPAN}',text)
            if not match and pending==(key,):
                match = re.fullmatch(SPAN+r'\s*(?:까지|입니다|예요|이요)?[.!]?',text)
            if match and not re.match(NEG,text[match.end():]):
                start = _clock(match,'a_')
                end = _clock(match,'b_', match['a_meridiem'] if match['a_meridiem']=='오후' else None)
                for day in ('sat','sun') if key=='both' else (key,):
                    put(day,[start,end],match[0],PERIODS[day]+' 통제 시각')
        if match:=re.search(rf'일요일(?:은|는|만)?\s*(?:통제\s*)?(?:종료(?:\s*상한)?\s*)?{ATTACH}{CLOCK}\s*(?:까지만|까지|상한|(?:에\s*)?(?:종료|마감|끝))',text):
            if not re.match(NEG,text[match.end():]):
                put('sun_cap',_clock(match),match[0],PERIODS['sun_cap'])
        if 'sun_cap' not in rows and (match:=re.search(rf'일요일\s*종료\s*상한{ATTACH}{CLOCK}',text)):
            put('sun_cap',_clock(match),match[0],PERIODS['sun_cap'])
    elif mode=='bus':
        for value,words in _values(text,r'버스\s*(?:전후|통제\s*전후)\s*공통\s*(?:거리|길이)',UNITS['km']):
            for side in ('before','after'):
                key = 'bus_'+side+'_km'
                put(key,value,words,SCALARS[key][0])
        if match:=re.search(r'NOx(?:\s*변화|\s*배출(?:량)?)?\s*(?:도|까지|를)?\s*(?:반영|계산|비교|알려)',text,re.I):
            put('want_nox',True,match[0],'버스 직접 NOx 비교 요청')
    elif mode=='monitor':
        particles = list(re.finditer(r'(?<![A-Za-z])PM\s*(?:2\.5|10)(?![\d.])',text,re.I))
        kinds = {re.sub(r'\s','',item[0]).upper() for item in particles}
        if len(kinds)>1:
            raise ValueError('농도 비교에 하나의 입경을 선택해 주세요. PM2.5와 PM10은 각각 계산합니다.')
        if particles:
            word = particles[-1][0]
            put('species',next(iter(kinds)),word,'비교할 입경')
        if match:=NOT_PAIRED.search(text):
            put('paired',False,match[0],'전후 관측 조건 불일치')
        elif (match:=PAIRED.search(text)) and not re.match(NEG,text[match.end():]):
            put('paired',True,match[0],'전후 비교 조건 확인')
        elif pending==('paired',) and (re.fullmatch(YES,text) or re.fullmatch(NO,text)):
            put('paired',bool(re.fullmatch(YES,text)),text,'전후 비교 조건 확인')
    elif mode=='coverage':
        for key,label in ROSTER.items():
            pattern = {'roads':r'(?:두\s*구역\s*)?전체\s*도로','closed':r'(?:실제\s*)?통제\s*도로','detours':r'(?:관측한\s*)?우회\s*도로'}[key]
            for match in re.finditer(rf'(?:{pattern})(?:\s*목록)?\s*(?:은|는|[:：])\s*([^.?!;:\n]+)',text):
                body = match[1].strip()
                if ':' in body or re.search(r'보여|계산|궁금|알려|어떻|목록|해주세요',body):
                    continue
                if body in ('없음','없습니다','없어요','0'):
                    values = []
                else:
                    values = [name.strip() for name in re.split(r'[,，、·/]+',body) if name.strip()]
                    if not values or any(not re.fullmatch(r'[\w -]{1,55}',name) for name in values):
                        raise ValueError(label+'의 도로명 또는 구간 ID를 쉼표로 나눠 주세요.')
                put(key,list(dict.fromkeys(values)),match[0],label)
    return rows


def try_respond(previous,text,regions,*,config=None):
    old = previous or {}
    active = old.get('route')==KIND and not re.search(RESET,text)
    opening = POLICY.search(text)
    found = next(((mode,match) for mode,pattern in MODES.items() if (match:=re.search(pattern,text))),None)
    if not (active or opening and found) or active and not opening and EXIT.search(text):
        return None
    before = deepcopy(old['fields']) if active else {}
    mode,mode_match = found if found else (before.get('mode','schedule'),None)
    if active and before['mode']=='schedule' and not opening and re.search(r'시간당\s*통제대상',text):
        mode,mode_match = 'schedule',None
    expected = tuple((old.get('pending_recheck') or {}).get('keys',())) if active and before['mode']==mode else ()
    location,quote,issue = _place(text,regions)
    place_only = location and location.get('code') and is_region_reply(re.sub(r'\s*변경(?=[.?!]?$)','',text),location['code'],regions)
    if not (opening or place_only or re.search(r'(?:대상\s*)?지역(?:은|을)\s',text)):
        location,quote,issue = None,None,None
    from .conversation import new_state

    saved = deepcopy(old or new_state())
    archive_result(saved)
    question = ((saved['question']+'\n추가 조건: ' if active else '')+text)[-4000:]
    state = new_state()
    state.update(route=KIND,fields=before or {'mode':mode},revision=saved['revision']+1,history=saved['history'],
                 question=question,messages=[*saved['messages'][-38:],dict(role='user',content=text)])
    def answer(message, keys=(), choices=(), *, prompt=None):
        if keys:
            state['pending_recheck'] = dict(keys=list(keys),prompt=prompt or message,origin='model_missing_input')
            state['clarification'] = dict(prompt=prompt or message,choices=list(choices),reason='같은 도로·시간·자료 범위에서만 계산합니다.')
        state['messages'].append(dict(role='assistant',content=message))
        return state

    def hold(message, keys, choices=()):
        if active and old.get('result'):
            state.update(result=old['result'],result_revision=result_revision(old))
        return answer(message,keys,choices)

    try:
        updates = _updates(text,mode,expected,location,quote,mode_match,opening)
        if not updates and not issue:
            return None
        if issue:
            return answer(str(issue),('place',))
        values = {key:item['value'] for key,item in updates.items()}
        fields = deepcopy(before)
        if 'place' in values and before.get('place') and values['place']!=before['place']:
            fields = {}
        if values.get('species') and fields.get('species') and values['species']!=fields['species']:
            for key in KEYS['monitor']:
                fields.pop(key,None)
        fields.update(values,mode=mode)
        selected = select(text,list(updates.values()),
            '차 없는 거리 검토에 명시된 범위와 값을 확인합니다. 시범·토·일 시각과 일요일 종료 상한은 별개입니다. '
            '버스 속도·거리·횟수, 농도 관측의 지점·전후 및 도로 목록의 범위를 서로 바꾸지 마세요.',config) if config is not None else []
        result = build(fields,question)
    except ProviderError as error:
        state['extraction'] = dict(message=text,interpreter='llm_rejected',failure_code=error.code,ai_updates={},applied_fields={})
        return hold('AI가 이번 조건을 모두 확인하지 못했습니다. 어떤 값을 적용할지 다시 알려주세요.',expected or tuple(updates))
    except ValueError as error:
        return hold(str(error),expected or ('conditions',))

    state.update(fields=fields,result=result)
    if selected:
        state['extraction'] = dict(message=text,interpreter='compatible_llm',ai_updates=values,applied_fields=values,
            proposals=[dict(key=item['key'],value=item['value'],quote=item['quote'],status='accepted',reason='원문 조건과 자료 범위 확인') for item in selected])
        state['interpreter'] = 'compatible_llm'
    keys,prompt = next_input(fields,result['document']['work'])
    if keys and 'pilot' in keys and (fields.get('place') or {}).get('code')=='11110':
        choices = (CHOICE,)
    elif keys==('paired',):
        choices = (CONFIRM,)
    else:
        choices = ()
    return answer(result['summary']+(' '+prompt if prompt else ''),keys,choices,prompt=prompt)
