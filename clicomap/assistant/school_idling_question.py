"""Ground school-front project inputs and preserve the active comparison across edits."""
from copy import deepcopy
import re

from clicomap.planning.school_idling import CHOICES, CODE, HISTORY, KEYS, SPECS, WAGE_CHOICES
from clicomap.reporting.school_idling import KIND, build, next_input

from .conversation_state import archive_result, result_revision
from .extraction_grounding import MONEY_NUM, NEG, number_value
from .provider import ProviderError
from .region_intake import is_region_reply
from .road_distance_range_question import _place
from .source_selection import select
from .sweeping_service_question import ATTACH, NO, RESET, SCALAR, YES
from .sweeping_trial_question import _values


OPENING = re.compile(r'학교\s*(?:앞|주변|인근)|통학로|어린이\s*보호구역')
EXIT = re.compile(r'보일러|굴뚝|육상전력|노면\s*청소|차\s*없는\s*거리|테헤란로')
MODES = {
    'safety':r'안전\s*성과|횡단\s*(?:방해|횟수)|통학로\s*안전|안전[^.?!]{0,22}대기',
    'fleet':r'전기차\s*(?:통행\s*)?비중|내연기관\s*비중',
    'plan':r'집중\s*(?:단속|안)|종일\s*(?:계도|안)|인력|가용\s*팀|배치\s*가능|근무\s*가능|시행일수',
    'observe':r'단속\s*건수|관찰\s*차량|실제\s*공회전',
}
HISTORY_REQUEST = re.compile(r'2024\s*년[^.?!]{0,35}안전신문고[^.?!]{0,35}(?:원장|기록|집계)')
HISTORY_WORDS = re.compile(r'안전신문고[^.?!]{0,35}(?:원장|기록|집계)')
WAGE_APPLY = re.compile(r'(20\d{2})\s*년\s*(?:대전\s*서구\s*)?생활\s*임금[^.?!]{0,24}(?:적용|사용|참고|추정|계산|써|잡아)')
WAGE_REMOVE = re.compile(r'생활\s*임금[^.?!]{0,22}(?:취소|제외|빼|쓰지|적용\s*하지)')
PLAN_YEAR = re.compile(r'(?:시행|사업|계획)\s*연도\s*(?:은|는|를)?\s*(20\d{2})\s*년?|'
                       r'(20\d{2})\s*년(?:도)?\s*(?:으로\s*(?:변경|바꿔)|(?:에\s*|부터\s*)?(?:시행|실시|계획))')
FLEET_CONFIRM = re.compile(r'통행\s*(?:대수|량)[^.?!]{0,24}차량\s*(?:1\s*)?대?\s*당[^.?!]{0,24}공회전[^.?!]{0,27}(?:같게|동일|그대로)')
WANT_NOX = re.compile(r'(?:NOx|질소산화물)(?:\s*배출량)?\s*(?:도|까지|을|를)?\s*(?:계산|반영|비교|알려|보여)',re.I)
SAME = re.compile(r'같은\s*학교[^.?!]{0,36}(?:기준|관찰|측정)')
DIFFERENT = re.compile(r'(?:요일|시간대|학교|방법|관찰\s*기준)(?:은|는|이|가)?\s*(?:다르|달랐|일치하지\s*않)')
ONE = re.compile(r'(?:한|1)\s*팀\s*뿐')
TEAM = re.compile(r'(?:인력|공통|가용|가능|배치)')
EV_TRANSITION = re.compile(rf'전기차\s*(?:통행\s*)?비중{ATTACH}(?P<base>{SCALAR})\s*%\s*(?:에서|→|->)\s*(?P<new>{SCALAR})\s*%')
PHASES = {'before':r'(?:시행|단속|계도)?\s*전(?:의)?','after':r'(?:시행|단속|계도)?\s*후(?:의)?'}
ARMS_TEXT = {'rush':r'등교(?:\s*시간(?:대)?)?\s*집중\s*(?:단속)?\s*안?',
             'all_day':r'(?:하루\s*)?종일\s*(?:계도)?\s*안?'}
