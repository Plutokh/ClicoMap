"""Bind excavator follow-ups to the current scope before running the model."""

import re
from copy import deepcopy

from clicomap.planning.excavator_upgrade import CAPSS_CHOICE, GRANT_CHOICES, LOAD_CHOICE, MATCHED_CHOICE, PRICE_ONLY, SPECS, SPECIES, TIERS
from clicomap.reporting.excavator_upgrade import KIND, build

from .conversation_state import archive_result, result_revision
from .extraction_grounding import MONEY_NUM, NEG, number_value
from .provider import ProviderError
from .road_distance_range_question import _place
from .sweeping_service_question import RESET
from .sweeping_trial_question import SCALAR, _values
from .source_selection import select


OPEN = re.compile(r'굴(?:착|삭)기')
TOPIC = re.compile(r'엔진.{0,8}교체|교체.{0,8}엔진|저공해\s*연료|유류\s*(?:비\s*)?보조|검사.+(?:먼지|배출)|가동\s*시간.{0,28}배출\s*계수|지원\s*(?:단가|금액)')
EXIT = re.compile(r'전기\s*굴(?:착|삭)기|다른\s*정책|지게차|덤프\s*트럭|\bDPF\b',re.I)
VIEWS = {'inspection':r'검사.{0,45}(?:실제로|배출|검증)|현장.{0,15}(?:실측|검증)|배기관\s*실측',
         'payback':r'회수\s*기간|투자비\s*회수|손익\s*분기',
         'energy':r'가동\s*시간.{0,40}(?:배출\s*계수|입력부터)|산식.{0,20}(?:보여|알려)|계산\s*경로',
         'support':r'(?:공개|공표)\s*(?:교체\s*|장치\s*)?(?:지원\s*)?단가|(?:엔진\s*교체\s*)?지원\s*(?:단가|금액)(?:은|이|을)?\s*(?:얼마|알려|있)',
         'compare':r'(?:연료|유류).{0,23}비교|두\s*안.{0,15}비교|연간\s*감축량.{0,12}비교'}
UNITS = {'대':'대','시간':r'시간|h','kW':'kW','g/kWh':r'g\s*/\s*kWh(?:축)?','g/L':r'g\s*/\s*(?:L|리터)',
         '%':r'%|퍼센트','년':'년','L':r'(?:L|리터)(?:\s*/\s*년)?','일':'일','주':'주','원':'원',
         '원/일':r'원(?:\s*/\s*일)?','원/년':r'원(?:\s*/\s*년)?','kg':r'kg(?:\s*/\s*년)?'}
ALIASES = {
    'fleet':r'(?:노후|전체|대상)\s*굴(?:착|삭)기', 'hours':r'대당\s*연간\s*가동\s*시간|연간\s*대당\s*가동\s*시간',
    'spring_hours':r'봄철\s*(?:굴착기\s*)?(?:대당\s*)?가동\s*시간', 'other_hours':r'(?:봄철\s*이외|나머지)\s*(?:대당\s*)?가동\s*시간',
    'weeks':r'(?:연간|1년)\s*(?:실제\s*)?(?:작업\s*)?주\s*수', 'investment':r'(?:대당|한\s*대당)\s*(?:순\s*투자비|순\s*초기비|자부담\s*초기비)',
    'saving':r'(?:대당\s*)?(?:작업일당|하루)\s*(?:유류비|연료비)\s*(?:절감|절약)(?:액)?', 'fixed':r'(?:대당\s*)?(?:연\s*간|연)\s*추가\s*고정비',
    'days_before':r'(?:기존|이전)\s*주(?:당)?\s*(?:작업일)?', 'days_after':r'(?:변경\s*후|이후|이제)\s*주(?:당)?\s*(?:작업일)?',
}
SHIFT = re.compile(r'주(?:당)?\s*([0-7])\s*일\s*(?:에서|→)\s*(?:주(?:당)?\s*)?([0-7])\s*일')
DIRECT_DAYS = re.compile(r'주(?:당)?\s*([0-7])\s*일(?:로|로만)(?:\s*(?:바꿔|변경|줄여|늘려))?')
FUEL_NAME = re.compile(r'(?:대체\s*연료(?:의\s*종류)?|연료안\s*연료)\s*(?:는|은|:)?\s*([\w\-]+?(?:\s+B\d+)?)(?=\s*(?:입니다|이에요|예요|으로\s*(?:변경|적용)|로\s*(?:변경|적용)|[,.\n]|$))',re.I)
SPRING_LOG = re.compile(r'봄철.{0,20}(?:따로|별도로)\s*(?:기록|집계|측정)')
SWITCHES = (('capss',CAPSS_CHOICE),('capss_load',LOAD_CHOICE),('matched',MATCHED_CHOICE),('price_only',PRICE_ONLY))


