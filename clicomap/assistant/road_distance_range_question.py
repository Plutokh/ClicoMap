"""Check what an uncertain road-cleaner distance includes before applying rates."""

from copy import deepcopy
import re

from clicomap.reporting.road_distance_range import COST_CHOICE, DISTANCE_CHOICE, EFFECT_CHOICE, KIND, LABELS, build, missing

from .conversation_state import archive_result, result_revision
from .extraction_grounding import MONEY_NUM, NEG, NUM, number_value
from .provider import ProviderError
from .region_intake import city_label, is_region_reply, resolve
from .source_selection import select


TYPES = {'vacuum':r'분진\s*흡입\s*(?:청소\s*)?차|흡진\s*차','sweeper':r'(?:진공\s*)?노면\s*청소\s*차'}
VEHICLE = '|'.join((r'청소\s*차',*TYPES.values()))
PUBLIC = r'공개\s*(?:참고|자료|기준|대용)|환경공단\s*(?:작업거리|매뉴얼)|매뉴얼\s*(?:기준|작업거리)'
RANGE = re.compile(rf'(?P<lo>{NUM})\s*(?:km\s*)?(?:[~∼～–—-]|에서|부터)\s*(?P<hi>{NUM})\s*km(?![A-Za-z/])',re.I)
POINT = re.compile(rf'(?:하루(?:\s*거리)?|(?<!공차 )(?<!공차이동 )(?<!공차주행 )(?:주행|청소|작업)\s*거리)\s*(?:를|는|는요|:)?\s*(?P<value>{NUM})\s*km(?![A-Za-z/])',re.I)
ATTACH = r'\s*(?:이|가|은|는|을|를|도|:)?\s*'
RESET = r'새\s*질문|처음부터|다른\s*사업'
WORK = r'실제\s*(?:청소|작업)(?:한)?\s*거리|(?:청소|작업)\s*거리\s*기준'
TOTAL = r'(?:공차\s*이동(?:을)?\s*포함한\s*)?총\s*(?:주행|이동)\s*거리|공차.{0,12}포함'
NET = r'순\s*감축|차량\s*(?:자체\s*)?배출(?:까지|도|을)?\s*(?:반영|차감|빼고|포함)'
CHOICES = {'work':'실제 청소 거리로 계산', 'total':'공차 포함 총 주행거리로 계산'}
REFERENCE_CHOICES = (DISTANCE_CHOICE,EFFECT_CHOICE,COST_CHOICE)
EFFECT_REFERENCE = r'KIST\s*(?:[·ㆍ]|와)?\s*대전(?:\s*작업거리)?(?:의)?\s*(?:PM\s*10\s*)?대용\s*계수'
COST_REFERENCE = r'울산항(?:만공사)?\s*(?:55\s*일\s*)?계약(?:의)?\s*(?:일당|일\s*단가)(?:\s*대용값)?'
OWN_FLEET = r'기존\s*(?:분진흡입차|청소차|차량)(?:를|을)?\s*(?:로\s*)?(?:추가\s*)?(?:운행|운영|가동)|자체\s*보유\s*(?:차|차량)'
RENTAL = r'임차|임대|렌탈'
MASS = r'(?:kg|g)\s*/\s*km(?![A-Za-z])'
VARIABLES = {
    'share': (r'(?:실제\s*)?(?:청소|작업)(?:한)?\s*(?:비중|비율)', NUM, r'%'),
    'deadhead': (r'(?:하루\s*)?공차(?:로)?\s*(?:이동|주행)?\s*거리', NUM, r'km(?![A-Za-z/])'),
    'cost_rate': (r'(?:주행거리(?:당)?\s*)?(?:거리당\s*)?운행\s*(?:비|단가)|km당\s*(?:비용|단가)', MONEY_NUM, r'원\s*/\s*km(?![A-Za-z])'),
    'fixed': (r'(?:하루\s*)?고정\s*(?:운영)?\s*비', MONEY_NUM, r'원(?:\s*/\s*일)?(?!\s*/)'),
    'day_cost': (r'일당\s*(?:총)?\s*비용|하루\s*총\s*비용|일\s*계약비', MONEY_NUM, r'원(?:\s*/\s*일)?(?!\s*/)'),
    'avoided': (r'(?:청소거리당\s*)?(?:재비산\s*)?PM\s*10\s*(?:감축|회피)\s*계수', NUM, MASS),
    'work_emit': (r'작업\s*(?:주행)?\s*PM\s*10\s*(?:배출\s*)?계수', NUM, MASS),
    'travel_emit': (r'공차\s*(?:주행)?\s*PM\s*10\s*(?:배출\s*)?계수', NUM, MASS),
    'days': (r'(?:작업|운행|청소)\s*일수', NUM, r'일'),
}
UNSAFE_TAIL = r'\s*(?:이상|이하|미만|초과|(?:~|∼|–|부터|에서|또는)\s*\d)'