LABELS = {
    'crew_cap':r'동시\s*배치\s*가능\s*팀|(?:단속·계도|단속|계도)\s*인력|가용\s*팀',
    'staff_hours':r'팀\s*당\s*하루\s*(?:근무|배치)\s*가능\s*시간|한\s*팀(?:이|은)?\s*하루',
    'days':r'(?:시행|운영|단속)\s*(?:일수|기간)',
    'fixed':r'(?:공통\s*)?(?:별도\s*)?준비비',
    'hourly_cost':r'(?:팀\s*당\s*)?시간\s*당\s*(?:인력비|비용)',
    'team_size':r'(?:팀\s*당|(?:한|1)\s*팀(?:에|은|당)?)\s*(?:인원)?',
    'base_ev':r'(?:기준|현재|기존|시행\s*전) 전기차\s*(?:통행\s*)?(?:비중)?',
    'new_ev':r'(?:변경|전환\s*후|시행\s*후|향후)\s*전기차\s*(?:통행\s*)?(?:비중)?',
    'arrivals':r'하루\s*(?:학교\s*앞\s*)?(?:통행\s*(?:차량\s*)?대수|통행량)',
    'saved_per_car':r'(?:내연기관\s*)?차량\s*(?:1\s*)?대?\s*당\s*공회전\s*(?:시간\s*)?감소(?:량)?',
    'nox':r'(?:내연기관\s*)?공회전\s*(?:NOx|질소산화물)\s*(?:배출\s*)?계수',
    **{f'{arm}_{key}':rf'(?:{name})\s*(?:{token})' for arm,name in ARMS_TEXT.items()
       for key,token in (('teams',r'배치\s*(?:팀\s*수|팀)|팀\s*수'),('hours',r'(?:하루\s*)?(?:배치\s*)?시간'),
                         ('idle',r'(?:하루\s*)?공회전\s*(?:시간\s*)?감소(?:량)?'))},
    **{f'{phase}_{key}':rf'(?:{period})\s*(?:{token})' for phase,period in PHASES.items()
       for key,token in (('tickets',r'(?:단속|적발)\s*건수'),('vehicles',r'(?:관찰|관측|조사)\s*차량(?:\s*대수)?'),
                         ('idle',r'(?:실제\s*)?공회전(?:\s*시간)?'),('crossings',r'(?:어린이\s*)?횡단\s*(?:횟수)?'),
                         ('blocked',r'횡단\s*방해(?:\s*건수)?'))},
}
UNITS = {'팀':'팀','시간/일':r'시간(?:\s*/\s*일)?','일':'일','원':'원',
         '원/팀·시간':r'원(?:\s*/\s*팀\s*[·⋅]\s*시간)?','분/일':r'분(?:\s*/\s*일)?','%':'%','대/일':r'대(?:\s*/\s*일)?',
         '분/대':r'분(?:\s*/\s*대)?','g/시간':r'g\s*/\s*(?:시간|h)','건':'건','대':'대','분':'분','회':'회','명':r'명(?:\s*/\s*팀)?'}


