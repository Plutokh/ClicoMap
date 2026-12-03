"""Apply the current question's time windows and the named traffic evidence."""

from copy import deepcopy
import re

from clicomap.planning.lez_window import OFFICIAL, REGISTER, SPECS, source_data
from clicomap.reporting.lez_window import KIND, build, next_input

from .conversation_state import archive_result, result_revision
from .extraction_grounding import NEG
from .provider import ProviderError
from .region_intake import is_region_reply
from .road_distance_range_question import _place
from .source_selection import select
from .sweeping_service_question import RESET
from .sweeping_trial_question import _values


OPENING = re.compile(r'저\s*배출\s*구역|저공해\s*구역|\bLEZ\b',re.I)
WINDOW_SCOPE = re.compile(r'시간대|출퇴근|전일|종일|시간\s*축소')
FULL = re.compile(r'평일\s*(?:전일|종일|24\s*시간)|(?:기준안?|현행)\s*(?:은|을|:)?\s*(?:전일|종일|24\s*시간)')
TIME = re.compile(r'(?<![-:0-9])(?P<p1>아침|저녁|오전|오후)?\s*(?P<h1>\d{1,2})\s*(?::(?P<m1>\d{2})|시)?\s*'
                  r'(?:~|∼|～|–|부터)\s*(?P<p2>아침|저녁|오전|오후)?\s*(?P<h2>\d{1,2})\s*(?::(?P<m2>\d{2})|시)(?![\d:])')
BASE_LABEL = re.compile(r'(?:기준안?|현행)\s*(?:제한)?\s*(?:시간대?|은|을|:)?\s*$')
EXCEPTION = re.compile(r'(?:상업용?|사업용|영업용)\s*(?:차량|차|통행)?\s*(?:을|은|를|는)?\s*(?:제외|예외|면제)')
REGISTER_YES = re.compile(r'등록\s*(?:차종\s*)?(?:구성|비중|자료)(?:을|를)?\s*(?:대용(?:값)?|기준)(?:으로|로)\s*(?:적용|사용|써|계산)')
REGISTER_NO = re.compile(r'등록\s*(?:차종\s*)?(?:구성|비중|자료).{0,20}(?:취소|쓰지|사용하지|빼|제외)')
EXIT = re.compile(r'도로\s*청소|보일러|육상전력|학교\s*앞|다른\s*정책')
LABELS = {
    'base_count':r'(?:기준안?|전일)\s*(?:시간대)?\s*(?:관측)?\s*(?:통행량|교통량)',
    'peak_count':r'출퇴근(?:안)?\s*(?:시간대)?\s*(?:관측)?\s*(?:통행량|교통량)',
    'eligible':r'(?:규제\s*)?대상(?:\s*(?:차량|통행))?\s*(?:비중|비율)|5\s*등급\s*(?:차량|통행)?\s*(?:비중|비율)',
    'avoid':r'(?:대상\s*중\s*)?(?:해당\s*)?(?:구간\s*)?(?:순\s*)?(?:미통과율|회피율|통행\s*감소율)',
    'biz':r'(?:(?:해당\s*구간을\s*피할\s*통행|규제\s*대상)\s*중\s*)?(?:사업용|영업용|상업용?)\s*(?:차량|통행)?\s*(?:비중|비율)',
    'length':r'(?:같은\s*)?(?:제한\s*|규제\s*)?구간\s*(?:길이|거리)',
    'factor':r'(?:규제\s*대상\s*)?(?:평균\s*)?NOx\s*(?:배출\s*)?계수',
    'car_share':r'승용(?:차)?\s*(?:통행\s*)?비중','van_share':r'승합(?:차)?\s*(?:통행\s*)?비중',
    'truck_share':r'화물(?:차)?\s*(?:통행\s*)?비중','special_share':r'특수(?:차)?\s*(?:통행\s*)?비중',
}
UNITS = {'대':r'대|건','%':r'%|퍼센트','km':r'km|킬로미터','g/km':r'g\s*/\s*km'}


