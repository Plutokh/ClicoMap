"""Ground truck queue inputs in the words of the current turn."""

from copy import deepcopy
import re

from clicomap.planning.port_truck_queue import COUNTS, SPECIES, SPECS, missing
from clicomap.reporting.port_truck_queue import KIND, build

from .conversation_state import archive_result, result_revision
from .extraction_grounding import NEG, NUM, number_value
from .provider import ProviderError
from .region_intake import is_region_reply, resolve
from .shore_cost_boundary_question import ATTACH, TAIL
from .source_selection import select


CHOICES = {
    'cargo_per_visit_same': '방문당 화물량이 같다고 가정',
    'no_shift': '다른 부두·인근 도로로 이동·우회 없음',
    'public_wait': 'BPA 신선대·감만 대기시간을 참고값으로 적용',
}
UNITS = {'건': r'(?:건|회|대)(?!\s*/)', '%': r'%|퍼센트', '분': r'분(?:/건)?(?!\s*/)',
         'g/시간': r'g\s*/\s*(?:시간|h)', 'g/km': r'g\s*/\s*km', 'km': r'km(?!\s*/)'}
NAMES = {
    'base_trips': r'기준\s*(?:부두\s*)?(?:트럭\s*)?방문\s*(?:건수|횟수)',
    'book_trips': r'(?:예약안|예약\s*후|대안)\s*(?:전체\s*)?방문\s*(?:건수|횟수)',
    'trip_growth': r'(?:트럭\s*)?방문\s*(?:건수|횟수)(?:의)?\s*(?:증감|증가|감소)율',
    'load_growth': r'(?:방문당|(?:차량|트럭)\s*(?:한\s*대|1\s*대)?당|대당)\s*(?:평균\s*)?(?:적재량|화물량)(?:의)?\s*(?:증감|증가|감소)율',
    'book_wait': r'(?:예약안|예약\s*후|대안)\s*대기\s*시간',
    'book_idle': r'(?:예약안|예약\s*후|대안)\s*(?:실제\s*)?공회전(?:\s*시간)?',
    'base_idle': r'기준\s*(?:실제\s*)?공회전(?:\s*시간)?',
    'idle_share': r'정차\s*[·ㆍ와+]\s*엔진\s*가동\s*비중|대기\s*중\s*실제\s*공회전\s*비중',
    'divert_count': r'(?:다른\s*부두\s*)?전환\s*(?:방문\s*)?건수|다른\s*부두로\s*(?:돌려보낸|보낸)\s*(?:차량|트럭)',
}
PORT = r'부두|부산항|창원항|마산항|항만|터미널|게이트'
TRUCK = r'화물차|트럭|대기\s*차량|컨테이너\s*차량'
QUEUE = r'대기|공회전|줄을\s*(?:섰|서|섭)'
SITE_CHANGE = r'(?:검토|대상|기준)\s*부두(?:를|는|가)?\s*(?:바꿔|변경)|다른\s*부두(?:를|로)\s*(?:검토|분석)'
RESET = r'새\s*(?:질문|대화)|처음부터'
RELEVANT = r'공회전|예약|대기|부두|우회|화물량|적재량|물동량|전원공급|배출계수|방문'
OBSERVE = r'게이트.{0,19}(?:기록|시각|자료).{0,23}(?:만|알\s*수|추정|공회전)'
SPLIT = r'(?:옮겨간|이동한|넘겨준|전가된).{0,18}(?:영향|배출|분리)|부두\s*안.{0,27}인근\s*도로|구간별\s*배출'
DIVERSION = r'다른\s*부두로\s*(?:돌려보낸|넘겨준|보낸|전환한)\s*(?:차량|트럭)(?:도|이|가)?\s*(?:있(?:어요|습니다|다)?|발생)'
PAIR = rf'대기\s*시간(?:은|이|을)?\s*(?P<base>{NUM})\s*분\s*(?:에서|→|->)\s*(?P<book>{NUM})\s*분'
LOAD = r'(?:방문\s*(?:한\s*건\s*)?당|(?:차량|트럭)\s*(?:한\s*대|1\s*대)?\s*당|대당)\s*(?:평균\s*)?(?:적재량|화물량)'
GROWTH = rf'(?P<target>{LOAD}|물동량|트럭\s*방문(?:\s*(?:건수|횟수))?|방문\s*(?:건수|횟수))(?:은|는|이|가|을|를)?\s*(?P<value>{NUM})\s*(?:%|퍼센트)\s*(?P<direction>늘|증가|줄|감소)'
CASE_IDLE_SHARE = re.compile(rf'(?P<case>기준|예약안|예약(?:제)?\s*후|대안)(?:에서는|에는|은|는)?\s*'
                             rf'대기(?:\s*시간)?\s*중\s*(?P<value>{NUM})\s*(?:%|퍼센트)\s*'
                             r'(?:만|를|를\s*실제|에만)?\s*(?:공회전|엔진(?:을|이)?\s*(?:켭|켜|가동))')


