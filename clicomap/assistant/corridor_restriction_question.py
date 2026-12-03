"""Ground road-restriction dates, traffic observations and response assumptions."""

from copy import deepcopy
from datetime import date
import re

from clicomap.planning.corridor_restriction import DIRECTIONS, SCALARS, assess
from clicomap.reporting.corridor_restriction import KIND, build, next_input

from .conversation_state import archive_result, result_revision
from .extraction_grounding import NEG, number_value
from .provider import ProviderError
from .region_intake import is_region_reply
from .road_distance_range_question import _place
from .source_selection import select
from .sweeping_service_question import ATTACH, RESET, SCALAR


ROAD = re.compile(r'테헤란로|(?:해당\s*)?(?:도로|단일\s*링크|교차로)\s*(?:의\s*)?(?:한\s*)?(?:구간|센서)|도로\s*한\s*곳')
ROAD_NAME = r'[가-힣A-Za-z0-9]+(?:대로|로|길)'
ROAD_CORRECTION = re.compile(rf'(?P<old>{ROAD_NAME})(?:이|가|은|는)?\s*(?:아니라|말고|대신)\s*'
                             rf'(?P<new>{ROAD_NAME})\s*(?:쪽|한\s*구간)?\s*'
                             r'(?:이에요|예요|입니다|(?:으로|로)\s*(?:봐\s*줘요?|바꿔\s*줘요?|검토해\s*줘요?))?(?=\s*(?:[.,?!]|$))')
GRADE = re.compile(r'(?:배출가스\s*)?5\s*등급')
RULE = re.compile(r'(?:통행|운행)\s*(?:규제|제한|금지|못\s*하게)|차량.{0,25}제한')
OBSERVATION_REVIEW = re.compile(r'(?:센서|검지기|교통량).{0,30}(?:고장|결측|누락|유효일|관측일)|관측(?:일|값)?.{0,16}(?:기준|비교|복사)')
EXIT = re.compile(r'친환경\s*보일러|사업장.{0,12}(?:가동|방지시설)|도로\s*청소|육상전력|다른\s*정책')
DAY = r'20\d{2}(?:-\d{1,2}-\d{1,2}|\s*년\s*\d{1,2}\s*월\s*\d{1,2}\s*일)'
FIRST_DAYS = re.compile(r'(20\d{2})\s*년\s*(\d{1,2})\s*월\s*(?:의\s*)?(?:첫|처음)\s*(한|두|세|네|\d{1,2})\s*(?:개\s*)?(?:평일|영업일)')
PREFERRED_DAYS = re.compile(r'(?<!\d)(?:(?P<year>20\d{2})\s*년\s*)?(?P<month>1[0-2]|0?[1-9])\s*월\s*(?:중\s*)?평일\s*'
                            r'(?:(?P<count>\d{1,2})\s*일|(?P<words>하루|이틀|사흘|나흘))')
DATES = re.compile(rf'(?:실제\s*)?(?:시행일|실시일|제한일)(?:은|는|:)?\s*(?P<days>{DAY}(?:\s*(?:,|·|와|과|및)\s*{DAY})*)')
OBS = re.compile(rf'(?P<day>{DAY})\s*(?:의|에는|은|는|:)?\s*(?:관측\s*|기준\s*|전체\s*)?(?:(?:통행|교통)량\s*(?:은|는|:)?\s*)?'
                 rf'(?:(?P<value>{SCALAR})\s*대|(?P<miss>결측|기록\s*없(?:음|어요)?|센서\s*고장))')
TIME = re.compile(r'(?<!\d)(?P<am1>오전|오후)?\s*(?P<first>\d{1,2})\s*(?:시(?:\s*(?P<m1>\d{1,2})\s*분)?|:(?P<c1>\d{2}))'
                  r'\s*(?:~|～|–|-|에서|부터)\s*(?P<am2>오전|오후)?\s*(?P<last>\d{1,2})\s*(?:시(?:\s*(?P<m2>\d{1,2})\s*분)?|:(?P<c2>\d{2}))')
