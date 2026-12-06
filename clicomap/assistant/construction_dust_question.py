"""Ground building dust and school schedule inputs in the current turn."""

from copy import deepcopy
import re

from clicomap.planning.construction_dust import BUILDINGS, missing
from clicomap.reporting.construction_dust import KIND, build
from .conversation_state import archive_result, result_revision
from .extraction_grounding import NEG, NUM, number_value
from .provider import ProviderError
from .region_intake import is_region_reply, resolve
from .shore_cost_boundary_question import ATTACH, TAIL
from .source_selection import select


SITE = r'재개발\s*현장|(?:건설|건축|토공|공사)\s*(?:현장|장)|건축\s*공사'
SCHOOL = r'학교|등교|하교|학생|교실|운동장'
MASS = r'(?:현장\s*)?(?:총\s*배출|배출량|착공면적|토공\s*기간)|배출계수|CAPSS'
RESET = r'새\s*(?:질문|대화)|처음부터'
SCHEDULE = r'공사\s*시간|작업\s*시간|작업을.{0,15}(?:미뤄|늦추|앞당)|시간.{0,8}(?:늦추|미루|미뤄|앞당)'
SENSOR = r'측정기|센서|측정\s*높이'
CONTROL = r'살수|방진막'
WINDOW = (r'(?:(?P<meridiem>오전|오후)\s*)?(?P<a>\d{1,2})(?:시(?:\s*(?P<b>\d{1,2})분)?|:(?P<bc>\d{2}))'
          r'(?:\s*(?:부터|에서|~|–|－|-)\s*)'
          r'(?:(?P<meridiem2>오전|오후)\s*)?(?P<c>\d{1,2})(?:시(?:\s*(?P<d>\d{1,2})분)?|:(?P<dc>\d{2}))(?:까지)?')
DELAY = rf'(?P<amount>{NUM}|한|두|세|네)\s*(?P<unit>시간|분)\s*(?P<direction>늦추|미루|미뤄|앞당)'
STANDARD = 'CAPSS 7개월 적용'


def _window(match):
    def minute(hour, minute, meridiem):
        hour, minute = int(hour), int(minute or 0)
        if meridiem:
            if not 1 <= hour <= 12:
                raise ValueError('오전·오후가 붙으면 시각은 1~12시로 입력해 주세요.')
            hour = hour % 12 + (12 if meridiem == '오후' else 0)
        if minute >= 60 or hour > 24 or hour==24 and minute:
            raise ValueError('시각은 00:00부터 24:00 사이로 입력해 주세요.')
        return hour*60+minute
    return [minute(match['a'],match['b'] or match['bc'],match['meridiem']),
            minute(match['c'],match['d'] or match['dc'],match['meridiem2'] or match['meridiem'])]


def _items(text, pending):
    items = {}

    def add(key,value,quote,label):
        if key in items and items[key]['value'] != value:
            raise ValueError(f'{label}을 한 값으로 알려주세요.')
        items[key] = dict(key=key,value=value,quote=quote,label=label)

    numbers = (
        ('area','건축 착공면적',r'(?:건축\s*)?착공\s*면적',r'm[²2]|㎡|제곱미터'),
        ('months','토공 기간',r'토공\s*(?:기간)?',r'개월'),
        ('school_height','학교 측정기 높이',r'학교\s*(?:측정기|센서)(?:\s*높이)?',r'm(?![²2])|미터'),
        ('site_height','현장 측정기 높이',r'현장\s*(?:측정기|센서)(?:\s*높이)?',r'm(?![²2])|미터'),
    )
    for key,label,pattern,unit in numbers:
        expr = rf'(?P<value>{NUM})\s*(?:{unit})'
        matches = list(re.finditer(rf'(?:{pattern}){ATTACH}{expr}',text,re.I))
        if not matches and pending == (key,) and (match := re.fullmatch(expr+r'\s*(?:입니다|이요|요)?[.!?]?',text,re.I)):
            matches.append(match)
        for match in matches:
            if not re.match(NEG,text[match.end():]):
                if re.match(TAIL,text[match.end():]):
                    raise ValueError(f'{label}의 단일 값을 알려주세요.')
                add(key,number_value(match['value']),match[0],label)
    if match := re.search(r'CAPSS\s*7\s*개월\s*(?:적용|사용)|표준\s*토공\s*기간\s*(?:적용|사용)',text,re.I):
        negative = re.match(r'\s*(?:하지\s*않|하지\s*말|안\s*함|취소|제외)',text[match.end():])
        add('standard_period',not bool(negative),match[0]+(negative[0] if negative else ''),'CAPSS 표준 토공 기간')
    categories = [(match,key) for key,(name,_) in BUILDINGS.items()
                  for match in re.finditer(name+(r'|아파트' if key=='multi' else ''),text)
                  if not re.match(r'\s*(?:이?\s*아니라|말고|대신)',text[match.end():])]
    for match,key in categories:
        add('building',key,match[0],'건축물 유형')
    for match in re.finditer(WINDOW,text):
        before,after = text[:match.start()],text[match.end():]
        prefix = re.split(r'[,.;\n]|(?:까지|사이)',before)[-1][-35:]
        markers = list(re.finditer(r'등교|하교|학생|작업|공사',prefix))
        if markers:
            key = 'school' if markers[-1][0] in ('등교','하교','학생') else 'work'
        elif re.match(r'\s*(?:사이\s*)?(?:학생|등교|하교|작업|공사)',after):
            key = 'school' if re.match(r'\s*(?:사이\s*)?(?:학생|등교|하교)',after) else 'work'
        elif pending in (('school',),('work',)) and not before.strip():
            key = pending[0]
        else:
            continue
        if not re.match(NEG,after):
            add(key,_window(match),match[0],'등하교 시간' if key=='school' else '먼지 작업 시간')
    for match in re.finditer(DELAY,text):
        if re.match(r'(?:지|지\s*말)',text[match.end():]):
            continue
        native = {'한':1,'두':2,'세':3,'네':4}
        amount = native.get(match['amount'])
        amount = amount if amount is not None else number_value(match['amount'])
        minutes = amount * (60 if match['unit']=='시간' else 1)
        if not 0 < minutes < 1440 or int(minutes) != minutes:
            raise ValueError('같은 날 안에서 이동하는 시간을 분 단위로 알려주세요.')
        add('delay',int(minutes)*(-1 if match['direction']=='앞당' else 1),match[0],'작업 시간 이동 (분)')
    return items


