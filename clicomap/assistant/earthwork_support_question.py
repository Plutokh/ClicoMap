"""Read explicit earthwork values and keep calendar, payment and effect dates apart."""

from copy import deepcopy
from datetime import date
import re

from clicomap.planning.earthwork_support import EVENTS, SPECS, TRANSFER, missing
from clicomap.reporting.earthwork_support import KIND, build
from .conversation_state import archive_result, result_revision
from .extraction_grounding import MONEY_NUM, NEG, NUM, number_value
from .provider import ProviderError
from .region_intake import is_region_reply, resolve
from .shore_cost_boundary_question import ATTACH, TAIL
from .source_selection import select


SITE = r'토공|터파기|굴착|토사.{0,15}(?:계근|상하차)|(?:광역|건설)\s*공사장'
SUPPORT = r'(?:면적|시간)(?:별|당|\s*기준)?.{0,22}지원|지원.{0,20}(?:면적|시간)'
RAIN = r'장마|우천|강우.{0,12}(?:중단|멈추|휴업)'
EVIDENCE = r'계근표|작업일보|반출\s*계근'
TIMELINE = r'집행일|지급일|저감\s*(?:확인일|효과가?\s*나타나|나타나는\s*날)|장비\s*가동\s*(?:시작일|개시일)'
RESET = r'새\s*(?:질문|대화)|처음부터'
DATED = r'(?:19|20|21)\d{2}(?:년\s*\d{1,2}월\s*\d{1,2}일|[-/.]\d{1,2}[-/.]\d{1,2})'
START = (rf'(?:(?:공사|토공|사업|계획)\s*|^)시작\s*(?:일|일자){ATTACH}(?P<day>{DATED})|'
         r'(?:(?P<year>(?:19|20|21)\d{2})(?:년\s*|-))?(?P<month>\d{1,2})(?:월|-)(?:부터\s*(?:시작)?|에\s*시작|\s*시작)')
UNIT = {'개월':r'(?:개\s*월|달)', 'm²':r'(?:m[²2]|㎡|제곱미터)(?!\s*/)',
        '원/m²':r'원\s*/\s*(?:m[²2]|㎡|제곱미터)', '시간':r'시간(?!\s*/)',
        '원/시간':r'원\s*/\s*(?:시간|h)', 'g/시간':r'g\s*/\s*(?:시간|h)',
        '톤':r'(?:톤|t)(?!\s*/)', 'm/s':r'm\s*/\s*s|미터\s*/\s*초', '%':r'%|퍼센트'}
NAMES = {
    'months':r'(?:계획\s*)?토공\s*기간|예정\s*기간',
    'area':r'(?:지원\s*대상\s*)?토공\s*면적',
    'hours':r'(?:계획|예정)\s*(?:적격\s*)?(?:작업|가동)\s*시간',
    'stopped':r'(?:(?:장마|우천)로\s*)?중단한\s*(?:적격\s*)?(?:작업|가동)\s*시간|(?:장마|우천)\s*중단\s*시간',
    'recovered':r'(?:평가\s*)?마감\s*전\s*보충한\s*작업\s*시간|보충\s*(?:작업\s*)?시간',
    'pm_rate':r'(?:같은\s*작업의\s*)?PM\s*10\s*(?:시간당\s*)?배출\s*계수',
    'tonnes':r'(?:토사\s*)?상하차\s*작업량|상하차\s*중량|계근표\s*순중량',
    'wind':r'(?:상하차\s*)?평균\s*풍속',
    'moisture':r'(?:토사\s*)?수분\s*함량',
    'silt':r'(?:토사\s*)?실트\s*함량',
}
EVENT_NAMES = {'payment':r'(?:실제\s*)?(?:집행일|지급일)',
               'operation':r'(?:장비\s*)?(?:가동\s*시작일|가동일|가동\s*개시일)',
               'observed':r'(?:최초\s*)?저감\s*확인일'}