PCT = rf'({SCALAR})\s*(?:%|퍼센트)'
PAIR = re.compile(rf'준수율\s*(?:이|은|는|을|:)?\s*{PCT}\s*(?:에서|→|와|과|대비|vs\.?)\s*{PCT}',re.I)
DETOUR_CHANGE = re.compile(rf'우회\s*거리(?:가|는|를)?\s*({SCALAR})\s*km\s*(늘|증가|줄|감소|단축)',re.I)
HISTORY_CHOICE = '선릉역 D-42의 2025년 1월 공개 교통량을 과거 참고값으로 사용'
HISTORY = re.compile(r'(?:선릉역|D-?42).{0,48}(?:교통량|통행량).{0,22}(?:참고값|대용값|기준).{0,10}(?:사용|적용)|(?:공개|과거)\s*교통량.{0,18}(?:참고값|대용값).{0,12}(?:사용|적용)',re.I)
EXEMPTIONS = re.compile(r'(?:긴급\s*(?:자동)?차량|통학\s*(?:차량|차|버스)|장애인\s*차량|저공해\s*조치\s*차량)'
                        r'(?:[^.!?]{0,40}?)(?:는|은|을|를)?\s*면제(?!\s*비중)')
LABELS = {
    'traffic_total':r'(?:시행\s*기간\s*(?:의\s*)?(?:전체|합계)|전체\s*기간\s*(?:의\s*)?전체)\s*(?:통행|교통)량',
    'grade_pct':r'(?:전체\s*통행\s*중\s*)?5\s*등급\s*(?:차량|통행)?\s*(?:비중|비율)',
    'exempt_pct':r'(?:5\s*등급\s*(?:통행\s*)?중\s*)?면제\s*(?:통행\s*)?(?:비중|비율)',
    'eligible_total':r'(?:시행\s*기간\s*)?면제\s*(?:제외|를\s*뺀)\s*5\s*등급\s*(?:대상\s*)?통행량',
    'compliance':r'(?:기준안\s*)?준수율', 'after_compliance':r'(?:변경안|변경)\s*준수율',
    'cancel_pct':r'(?:준수\s*(?:차량|통행)\s*중\s*)?(?:미운행|운행\s*취소)\s*(?:비중|비율)',
    'detour_pct':r'(?:준수\s*(?:차량|통행)\s*중\s*)?우회\s*(?:비중|비율)',
    'segment_km':r'(?:원래\s*|규제\s*|제한\s*)구간\s*(?:길이|거리)',
    'detour_km':r'(?:기준안|기준|기존)\s*우회\s*(?:구간\s*)?(?:길이|거리)',
    'original_ef':r'(?:원래|기준|제한)\s*(?:구간\s*)?(?:5\s*등급\s*)?NOx\s*(?:배출\s*)?계수',
    'detour_ef':r'우회\s*(?:구간\s*)?(?:5\s*등급\s*)?NOx\s*(?:배출\s*)?계수',
}
UNITS = {'%':r'%|퍼센트', '대':r'대|건', 'km':r'km|킬로미터', 'g/km':r'g\s*/\s*km'}


def _iso(text):
    if '-' in text:
        return date(*map(int,text.split('-'))).isoformat()
    return date(*map(int,re.findall(r'\d+',text))).isoformat()


def _preferred_days(text):
    matches=list(PREFERRED_DAYS.finditer(text))
    if len(matches)!=1:
        return None
    match=matches[0]
    days=int(match['count']) if match['count'] else {'하루':1,'이틀':2,'사흘':3,'나흘':4}[match['words']]
    if not 1<=days<=31:
        raise ValueError('희망 시행일 수를 1~31일 사이로 입력해 주세요.')
    value=dict(month=int(match['month']),days=days)
    if match['year']:
        value['year']=int(match['year'])
    return value,match[0]


