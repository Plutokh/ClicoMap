"""Collect the route, trip definition, and emission boundary from each utterance."""

from copy import deepcopy
import re

from clicomap.planning.quarry_transport import (
    CLOSED_LOOP, DISTANCE, DRY, DUST_FIXED, FULL_EV, KICT_TAILPIPE, PASS_COUNT, SAME_TRAVEL, SILT_CHOICES, SPECS,
    SPECIES, TAILPIPE_REFERENCE,
)
from clicomap.reporting.quarry_transport import KIND, build

from .conversation_state import archive_result, result_revision
from .extraction_grounding import NEG, number_value
from .provider import ProviderError
from .region_intake import is_region_reply
from .road_distance_range_question import _place
from .source_selection import select
from .sweeping_service_question import RANGE, RESET, SCALAR
from .sweeping_trial_question import _values


OPEN = re.compile(r'채석(?:장|단지)|석산|골재\s*채취장|(?:사유지|사업장\s*안).{0,22}(?:흙길|비포장)')
VEHICLE = re.compile(r'덤프\s*트럭|운반차|사유지|운반로')
EXIT = re.compile(r'다른\s*정책|굴착기|지게차|차고지|고속도로|컨베이어')
VIEWS = {
    'traffic':r'(?:공공|공도|일반)\s*도로.{0,35}(?:교통량|통행량).{0,26}(?:대용|써|쓸|갈음)',
    'weight':r'무거운\s*(?:차|트럭|차량)|중량.{0,20}(?:바뀌|변경|늘|변화|비교)|무게.{0,20}(?:바뀌|변화|비교)',
    'layers':r'(?:연료|배기관).{0,30}(?:흙길|먼지|재비산).{0,30}(?:분리|전력)|전력.{0,20}(?:분리|따로|계산)|(?:발전|간접)\s*배출.{0,14}(?:알려|보여|계산)',
    'compare':r'(?:전기|포장).{0,35}(?:도로\s*포장|전기\s*덤프).{0,40}(?:비교|저감|어떻)',
}
CHOICES = (('closed_loop',CLOSED_LOOP),('dry',DRY),('same_silt',DUST_FIXED),('same_travel',SAME_TRAVEL),
           ('full_ev',FULL_EV),('kict_tailpipe',TAILPIPE_REFERENCE))
UNITS = {'km':'km','회/일':r'(?:회|번)(?:\s*/\s*일)?','일':'일','대·km':r'(?:대\s*[·⋅×-]\s*)?km',
         '대/일':r'대(?:\s*/\s*일)?','톤':r'톤|t','km/h':r'km\s*/\s*h','%':r'%|퍼센트','g/m²':r'g\s*/\s*(?:m[²2]|㎡)',
         'g/km':r'g\s*/\s*km','L':r'L|리터','g/L':r'g\s*/\s*(?:L|리터)','kWh':'kWh','kWh/km':r'kWh\s*/\s*km','g/kWh':r'g\s*/\s*kWh'}
ALIASES = {
    'length':r'(?:트럭이\s*이동하는\s*)?사유지\s*(?:안\s*)?(?:구간|운반로)(?:\s*(?:거리|길이))?',
    'site_vkt':r'(?:기존\s*)?사유지\s*(?:실제|실측|GPS)\s*(?:주행량|총\s*주행거리)',
    'after_vkt':r'(?:전기안|변경\s*후)\s*(?:사유지\s*)?(?:실제|실측|GPS)\s*(?:주행량|총\s*주행거리)',
    'weight':r'(?:기존|기준)\s*(?:트럭\s*|차군\s*|전체\s*)?(?:운행\s*)?평균\s*(?:중량|무게)',
    'after_weight':r'(?:변경(?:\s*후)?|전기안|새\s*트럭)\s*(?:트럭\s*|차군\s*|전체\s*)?(?:운행\s*)?평균\s*(?:중량|무게)',
    'speed':r'(?:공통\s*)?평균\s*(?:차속|속도)', 'days':r'(?:공통|건조|실제)\s*(?:운행|작업)\s*일(?:수)?',
    'silt':r'(?:비포장\s*)?(?:노면\s*)?(?:미사|실트)\s*함량', 'paved_silt':r'포장\s*(?:후|도로의)\s*(?:노면\s*)?(?:실트\s*부하|미사\s*부하)',
    'public_passes':r'(?:공공|일반)\s*도로의?\s*(?:하루\s*)?(?:교통량|통행량)',
    'meter':r'(?:전기안\s*)?충전기\s*(?:실측|계량기)\s*(?:전력량|사용량)',
}
DIRECT_LENGTH = re.compile(rf'(?:편도|왕복(?:\s*전체)?)\s*(?:길이|거리)?\s*(?P<n>{SCALAR})\s*km(?![A-Za-z/])',re.I)
TRIPS = re.compile(rf'(?:하루|일일|일평균)\s*(?:사유지\s*)?(?P<t>왕복(?:\s*운송)?|(?:양방향\s*)?편도\s*통과)\s*(?P<n>{SCALAR})\s*(?:회|번)',re.I)
WEIGHT_SHIFT = re.compile(rf'(?P<before>{SCALAR})\s*(?:톤|t)\s*(?:에서|→)\s*(?P<after>{SCALAR})\s*(?:톤|t)(?![A-Za-z/])',re.I)
GRID_REQUEST = re.compile(r'(?:발전|간접)\s*배출(?:도|량)?(?:을|를)?\s*(?:알려|보여|계산|포함|보고|궁금)')


