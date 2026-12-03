"""Bind municipal diversion conditions without merging plan and actual quantities."""

from copy import deepcopy
import re

from clicomap.planning.waste_diversion import (
    BILLING, COST_SCOPE, EFF, GEOGRAPHY, INPUTS, KIND, MASS_FIELDS, MATCHED, PLAN_ALL, RATES, SAME_SERVICE, missing,
)
from clicomap.reporting.waste_diversion import build

from .conversation_state import archive_result, result_revision
from .extraction_grounding import NEG, number_value, positive_species
from .provider import ProviderError
from .region_intake import city_label, is_region_reply, resolve
from .source_selection import select


FACILITY = re.compile(r'소각\s*(?:장|시설|로)|환경에너지시설')
OUTAGE = re.compile(r'정기\s*(?:점검|정비|보수)|점검\s*기간|소각.{0,16}(?:중단|정지)|가동\s*중지')
TRANSFER = re.compile(r'외부\s*(?:반출|위탁|처리)|관외\s*(?:반출|위탁|처리)|다른\s*(?:시군구|시군|지자체|지역)(?:로|에|의)')
EVIDENCE = re.compile(r'(?:계근량|계근\s*(?:표|기록)|계약량|인계서).{0,42}(?:검증|어느|근거|맞춰|대조)|실제\s*운반.{0,18}(?:확인|검증)')
EMISSIONS = re.compile(r'배출.{0,28}(?:옮겨|이전|함께|비교|구분)|(?:관내|관외|외부|굴뚝|처리시설\s*밖).{0,18}(?:감축|배출)')
COST = re.compile(r'비용.{0,18}(?:같이|다시|비교|얼마|달라)|운전비\s*절감|외부\s*처리비.{0,18}(?:비교|절감)')
RESET = re.compile(r'처음부터|새\s*질문|다른\s*정책')
LEG = re.compile(r'빈\s*차|공차|적재\s*편도|왕복')
WANT_RETURN = re.compile(r'(?:공차|빈\s*차)(?:.{0,12}(?:복귀|돌아)).{0,18}(?:포함|넣|반영)')
SEP = r'\s*(?:을|를|이|가|은|는|:|=)?\s*'
NUMBER_PART = r'(?:[\d영공일이삼사오육칠팔구십백천만억조]|(?<=\d)[.,](?=\d))+'
QUANTITY = '-?'+NUMBER_PART
DISTANCE_CHANGE = re.compile(rf'왕복(?:\s*거리)?{SEP}({QUANTITY})\s*km\s*(?:에서|→)\s*({QUANTITY})\s*km',re.I)
ROUND_EDIT = re.compile(rf'(?:회당\s*)?왕복(?:\s*거리)?{SEP}({QUANTITY})\s*km(?![A-Za-z]|\s*(?:에서|→))',re.I)
FACILITY_OUTSIDE = re.compile(r'다른\s*(?:지자체|시군구|시군)로|관외\s*처리시설|(?:처리시설|처리장)이\s*(?:관할\s*밖|관외)')
MATCH_SCOPE = re.compile(r'(?:같은\s*(?:반출\s*건|차량)|동일\s*(?:반출\s*건|차량)).{0,25}(?:같은\s*기간|기간(?:입니다|이에요|으로|이\s*같|을\s*맞)|기간\s*확인)')
BAD_SCOPE = re.compile(r'(?:기간|반출\s*건|폐기물\s*종류).{0,14}(?:달라|다르|같지\s*않)|중복\s*(?:이|은)?\s*(?:있|발견)')
ALL = re.compile(r'계획량.{0,14}전량.{0,16}(?:인수|반입).{0,12}처리')
EQUAL = re.compile(r'관내\s*(?:기준안|소각장|기존안).{0,25}(?:같은|동일한)\s*물량.{0,14}(?:소각|처리)')
UNEQUAL = re.compile(r'관내\s*(?:기준안|소각장|기존안).{0,25}(?:다른|상이한)\s*물량.{0,14}(?:소각|처리)')
COST_SCOPE_RULES = (('separate',re.compile(r'처리비(?:와|랑|하고)?\s*운반비.{0,12}(?:별도|따로)|운반비(?:는|가|를)?\s*(?:별도|따로)')),
                    ('bundled',re.compile(r'(?:위탁|처리)\s*(?:계약)?\s*단가.{0,14}(?:운송비|운반비).{0,10}포함|운반비\s*포함\s*위탁')))