def _updates(text, place, quote, pending):
    updates = {}

    def put(key,value,words,label):
        if key in updates and updates[key]['value']!=value:
            raise ValueError(label+'에 적용할 값을 하나로 알려주세요.')
        updates[key] = dict(key=key,value=value,quote=words,label=label)

    if place:
        put('place',place,quote,'대상 지역')
    named = re.search(r'(?:대상|규제)\s*도로(?:는|을|:)?\s*([가-힣A-Za-z0-9]+(?:\s*[가-힣0-9]+)?(?:로|길))(?=\s*(?:입니다|이에요|[.,?!]|$))',text)
    if corrections:=list(ROAD_CORRECTION.finditer(text)):
        for correction in corrections:
            put('corridor',correction['new'],correction['new'],'대상 도로 범위')
    elif named:
        put('corridor',named[1],named[0],'대상 도로 범위')
    elif road:=ROAD.search(text):
        put('corridor',road[0],road[0],'대상 도로 범위')
    if grade:=GRADE.search(text):
        put('grade',5,grade[0],'대상 차량 등급')
    if match:=FIRST_DAYS.search(text):
        count = {'한':1,'두':2,'세':3,'네':4}.get(match[3],match[3])
        put('first_workdays',[int(match[1]),int(match[2]),int(count)],match[0],'공휴일 제외 첫 평일')
    elif preferred:=_preferred_days(text):
        put('preferred_days',preferred[0],preferred[1],'희망 시행 월과 평일 수')
    if match:=DATES.search(text):
        if re.match(r'\s*(?:부터|에서|~|∼|–|까지)',text[match.end():]):
            raise ValueError('기간 안의 모든 날을 시행일로 가정할 수 없습니다. 실제 시행일을 쉼표로 나누어 알려주세요.')
        put('dates',[_iso(day) for day in re.findall(DAY,match['days'])],match[0],'직접 지정한 시행일')
    if match:=TIME.search(text):
        start,end = (int(match[key]) for key in ('first','last'))
        start_period,end_period = match['am1'],match['am2'] or match['am1']
        if (any(int(match[key] or 0) for key in ('m1','m2','c1','c2'))
                or any(period and not 1<=hour<=12 for hour,period in ((start,start_period),(end,end_period)))):
            raise ValueError('지점별 시간 자료와 맞춰 24시간제의 정각 범위를 알려주세요.')
        def hour(value,period):
            return value if not period else value%12 + 12*(period=='오후')
        put('hours',[hour(start,start_period),hour(end,end_period)],match[0],'시행 시간대')
    for key,word in DIRECTIONS.items():
        if match:=re.search(re.escape(word).replace(r'\ →\ ',r'\s*(?:→|->|에서)\s*'),text):
            if not re.match(NEG,text[match.end():]):
                put('direction',key,match[0],'통행 방향')
    for key,pattern in (('toward_posco',r'포스코사거리\s*방향'),('toward_seolleung',r'선릉역\s*방향')):
        if match:=re.search(pattern,text):
            if not re.match(NEG,text[match.end():]):
                put('direction',key,match[0],'통행 방향')
    if match:=re.search(r'(?:공개|과거)\s*(?:교통량|참고값).{0,8}(?:빼|제외|적용하지|사용하지)',text):
        put('history',False,match[0],'과거 참고값 적용 해제')
    elif match:=HISTORY.search(text):
        if not re.match(r'\s*(?:할\s*수\s*있|해도\s*(?:되|괜찮)|가능한|할까요|\?)',text[match.end():]):
            source = '선릉역' in text or re.search(r'D-?42',text,re.I)
            if source and not re.match(NEG,text[match.end():]):
                if explicit:=re.search(r'(20\d{2})\s*년\s*(\d{1,2})\s*월',match[0]):
                    if tuple(map(int,explicit.groups()))!=(2025,1):
                        raise ValueError('연결된 선릉역 원장은 2025년 1월입니다. 이 자료를 선택할지, 다른 기간의 원장을 적용할지 알려주세요.')
                put('history',True,match[0],'TOPIS 선릉역 운영일 과거 참고')
    if match:=EXEMPTIONS.search(text):
        if not re.match(NEG,text[match.end():]):
            put('exemption_note',match[0],match[0],'가정한 면제 차량 유형')
    observations = {}
    for match in OBS.finditer(text):
        day = _iso(match['day'])
        value = None if match['miss'] else number_value(match['value'])
        if value is not None and not value.is_integer():
            raise ValueError('일별 관측값은 정수 대수로 알려주세요.')
        value = None if value is None else int(value)
        if day in observations and observations[day]!=value:
            raise ValueError('같은 날에는 통행량 한 값 또는 결측 중 하나만 적용할 수 있습니다.')
        observations[day] = value
        put('obs.'+day,value,match[0],'같은 시간·방향의 일별 통행량')
    pair = PAIR.search(text)
    if pair:
        for key,group in (('compliance',1),('after_compliance',2)):
            put(key,number_value(pair[group]),pair[0],SCALARS[key][0])
    for key,pattern in LABELS.items():
        label,unit = SCALARS[key]
        for match in re.finditer(rf'(?<![\w])(?:{pattern}){ATTACH}({SCALAR})\s*(?:{UNITS[unit]})',text,re.I):
            if re.match(NEG,text[match.end():]) or pair and match.start()<pair.end() and match.end()>pair.start():
                continue
            if re.match(r'\s*(?:~|∼|에서|또는|이상|이하)',text[match.end():]):
                raise ValueError(label+'의 적용값을 하나로 알려주세요.')
            put(key,number_value(match[1]),match[0],label)
    if len(pending)==1 and pending[0] in SCALARS and pending[0] not in updates:
        key = pending[0]
        label,unit = SCALARS[key]
        if match:=re.fullmatch(rf'({SCALAR})\s*(?:{UNITS[unit]})(?:입니다|이요|요)?[.!]?',text):
            put(key,number_value(match[1]),match[0],label)
    if match:=re.search(rf'변경안\s*우회거리\s*(?:변화|증감|증가){ATTACH}({SCALAR})\s*km',text):
        put('extra_km',number_value(match[1]),match[0],SCALARS['extra_km'][0])
    if match:=DETOUR_CHANGE.search(text):
        value = number_value(match[1])
        if value<0:
            raise ValueError('우회거리가 몇 km 늘거나 줄었는지 양수로 알려주세요.')
        put('extra_km',value if match[2] in ('늘','증가') else -value,match[0],SCALARS['extra_km'][0])
    if match:=re.search(r'우회\s*(?:경로|거리)(?:는|가|를)?\s*(?:그대로|동일|유지)',text):
        put('same_detour',True,match[0],'변경안이 같은 우회경로 사용')
    if match:=OBSERVATION_REVIEW.search(text):
        put('review_observations',True,match[0],'관측 결측과 유효일 검토')
    return updates