def _items(text, pending):
    changes = {}

    def add(key, value, quote, label=None):
        if key in changes and changes[key]['value'] != value:
            raise ValueError((label or SPECS[key][0])+'을 한 값으로 확인해 주세요.')
        changes[key] = dict(key=key,value=value,quote=quote,label=label or SPECS[key][0])

    for key,(label,unit) in SPECS.items():
        pattern = NAMES.get(key,re.escape(label).replace(r'\ ',r'\s*'))
        expr = rf'(?P<value>{"[+]?" if key in ("trip_growth","cargo_growth","load_growth") else ""}{NUM})\s*(?:{UNITS[unit]})'
        matches = list(re.finditer(rf'(?:{pattern}){ATTACH}{expr}',text,re.I))
        if not matches and pending == (key,):
            if match := re.fullmatch(expr+r'\s*(?:입니다|이요|요|로)?[.!?]?',text,re.I):
                matches.append(match)
        if not matches and re.search(rf'(?:{pattern}){ATTACH}[+-]?\d',text,re.I):
            raise ValueError(f'{label}의 단위는 {unit}입니다. 단위를 확인해 주세요.')
        for match in matches:
            if re.match(NEG,text[match.end():]):
                continue
            if re.match(TAIL,text[match.end():]):
                raise ValueError(label+'을 한 값으로 알려주세요.')
            value = number_value(match['value'])
            add(key,int(value) if key in COUNTS and value.is_integer() else value,match[0])
    if match := re.search(PAIR,text):
        if not re.match(rf'(?:{NEG})|(?:\s*(?:으)?로\s*(?:줄|바뀌|변경되)지\s*않)',text[match.end():]):
            for key,group in (('base_wait','base'),('book_wait','book')):
                add(key,number_value(match[group]),match[0])
    for match in re.finditer(GROWTH,text):
        if re.match(r'(?:지|하지)\s*않',text[match.end():]):
            continue
        if match['value'].startswith('-'):
            raise ValueError('증가·감소 방향과 증감률의 부호를 한 가지 방식으로 알려주세요.')
        target = match['target']
        key = 'cargo_growth' if target=='물동량' else 'load_growth' if re.fullmatch(LOAD,target) else 'trip_growth'
        add(key,number_value(match['value'])*(-1 if match['direction'] in ('줄','감소') else 1),match[0])
    for match in CASE_IDLE_SHARE.finditer(text):
        if not re.match(r'\s*(?:하지|지)\s*않',text[match.end():]):
            key = 'base_idle_share' if match['case']=='기준' else 'book_idle_share'
            add(key,number_value(match['value']),match[0])
    if match := re.search(DIVERSION,text):
        add('diversion_known',True,match[0],'다른 부두로 전환한 차량 있음')
    for key,phrase in CHOICES.items():
        if match := re.search(re.escape(phrase),text):
            tail = re.match(r'\s*(?:하지\s*않|하지\s*말|안\s*함|제외|취소)',text[match.end():])
            add(key,not bool(tail),match[0]+(tail[0] if tail else ''),phrase)
    if match := re.search(r'방문당\s*화물량(?:은|이)?\s*(?:그대로|동일|같습니다|같아요)',text):
        tail = re.match(r'\s*(?:하지|이지|가)\s*않',text[match.end():])
        add('cargo_per_visit_same',not bool(tail),match[0]+(tail[0] if tail else ''),CHOICES['cargo_per_visit_same'])
    if matches := list(re.finditer(r'(?<![a-z])(?:NOx|PM\s*2\.5|PM\s*10|CO2|CO)(?![a-z])',text,re.I)):
        tag = lambda word: next(p for p in SPECIES if p.upper()==re.sub(r'\s+','',word).upper())
        readings = [tag(match[0]) for match in matches]
        if len(set(readings)) > 1:
            if re.search(r'말고|대신|아니라',text) and len(readings)==2:
                add('species',readings[-1],text,'배출물질')
            else:
                raise ValueError('먼저 비교할 배출물질을 한 가지 알려주세요.')
        else:
            add('species',readings[0],matches[0][0],'배출물질')
    return list(changes.values())