BILLING_RULES = {key:re.compile(r'(?:위탁비|처리비|정산).{0,30}'+amount+r'.{0,9}(?:기준|정산)')
                 for key,amount in (('received_t',r'반입\s*(?:계근)?량'),('treated_t',r'(?:최종|실제)\s*처리량'),
                                    ('dispatched_t',r'(?:발송지\s*|출발지\s*|반출지\s*)?반출\s*(?:계근)?량'))}
SPEC = r'(?:NOx|SO2|SO₂|PM[- ]?2\.5|PM[- ]?10|CO(?:2|₂)?|총먼지|질소산화물)'
UNITS = {'일':'일(?!당)','톤/일':r'(?:톤|t)(?:\s*/\s*(?:일|day|d))?','톤':r'(?:톤|t)',
         '톤/회':r'(?:톤|t)(?:\s*/\s*회)?','회':'회','km':r'km(?:\s*/\s*회)?',
         '원/톤':r'원\s*/\s*(?:톤|t)', '원/km':r'원\s*/\s*km','원/회':r'원\s*/\s*회',
         'kg/톤':r'(?P<mass>kg|g)\s*/\s*(?:톤|t)','g/km':r'g\s*/\s*km'}
RULES = {
    'days':r'(?:외부\s*반출\s*|반출\s*|평가\s*)?기간',
    'daily_plan':r'(?:일일|하루|일\s*평균)\s*(?:계획\s*)?반출량|하루에?\s*반출',
    'total_plan':r'(?:기간\s*계획|총\s*계획|전체\s*계획)\s*반출량',
    'contract_t':r'계약\s*(?:예정량|반출량|물량|량)',
    'dispatched_t':r'(?:출발지\s*|관내\s*)?반출\s*계근\s*(?:순중량|량|중량)?',
    'received_t':r'(?:처리장\s*|외부\s*)?반입\s*계근\s*(?:순중량|량|중량)?|처리장\s*계근량',
    'treated_t':r'외부\s*(?:시설|처리장|소각장)?\s*실제\s*(?:최종\s*)?처리량',
    'payload':r'(?:차량\s*)?(?:실적재|적재|유효\s*적재)\s*(?:한도|량)|차량\s*한\s*대당\s*적재',
    'trips':r'(?:기간\s*)?(?:실제\s*왕복\s*(?:운행\s*)?(?:횟수)?|(?:전체|총)\s*(?:왕복\s*)?(?:운행\s*)?(?:횟수)?(?=\s*[:=]?\s*\d))',
    'previous_round':r'(?:이전|기존|변경\s*전)\s*(?:회당\s*)?왕복\s*거리',
    'loaded':r'(?:회당\s*)?적재\s*(?:편도|출발)\s*거리',
    'empty':r'(?:회당\s*)?(?:공차|빈\s*차)\s*(?:복귀|귀로|돌아오는)\s*거리',
    'inside':r'(?:회당\s*)?관내\s*(?:왕복\s*)?(?:구간\s*)?거리',
    'inside_loaded':r'(?:회당\s*)?관내\s*적재\s*(?:구간\s*)?거리',
    'inside_empty':r'(?:회당\s*)?관내\s*(?:공차|복귀)\s*(?:구간\s*)?거리',
    'local_avoid':r'관내\s*(?:회피\s*가능|회피|줄어드는)\s*(?:운전|운영)\s*(?:비\s*)?단가',
    'treatment':r'외부\s*(?:처리|위탁)\s*(?:계약\s*)?단가',
    'km_rate':r'운반\s*(?:계약\s*)?(?:거리|km)\s*단가',
    'trip_rate':r'(?:왕복\s*)?(?:1회|회당)\s*운반\s*단가',
    'ton_rate':r'(?:톤당|중량)\s*운반\s*단가',
    'local_ef':rf'관내\s*소각\s*(?:{SPEC}\s*)?배출계수',
    'foreign_ef':rf'외부\s*(?:시설\s*|처리\s*|소각\s*)?(?:{SPEC}\s*)?배출계수',
    'combined_ef':rf'왕복\s*공통\s*(?:차량\s*)?(?:{SPEC}\s*)?배출계수',
    'loaded_ef':rf'적재\s*(?:운행\s*)?(?:{SPEC}\s*)?배출계수',
    'empty_ef':rf'공차\s*(?:운행\s*)?(?:{SPEC}\s*)?배출계수',
}
CHOICES = {PLAN_ALL:('plan_all',True),MATCHED:('matched',True),SAME_SERVICE:('same_service',True),
           **{label:('cost_scope',value) for label,value in COST_SCOPE.items()},
           **{label:('billing_basis',value) for label,value in BILLING.items()}}


