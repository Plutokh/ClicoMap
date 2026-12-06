"""Collect source-anchored inputs for delivery motorcycle follow-up questions."""

from copy import deepcopy
import re

from clicomap.planning.delivery_moto import (
    CAPSS_CHOICES, CAPS, CAP_CHOICE, DIRECT_FACTORS, DIRECT_SPECS, ELECTRIC, EQUAL_GRANT, EXTRA_INCLUDED, PAYMENT_KEYS, RENT_SPLIT,
    SPECS, SPECIES, STABLE_ACTIVITY, next_input,
)
from clicomap.reporting.delivery_moto import KIND, build

from .conversation_state import archive_result, result_revision
from .extraction_grounding import ALIASES as POLLUTANT_ALIASES, MONEY_NUM, NEG, number_value, positive_species
from .provider import ProviderError
from .region_intake import is_region_reply
from .road_distance_range_question import _place
from .source_selection import select
from .sweeping_service_question import RESET
from .sweeping_trial_question import SCALAR, _values


DELIVERY = re.compile(r'배달[^.!?]{0,10}(?:이륜차|오토바이)|(?:이륜차|오토바이)[^.!?]{0,10}배달',re.I)
TRANSITION = re.compile(r'전기\s*이륜차|전기\s*오토바이|전기로\s*(?:바꾸|전환)|배터리\s*(?:구독|대여|교환)',re.I)
ELECTRIC_VEHICLE = re.compile(r'전기\s*(?:이륜차|오토바이)|전기로\s*(?:바꾸|전환|요)')
ELECTRIC_YES = re.compile(r'(?:네|예|맞아요|맞습니다)(?:[, ]+맞(?:아요|습니다))?[.!]?')
DIRECT_QUESTION = re.compile(r'감축|저감|배출|줄(?:어|일|이|어요)')
NON_DIRECT_QUESTION = re.compile(r'건강|(?:대기|주변|지역|노출)\s*농도|µg/m|μg/m|최적화|대안\s*순위')
EXIT = re.compile(r'청소\s*차|마을\s*버스|통학\s*버스|항만\s*화물차|다른\s*정책')
VIEW = (
    ('activity',r'등록.{0,18}(?:대수|대).{0,28}(?:실제|배달|투입)|일별\s*투입\s*(?:검증|집계)'),
    ('payers',r'부담\s*주체|누가\s*(?:부담|내)|(?:지급|비용)\s*주체'),
    ('effect',r'(?:감축량|배출효과|배출량).{0,15}(?:달라|비교|계산|알려|얼마|어떻게)|(?:주행|운행)\s*거리를?.{0,18}(?:절반|반만)'),
    ('compare',r'(?:보조금|지원금).{0,48}비교|(?:다시\s*)?구독비\s*비교|공공\s*비용\s*비교'),
)
UNITS = {'대':'대','년':'년','원':'원','원/대·년':r'원(?:\s*/\s*대[·ㆍ]년)?','원/년':r'원(?:\s*/\s*년)?',
         'km/년':r'km(?:\s*/\s*년)?','g/km':r'g\s*/\s*km','%':r'%|퍼센트'}
ALIASES = {
    'count':r'전환할\s*(?:이륜차\s*)?대수|전환\s*예정', 'years':r'(?:공통\s*)?평가\s*기간|비교\s*기간|기간',
    'grant_a':r'구매안\s*(?:대당\s*)?(?:공공\s*)?(?:구매\s*)?보조금', 'grant_b':r'구독안\s*(?:대당\s*)?(?:공공\s*)?(?:구매\s*)?보조금',
    'rent':r'(?:대당\s*연간|연간\s*대당)\s*(?:배터리\s*)?구독료|배터리\s*대당\s*연간\s*구독료',
    'private_pct':r'업체\s*(?:가\s*)?(?:구독료\s*)?부담(?:률)?|구독료(?:는|의)?\s*업체가',
    'registered':r'(?:업체\s*)?(?:이륜차\s*)?등록\s*(?:대수)?', 'dispatched':r'(?:하루\s*)?(?:실제\s*)?배달\s*(?:에\s*)?투입(?:\s*대수)?',
    'fleet_km':r'(?:예상|기준)\s*연간\s*(?:대체\s*)?주행거리\s*(?:합계|총량)|(?:예상|기준)\s*연간\s*총\s*주행거리',
    'distance_pct':r'예상\s*대비(?:\s*연간\s*주행거리)?',
    'factor':r'기존\s*이륜차(?:의)?\s*(?:배기관\s*)?(?:NOx|PM2\.5|PM10|VOC|CO)\s*(?:배출\s*)?계수',
}
CHOICES = (
    (EQUAL_GRANT,'equal_grant',True,'두 안의 구매 보조금 기준'),
    (EXTRA_INCLUDED,'included',True,'배터리 교체비의 구독 포함 여부'),
    (RENT_SPLIT,'city_balance',True,'업체 부담을 뺀 구독료 지자체 부담'),
    (STABLE_ACTIVITY,'aligned',True,'두 대수 자료의 모집단 일치'),
    *((CAP_CHOICE.format(row[0]),'cap',key,'대구 1차 공고의 차급별 지원 상한') for key,row in CAPS.items()),
    *((phrase,'capss',key,'기존 이륜차의 CAPSS 실적용연식·배기량') for key,phrase in CAPSS_CHOICES.items()),
)
PAYER_WORDS = r'(?:배터리\s*공급사|공급사|지자체|업체|라이더|배달원)'
PAYER_LABELS = {'fuel_payer':r'(?:기존\s*)?(?:차량\s*)?연료비','electricity_payer':r'(?:전환\s*후\s*)?(?:충전비|전기료)',
                'replacement_payer':r'(?:별도\s*)?배터리\s*교체비'}