def _extract(text,pending,prior,place,quote,opening):
    items = {}

    def put(key,value,span,label):
        if key in items and items[key]['value']!=value:
            raise ValueError(f'{label}에 적용할 값을 하나로 알려주세요.')
        items[key] = dict(key=key,value=value,quote=span,label=label)

    if place:
        put('place',place['name'],quote,'대상 지역')
    if opening or re.search(r'[?？]|어떻게|얼마나|보여|분리해|비교해|알려|대용으로',text):
        for view,pattern in VIEWS.items():
            if match:=re.search(pattern,text):
                put('view',view,match[0],'확인할 비교 범위')
                break
    if opening and not prior and 'view' not in items:
        put('view','compare',opening[0],'운반로 정책 비교')
    if match:=GRID_REQUEST.search(text):
        if not re.match(NEG,text[match.end():]):
            put('grid_requested',True,match[0],'전력 공급의 배출 확인')
    lines = [line.strip().rstrip('.') for line in text.splitlines()]
    for key,phrase in CHOICES:
        if phrase in lines:
            put(key,True,phrase,'비교 경계·출처 선택')
    for key,(phrase,*_) in SILT_CHOICES.items():
        if phrase in lines:
            put('silt_ref',key,phrase,'선택한 비포장 노면 미사 자료')
    for field,choices in (('length_basis',DISTANCE),('count_basis',PASS_COUNT)):
        for key,phrase in choices.items():
            if phrase in lines:
                put(field,key,phrase,'노선 길이와 통과 기준')
    if pending==('length_basis',) and (reply:=re.fullmatch(r'(편도|왕복)(?:\s*(?:전체|길이|거리))?\s*(?:예요|이에요|입니다|이요|요)?[.!]?',text)):
        put('length_basis','oneway' if reply[1]=='편도' else 'round',reply[0],'노선 길이 기준')
    if pending==('count_basis',) and (reply:=re.fullmatch(r'(편도(?:\s*통과)?|왕복)(?:\s*(?:횟수|합계))?\s*(?:예요|이에요|입니다|이요|요)?[.!]?',text)):
        put('count_basis','traverse' if reply[1].startswith('편도') else 'round',reply[0],'통과 집계 기준')
    for match in DIRECT_LENGTH.finditer(text):
        if not re.match(rf'(?:{NEG}|{RANGE})',text[match.end():]):
            put('length',number_value(match['n']),match[0],SPECS['length'][0])
            put('length_basis','oneway' if match[0].startswith('편도') else 'round',match[0],'노선 길이 기준')
    for match in TRIPS.finditer(text):
        if not re.match(rf'(?:{NEG}|{RANGE})',text[match.end():]):
            put('passes',number_value(match['n']),match[0],SPECS['passes'][0])
            put('count_basis','round' if match['t'].startswith('왕복') else 'traverse',match[0],'통과 집계 기준')
    if match:=re.search(r'(?:같은\s*(?:구간|경로|길)|동일\s*(?:구간|경로))(?:을|를|로)?\s*(?:양방향으로\s*)?왕복',text):
        if not re.match(NEG,text[match.end():]):
            put('closed_loop',True,match[0],'같은 경로 왕복')
    if items.get('view',{}).get('value',prior.get('view'))=='weight' and (match:=WEIGHT_SHIFT.search(text)):
        if not re.match(rf'(?:{NEG}|{RANGE})',text[match.end():]):
            for key,part in (('weight','before'),('after_weight','after')):
                put(key,number_value(match[part]),match[0],SPECS[key][0])

    names = '|'.join(s.replace('.',r'\.?') if s=='PM2.5' else s for s in SPECIES)
    if 'species' in pending and (reply:=re.fullmatch(rf'({names})\s*(?:입니다|으로|로|이요|요)?[.!]?',text,re.I)):
        put('species',next(s for s in SPECIES if s.casefold().replace('.','')==reply[1].casefold().replace('.','')),reply[1],'대상 물질')
    for match in re.finditer(rf'(?:대상\s*물질|배출\s*물질)(?:은|을|:)?\s*(?P<s>{names})\b|\b(?P<p>{names})\s*(?:배출계수|감축량|재비산)',text,re.I):
        if not re.match(NEG,text[match.end():]):
            species = (match['s'] or match['p']).casefold().replace('.','')
            put('species',next(s for s in SPECIES if s.casefold().replace('.','')==species),match[0],'대상 물질')
    numeric_pending = tuple(key for key in pending if key in SPECS)
    for key,(label,unit,_) in SPECS.items():
        main = re.escape(label).replace(r'\ ',r'\s*')
        pattern = '|'.join((main,ALIASES[key])) if key in ALIASES else main
        wording = text.replace(SILT_CHOICES['domestic'][0],'') if key=='silt' and 'silt_ref' in items else text
        for value,span in _values(wording,pattern,UNITS[unit],SCALAR,bare=numeric_pending==(key,)):
            put(key,int(value) if value.is_integer() else value,span,label)
    return items