def _fields(text,prior,pending,place,quote):
    found = {}

    def add(key,value,span,label=None):
        if key in found and found[key]['value']!=value:
            raise ValueError((label or INPUTS[key][0])+'의 적용값을 한 가지로 알려주세요.')
        found[key] = dict(key=key,value=value,quote=span,label=label or INPUTS[key][0])

    if place:
        add('origin',place,quote,'반출지 지역')
    for key,(pattern) in RULES.items():
        _,unit,_,_ = INPUTS[key]
        raw = rf'{QUANTITY}(?:[ \t]+{NUMBER_PART})*' if unit.startswith('원') else QUANTITY
        quantity = rf'(?P<value>{raw})\s*{UNITS[unit]}(?![A-Za-z]|\s*/)'
        candidates = list(re.finditer(rf'(?:{pattern}){SEP}{quantity}',text,re.I))
        if not candidates and pending==[key] and (bare:=re.fullmatch(rf'{quantity}(?:입니다|이에요|이요|요)?[.!]?',text,re.I)):
            candidates = [bare]
        for m in candidates:
            if re.match(NEG,text[m.end():]):
                continue
            if re.match(r'\s*(?:~|∼|–|부터|이상|이하|미만|초과)',text[m.end():]):
                raise ValueError(INPUTS[key][0]+'의 적용값을 하나만 알려주세요.')
            value = number_value(m['value'])
            if m.groupdict().get('mass','').lower()=='g':
                value /= 1000
            add(key,int(value) if int(value)==value else value,m[0])
    if 'days' not in found:
        if half:=re.search(r'보름(?:간|\s*동안)',text):
            add('days',15,half[0])
        elif (period:=re.search(rf'({QUANTITY})\s*일\s*(?:간|동안)',text)) and not re.match(NEG,text[period.end():]):
            add('days',number_value(period[1]),period[0])
    if (change:=DISTANCE_CHANGE.search(text)) and not re.match(NEG,text[change.end():]):
        add('previous_round',number_value(change[1]),change[0])
        add('round',number_value(change[2]),change[0])
    elif (distance:=ROUND_EDIT.search(text)) and not re.match(NEG,text[distance.end():]) and not any(
        field in found and distance[0] in found[field]['quote'] for field in ('previous_round','inside')
    ):
        add('round',number_value(distance[1]),distance[0])
    if (ret:=WANT_RETURN.search(text)) and not re.match(NEG,text[ret.end():]):
        add('include_return',True,ret[0],'공차 복귀 거리 확인 요청')
    for label,(key,value) in CHOICES.items():
        if label in text and re.search(rf'(?:^|[.\n]\s*){re.escape(label)}(?=[.\n]|$)',text):
            add(key,value,label,label)
    if (m:=BAD_SCOPE.search(text)) and (EVIDENCE.search(text) or prior.get('matched') is not None or any(key in prior for key in MASS_FIELDS)):
        add('matched',False,m[0],'반출·처리 기록 범위 불일치')
    elif (m:=MATCH_SCOPE.search(text)) and not re.match(NEG,text[m.end():]):
        add('matched',True,m[0],'같은 반출 건과 기간 확인')
    for key,pattern,label in (('plan_all',ALL,'계획량 전량 인수·처리 가정'),('same_service',EQUAL,'같은 폐기물량의 관내 기준 처리'),
                              ('destination_outside',FACILITY_OUTSIDE,'수용시설의 관할 밖 위치')):
        if (m:=pattern.search(text)) and not re.match(NEG,text[m.end():]):
            add(key,True,m[0],label)
    if m:=UNEQUAL.search(text):
        add('same_service',False,m[0],'관내 기준안의 처리량 불일치')
    for mode,pattern in COST_SCOPE_RULES:
        if (m:=pattern.search(text)) and not re.match(NEG,text[m.end():]):
            add('cost_scope',mode,m[0],'외부 처리단가의 운반비 포함 범위')
    for basis,pattern in BILLING_RULES.items():
        if (m:=pattern.search(text)) and not re.match(NEG,text[m.end():]):
            add('billing_basis',basis,m[0],'외부 위탁비 정산 물량 기준')
    species = [name for name in positive_species(text) if name in ('NOx','PM2.5','PM10','TSP')]
    for key,pattern in (('SO2',r'SO[₂2](?!\d)|이산화황'),('CO2',r'CO[₂2](?!\d)|이산화탄소'),
                        ('CO',r'(?<![A-Za-z])CO(?![A-Za-z\d₂])|일산화탄소')):
        if (m:=re.search(pattern,text,re.I)) and not re.match(NEG,text[m.end():]):
            species.append(key)
    if len(set(species))>1:
        raise ValueError('시설과 운송의 같은 물질을 비교합니다. 우선 볼 한 물질을 지정해 주세요.')
    if species:
        add('species','총먼지' if species[0]=='TSP' else species[0],text,'시설·운송 공통 배출물질')
    return found