RELATIVE = re.compile(rf'예상(?:보다|의|\s*대비)?\s*(?:절반|반만|반으로|(?P<percent>{SCALAR})\s*(?:%|퍼센트)\s*(?P<direction>줄|적|감소|늘|많|증가))')
DIRECT_ALIASES = {
    'replacement_km':r'(?:연간|1년간|연)\s*(?:실제로?\s*)?(?:대체하는|대체된|대체할|대체)\s*(?:총\s*)?주행거리(?:\s*(?:합계|총량))?',
    'per_vehicle_km':r'(?:대당|한\s*대당)\s*(?:연간|1년간|연)\s*(?:실제로?\s*)?(?:대체하는|대체된|대체할|대체)?\s*주행거리',
    **{key:rf'(?:기존\s*이륜차(?:의)?\s*)?(?:{POLLUTANT_ALIASES[species]})\s*(?:배출\s*)?계수'
       for species,key in DIRECT_FACTORS.items()},
}
NAMED_FACTOR = r'(?:배출\s*)?계수'


def _extract(text, pending, place, place_quote, opening, fields, direct):
    found = {}

    def put(key,value,quote,label):
        if key in found and found[key]['value']!=value:
            raise ValueError(f'{label}에 적용할 값을 하나로 알려주세요.')
        found[key] = dict(key=key,value=value,quote=quote,label=label)

    if place:
        put('place',place['name'],place_quote,'대상 지역')
    for view,pattern in VIEW:
        if match:=re.search(pattern,text):
            put('view',view,match[0],'검토 목적')
            break
    if direct:
        if opening and found.get('view',{}).get('value') in (None,'effect'):
            found.pop('view',None)
            put('view','direct',opening[0],'배기관 배출 감축')
        elif found.get('view',{}).get('value')=='effect':
            found.pop('view')
    if 'view' not in found and opening and not fields:
        put('view','compare',opening[0],'구매·구독 비용 비교')
    direct = found.get('view',{}).get('value',fields.get('view'))=='direct'
    if direct:
        if match:=ELECTRIC_VEHICLE.search(text):
            rejected = re.match(NEG,text[match.end():])
            put('electric',not bool(rejected),text[match.start():match.end()+(rejected.end() if rejected else 0)],'전기 이륜차 전환')
        elif pending==('electric',) and ELECTRIC_YES.fullmatch(text):
            put('electric',True,text,'사용자가 확인한 직전 전기 이륜차 조건')
        if species:=list(dict.fromkeys(s for s in positive_species(text) if s in DIRECT_FACTORS)):
            previous = fields.get('pollutants',[])
            only_factor = re.search(NAMED_FACTOR,text) and not re.search(r'대상\s*(?:배출\s*)?물질|(?:결과|감축량)\s*(?:을|를)?\s*(?:보여|계산)',text)
            if not (previous and only_factor):
                additions = any(re.search(rf'(?:{POLLUTANT_ALIASES[s]})\s*(?:도|까지)',text,re.I) for s in species)
                if additions:
                    species = list(dict.fromkeys([*previous,*species]))
                put('pollutants',species,text,'대상 배출 물질')
        for key,(label,unit,_) in DIRECT_SPECS.items():
            pattern = rf'(?:{DIRECT_ALIASES[key]})|{re.escape(label)}'
            for value,quote in _values(text,pattern,UNITS[unit],bare=pending==(key,)):
                if key=='replacement_km' and re.search(r'(?:대당|한\s*대당)\s*$',text[:text.index(quote)]):
                    continue
                put(key,value,quote,label)
    lines = text.splitlines()
    for phrase,key,value,label in CHOICES:
        if phrase in lines:
            put(key,value,phrase,label)
    if 'city_balance' not in found and (match:=re.search(r'(?:업체.{0,14})?나머지(?:를|는)?\s*지자체(?:가|에서)?\s*(?:전액\s*)?부담',text)) and not re.match(NEG,text[match.end():]):
        put('city_balance',True,match[0],'업체 부담을 뺀 구독료 지자체 부담')
    for ratio,pattern in ((50,r'구독료.{0,12}업체(?:가|에서)?\s*(?:절반|반만|반을)\s*(?:을\s*)?부담'),
                          (100,r'구독료.{0,12}업체(?:가|에서)?\s*(?:전액|모두)\s*(?:을\s*)?부담')):
        if (match:=re.search(pattern,text)) and not re.match(NEG,text[match.end():]):
            put('private_pct',ratio,match[0],SPECS['private_pct'][0])
    relative_quotes = []
    for match in RELATIVE.finditer(text):
        clause = re.split(r'[.!?\n,;]',text[:match.start()])[-1]
        if re.search(r'지원금|보조금|구매비|충전비|연료비|부담률',clause) or re.match(NEG,text[match.end():]):
            continue
        rent = bool(re.search(r'구독료',clause))
        distance = bool(re.search(r'(?:주행|운행)\s*거리',clause))
        if rent and distance:
            raise ValueError('예상과 달라지는 항목이 구독료인지 주행거리인지 하나로 알려주세요.')
        if not (rent or distance or fields.get('view')=='effect'):
            continue
        ratio = 50
        if match['percent'] is not None:
            change = number_value(match['percent'])
            if change<0:
                raise ValueError('늘거나 줄어드는 비율은 양수로 알려주세요.')
            ratio = 100-change if match['direction'] in ('줄','적','감소') else 100+change
        key = 'rent_pct' if rent else 'distance_pct'
        put(key,ratio,match[0],SPECS[key][0])
        relative_quotes.append((key,match[0]))
        if 'view' not in found and not direct:
            put('view','compare' if rent else 'effect',match[0],'구독료 변경' if rent else '주행거리 변화 효과')
    for key,(label,unit,_) in SPECS.items():
        if direct and key=='factor':
            continue
        label_pattern = re.escape(label).replace(r'\ ',r'\s*')
        pattern = '|'.join((label_pattern,ALIASES[key])) if key in ALIASES else label_pattern
        if direct and key=='count' and opening:
            pattern += '|'+re.escape(opening[0])
        for value,quote in _values(text,pattern,UNITS[unit],MONEY_NUM if unit.startswith('원') else SCALAR,bare=pending==(key,)):
            if any(key==matched_key and quote in span for matched_key,span in relative_quotes):
                continue
            if unit in ('대','년','원','원/년','원/대·년') and value.is_integer():
                value = int(value)
            put(key,value,quote,label)
    if not direct:
        species_pattern = '|'.join(map(re.escape,SPECIES))
        for match in re.finditer(rf'(?:배출\s*물질|대상\s*물질|물질)(?:은|을|:)?\s*(?P<s>{species_pattern})|(?P<factor>{species_pattern})\s*(?:배출\s*)?계수',text,re.I):
            if re.match(NEG,text[match.end():]):
                continue
            literal = match['s'] or match['factor']
            put('species',next(s for s in SPECIES if s.casefold()==literal.casefold()),match[0],'대상 배출 물질')
    for key, label in PAYER_LABELS.items():
        for match in re.finditer(rf'(?:{label})(?:는|은|를|을|\s*부담(?:은|:))?\s*(?P<p>{PAYER_WORDS})(?:가|이|에서)?(?:\s*(?:부담|지급))?',text):
            if re.match(NEG,text[match.end():]):
                continue
            name = re.sub(r'\s+','',match['p'])
            payer = {'배터리공급사':'provider','공급사':'provider','지자체':'government','업체':'operator','라이더':'rider','배달원':'rider'}[name]
            put(key,payer,match[0],PAYMENT_KEYS[key]+' 부담 주체')
    return found