def _place(text,regions):
    code,issue = resolve(text,regions)
    if code:
        name = next(row['name'] for row in regions if row['code']==code)
        return dict(name=name,code=code),text,None
    if city:=city_label(text,regions):
        # This scenario consumes declared distances and factors, so the
        # display scope can be a city name without a district lookup.
        return dict(name=city[0],whole=True),city[1],None
    return None,None,issue


def _inputs(text,fields,pending,place,place_quote):
    records = {}

    def put(key,value,quote,label):
        if key in records and records[key]['value']!=value:
            raise ValueError(f'{label}에 적용할 값을 확인해 주세요.')
        records[key] = dict(key=key,value=value,quote=quote,label=label)

    if place:
        put('place',place,place_quote,'대상 지역')
    for key,pattern in TYPES.items():
        if (match:=re.search(pattern,text)) and not re.match(NEG,text[match.end():]):
            put('vehicle_type',key,match[0],'대상 청소차 종류')
    if match:=re.search(OWN_FLEET,text):
        put('own_fleet',True,match[0],'기존 차량 운행')
    elif (match:=re.search(RENTAL,text)) and not re.match(NEG,text[match.end():]):
        put('own_fleet',False,match[0],'임차 검토')
    for match in RANGE.finditer(text):
        if text==DISTANCE_CHOICE:
            break
        if not re.match(NEG,text[match.end():]):
            if re.search(r'공차\s*(?:이동|주행)?\s*거리\s*(?:는|가|를)?\s*$',text[:match.start()]):
                raise ValueError('공차 이동 범위와 하루 청소·총 주행거리 범위를 구분해 주세요.')
            put('distance',[number_value(match['lo']),number_value(match['hi'])],match[0],'하루 거리 하한과 상한')
    if 'distance' not in records and (match:=POINT.search(text)):
        if not re.match(NEG,text[match.end():]) and not re.match(UNSAFE_TAIL,text[match.end():]):
            value = number_value(match['value'])
            put('distance',[value,value],match[0],'하루 거리')
    scopes = [(key,match[0]) for key,pattern in (('work',WORK),('total',TOTAL))
              if (match:=re.search(pattern,text)) and not re.match(NEG,text[match.end():])]
    if len(scopes)==1:
        put('basis',*scopes[0],'입력 거리 구분')
    if match:=re.search(NET,text):
        put('wants_net',not bool(re.match(NEG,text[match.end():])),match[0],'차량 자체 배출을 차감하는 범위')
    for key,(label,number,unit) in VARIABLES.items():
        matches = list(re.finditer(rf'(?:{label}){ATTACH}(?P<n>{number})\s*(?P<u>{unit})',text,re.I))
        if pending==key and (bare:=re.fullmatch(rf'(?P<n>{number})\s*(?P<u>{unit})\s*(?:입니다|이에요|예요|이요|요)?[.!]?',text,re.I)):
            matches.append(bare)
        for match in matches:
            tail = text[match.end():]
            if re.match(NEG,tail):
                continue
            if re.match(UNSAFE_TAIL,tail):
                raise ValueError(f'{LABELS[key][0]}에 적용할 값 하나를 알려주세요.')
            value = number_value(match['n'])
            if key in ('avoided','work_emit','travel_emit') and match['u'].lower().startswith('g'):
                value /= 1000
            put(key,value,match[0],LABELS[key][0])
    reference = re.search(PUBLIC,text)
    if reference and not re.match(NEG,text[reference.end():]):
        vehicle = records.get('vehicle_type',{}).get('value',fields.get('vehicle_type'))
        scope = records.get('basis',{}).get('value',fields.get('basis'))
        if ('distance' not in records and 'distance' not in fields and vehicle and scope in (None,'work')
                and (pending=='distance' or re.search(r'작업\s*거리|청소\s*거리',text))):
            put('distance_reference',True,reference[0],'공개 작업거리 적용 요청')
            if not scope:
                put('basis','work',reference[0],'공개 작업거리의 범위')
    for choice,key,label in ((DISTANCE_CHOICE,'distance_reference','환경공단 작업거리'),
                             (EFFECT_CHOICE,'effect_reference','PM10 대용계수'),(COST_CHOICE,'cost_reference','울산항 계약 일당')):
        if text==choice:
            put(key,True,text,label)
            if key=='distance_reference':
                put('basis','work',text,'공개 작업거리의 범위')
    for key,pattern,label in (('effect_reference',EFFECT_REFERENCE,'PM10 대용계수'),
                              ('cost_reference',COST_REFERENCE,'울산항 계약 일당')):
        if match:=re.search(rf'{pattern}\s*(?:을|를|으로|로)?\s*(?:적용|사용|써)',text,re.I):
            put(key,True,match[0],label)
    return list(records.values())