def _merge(prior,changes):
    fields = prior.copy()
    if 'origin' in changes and fields.get('origin') not in (None,changes['origin']):
        fields = {}
    if 'days' in changes and fields.get('days') not in (None,changes['days']):
        for key in (*MASS_FIELDS,'trips','matched','total_plan'):
            fields.pop(key,None)
    if 'species' in changes and fields.get('species') not in (None,changes['species']):
        for key in EFF:
            fields.pop(key,None)
    if 'daily_plan' in changes and 'total_plan' in changes:
        raise ValueError('기간 합계와 일일 계획 중 적용할 계획 기준을 하나로 지정해 주세요.')
    if 'daily_plan' in changes:
        fields.pop('total_plan',None)
    if 'total_plan' in changes:
        fields.pop('daily_plan',None)
    if 'round' in changes and 'previous_round' not in changes:
        old_round = fields.get('round')
        if old_round is None and {'loaded','empty'}<=fields.keys():
            old_round = fields['loaded']+fields['empty']
        if old_round is not None and old_round!=changes['round']:
            fields['previous_round'] = old_round
    if 'round' in changes:
        for key in ('loaded','empty',*GEOGRAPHY):
            fields.pop(key,None)
    elif {'loaded','empty'} & changes.keys():
        fields.pop('round',None)
        for key in GEOGRAPHY:
            if key not in changes:
                fields.pop(key,None)
    if 'inside' in changes and not {'inside_loaded','inside_empty'} & changes.keys():
        for key in ('inside_loaded','inside_empty'):
            fields.pop(key,None)
    elif {'inside_loaded','inside_empty'} & changes.keys() and 'inside' not in changes:
        fields.pop('inside',None)
    if changes.keys() & set(RATES):
        for key in RATES:
            fields.pop(key,None)
    if 'combined_ef' in changes:
        for key in ('loaded_ef','empty_ef'):
            fields.pop(key,None)
    if {'loaded_ef','empty_ef'} & changes.keys():
        fields.pop('combined_ef',None)
    if 'combined_ef' in changes and {'loaded_ef','empty_ef'} & changes.keys():
        raise ValueError('왕복 공통 계수와 적재·공차 분리 계수 중 하나로 비교해 주세요.')
    fields.update(changes)
    return fields