def _apply(before,updates):
    relevant = set(updates)
    if {'dates','first_workdays'}<=relevant:
        raise ValueError('시행일 직접 지정과 월의 첫 평일 조건에서 한 가지를 선택해 주세요.')
    location_changed = ('place' in updates and before.get('place') and before['place']!=updates['place']
                        or 'corridor' in updates and before.get('corridor') and before['corridor']!=updates['corridor'])
    changed = {key for key in ('dates','first_workdays','hours','direction') if key in updates and key in before and updates[key]!=before[key]}
    remove = set()
    if location_changed:
        remove.update((*SCALARS,'history','observations','direction','hours','exemption_note','same_detour'))
        if 'place' in updates and 'corridor' not in updates:
            remove.add('corridor')
    elif changed or 'dates' in relevant and 'first_workdays' in before or 'first_workdays' in relevant and 'dates' in before:
        remove.update(('traffic_total','eligible_total','observations','grade_pct','exempt_pct'))
    if 'exemption_note' in updates and before.get('exemption_note')!=updates['exemption_note']:
        remove.update(('eligible_total','exempt_pct'))
    if 'dates' in relevant:
        remove.add('first_workdays')
    if 'first_workdays' in relevant:
        remove.add('dates')
    if 'extra_km' in relevant:
        remove.add('same_detour')
    if 'same_detour' in relevant:
        remove.add('extra_km')
    fields = {key:value for key,value in before.items() if key not in remove}
    fields.update({key:value for key,value in updates.items() if not key.startswith('obs.')})
    if relevant & {'dates','first_workdays'}:
        fields.pop('preferred_days',None)
    if observations:={key[4:]:value for key,value in updates.items() if key.startswith('obs.')}:
        fields['observations'] = {**fields.get('observations',{}),**observations}
        if 'traffic_total' not in relevant:
            fields.pop('traffic_total',None)
            if 'eligible_total' not in relevant:
                fields.pop('eligible_total',None)
    fields['teheran'] = fields.get('corridor')=='테헤란로' and (fields.get('place') or {}).get('code')=='11680'
    if fields.get('history') and not fields['teheran']:
        raise ValueError('이 공개 교통량 원장은 서울 강남구 테헤란로의 선릉역 D-42 지점에 한해 적용합니다.')
    return fields