VENDOR = re.compile(r'(?<![\w])(?P<name>[A-Za-z0-9가-힣][A-Za-z0-9가-힣·_-]{0,23})\s*업체(?!별|마다)')


def _date(value):
    try:
        return date(*map(int,re.findall(r'\d+',value))).isoformat()
    except ValueError as error:
        raise ValueError('달력에 있는 연·월·일로 날짜를 알려주세요.') from error


def _explicit(text,pending,opening,previous_events):
    items = {}

    def add(key,value,quote,label):
        if key in items and items[key]['value'] != value:
            raise ValueError(label+'의 적용값을 하나로 정해 주세요.')
        items[key] = dict(key=key,value=value,quote=quote,label=label)

    for key,(label,unit) in SPECS.items():
        pattern = NAMES.get(key,re.escape(label).replace(r'\ ',r'\s*'))
        expr = rf'(?P<n>{MONEY_NUM if unit.startswith("원") else NUM})\s*(?:{UNIT[unit]})'
        matches = list(re.finditer(rf'(?:{pattern}){ATTACH}{expr}',text,re.I))
        if not matches and pending==(key,) and (match:=re.fullmatch(expr+r'\s*(?:입니다|이요|요)?[.!?]?',text,re.I)):
            matches.append(match)
        if not matches and key=='months' and opening and (match:=re.search(rf'{expr}\s*(?:이어|진행|일정|예정|동안)',text)):
            matches.append(match)
        for match in matches:
            after = text[match.end():]
            if re.match(NEG,after):
                continue
            if re.match(TAIL,after):
                if re.match(r'\s*(?:이|가)?\s*(?:아니라|말고|대신)',after):
                    continue
                raise ValueError(label+'을 하나의 값으로 입력해 주세요.')
            add(key,number_value(match['n']),match[0],label)

    for match in re.finditer(START,text):
        if re.match(NEG,text[match.end():]) or re.match(r'\s*(?:하지|이)\s*않',text[match.end():]):
            continue
        if match['day']:
            year,month,day = map(int,_date(match['day']).split('-'))
            add('start',[year,month,day],match[0],'토공 시작일')
        else:
            add('start',[int(match['year']) if match['year'] else None,int(match['month']),None],match[0],'토공 시작 월')
    if match:=re.search(r'토사\s*상하차\s*AP[\s-]*42\s*(?:적용|사용)',text,re.I):
        negative = re.match(r'\s*(?:하지\s*않|하지\s*말|제외|취소)',text[match.end():])
        add('ap42',not bool(negative),match[0]+(negative[0] if negative else ''),'토사 상하차 AP-42 적용 선택')

    vendors = list(VENDOR.finditer(text))
    spans = [(vendor['name']+'업체',vendor.start(),vendors[index+1].start() if index+1<len(vendors) else len(text))
             for index,vendor in enumerate(vendors)]
    if not spans and len(previous_events)==1:
        spans = [(next(iter(previous_events)),0,len(text))]
    for name,start,end in spans:
        for key,label in EVENTS.items():
            pattern = rf'{EVENT_NAMES[key]}{ATTACH}(?P<day>{DATED})'
            for match in re.finditer(pattern,text[start:end]):
                if not re.match(NEG,text[start+match.end():]):
                    add(f'{name}:{key}',_date(match['day']),text[start:start+match.end()],name+' '+label)
    if not spans and re.search(rf'(?:{TIMELINE}){ATTACH}{DATED}',text):
        raise ValueError('날짜를 적용할 업체 이름을 함께 알려주세요.')
    return items