def _travel_prompt(fields,work):
    if work['scope_issue']:
        return ('closed_loop',),work['scope_issue'],[CLOSED_LOOP]
    if work['private'] is None:
        if 'length' not in fields:
            return ('site_vkt','length'),'사유지 내부의 GPS 총 주행량 또는 실제 운반 구간 거리를 먼저 알려주세요.',[]
        if 'length_basis' not in fields:
            return ('length_basis',),'입력한 거리는 편도 길이인가요, 왕복 전체 길이인가요?',list(DISTANCE.values())
        if 'passes' not in fields:
            return ('passes','count_basis'),'사유지에서 하루 몇 번 운행하나요? 편도 통과 합계와 왕복 운송 횟수를 구분해 주세요.',[]
        if 'count_basis' not in fields:
            return ('count_basis',),'입력한 횟수를 어떤 기준으로 집계했나요?',list(PASS_COUNT.values())
        return ('days',),'같은 평가기간의 실제 운행일을 알려주세요. 건조 노면 비교에는 공개식에 맞는 건조 운행일을 사용합니다.',[]
    return (), '', []


def _next(fields,work):
    view = fields['view']
    travel = _travel_prompt(fields,work)
    if travel[0] and view!='weight':
        return travel
    if view=='traffic':
        return (), '', []
    if 'species' not in fields:
        return ('species',),'어떤 물질을 비교할까요? 노면 재비산은 PM10이나 PM2.5를 선택할 수 있습니다.',[]

    dust = work['dust']
    if dust['k'] is not None:
        if not fields.get('dry'):
            return ('dry',),'양쪽 모두 건조한 같은 운행일만 비교할까요? 비·살수일은 별도로 다뤄야 합니다.',[DRY]
        if dust['reasons'] and not dust['base']:
            return ('weight','speed','silt'),next(iter(dust['reasons'].values())),[]
        keys = [key for key in ('weight','speed') if key not in fields]
        if view in ('compare','weight') and 'after_weight' not in fields:
            keys.append('after_weight')
        if keys:
            return keys,'운행 중인 전체 차량의 통과 가중 평균중량과 평균 차속을 확인해 주세요. 공차·적재차를 함께 포함합니다.',[]
        if view in ('compare','weight') and not fields.get('same_silt'):
            return ('same_silt',),'중량 변경안도 같은 비포장 노면을 사용하나요? 같은 미사 함량 조건이면 중량 효과를 따로 계산합니다.',[DUST_FIXED]
        if view in ('compare','weight') and work['ev_distance'] is None and not fields.get('same_travel'):
            return ('after_vkt','same_travel'),'변경안도 같은 운송량·주행거리인가요? 달라지면 변경안의 사유지 주행량을 알려주세요.',[SAME_TRAVEL]
        if travel[0] and view=='weight':
            keys,prompt,choices = travel
            return keys,'kg 단위의 변화도 보려면 운반 기록이 필요합니다. '+prompt,choices
        if dust['silts'] is None:
            return ('silt','silt_ref'),'비포장 노면 미사 함량의 실측값이 있나요? 없으면 노면 유형이 맞는 출처의 참고값을 선택할 수 있습니다.',[row[0] for row in SILT_CHOICES.values()]
        if view in ('compare','weight') and 'electric' in dust['reasons']:
            return ('after_weight',),dust['reasons']['electric'],[]
        if view=='compare' and not dust['paved']:
            return ('paved_silt','paved_factor','pave_pct'),dust['reasons'].get('paved','포장 뒤 실트부하나 현장 재비산 계수, 또는 같은 범위의 포장 저감률을 알려주세요.'),[]
    if view in ('compare','layers') and not fields.get('full_ev'):
        return ('full_ev',),'경유차를 전량 완전 배터리 전기차로 바꾸는 안인가요? 차종에 따라 배기관 배출 경계가 달라집니다.',[FULL_EV]
    if view in ('compare','layers') and work['direct'] is None:
        return ('diesel_l','diesel_g_l','diesel_g_km','kict_tailpipe'),'기존 경유 배기관 배출계수와 같은 범위의 경유량 또는 거리계수가 필요합니다.',[TAILPIPE_REFERENCE] if fields['species'] in KICT_TAILPIPE else []
    if view=='layers' and work['power'] is None:
        return ('meter','charge_rate','after_vkt','same_travel'),'충전기 실측 전력량, 또는 전기안 주행량과 충전기 전력 원단위를 알려주세요.',[SAME_TRAVEL] if work['ev_distance'] is None else []
    if view=='layers' and fields.get('grid_requested') and 'grid' not in fields:
        return ('grid',),f"충전 소비단의 {fields['species']} 배출계수를 g/kWh로 알려주세요.",[]
    return (), '', []