def try_respond(previous,text,regions,*,config=None):
    old = previous or {}
    active = old.get('route')==KIND and not re.search(RESET,text)
    onsite = bool(re.search(SITE,text))
    school = onsite and bool(re.search(SCHOOL,text)) and bool(re.search(
        rf'{SENSOR}|{SCHEDULE}|{CONTROL}|등하교|운동장\s*노출|교실\s*밖|노출',text))
    building = onsite and bool(re.search(MASS,text,re.I)) and bool(re.search(
        r'착공\s*면적|토공\s*기간|CAPSS|(?:현장\s*)총\s*배출|비산\s*(?:먼지|배출)',text,re.I))
    if not (active or school or building):
        return None
    if active and not school and not building and re.search(r'보일러|항만|선박|실내\s*공기청정|내일.{0,15}농도',text):
        return None
    from .conversation import new_state

    saved = deepcopy(old or new_state())
    fields = saved['fields'].copy() if active else {}
    pending = tuple((old.get('pending_recheck') or {}).get('keys',())) if active else ()
    question = ((saved['question']+'\n추가 조건: ' if active else '')+text)[-4000:]
    archive_result(saved)
    state = new_state()
    state.update(route=KIND,fields=fields,revision=saved['revision']+1,history=saved['history'],question=question,
                 messages=[*saved['messages'][-38:],dict(role='user',content=text)])

    def reply(content,keys=(),prompt=''):
        if prompt:
            choices = [name for name,_ in BUILDINGS.values()] if keys==('building',) else [STANDARD] if keys==('months',) else []
            state['clarification'] = dict(prompt=prompt,choices=choices,reason='같은 현장의 근거와 적용 범위를 확인합니다.')
        if keys:
            state['pending_recheck'] = dict(keys=list(keys),prompt=prompt,origin=KIND)
        state['messages'].append(dict(role='assistant',content='\n\n'.join(filter(None,(content,prompt)))))
        return state

    def hold(prompt):
        if active and old.get('result'):
            state.update(result=old['result'],result_revision=result_revision(old))
        return reply('',pending,prompt)

    try:
        items = _items(text,pending)
        region,issue = resolve(text,regions)
        if region and (school or building or is_region_reply(text,region,regions) or '지역은' in text):
            items['region'] = dict(key='region',value=next(row['name'] for row in regions if row['code']==region),
                                   quote=text,label='대상 지역')
        elif issue and '지역은' in text:
            return hold(str(issue))
        mode = fields.get('mode')
        if '운동장' in text and re.search(r'교실\s*밖|총\s*배출',text):
            mode = 'endpoints'
        elif re.search(SENSOR,text) and (school or active):
            mode = 'sensors'
        elif 'delay' in items or 'work' in items or re.search(SCHEDULE,text) and (school or active):
            mode = 'schedule'
        elif re.search(CONTROL,text) and school:
            mode = 'control'
        elif building or {'building','area','months','standard_period'} & items.keys() or active and re.search(r'총\s*배출(?:량)?만|총\s*배출(?:량)?.{0,8}계산',text):
            mode = 'mass'
        elif school and not mode:
            mode = 'endpoints'
        if mode and mode != fields.get('mode'):
            items['mode'] = dict(key='mode',value=mode,quote=text,label='비교 목적')
        if not items:
            return None
        edits = {key:item['value'] for key,item in items.items()}
        if ('region' in edits and fields.get('region') not in (None,edits['region'])
                or re.search(r'(?:다른|새)\s*(?:공사\s*현장|사업장|공사장)',text)):
            fields = {key:value for key,value in fields.items() if key=='mode'}
        if 'building' in edits and fields.get('building') not in (None,edits['building']):
            fields.pop('standard_period',None)
        proposed = {'mode':mode or 'endpoints',**fields,**edits}
        accepted = select(text,list(items.values()),
                          '공사 현장의 전체 질량, 학교 실외 농도, 학생이 있는 시간의 노출을 구분합니다. '
                          '실제 토공 기간과 표준 토공 기간의 적용 여부를 각각 확인하세요.',config) if config is not None else []
        result = build(proposed,question)
    except ProviderError as error:
        state['extraction'] = dict(message=text,interpreter='llm_rejected',failure_code=error.code,ai_updates={},applied_fields={})
        return hold('이번 입력은 AI 확인을 통과하지 못했습니다. 변경할 조건과 단위를 알려주세요.')
    except (ValueError,OverflowError) as error:
        return hold(str(error))
    state.update(fields=proposed,result=result)
    if accepted:
        applied = {item['key']:item['value'] for item in accepted}
        state['extraction'] = dict(message=text,interpreter='compatible_llm',ai_updates=applied,applied_fields=applied,
                                   proposals=[dict(key=item['key'],value=item['value'],quote=item['quote'],status='accepted',
                                                   reason='원문의 조건·값·단위를 대조') for item in accepted])
    return reply(result['summary'],*missing(proposed,result['document']['work']))