def _extract(text,fields,pending,place,quote,opening):
    updates = {}

    def put(key,value,phrase,label):
        if key in updates and updates[key]['value']!=value:
            raise ValueError(f'{label}에 적용할 값을 하나로 알려주세요.')
        updates[key] = dict(key=key,value=value,quote=phrase,label=label)

    if place:
        put('place',place['name'],quote,'대상 지역')
    for view,pattern in VIEWS.items():
        if match:=re.search(pattern,text):
            put('view',view,match[0],'검토할 결과')
            break
    if opening and 'view' not in updates and not fields:
        put('view','compare',opening[0],'엔진과 연료 대안 비교')
    lines = [line.strip().rstrip('.') for line in text.splitlines()]
    for key,phrase in SWITCHES:
        if phrase in lines:
            put(key,True,phrase,'적용 범위 또는 공개 참고 선택')
    for key,(phrase,_) in GRANT_CHOICES.items():
        if phrase in lines:
            put('grant',key,phrase,'공개 장치 지원 규격')
    if match:=SPRING_LOG.search(text):
        put('spring_record',True,match[0],'봄철 작업 기록 범위')
    names = '|'.join(map(re.escape,SPECIES))
    if 'species' in pending and (species_reply:=re.fullmatch(rf'({names})\s*(?:입니다|이요|요)?[.!]?',text,re.I)):
        put('species',next(s for s in SPECIES if s.lower()==species_reply[1].lower()),species_reply[1],'대상 물질')
    for match in re.finditer(rf'(?:대상\s*물질|배출\s*물질)(?:은|을|:)?\s*(?P<s>{names})|\b(?P<p>{names})\s*(?:배출계수|감축(?:량)?|질량)',text,re.I):
        if not re.match(NEG,text[match.end():]):
            put('species',next(s for s in SPECIES if s.lower()==(match['s'] or match['p']).lower()),match[0],'대상 물질')
    for arm,name in (('old','기존'),('new','교체')):
        if match:=re.search(rf'{name}\s*(?:후\s*)?엔진\s*(?:규제\s*단계)?\s*(?:은|는|이|:)?\s*Tier\s*-?\s*([1-4])',text,re.I):
            if not re.match(NEG,text[match.end():]):
                put(arm+'_tier',TIERS[int(match[1])-1],match[0],name+' 엔진 규제 단계')
    if match:=FUEL_NAME.search(text):
        if not re.match(NEG,text[match.end():]) and match[1] not in ('모름','미입력','없음','미정'):
            put('fuel_name',match[1],match[0],'대체 연료 종류·혼합 규격')
    if fields.get('view')=='payback' or updates.get('view',{}).get('value')=='payback':
        if match:=SHIFT.search(text):
            if not re.match(NEG,text[match.end():]):
                put('days_before',int(match[1]),match[0],SPECS['days_before'][0])
                put('days_after',int(match[2]),match[0],SPECS['days_after'][0])
        elif match:=DIRECT_DAYS.search(text):
            if not re.match(NEG,text[match.end():]):
                put('days_after',int(match[1]),match[0],SPECS['days_after'][0])
    for key,(label,unit,_) in SPECS.items():
        main = re.escape(label).replace(r'\ ',r'\s*')
        pattern = '|'.join((main,ALIASES[key])) if key in ALIASES else main
        for value,span in _values(text,pattern,UNITS[unit],MONEY_NUM if unit.startswith('원') else SCALAR,bare=pending==(key,)):
            put(key,int(value) if value.is_integer() else value,span,label)
    return updates