def try_respond(previous,text,regions,*,config=None):
    old = previous or {}
    active = old.get('route')==KIND and not re.search(RESET,text)
    opening = OPEN.search(text) if VEHICLE.search(text) else None
    if not (active or opening) or EXIT.search(text):
        return None
    place,quote,issue = _place(text,regions)
    region_only = bool(place and is_region_reply(text,place.get('code','whole'),regions if 'code' in place else [dict(code='whole',name=place['name'])]))
    if not (opening or region_only or re.search(r'(?:대상\s*)?지역\s*(?:은|을|:)',text)):
        place,quote,issue = None,None,None
    prior = deepcopy(old['fields']) if active else {}
    pending = tuple((old.get('pending_recheck') or {}).get('keys',())) if active else ()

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
            state['clarification'] = dict(prompt=prompt,choices=list(choices),reason='사유지 운행과 배출의 단위를 같은 평가기간으로 맞춥니다.')
        state['messages'].append(dict(role='assistant',content=' '.join(filter(None,(summary,prompt)))))
        return state

    def hold(prompt):
        if old.get('result') and active:
            state.update(result=old['result'],result_revision=result_revision(old))
        return finish('',pending or ('conditions',),prompt)

    try:
        if issue:
            return hold(str(issue))
        proposed = _extract(text,pending,prior,place,quote,opening)
        if not proposed:
            return None
        updates = {key:row['value'] for key,row in proposed.items()}
        fields = deepcopy(prior) or {'view':'compare'}
        if place and fields.get('place') not in (None,place['name']):
            fields = {'view':fields['view']}
        if 'species' in updates and fields.get('species') not in (None,updates['species']):
            for key in ('diesel_g_km','diesel_g_l','grid','paved_factor','pave_pct'):
                fields.pop(key,None)
        for group in ({'silt','silt_ref'},{'paved_silt','paved_factor','pave_pct'}):
            selection = group & updates.keys()
            if len(selection)>1:
                raise ValueError('같은 노면에 적용할 실측값, 저감률 또는 참고값을 하나만 선택해 주세요.')
            if selection:
                for key in group-selection:
                    fields.pop(key,None)
        if 'after_vkt' in updates and 'same_travel' not in updates:
            fields.pop('same_travel',None)
        if 'same_travel' in updates and 'after_vkt' not in updates:
            fields.pop('after_vkt',None)
        activity = {'length','passes','days','length_basis','count_basis'}
        if any(key in fields and fields[key]!=updates[key] for key in activity & updates.keys()):
            for key in {'site_vkt','after_vkt','meter','diesel_l','public_passes'}-updates.keys():
                fields.pop(key,None)
        fields.update(updates)
        evidence=(old.get('result') or {}).get('document',{}).get('source_snapshot',{}) if active else {}
        accepted = select(text,list(proposed.values()),'사유지 길이와 통과 기준, 경유·전력 및 재비산 근거를 각각 확인하세요. 공공 교통량을 사유지 통과 횟수에 합치지 마세요.',config) if config is not None else []
        result = build(fields,question,paved_reference=evidence.get('paved_reference'))
    except ProviderError as error:
        state['extraction'] = dict(message=text,interpreter='llm_rejected',failure_code=error.code,ai_updates={},applied_fields={})
        return hold('AI가 이번 입력을 확인하지 못했습니다. 바꿀 값과 단위를 다시 알려주세요.')
    except ValueError as error:
        return hold(str(error))
    state.update(fields=fields,result=result)
    if accepted:
        state['interpreter'] = 'compatible_llm'
        state['extraction'] = dict(message=text,interpreter='compatible_llm',ai_updates=updates,applied_fields=updates,
            proposals=[dict(key=row['key'],value=row['value'],quote=row['quote'],status='accepted',reason='원문에서 조건과 단위 확인') for row in accepted])
    return finish(result['summary'],*_next(fields,result['document']['work']))