def try_respond(previous,text,regions,*,config=None):
    old = previous or {}
    active = old.get('route')==KIND and not re.search(RESET,text)
    prior_question=old.get('question','')
    prior_fields=old.get('fields',{})
    handoff=(old.get('route')=='comparison' and not re.search(RESET,text) and ROAD_CORRECTION.search(text)
             and GRADE.search(prior_question) and RULE.search(prior_question))
    opening = (ROAD.search(text) or ROAD_CORRECTION.search(text)) and GRADE.search(text) and (RULE.search(text) or re.search(r'준수율|우회|센서',text))
    if not (active or opening or handoff) or active and not opening and EXIT.search(text):
        return None
    place,quote,issue = _place(text,regions)
    place_text = re.sub(r'\s*변경(?:해\s*주세요|합니다)?(?=[.!?]?\s*$)','',text)
    region_reply = place and place.get('code') and is_region_reply(place_text,place['code'],regions)
    if not (opening or handoff or region_reply):
        place,quote,issue = None,None,None
    before = deepcopy(prior_fields) if active else {}
    from .conversation import new_state

    saved = deepcopy(old or new_state())
    archive_result(saved)
    question = ((saved['question']+'\n추가 조건: ' if active or handoff else '')+text)[-4000:]
    state = new_state()
    state.update(route=KIND,fields=before,revision=saved['revision']+1,history=saved['history'],
                 question=question,messages=[*saved['messages'][-38:],dict(role='user',content=text)])
    if old.get('result'):
        state['result_revision'] = result_revision(old)

    def answer(message, keys=(), choices=()):
        if keys:
            state['pending_recheck'] = dict(keys=list(keys),prompt=message,origin='model_missing_input')
            state['clarification'] = dict(prompt=message,choices=list(choices),reason='같은 구간·시각·차량 집단의 조건을 확인합니다.')
        state['messages'].append(dict(role='assistant',content=message))
        return state

    try:
        if handoff:
            if inherited:=next((row for row in regions if row['code']==prior_fields.get('region')),None):
                before['place']={key:inherited[key] for key in ('code','name')}
            before['grade']=5
            if preferred:=_preferred_days(prior_question):
                before['preferred_days']=preferred[0]
        pending = tuple((old.get('pending_recheck') or {}).get('keys',())) if active else ()
        updates = _updates(text,place,quote,pending)
        if active and before.get('corridor') and (corridor:=updates.get('corridor')):
            if corridor['value']!='테헤란로' and ROAD.fullmatch(corridor['value']):
                updates.pop('corridor')
        if not updates and not issue:
            return None
        if issue:
            return answer(str(issue),('place',))
        values = {key:row['value'] for key,row in updates.items()}
        new = _apply(before,values)
        selected = select(text,list(updates.values()),
                          '같은 도로 구간 5등급 규제의 날짜·시간·방향과 교통량·면제·우회 입력을 고르세요. '
                          '전체 통행량, 면제 제외 5등급 통행량, 준수율과 준수한 차량 중 미운행·우회 비중은 다른 입력입니다. '
                          '준수율 전후 두 값과 늘어난 거리도 각각 별도 선택입니다. 결측은 0대로 바꾸지 않습니다.',config) if config is not None else []
        assess(new)
        result = build(new,question)
    except ProviderError as error:
        state['extraction'] = dict(message=text,interpreter='llm_rejected',failure_code=error.code,ai_updates={},applied_fields={})
        return answer('AI가 도로 규제 조건을 확인하지 못했습니다. 유지할 조건은 그대로 두고 이번에 적용할 조건을 다시 알려주세요.',tuple(updates))
    except (ValueError,FileNotFoundError) as error:
        return answer(str(error) if isinstance(error,ValueError) else '선릉역 공개 교통량 원장을 불러올 수 없습니다.',('conditions',))
    state.update(fields=new,result=result)
    if selected:
        state['extraction'] = dict(message=text,interpreter='compatible_llm',ai_updates=values,applied_fields=values,
            proposals=[dict(key=row['key'],value=row['value'],quote=row['quote'],status='accepted',reason='원문과 자료 범위 확인') for row in selected])
        state['interpreter'] = 'compatible_llm'
    work = result['document']['work']
    keys,prompt = next_input(new,work)
    choices = [HISTORY_CHOICE] if 'traffic_total' in keys and new.get('teheran') and not new.get('history') else []
    message = result['summary']+(' '+prompt if prompt else '')
    return answer(message,keys,choices)