def try_respond(previous,text,regions,*,config=None):
    from .conversation import new_state

    old = previous or {}
    active = old.get('route')==KIND and not RESET.search(text)
    facility = FACILITY.search(text)
    opening = facility and (OUTAGE.search(text) and TRANSFER.search(text) or re.search(r'폐기물.{0,16}관외\s*반출',text))
    if not (active or opening):
        return None
    if active and not opening and re.search(r'전기버스|보일러|육상전력|산림\s*파쇄|노천\s*소각',text):
        return None
    prior = deepcopy(old['fields']) if active else {}
    pending = list((old.get('pending_recheck') or {}).get('keys',())) if active else []
    # A destination name in a comparison does not replace the origin boundary.
    location_text = (text[:facility.start()] if opening else text if
                     re.fullmatch(r'(?:반출지\s*)?[가-힣\s]+(?:입니다|이에요|로요)?[.?!]?',text) else '')
    code,issue = resolve(location_text,regions) if location_text and regions else (None,None)
    city = city_label(location_text,regions) if location_text and not code else None
    name = next((row['name'] for row in regions if row['code']==code),None) if code else city[0] if city else None
    place = (dict(name=name,code=code) if code else dict(name=name,whole=True)) if name else None
    alias = name.split()[-1] if name else ''
    quote = next((value for value in (name,alias,alias.removesuffix('시').removesuffix('군').removesuffix('구')) if value and value in text),text)
    region_only = code and is_region_reply(text,code,regions) or city and text.rstrip('.!?') in (city[1],city[1]+'입니다')
    evidence,emission,dist = EVIDENCE.search(text),EMISSIONS.search(text),DISTANCE_CHANGE.search(text)
    if not (opening or evidence or emission or dist or LEG.search(text) or region_only or issue or text in CHOICES
            or any(p.search(text) for p in (MATCH_SCOPE,BAD_SCOPE,ALL,EQUAL,UNEQUAL,FACILITY_OUTSIDE,COST))
            or any(pattern.search(text) for _,pattern in COST_SCOPE_RULES)
            or any(pattern.search(text) for pattern in BILLING_RULES.values())
            or any(re.search(pattern,text,re.I) for pattern in RULES.values())
            or re.search(r'\d+\s*일\s*(?:간|동안)|보름간',text) or re.fullmatch(rf'{SPEC}(?:로|입니다|요)?[.?!]?',text,re.I)
            or len(pending)==1 and re.match(QUANTITY,text)):
        return None
    saved = deepcopy(old or new_state())
    archive_result(saved)
    state = new_state()
    question = ((saved['question']+'\n' if active else '')+text)[-4000:]
    state.update(route=KIND,fields=prior,revision=saved['revision']+1,history=saved['history'],question=question,
                 messages=[*saved['messages'][-38:],dict(role='user',content=text)])

    def reply(summary,keys,prompt,choices):
        if prompt:
            state['clarification'] = dict(prompt=prompt,choices=list(choices),reason='같은 기간의 처리량·이동 범위·시설 경계를 확인합니다.')
            if keys:
                state['pending_recheck'] = dict(keys=keys,prompt=prompt,origin=KIND)
        state['messages'].append(dict(role='assistant',content='\n\n'.join(filter(None,(summary,prompt)))))
        return state

    def hold(prompt,keys=None):
        if active and old.get('result'):
            state.update(result=old['result'],result_revision=result_revision(old))
        choices = (old.get('clarification') or {}).get('choices',()) if keys is None and active else ()
        return reply('기존 입력을 유지했습니다.' if active else '',pending if keys is None else keys,prompt,choices)

    if issue and not city:
        return hold(str(issue),['origin'])
    try:
        found = _fields(text,prior,pending,place,quote)
        focus = prior.get('focus','cost')
        signal = evidence or (emission if not found.keys()&set(EFF) else None) or dist or COST.search(text)
        if evidence:
            focus = 'evidence'
        elif emission and not found.keys()&set(EFF):
            focus = 'emissions'
        elif dist:
            focus = 'distance'
        elif COST.search(text):
            focus = 'cost'
        if focus!=prior.get('focus') and (signal or opening):
            found['focus'] = dict(key='focus',value=focus,quote=(signal or opening)[0],label='비교 목적')
        changes = {key:row['value'] for key,row in found.items()}
        if not changes:
            return hold('바꿀 조건과 값, 단위를 함께 알려주세요.')
        proposed = {'focus':focus,**_merge(prior,changes)}
        approved = (select(text,list(found.values()),'예정·반출·반입·처리 중량, 적재와 공차 거리, 계약 범위, 굴뚝과 운송 배출의 역할을 원문에서 확인하세요.',
                           config) if config and text not in CHOICES else [])
        result = build(proposed,question)
    except ProviderError as error:
        state['extraction'] = dict(message=text,interpreter='llm_rejected',failure_code=error.code,ai_updates={},applied_fields={})
        return hold('이번 입력을 AI가 확인하지 못했습니다. 적용할 항목과 단위를 다시 알려주세요.')
    except ValueError as error:
        return hold(str(error))
    state.update(fields=proposed,result=result)
    if approved:
        state['extraction'] = dict(message=text,interpreter='compatible_llm',ai_updates=changes,applied_fields=changes,
            proposals=[dict(key=row['key'],value=row['value'],quote=row['quote'],status='accepted',reason='원문 항목·단위 확인')
                       for row in approved])
    return reply(result['summary'],*missing(proposed,result['document']['work']))