def _extract(text,mode,pending,location,quote,transition):
    rows = {}

    def put(key,value,span,label):
        if key in rows and rows[key]['value']!=value:
            raise ValueError(label+'에 적용할 값을 하나로 알려주세요.')
        rows[key] = dict(key=key,value=value,quote=span,label=label)

    if location:
        put('place',location,quote,'대상 지역')
    if transition:
        put('mode',mode,transition[0],'검토 방식')
    for key in KEYS[mode]:
        label,unit,_ = SPECS[key]
        kwargs = {'number':MONEY_NUM} if unit.startswith('원') else {}
        for value,span in _values(text,LABELS[key],UNITS[unit],bare=pending==(key,),**kwargs):
            put(key,value,span,label)
    if mode=='plan' and (match:=ONE.search(text)) and (pending==('crew_cap',) or TEAM.search(text)):
        put('crew_cap',1,match[0],SPECS['crew_cap'][0])
    if mode=='plan':
        for match in PLAN_YEAR.finditer(text):
            put('plan_year',int(match[1] or match[2]),match[0],'시행 연도')
        if match:=WAGE_REMOVE.search(text):
            put('wage_reference',None,match[0],'생활임금 참고 취소')
        else:
            for match in WAGE_APPLY.finditer(text):
                put('wage_reference',int(match[1]),match[0],'해당 연도 생활임금으로 기본급 추정')
    if mode=='fleet':
        if match:=EV_TRANSITION.search(text):
            for key,part in (('base_ev','base'),('new_ev','new')):
                put(key,number_value(match[part]),match[0],SPECS[key][0])
        if 'new_ev' not in rows:
            for value,span in _values(text,r'전기차\s*(?:통행\s*)?비중',UNITS['%'],tails=r'\s*로\s*(?:늘|바뀌|높|변경)'):
                if not rows.get('base_ev') or span not in rows['base_ev']['quote']:
                    put('new_ev',value,span,SPECS['new_ev'][0])
        if match:=FLEET_CONFIRM.search(text):
            put('fleet_basis',not bool(re.match(NEG,text[match.end():])),match[0],'전기차 비교에서 동일 활동 가정')
        elif pending==('fleet_basis',) and (re.fullmatch(YES,text) or re.fullmatch(NO,text)):
            put('fleet_basis',bool(re.fullmatch(YES,text)),text,'전기차 비교에서 동일 활동 가정')
    if mode in ('observe','safety'):
        if match:=DIFFERENT.search(text):
            put('matched',False,match[0],'전후 관찰 기준이 다름')
        elif (match:=SAME.search(text)) and not re.match(NEG,text[match.end():]):
            put('matched',True,match[0],'같은 전후 관찰 범위')
        elif pending==('matched',) and (re.fullmatch(YES,text) or re.fullmatch(NO,text)):
            put('matched',bool(re.fullmatch(YES,text)),text,'같은 전후 관찰 범위')
    if mode in ('fleet','observe','safety') and (match:=WANT_NOX.search(text)):
        put('want_nox',True,match[0],'공회전 직접 NOx 계산 요청')
    return rows