def _next(fields,work):
    view = fields['view']
    if view=='support':
        if 'grant' not in fields:
            return ('grant',),'공개 단가를 적용하려면 같은 5톤급 장비와 교체 엔진 규격을 선택해 주세요.',[row[0] for row in GRANT_CHOICES.values()]
        if 'fleet' not in fields:
            return ('fleet',),'같은 규격에 해당하는 굴착기 대수를 알려주세요.',[]
        return (), '', []
    if view=='payback':
        keys = [key for key in ('days_before','days_after','weeks','investment','saving','fixed') if key not in fields]
        if keys:
            return keys,'같은 기간과 대당 비용을 적용합니다. 필요한 값은 '+', '.join(SPECS[key][0] for key in keys)+'입니다.',[]
        return (), '', []
    if view=='inspection':
        keys = [key for key in ('species','measured_old','measured_new','matched') if key not in fields]
        if keys==['matched']:
            return keys,'전후 질량을 입력했습니다. 두 값이 같은 장비·연간 작업 범위의 배기관 측정인가요?',[MATCHED_CHOICE]
        if keys:
            return keys,'현장 감축까지 대조하려면 같은 장비·연간 작업 범위의 오염물질과 전후 배기관 질량이 필요합니다.',[MATCHED_CHOICE] if 'matched' in keys else []
        return (), '', []

    essentials = []
    if 'fleet' not in fields:
        essentials.append('fleet')
    if work['hours'] is None:
        if 'spring_hours' in fields:
            return ('hours','other_hours'),'봄철 기록은 확인했습니다. 대당 연간 합계 또는 봄철 이외 가동시간을 알려주세요.',[]
        essentials.append('hours')
    if 'species' not in fields:
        essentials.append('species')
    if essentials:
        message = '비교에 필요한 값은 '+', '.join({'fleet':'굴착기 대수','hours':'대당 연간 가동시간','species':'대상 오염물질'}[key] for key in essentials)+'입니다.'
        if fields.get('spring_record'):
            message += ' 봄철은 업체 기록에서 확인하고 나머지 기간과 합쳐주세요.'
        return essentials,message,[]

    for arm in ('old','new'):
        part = work[arm]
        side = '기존' if arm=='old' else '교체'
        if part['power'] is None:
            keys = (arm+'_average',arm+'_rated',arm+'_load') if arm+'_rated' not in fields else (arm+'_average',arm+'_load')
            return keys,f'{side} 엔진의 실측 평균 축출력 또는 정격출력과 평균 부하율을 알려주세요.',[LOAD_CHOICE] if arm+'_rated' in fields else []
        if part['coefficient'] is None:
            ref = part['reference']
            if ref is None:
                if fields.get('capss') and arm+'_tier' in fields and arm+'_rated' in fields:
                    return (arm+'_coefficient',),f'{side} 엔진 정격출력이 CAPSS {fields[arm+"_tier"]} 선택 범위 밖입니다. 해당 배출계수를 알려주세요.',[]
                return (arm+'_coefficient',arm+'_tier',arm+'_rated','capss'),f'{side} 엔진의 배출계수, 또는 CAPSS 적용을 위한 규제 단계와 정격출력을 확인해 주세요.',[CAPSS_CHOICE] if not fields.get('capss') else []
            if fields['species']=='SOx':
                return (arm+'_sulfur',),f'{side} 엔진 연료의 황함량을 백분율로 알려주세요.',[]
            return (arm+'_warranty',),f'{side} 엔진 보증기간을 얼마나 초과했나요? 보증기간 이내면 0년을 입력해 주세요.',[]

    if view=='compare' and not fields.get('price_only'):
        keys = [key for key in ('fuel_name','fuel_before','fuel_after','fuel_old_factor','fuel_new_factor') if key not in fields]
        if keys:
            return keys,'대체 연료를 쓰는 안이라면 연료 규격, 같은 장비의 사용량과 연료당 계수가 필요합니다. 유류비만 보조하는 안도 선택할 수 있습니다.',[PRICE_ONLY]
    return (), '', []