def _merge(fields,updates):
    kept = fields.copy()
    if 'place' in updates and fields.get('place') not in (None,updates['place']):
        kept = {}
    if 'basis' in updates and kept.get('basis') not in (None,updates['basis']):
        for key in ('distance','distance_reference','share','deadhead'):
            kept.pop(key,None)
    if 'vehicle_type' in updates and fields.get('vehicle_type') not in (None,updates['vehicle_type']):
        for key in ('distance_reference','effect_reference','cost_reference','avoided','work_emit','travel_emit'):
            kept.pop(key,None)
    if updates.get('own_fleet') and 'cost_reference' not in updates:
        kept.pop('cost_reference',None)
    if 'day_cost' in updates and not {'fixed','cost_rate'}&updates.keys():
        kept.pop('cost_rate',None)
        kept.pop('fixed',None)
    if 'cost_rate' in updates and 'day_cost' not in updates:
        kept.pop('day_cost',None)
    for explicit,reference in (({'distance'},'distance_reference'),({'avoided'},'effect_reference'),
                               ({'day_cost','cost_rate','fixed'},'cost_reference')):
        if explicit & updates.keys():
            kept.pop(reference,None)
        elif reference in updates:
            if reference=='cost_reference' and explicit & fields.keys():
                raise ValueError('현재 입력한 비용이 있습니다. 같은 비용에 다른 계약의 일당 대용값을 섞을 수 없습니다.')
            for key in explicit:
                kept.pop(key,None)
    return {**kept,**updates}