def try_respond(previous,text,regions,*,config=None):
    old = previous or {}
    active = old.get('route')==KIND and not re.search(RESET,text)
    onsite = bool(re.search(SITE,text))
    opening = onsite and bool(re.search(rf'{SUPPORT}|{RAIN}|{EVIDENCE}|{TIMELINE}|토사\s*상하차\s*AP',text,re.I))
    if not (active or opening):
        return None
    if active and not opening and re.search(r'보일러|선박|항만|내일.{0,15}농도|학교\s*측정기|세륜장',text):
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

    def reply(summary,keys=(),prompt=''):
        if prompt:
            state['clarification'] = dict(prompt=prompt,choices=[TRANSFER] if keys==('ap42',) else [],
                                          reason='같은 토공 공정과 평가 범위의 원장을 확인합니다.')
        if keys:
            state['pending_recheck'] = dict(keys=list(keys),prompt=prompt,origin=KIND)
        state['messages'].append(dict(role='assistant',content='\n\n'.join(filter(None,(summary,prompt)))))
        return state

    def hold(prompt):
        if active and old.get('result'):
            state.update(result=old['result'],result_revision=result_revision(old))
        return reply('',pending,prompt)

    try:
        region,issue = resolve(text,regions)
        region_name = next((r['name'] for r in regions if r['code']==region),None)
        region_name = region_name if opening or '지역은' in text or region and is_region_reply(text,region,regions) else None
        if issue and '지역은' in text:
            return hold(str(issue))
        reset_site = bool(region_name and fields.get('region') not in (None,region_name)
                          or re.search(r'(?:다른|새)\s*(?:토공\s*)?(?:현장|공사장)',text))
        items = _explicit(text,() if reset_site else pending,opening,{} if reset_site else fields.get('events',{}))
        if region_name:
            items['region'] = dict(key='region',value=region_name,quote=text,label='대상 지역')
        mode = fields.get('mode','support')
        if re.search(TIMELINE,text) or any(':' in key for key in items):
            mode = 'timeline'
        elif 'ap42' in items or {'tonnes','wind','moisture','silt'} & items.keys():
            mode = 'transfer'
        elif re.search(EVIDENCE,text):
            mode = 'evidence'
        elif re.search(RAIN,text) or {'stopped','recovered','pm_rate'} & items.keys():
            mode = 'rain'
        elif re.search(SUPPORT,text) or {'area','area_rate'} & items.keys():
            mode = 'support'
        if mode!=fields.get('mode'):
            items['mode'] = dict(key='mode',value=mode,quote=text,label='비교 목적')
        if not items:
            return None

        edits = {key:item['value'] for key,item in items.items()}
        proposed = {} if reset_site else deepcopy(fields)
        if 'start' in edits:
            year,month,day = edits.pop('start')
            proposed.update(start_month=month,start_year=year or proposed.get('start_year'),start_day=day)
        events = proposed.get('events',{})
        for key in tuple(edits):
            if ':' in key:
                name,event = key.split(':')
                events.setdefault(name,{})[event] = edits.pop(key)
        if events:
            proposed['events'] = events
        proposed.update(edits,mode=mode)
        accepted = select(text,list(items.values()),'토공 보조금 산정 단위와 장마로 실제 변한 시간, '
                          '업체별 집행·가동·저감 확인 날짜를 나누어 이번 문장의 변경 조건만 확인하세요.',config) if config is not None else []
        result = build(proposed,question)
    except ProviderError as error:
        state['extraction'] = dict(message=text,interpreter='llm_rejected',failure_code=error.code,ai_updates={},applied_fields={})
        return hold('AI가 이번 변경 조건을 확인하지 못했습니다. 바꿀 항목과 수치·단위를 알려주세요.')
    except (ValueError,OverflowError) as error:
        return hold(str(error))
    state.update(fields=proposed,result=result)
    if accepted:
        applied = {item['key']:item['value'] for item in accepted}
        state['extraction'] = dict(message=text,interpreter='compatible_llm',ai_updates=applied,applied_fields=applied,
                                   proposals=[dict(key=item['key'],value=item['value'],quote=item['quote'],
                                                   status='accepted',reason='원문 조건 및 단위 대조') for item in accepted])
    return reply(result['summary'],*missing(proposed))