def _hour(token, period):
    value = int(token)
    if not period:
        return value
    if not 1<=value<=12:
        raise ValueError('오전·오후가 붙은 시간은 1~12시로 알려주세요.')
    return value%12+12*(period in ('오후','저녁'))


def _extract(text, pending, place, place_quote, opening):
    source = source_data()
    proposals = {}

    def put(key,value,quote,label):
        if key in proposals and value!=proposals[key]['value']:
            raise ValueError(label+'에 적용할 값을 하나로 알려주세요.')
        proposals[key] = dict(key=key,value=value,quote=quote,label=label)

    if place: put('place',place,place_quote,'대상 지역')
    if match:=FULL.search(text):
        put('base',[[0,24]],match[0],'평일 전일 비교 시나리오')
        put('official',False,match[0],'사용자가 지정한 기준안 시간')
    elif text==OFFICIAL:
        put('base',[[6,21]],text,'수원시 공표 시간')
        put('official',True,text,'공표 운영시간 적용')
    windows = {}
    end = 0
    for match in TIME.finditer('' if text==OFFICIAL else text):
        if any(int(match[key] or 0) for key in ('m1','m2')):
            raise ValueError('공개 교통량의 시간 간격에 맞춰 분 단위 없이 정각 범위를 알려주세요.')
        side = 'base' if BASE_LABEL.search(text[end:match.start()]) or pending==('base',) else 'peak'
        windows.setdefault(side,[]).append([_hour(match['h1'],match['p1']),_hour(match['h2'],match['p2'] or match['p1'])])
        end = match.end()
    for side,values in windows.items():
        put(side,values,text,'기준안 제한 시간' if side=='base' else '출퇴근안 제한 시간')
        if side=='base': put('official',False,text,'사용자가 지정한 기준안 시간')
    if match:=REGISTER_NO.search(text):
        put('register',False,match[0],'등록 구성 대용 해제')
    elif text==REGISTER or (match:=REGISTER_YES.search(text)) and not re.match(NEG,text[match.end():]):
        put('register',True,text if text==REGISTER else match[0],'수원시 등록 구성을 통행 구성으로 선택')
    if match:=re.search(r'(?:사업용|영업용|상업용?)\s*(?:차량)?\s*(?:예외|면제)\s*(?:없이|취소|해제)',text):
        put('exception',False,match[0],'사업용 통행 예외 해제')
    elif (match:=EXCEPTION.search(text)) and not re.match(NEG,text[match.end():]):
        put('exception',True,match[0],'사업용 통행 예외 적용')
        put('view','business',match[0],'사업용 예외 차이 검토')
    if match:=re.search(r'등록\s*자료.{0,28}(?:가정|보여)',text):
        if 'view' not in proposals:
            put('view','basis',match[0],'등록자료 가정 확인')
    elif (match:=re.search(r'차종\s*별.{0,24}(?:변화|비교|흐름|통행)',text)) and 'view' not in proposals:
        put('view','classes',match[0],'차종별 흐름 비교')
    elif (match:=re.search(r'감축량|NOx를?\s*(?:계산|비교)|배출\s*(?:변화|감소)',text,re.I)) and 'view' not in proposals:
        put('view','effects',match[0],'구간 NOx 평가')
    elif opening and 'view' not in proposals:
        put('view','traffic',opening[0],'시간대별 통행 평가')
    if opening or pending==('site',) or re.search(r'교통량\s*(?:적용|사용)|지점\s*(?:변경|은|:)',text):
        sites = set(source['sites'])|set(source['excluded'])
        for site in sorted(sites):
            if site in text:
                put('site',site,site,'같은 교차로 관측 지점')
    for key,pattern in LABELS.items():
        label,unit,_ = SPECS[key]
        for value,quote in _values(text,pattern,UNITS[unit],bare=pending==(key,)):
            put(key,int(value) if unit=='대' and value.is_integer() else value,quote,label)
    return proposals