def try_respond(previous, text, regions, *, config=None):
    old = previous or {}
    active = old.get('route')==KIND and not re.search(RESET,text)
    delivery = DELIVERY.search(text)
    intake = (delivery and re.search(r'전환|교체|바꾸',text) and DIRECT_QUESTION.search(text)
              and not NON_DIRECT_QUESTION.search(text) and not RELATIVE.search(text))
    direct = bool(intake or active and old.get('fields',{}).get('view')=='direct')
    opening = delivery if TRANSITION.search(text) or intake else None
    if not (active or opening) or EXIT.search(text):
        return None
    place,quote,issue = _place(text,regions)
    location = re.sub(r'\s*변경(?:해\s*(?:줘요?|주세요)|합니다)?[.!?]?\s*$', '', text)
    region_reply = bool(place and is_region_reply(location,place.get('code','whole'),regions if 'code' in place else [dict(code='whole',name=place['name'])]))
    if not (opening or region_reply or re.search(r'(?:대상\s*)?지역\s*(?:은|을|:)',text)):
        place,quote,issue = None,None,None
    pending = tuple((old.get('pending_recheck') or {}).get('keys',())) if active else ()
    prior = deepcopy(old['fields']) if active else {}

    from .conversation import new_state

    saved = deepcopy(old or new_state())
    archive_result(saved)
    question = ((saved['question']+'\n' if active else '')+text)[-4000:]
    state = new_state()
    state.update(route=KIND,fields=prior,question=question,revision=saved['revision']+1,history=saved['history'],
                 messages=[*saved['messages'][-38:],dict(role='user',content=text)])

    def finish(summary,keys=(),prompt='',choices=()):
        if keys:
            state['pending_recheck'] = dict(keys=list(keys),prompt=prompt,origin='model_missing_input')
            state['clarification'] = dict(prompt=prompt,choices=list(choices),reason='비용 단위와 대수·주행거리의 집계 범위를 맞춥니다.')
        state['messages'].append(dict(role='assistant',content=' '.join(filter(None,(summary,prompt)))))
        return state

    def hold(prompt):
        if old.get('result') and active:
            state.update(result=old['result'],result_revision=result_revision(old))
        return finish('',pending or ('conditions',),prompt)

    try:
        if issue:
            return hold(str(issue))
        proposed = _extract(text,pending,place,quote,opening,prior,direct)
        if not proposed:
            return None
        updates = {key:row['value'] for key,row in proposed.items()}
        fields = deepcopy(prior) or {'view':'compare'}
        if place and fields.get('place') not in (None,place['name']):
            fields = {'view':fields['view']}
        if 'cap' in updates:
            for key in ('grant_a','grant_b','equal_grant'):
                fields.pop(key,None)
        if 'equal_grant' in updates:
            fields.pop('grant_b',None)
        if 'species' in updates and fields.get('species') not in (None,updates['species']):
            fields.pop('factor',None)
        if 'capss' in updates:
            fields.pop('factor',None)
        if 'rent' in updates:
            fields.pop('rent_pct',None)
        if 'included' in updates:
            for key in ('replacement','replacement_payer'):
                fields.pop(key,None)
        if 'replacement_km' in updates and 'per_vehicle_km' not in updates:
            fields.pop('per_vehicle_km',None)
        if 'per_vehicle_km' in updates and 'replacement_km' not in updates:
            fields.pop('replacement_km',None)
        fields.update(updates)
        accepted = select(text,list(proposed.values()),
            '배달 이륜차의 전환 대수, 등록 대수, 실제 일일 투입을 구분하세요. 주행거리의 예상 대비 비중과 구독료의 업체 부담률을 혼동하지 마세요. 공고 한도와 실제 보조금은 별개입니다.',
            config) if config is not None else []
        calculated = build(fields,question)
    except ProviderError as error:
        state['extraction'] = dict(message=text,interpreter='llm_rejected',failure_code=error.code,ai_updates={},applied_fields={})
        return hold('AI가 이번 입력을 확인하지 못했습니다. 변경할 수치와 단위를 다시 알려주세요.')
    except ValueError as error:
        return hold(str(error))
    state.update(fields=fields,result=calculated)
    if accepted:
        state['interpreter'] = 'compatible_llm'
        state['extraction'] = dict(message=text,interpreter='compatible_llm',ai_updates=updates,applied_fields=updates,
            proposals=[dict(key=row['key'],value=row['value'],quote=row['quote'],status='accepted',reason='원문에서 조건과 단위 확인') for row in accepted])
    return finish(calculated['summary'],*next_input(fields,calculated['document']['work']))