def try_respond(previous,text,regions,*,config=None):
    old = previous or {}
    active = old.get('route')==KIND and not re.search(RESET,text)
    opening = OPENING.search(text) if re.search(r'공회전|불법\s*주정차',text) else None
    history_request = HISTORY_REQUEST.search(text)
    if not (active or opening or history_request) or active and not opening and EXIT.search(text):
        return None
    before = deepcopy(old['fields']) if active else {}
    current = before.get('mode','observe')
    # Field updates stay on the active worksheet, including isolated ticket or time entries.
    mode = current
    topic = next(((key,match) for key,regex in MODES.items() if (match:=re.search(regex,text))),None)
    transition = opening
    if history_request:
        mode,transition = 'history',history_request
    elif topic and (opening or current=='history' or re.search(r'비교|보여|바꾸|따로|검토|얼마나',text) and
                    not any(re.search(LABELS[key],text,re.I) for key in KEYS[current])):
        mode,transition = topic
    pending = tuple((old.get('pending_recheck') or {}).get('keys',())) if current==mode else ()
    place,quote,issue = _place(text,regions)
    out_of_region_wage = mode=='plan' and WAGE_APPLY.search(text) and place and place.get('code')!=CODE
    region_reply = place and place.get('code') and is_region_reply(text,place['code'],regions)
    if not (opening or history_request or region_reply or re.search(r'(?:대상\s*)?지역(?:은|을)\s',text)):
        place,quote,issue = None,None,None

    from .conversation import new_state

    saved = deepcopy(old or new_state())
    archive_result(saved)
    question = ((saved['question']+'\n추가 조건: ' if active else '')+text)[-4000:]
    state = new_state()
    state.update(route=KIND,fields=before or {'mode':mode},revision=saved['revision']+1,history=saved['history'],question=question,
                 messages=[*saved['messages'][-38:],dict(role='user',content=text)])

    def finish(summary,keys=(),prompt=''):
        choices = [CHOICES[key] for key in keys if key in CHOICES]
        if keys and mode in ('observe','safety') and state['fields'].get('place',{}).get('code')==CODE:
            choices.append(HISTORY)
        if 'hourly_cost' in keys and mode=='plan' and state['fields'].get('place',{}).get('code')==CODE:
            year = state['fields'].get('plan_year')
            choices.extend(label for key,label in WAGE_CHOICES.items() if year in (None,key))
        if keys:
            state['pending_recheck'] = dict(keys=list(keys),prompt=prompt,origin='model_missing_input')
            state['clarification'] = dict(prompt=prompt,choices=choices,reason='같은 장소·시간·관찰 범위의 값으로 계산합니다.')
        state['messages'].append(dict(role='assistant',content=' '.join(filter(None,(summary,prompt)))))
        return state

    def hold(prompt,keys=()):
        if active and old.get('result'):
            state.update(result=old['result'],result_revision=result_revision(old))
        return finish('',keys or pending or ('conditions',),prompt)

    try:
        if out_of_region_wage:
            return hold('연결한 생활임금 자료는 대전 서구에 적용합니다. 사업 지역과 참고할 임금 기준을 확인해 주세요.',('wage_reference',))
        if issue:
            return hold(str(issue),('place',))
        if (active or opening) and not history_request and HISTORY_WORDS.search(text):
            if re.search(r'20\d{2}\s*년',text):
                return hold('연결한 대전 서구 안전신문고 횡단보도 원장은 2024년 자료입니다.',('history',))
        proposals = _extract(text,mode,pending,place,quote,transition)
        if not proposals:
            return None
        values = {key:row['value'] for key,row in proposals.items()}
        fields = before.copy()
        if place and fields.get('place') not in (None,place):
            fields = {}
        if 'matched' not in values and values.keys() & {key for key in KEYS['safety']+KEYS['observe'] if key!='nox'}:
            fields.pop('matched',None)
        fields.update(values,mode=mode)
        if 'hourly_cost' in values or ('plan_year' in values and 'wage_reference' not in values and
                                      fields.get('wage_reference')!=fields['plan_year']):
            fields.pop('wage_reference',None)
        if values.get('wage_reference') is not None and 'hourly_cost' in before and 'hourly_cost' not in values:
            return hold('이미 입력한 팀당 비용을 사용 중입니다. 생활임금은 별도의 기본급 추정에 쓰입니다.',('hourly_cost',))
        accepted = select(text,list(proposals.values()),
            '학교 앞 검토에 나온 팀·배치시간·비용, 전기차 비중, 전후 관찰값을 대조하세요. '
            '단속 건수와 공회전 시간, 어린이 횡단과 관찰 차량은 서로 다른 조건입니다.',config) if config is not None else []
        result = build(fields,question)
    except ProviderError as error:
        state['extraction'] = dict(message=text,interpreter='llm_rejected',failure_code=error.code,ai_updates={},applied_fields={})
        return hold('AI가 이번 턴의 조건을 모두 확인하지 못했습니다. 이번에 바꿀 값과 단위를 다시 알려주세요.')
    except ValueError as error:
        return hold(str(error))

    state.update(fields=fields,result=result)
    if accepted:
        state['extraction'] = dict(message=text,interpreter='compatible_llm',ai_updates=values,applied_fields=values,
            proposals=[dict(key=row['key'],value=row['value'],quote=row['quote'],status='accepted',reason='원문 값과 단위 확인') for row in accepted])
        state['interpreter'] = 'compatible_llm'
    keys,prompt = next_input(fields,result['document']['work'])
    return finish(result['summary'],keys,prompt)