def try_respond(previous,text,regions,*,config=None):
    old = previous or {}
    active = old.get('route')==KIND and not re.search(RESET,text)
    opening = OPENING.search(text) if WINDOW_SCOPE.search(text) else None
    if not (active or opening) or EXIT.search(text):
        return None
    before = deepcopy(old['fields']) if active else {}
    pending = tuple((old.get('pending_recheck') or {}).get('keys',())) if active else ()
    place,quote,issue = _place(text,regions)
    region_text = re.sub(r'\s*변경(?:해\s*(?:줘요?|주세요)|합니다)?[.!?]?\s*$', '', text)
    region_reply = place and (is_region_reply(region_text,place['code'],regions) if 'code' in place else
                              is_region_reply(region_text,'whole',[dict(code='whole',name=place['name'])]) or region_text.strip() == quote)
    if not (opening or region_reply or re.search(r'(?:대상\s*)?지역\s*(?:은|을|:)',text)):
        place,quote,issue = None,None,None
    from .conversation import new_state

    saved = deepcopy(old or new_state())
    archive_result(saved)
    question = ((saved['question']+'\n' if active else '')+text)[-4000:]
    state = new_state()
    state.update(route=KIND,fields=before,question=question,revision=saved['revision']+1,history=saved['history'],
                 messages=[*saved['messages'][-38:],dict(role='user',content=text)])

    def finish(summary,keys=(),prompt='',choices=()):
        if keys:
            state['pending_recheck'] = dict(keys=list(keys),prompt=prompt,origin='model_missing_input')
            state['clarification'] = dict(prompt=prompt,choices=list(choices),reason='같은 지점과 시간대에서 관측과 추정을 구분합니다.')
        state['messages'].append(dict(role='assistant',content=' '.join(filter(None,(summary,prompt)))))
        return state

    def hold(prompt):
        if old.get('result'):
            state.update(result=old['result'],result_revision=result_revision(old))
        return finish('',pending or ('conditions',),prompt)

    try:
        if issue: return hold(str(issue))
        proposals = _extract(text,pending,place,quote,opening)
        if not proposals: return None
        updates = {key:row['value'] for key,row in proposals.items()}
        fields = deepcopy(before)
        if place and fields.get('place') not in (None,place):
            fields = {key:fields[key] for key in ('base','peak','view','exception') if key in fields and not (key=='base' and fields.get('official'))}
        for side in ('base','peak'):
            if (side in updates and updates[side]!=fields.get(side) or 'site' in updates and updates['site']!=fields.get('site')):
                fields.pop(side+'_count',None)
        fields.update(updates)
        accepted = select(text,list(proposals.values()),
            '확인할 조건은 기준안과 출퇴근안의 시간, 교차로, 같은 지점의 통행량 및 차종 가정입니다. 원문에 없는 배출 등급·통행·면제 효과를 추가하지 마세요.',
            config) if config is not None else []
        calculated = build(fields,question)
    except ProviderError as error:
        state['extraction'] = dict(message=text,interpreter='llm_rejected',failure_code=error.code,ai_updates={},applied_fields={})
        return hold('AI가 이번 입력을 모두 확인하지 못했습니다. 바꿀 조건과 단위를 다시 알려주세요.')
    except ValueError as error:
        return hold(str(error))
    state.update(fields=fields,result=calculated)
    if accepted:
        state['interpreter'] = 'compatible_llm'
        state['extraction'] = dict(message=text,interpreter='compatible_llm',ai_updates=updates,applied_fields=updates,
            proposals=[dict(key=row['key'],value=row['value'],quote=row['quote'],status='accepted',reason='원문에서 조건과 단위 확인')
                       for row in accepted])
    return finish(calculated['summary'],*next_input(fields,calculated['document']['work']))