def try_respond(previous,text,regions,*,config=None):
    old = previous or {}
    active = old.get('route')==KIND and not re.search(RESET,text)
    opening = all(re.search(pattern,text,re.I) for pattern in
                  (PORT,TRUCK,QUEUE,r'예약|게이트|부두\s*(?:밖|안|내부)|공회전|줄을'))
    if not (active or opening):
        return None
    if not opening and re.search(r'보일러|야적|연마|지게차|선내|보조엔진|육상전력|내일.{0,10}농도',text):
        return None
    from .conversation import new_state

    saved = deepcopy(old or new_state())
    fields = saved['fields'].copy() if active else {}
    pending = tuple((old.get('pending_recheck') or {}).get('keys',())) if active else ()
    question = ((saved['question']+'\n추가 조건: ' if active else '')+text)[-4000:]
    archive_result(saved)
    state = new_state()
    state.update(route=KIND,fields=fields,revision=saved['revision']+1,history=saved['history'],
                 question=question,messages=[*saved['messages'][-38:],dict(role='user',content=text)])

    def reply(content,keys=(),prompt=''):
        if prompt:
            choices = list(SPECIES) if keys==('species',) else []
            if 'trip_growth' in keys and 'cargo_growth' in state['fields']:
                choices.append(CHOICES['cargo_per_visit_same'])
            if 'divert_count' in keys and not state['fields'].get('diversion_known'):
                choices.append(CHOICES['no_shift'])
            if 'base_idle' in keys and not state['fields'].get('base_wait'):
                choices.append(CHOICES['public_wait'])
            state['clarification'] = dict(prompt=prompt,choices=choices,reason='같은 기간·차량 범위에서 대기, 엔진 가동, 전환을 확인합니다.')
        if keys:
            state['pending_recheck'] = dict(keys=list(keys),prompt=prompt,origin=KIND)
        state['messages'].append(dict(role='assistant',content='\n\n'.join(filter(None,(content,prompt)))))
        return state

    def hold(message):
        if active and old.get('result'):
            state.update(result=old['result'],result_revision=result_revision(old))
        return reply('',pending,message)

    try:
        items = _items(text,pending)
        region,issue = resolve(text,regions)
        changwon = re.search(r'(?<![가-힣])창원시',text)
        if region and (opening or is_region_reply(text,region,regions) or '지역은' in text):
            name = next(row['name'] for row in regions if row['code']==region)
            items.append(dict(key='region',value=name,quote=text,label='대상 지역'))
        elif changwon and (opening or re.fullmatch(r'(?:지역은\s*)?(?:경남\s*)?창원시(?:입니다|요)?[.\s]*',text)):
            if '창원시' not in fields.get('region',''):
                items.append(dict(key='region',value='창원시',quote=changwon[0],label='대상 지역'))
        elif issue and '지역은' in text:
            return hold(str(issue))
        elif region and active and re.search(r'대상\s*(?:지역|부두)',text):
            return hold('검토 지역과 부두를 함께 확인해 주세요.')
        if match := re.search(SITE_CHANGE,text):
            items.append(dict(key='new_site',value=True,quote=match[0],label='기준 부두 변경'))
        if match := re.search(r'부두\s*(?P<zone>밖|내부|안)\s*(?:의\s*)?(?:도로에\s*줄|대기\s*구간(?:을|이|으로|은))',text):
            items.append(dict(key='zone',value='부두 밖 원래 대기구간' if match['zone']=='밖' else '부두 안 원래 대기구간',
                              quote=match[0],label='비교할 기존 대기 위치'))
        mode = fields.get('mode','compare')
        if re.search(OBSERVE,text):
            mode = 'evidence'
        elif re.search(SPLIT,text):
            mode = 'split'
            if part := re.search(r'부두\s*안.{0,27}인근\s*도로',text):
                items.append(dict(key='include_inside',value=True,quote=part[0],label='부두 안과 인근 도로 분리'))
        elif re.search(r'BPA|신선대|감만|공개\s*(?:실측|실적)',text,re.I) and re.search(r'보여|어떤|알려|있나',text):
            mode = 'public'
        elif any(row['key'] in ('trip_growth','cargo_growth','load_growth','base_wait','book_wait') for row in items):
            mode = 'growth' if not active or mode not in ('compare','split') else mode
        elif mode in ('evidence','public') and items:
            mode = 'compare'
        if mode != fields.get('mode'):
            items.append(dict(key='mode',value=mode,quote=text,label='질문의 계산 또는 근거 목적'))
        if not items:
            return hold('비교할 대기·공회전·전환 조건과 수치 단위를 알려주세요.') if re.search(RELEVANT,text) else None
        edits = {row['key']:row['value'] for row in items}
        if edits.pop('new_site',False) or ('region' in edits and fields.get('region') not in (None,edits['region'])
                                           and not (fields['region']=='창원시' and '창원시' in edits['region'])):
            fields = {key:value for key,value in fields.items() if key in ('region','mode')}
        if 'zone' in edits and fields.get('zone') not in (None,edits['zone']):
            fields = {key:value for key,value in fields.items() if key in ('region','mode')}
        if edits.get('species',fields.get('species')) != fields.get('species'):
            fields = {key:value for key,value in fields.items() if key not in ('idle_factor','road_factor')}
        if edits.get('diversion_known') or edits.get('divert_count',0)>0 or edits.get('adjacent_idle',0)>0:
            if edits.get('no_shift'):
                raise ValueError('이동·우회가 없다는 조건과 전환 차량 또는 인근 도로 공회전이 함께 있습니다.')
            fields.pop('no_shift',None)
        if edits.get('no_shift'):
            fields = {key:value for key,value in fields.items() if key not in
                      ('diversion_known','divert_count','divert_idle','detour_km','road_factor','adjacent_idle')}
            if any(edits.get(key,0)>0 for key in ('divert_count','divert_idle','detour_km','adjacent_idle')):
                raise ValueError('이동·우회가 없다는 조건과 추가 활동을 함께 적용할 수 없습니다.')
        if edits.get('public_wait'):
            for key in ('base_wait','book_wait'):
                fields.pop(key,None)
            if {'base_wait','book_wait'} & edits.keys():
                raise ValueError('현장 대기시간과 BPA 공개 참고값 중 어느 쌍을 적용할까요?')
        if {'base_wait','book_wait'} & edits.keys():
            fields.pop('public_wait',None)
        if ('trip_growth' in edits or 'cargo_growth' in edits and fields.get('cargo_per_visit_same')) and 'book_trips' not in edits:
            fields.pop('book_trips',None)
        if 'book_trips' in edits and 'trip_growth' not in edits:
            fields.pop('trip_growth',None)
        if 'load_growth' in edits and edits.get('cargo_per_visit_same') and edits['load_growth']!=0:
            raise ValueError('방문당 적재량이 일정하다는 가정과 적재량 증감률 중 하나를 알려주세요.')
        if 'load_growth' in edits and 'cargo_per_visit_same' not in edits:
            fields.pop('cargo_per_visit_same',None)
        if edits.get('cargo_per_visit_same') and 'load_growth' not in edits:
            fields.pop('load_growth',None)
        for key in ('base_idle','book_idle'):
            if key+'_share' in edits and key not in edits:
                fields.pop(key,None)
        proposed = {'mode':mode,**fields,**edits}
        accepted = select(text,items,'항만 화물차의 대기시간과 실제 공회전을 구분하세요. 전체 물동량, 트럭 방문 건수, 방문당 적재량은 각각 다른 입력입니다. '
                           '기준의 공회전 비중과 예약안의 공회전 비중을 구분하세요. 다른 부두 전환과 우회는 배출 경계에 반영합니다. '
                           '전원공급은 전체 방문당 실제 엔진을 끈 시간을 의미합니다.',config) if config is not None else []
        result = build(proposed,question)
    except ProviderError as error:
        state['extraction'] = dict(message=text,interpreter='llm_rejected',failure_code=error.code,ai_updates={},applied_fields={})
        return hold('이번 입력은 AI 확인을 통과하지 못했습니다. 바꿀 항목과 수치·단위를 알려주세요.')
    except (ValueError,OverflowError) as error:
        return hold(str(error))
    state.update(fields=proposed,result=result)
    if accepted:
        applied = {item['key']:item['value'] for item in accepted}
        state['extraction'] = dict(message=text,interpreter='compatible_llm',ai_updates=applied,applied_fields=applied,
                                   proposals=[dict(key=row['key'],value=row['value'],quote=row['quote'],status='accepted',
                                                   reason='원문의 조건·값·단위를 대조') for row in accepted])
    return reply(result['summary'],*missing(proposed,result['document']['work']))