def try_respond(previous,text,regions,*,config=None):
    old = previous or {}
    active = old.get('route')==KIND and not re.search(RESET,text)
    opening = re.search(VEHICLE,text) and re.search(r'거리|\d\s*km',text) and (RANGE.search(text) or re.search(PUBLIC,text))
    if not (active or opening):
        return None
    region_text = re.sub(rf'{EFFECT_REFERENCE}|{COST_REFERENCE}',' ',text,flags=re.I).strip()
    place,quote,issue = _place(region_text,regions) if region_text!=text or text not in REFERENCE_CHOICES else (None,None,None)
    if place and not place.get('whole'):
        quote = text
    pending = next(iter((old.get('pending_recheck') or {}).get('keys',())),None) if active else None
    follow = RANGE.search(text) or POINT.search(text) or text in REFERENCE_CHOICES or re.search(
        rf'{WORK}|{TOTAL}|{NET}|{PUBLIC}|{EFFECT_REFERENCE}|{COST_REFERENCE}|{OWN_FLEET}',text,re.I) or any(
        re.search(label,text,re.I) for label,_,_ in VARIABLES.values()) or pending and re.match(NUM,text) or place and (
        text==quote or place.get('code') and is_region_reply(text,place['code'],regions) or
        place.get('whole') and re.fullmatch(rf'(?:대상\s*지역은\s*)?{re.escape(quote)}\s*(?:전체)?(?:입니다|로\s*변경해줘)?[.!]?',text))
    if not (opening or active and follow):
        return None
    if active and not re.search(VEHICLE,text) and re.search(r'보일러|경유버스|사업장\s*방지시설|육상전력',text):
        return None
    from .conversation import new_state

    saved = deepcopy(old or new_state())
    archive_result(saved)
    fields = deepcopy(saved['fields']) if active else {}
    question = ((saved['question']+'\n추가 조건: ' if active else '')+text)[-4000:]
    state = new_state()
    state.update(route=KIND,fields=fields,revision=saved['revision']+1,history=saved['history'],
                 question=question,messages=[*saved['messages'][-38:],dict(role='user',content=text)])

    def reply(summary,field,prompt):
        if prompt:
            choices = list(CHOICES.values()) if field=='basis' else []
            vehicle = state['fields'].get('vehicle_type')
            if field=='distance' and vehicle and state['fields'].get('basis')!='total':
                choices.append(DISTANCE_CHOICE)
            if field=='cost_rate' and vehicle=='vacuum' and not state['fields'].get('own_fleet'):
                choices.append(COST_CHOICE)
            if field=='avoided' and vehicle=='vacuum':
                choices.append(EFFECT_CHOICE)
            state['clarification'] = dict(prompt=prompt,choices=choices,
                                          reason='청소 작업과 이동 거리를 구분하고 같은 차량 범위의 비용과 효과를 적용합니다.')
            if field:
                state['pending_recheck'] = dict(keys=[field],prompt=prompt,origin=KIND)
        state['messages'].append(dict(role='assistant',content='\n\n'.join(filter(None,(summary,prompt)))))
        return state

    def hold(prompt):
        if active and old.get('result'):
            state.update(result=old['result'],result_revision=result_revision(old))
        return reply('기존 입력을 유지했습니다.' if active else '',pending,prompt)

    try:
        if issue:
            return hold(str(issue))
        candidates = _inputs(text,fields,pending,place,quote)
        if not candidates:
            return hold(missing(fields)[1] or '바꿀 거리, 비용 또는 배출계수와 단위를 알려주세요.')
        updates = {row['key']:row['value'] for row in candidates}
        proposed = _merge(fields,updates)
        confirmed = select(text,candidates,'청소차 거리 하한과 상한, 전체 거리 기준인지 청소 작업 거리 기준인지, 단가와 PM10 단위를 원문에서 확인하세요.',
                           config) if config and text not in (*CHOICES.values(),*REFERENCE_CHOICES) else []
        result = build(proposed,question)
    except ProviderError as error:
        state['extraction'] = dict(message=text,interpreter='llm_rejected',failure_code=error.code,ai_updates={},applied_fields={})
        return hold('이번 입력의 AI 확인에 실패했습니다. 바꿀 값과 단위를 다시 알려주세요.')
    except (ValueError,OverflowError) as error:
        return hold(str(error))
    state.update(fields=proposed,result=result)
    if confirmed:
        state['extraction'] = dict(message=text,interpreter='compatible_llm',ai_updates=updates,applied_fields=updates,
            proposals=[dict(key=row['key'],value=row['value'],quote=row['quote'],status='accepted',reason='원문의 항목과 단위를 확인')
                       for row in confirmed])
    return reply(result['summary'],*missing(proposed))