def try_respond(previous,text,regions,*,config=None):
    old = previous or {}
    active = old.get('route')==KIND and not re.search(RESET,text)
    opening = OPEN.search(text) if TOPIC.search(text) else None
    if not (active or opening) or EXIT.search(text):
        return None
    place,quote,issue = _place(text,regions)
    if not (opening or re.fullmatch(r'[^\d,?!.]{1,35}(?:입니다)?[.]?',text) or re.search(r'(?:대상\s*)?지역\s*(?:은|을|:)',text)):
        place,quote,issue = None,None,None
    prior = deepcopy(old['fields']) if active else {}
    pending = tuple((old.get('pending_recheck') or {}).get('keys',())) if active else ()

    from .conversation import new_state

    saved = deepcopy(old or new_state())
    archive_result(saved)
    state = new_state()
    question = ((saved['question']+'\n' if active else '')+text)[-4000:]
    state.update(route=KIND,fields=prior,question=question,revision=saved['revision']+1,history=saved['history'],
                 messages=[*saved['messages'][-38:],dict(role='user',content=text)])

    def finish(summary,keys=(),prompt='',choices=()):
        if keys:
            state['pending_recheck'] = dict(keys=list(keys),prompt=prompt,origin='model_missing_input')
            state['clarification'] = dict(prompt=prompt,choices=list(choices),reason='장비·활동·배출계수의 단위를 같은 비교 범위에서 확인합니다.')
        state['messages'].append(dict(role='assistant',content=' '.join(filter(None,(summary,prompt)))))
        return state

    def hold(prompt):
        if old.get('result') and active:
            state.update(result=old['result'],result_revision=result_revision(old))
        return finish('',pending or ('conditions',),prompt)

    try:
        if issue:
            return hold(str(issue))
        proposals = _extract(text,prior,pending,place,quote,opening)
        if not proposals:
            return None
        updates = {key:row['value'] for key,row in proposals.items()}
        fields = deepcopy(prior) or {'view':'compare'}
        if place and fields.get('place') not in (None,place['name']):
            fields = {'view':fields['view']}
        if 'species' in updates and fields.get('species') not in (None,updates['species']):
            for key in ('old_coefficient','new_coefficient','fuel_old_factor','fuel_new_factor','measured_old','measured_new','matched'):
                fields.pop(key,None)
        if 'fuel_name' in updates and fields.get('fuel_name') not in (None,updates['fuel_name']):
            for key in ('fuel_after','fuel_new_factor'):
                fields.pop(key,None)
        if 'fuel_name' in updates:
            if 'price_only' in updates:
                raise ValueError('유류비만 보조하는 안과 연료를 바꾸는 안 중 어느 쪽을 계산할까요?')
            fields.pop('price_only',None)
        if 'price_only' in updates:
            for key in ('fuel_name','fuel_after','fuel_new_factor'):
                fields.pop(key,None)
        for arm in ('old','new'):
            if any(key in updates and fields.get(key) not in (None,updates[key]) for key in (arm+'_tier',arm+'_rated')):
                fields.pop(arm+'_coefficient',None)
        if 'new_tier' in updates and 'grant' not in updates and 'grant' in fields:
            grant_tier = 'Tier-3' if fields['grant']=='tier3' else 'Tier-4'
            if updates['new_tier']!=grant_tier:
                fields.pop('grant')
        seasons = {'spring_hours','other_hours'}
        old_hours = (old.get('result') or {}).get('document',{}).get('work',{}).get('hours')
        if 'hours' in updates and not seasons & updates.keys() and old_hours is not None and old_hours!=updates['hours']:
            for key in seasons:
                fields.pop(key,None)
        if seasons & updates.keys() and seasons <= (fields.keys() | updates.keys()) and 'hours' not in updates:
            fields.pop('hours',None)
        fields.update(updates)
        accepted = select(text,list(proposals.values()),'굴착기 엔진별 정격·평균 축출력, 공통 가동시간, 주당 작업일과 금액에서 명시한 입력만 확인하세요.',config) if config is not None else []
        result = build(fields,question)
    except ProviderError as error:
        state['extraction'] = dict(message=text,interpreter='llm_rejected',failure_code=error.code,ai_updates={},applied_fields={})
        return hold('AI가 이번 조건을 확인하지 못했습니다. 바꿀 값과 단위를 다시 알려주세요.')
    except ValueError as error:
        return hold(str(error))
    state.update(fields=fields,result=result)
    if accepted:
        state['interpreter'] = 'compatible_llm'
        state['extraction'] = dict(message=text,interpreter='compatible_llm',ai_updates=updates,applied_fields=updates,
            proposals=[dict(key=row['key'],value=row['value'],quote=row['quote'],status='accepted',reason='원문에서 조건과 단위 확인') for row in accepted])
    return finish(result['summary'],*_next(fields,result['document']['work']))
