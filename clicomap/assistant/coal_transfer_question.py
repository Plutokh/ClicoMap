"""Keep coal route, tonnage, and downtime inputs tied to their original spans."""

from copy import deepcopy
from datetime import date
import re

from clicomap.planning.coal_transfer import (
    COAL_REF, KICT_CHOICE, MATCHED_DROP, MATCHED_PUBLIC, MASS_BASIS, ONE_LOT, OPEN_DROP, SAME_MASS, SPECS, UNIFORM,
)
from clicomap.reporting.coal_transfer import KIND, build

from .conversation_state import archive_result, result_revision
from .provider import ProviderError
from .road_distance_range_question import _place
from .source_selection import select
from .sweeping_service_question import RESET
from .sweeping_trial_question import _values


OPEN = re.compile(r'선탄장|저탄장|운탄\s*설비|(?:석탄|유연탄).{0,45}컨베이어')
BELT = re.compile(r'컨베이어|벨트|\b운탄\b')
EXIT = re.compile(r'다른\s*(?:정책|주제)|석탄(?:발전|화력).{0,15}(?:정지|폐지|출력\s*감축)')
MODES = {
    'identity':r'(?:동일|같은)\s*(?:물량|석탄).{0,22}(?:한\s*번|중복)|(?:두\s*번|중복)\s*(?:산정|계산|집계)',
    'inventory':r'(?:반입량|입출고|재고).{0,32}(?:처리량|정책\s*효과|공개\s*기록|확인|조회|물량\s*증감)|장부.{0,20}(?:조회|분리|비교)',
    'outages':r'(?:고장|중단|정지).{0,36}(?:우회|다시\s*쓰|트럭|운반차|반복|빈도)',
    'compare':r'(?:운반차|트럭).{0,22}(?:줄이|감축).{0,35}(?:컨베이어|벨트)|배출을?\s*(?:비교|계산)',
}
UNITS = {'톤':r'톤|t','톤/회':r'(?:톤|t)\s*/\s*(?:회|대)','톤/일':r'(?:톤|t)\s*/\s*일',
         '%':r'%|퍼센트','km':r'km|킬로미터','m/s':r'm\s*/\s*s','g/km':r'g\s*/\s*km',
         'g/톤':r'g\s*/\s*(?:톤|t)','일':'일','개월':r'개월|달'}
ALIASES = {
    'mass':r'기준\s*(?:석탄\s*)?(?:평가\s*)?(?:처리량|통과량|물량)',
    'after_mass':r'(?:대안|변경\s*후)\s*(?:계획\s*)?(?:처리량|통과량|물량)',
    'truck_before':r'기준\s*(?:운반차|트럭)\s*(?:비중|비율|분담률)',
    'truck_after':r'(?:대안|변경\s*후)\s*(?:정상\s*)?(?:운반차|트럭)\s*(?:비중|비율|분담률)',
    'payload':r'(?:트럭|운반차)\s*(?:평균\s*)?적재(?:\s*(?:중량|량))?',
    'trip':r'(?:트럭|운반차)\s*(?:한\s*번의\s*)?왕복(?:\s*(?:거리|길이))?',
    'tail':r'(?:운반차|트럭)\s*(?:배기(?:관)?|매연)\s*(?:배출\s*)?계수',
    'road':r'(?:도로|노면)\s*재비산\s*(?:먼지\s*)?(?:배출\s*)?계수',
    'truck_drop':r'(?:운반차|트럭)\s*상하차\s*(?:배출\s*)?계수',
    'belt_drop':r'(?:벨트|컨베이어)\s*(?:밀폐\s*)?(?:잔여\s*)?낙하\s*(?:배출\s*)?계수',
    'stop_days':r'(?:고장|다운타임)(?:은|시)?\s*(?:1\s*회당|회당|한\s*번에)\s*(?:중단(?:\s*일|\s*기간)?\s*)?',
    'every_months':r'고장\s*(?:반복\s*)?(?:주기|간격)',
    'fallback':r'고장일\s*(?:전체\s*)?(?:운반차|트럭)\s*(?:총\s*)?(?:처리\s*)?(?:한도|용량)',
}
DATE = r'(?P<year>20\d{2})\s*(?:[-/.]|년)\s*(?P<month>\d{1,2})\s*(?:[-/.]|월)\s*(?P<day>\d{1,2})\s*일?'
MONTH = r'(?P<year>20\d{2})\s*(?:[-/.]|년)\s*(?P<month>\d{1,2})\s*월?'
SPECIES = ('PM10','PM2.5','NOx','CO','SOx','VOC')
FLAGS = {'same_mass':SAME_MASS,'uniform':UNIFORM,'serial':ONE_LOT,'ap42':OPEN_DROP,'coal_ref':COAL_REF,
         'matched_drop':MATCHED_DROP,'kict':KICT_CHOICE}
DATE_FIELDS = {'start':'평가 시작일','first_stop':'첫 고장일','month':'공개자료 기준 월'}


def _extract(text,prior,pending,place,quote,opening):
    proposed = {}

    def put(key,value,source,label):
        if key in proposed and proposed[key]['value']!=value:
            raise ValueError(f'{label}에 적용할 값을 하나로 알려주세요.')
        proposed[key] = dict(key=key,value=value,quote=source,label=label)

    if place:
        put('place',place['name'],quote,'대상 지역')
    if opening or re.search(r'[?？]|알려|비교|보여|나누|중복',text):
        for name,pattern in MODES.items():
            if m:=re.search(pattern,text):
                put('mode',name,m[0],'검토 범위')
                break
    if opening and not prior and 'mode' not in proposed:
        put('mode','compare',opening[0],'검토 범위')
    for key,(label,unit,*_) in SPECS.items():
        pattern = re.escape(label).replace(r'\ ',r'\s+')
        if key in ALIASES:
            pattern += '|'+ALIASES[key]
        for value,source in _values(text,pattern,UNITS[unit],bare=pending==(key,)):
            put(key,value,source,label)
    if (m:=re.search(r'(?P<n>한|두|세|네|\d+)\s*(?:개월|달)\s*마다',text)) and (
            '고장' in text or 'every_months' in pending or prior.get('mode')=='outages'):
        spans = {'한':1,'두':2,'세':3,'네':4}
        value = spans[m['n']] if m['n'] in spans else int(m['n'])
        put('every_months',value,m[0],SPECS['every_months'][0])
    for key,pattern in (('start',r'평가\s*시작(?:일)?'),('first_stop',r'첫\s*(?:고장|정지|중단)(?:일)?')):
        if m:=re.search(rf'{pattern}\s*(?:은|:)?\s*{DATE}',text):
            put(key,date(*map(int,m.group('year','month','day'))).isoformat(),m[0],DATE_FIELDS[key])
    if any(term in text for term in ('공개','인수식','건식')) or 'month' in pending:
        if m:=re.search(MONTH,text):
            put('month',date(int(m['year']),int(m['month']),1).isoformat()[:7],m[0],DATE_FIELDS['month'])
    for basis in MASS_BASIS:
        if m:=re.search(basis,text):
            put('public_basis',basis,m[0],'공개 질량 기준')
    for species in SPECIES:
        token = re.escape(species).replace('PM',r'PM\s*')
        if m:=re.search(rf'(?<![A-Za-z0-9]){token}(?![A-Za-z0-9]|\.\d)',text,re.I):
            put('species',species,m[0],'배출 물질')
    for key,label in FLAGS.items():
        pattern = re.escape(label)
        if key=='same_mass':
            pattern += r'|(?:양쪽|두\s*안|전후)\s*(?:모두\s*)?(?:같은|동일)\s*(?:석탄\s*)?물량(?:으로\s*비교|을\s*처리)'
        if m:=re.search(pattern,text,re.I):
            tail = text[m.end():]
            if negative:=re.match(r'\s*(?:하)?지\s*(?:않|못)',tail):
                put(key,False,m[0]+negative[0],label)
            elif not re.match(r'\s*(?:[?？]|할까요|할\s*수\s*있|하는지)',tail):
                put(key,True,m[0],label)
    for key,label in MATCHED_PUBLIC.items():
        if m:=re.search(re.escape(label),text):
            put('matched_public',key,m[0],'장부와 선택한 이송 경계 일치 확인')
    return proposed


def _next(fields,work,public):
    if 'place' not in fields:
        return ('place',),'어느 지역의 선탄장이나 저탄장인가요?',()
    mode = fields['mode']
    wants_public = mode=='inventory' and 'mass' not in fields or any(
        key in fields for key in ('month','public_basis','matched_public'))
    if '보령시' in fields['place'] and wants_public:
        if 'month' not in fields or 'public_basis' not in fields:
            return ('public_basis','month'),'공개 장부에서 확인할 기준 월과 인수식·건식 중 하나를 알려주세요. 예를 들어 2025년 6월 인수식입니다.',()
        if not public['record']:
            return ('month',),'보령 공개자료가 있는 2024년 1월부터 2025년 6월 사이의 월을 알려주세요.',()
        if mode=='inventory' and not fields.get('matched_public') and 'mass' not in fields:
            if 'truck_before' not in fields and 'after_mass' not in fields:
                return (), '', ()
            return ('mass','matched_public'),'장부 입고·출고와 실제 이송 구간이 일치하나요? 실측 처리량을 쓰거나 한 가지 장부 항목의 경계를 확인해 주세요.',tuple(MATCHED_PUBLIC.values())
    if mode=='identity':
        if not fields.get('serial'):
            return ('serial',),'앞 공정과 뒤 공정을 같은 석탄이 각각 한 번씩 지나는 직렬 경로인가요?',(ONE_LOT,)
        if work['mass'] is None:
            return ('mass',),'해당 구간을 통과한 같은 석탄의 처리량을 톤 단위로 알려주세요.',()
        return (), '', ()
    down = work['outage']
    if down and down['missing']:
        phrases = {'start':'평가 시작일','days':'평가 기간(일)','first_stop':'첫 고장 날짜',
                   'stop_days':'고장 1회당 중단일(달력일)','every_months':'반복 간격(개월)',
                   'fallback':'고장일 전체 운반차 한도(톤/일)','uniform':'평가기간에 일별 처리량이 같은지'}
        keys = down['missing']
        return keys,', '.join(phrases[key] for key in keys)+'를 알려주세요.',(UNIFORM,) if 'uniform' in keys else ()
    if work['mass'] is None:
        return ('mass',),'비교할 기준 처리량(톤)을 알려주세요. 공정별 중복 집계를 피하려면 같은 이송 구간을 기준으로 합니다.',()
    if work['plan_mass'] is None:
        return ('after_mass','same_mass'),'대안 계획 처리량은 얼마인가요? 물량이 같다면 같은 물량 조건을 선택해 주세요.',(SAME_MASS,)
    if missing:=tuple(key for key in ('truck_before','truck_after') if key not in fields):
        return missing,'기준과 대안 정상일의 운반차 비중을 각각 %로 알려주세요. 나머지는 컨베이어 이송량입니다.',()
    if 'species' not in fields:
        return ('species',),'같은 배출물질을 골라 비교할까요? PM10은 배기관·도로 재비산·낙하 먼지를 나눠 봅니다.',SPECIES
    if not (work['before']['truck'] or work['after']['truck']):
        missing = ()
    else:
        missing = tuple(key for key in ('payload','trip') if key not in fields)
    if missing:
        return missing,'운반차의 평균 적재(톤/회)와 같은 노선의 왕복 거리(km)를 알려주세요.',()
    if work['factors']['tail'] is None and (work['before']['truck'] or work['after']['truck']):
        return ('tail','kict'),'같은 물질의 운반차 배기관 계수(g/km)를 알려주세요. 차량이 해당 국내 연구 조건과 일치하면 공개계수를 선택할 수 있습니다.',(KICT_CHOICE,)
    if fields['species'] in ('PM10','PM2.5'):
        factors = work['factors']
        if (work['before']['truck'] or work['after']['truck']) and factors['truck_drop'] is None:
            return ('truck_drop','ap42','wind','moisture','silt','coal_ref'),'운반차 상하차 계수(g/톤)가 있나요? 개방 낙하로 AP-42를 쓰려면 같은 낙하점의 풍속과 인수탄 수분·미사를 알려주세요.',(OPEN_DROP,COAL_REF)
        if (work['before']['belt'] or work['after']['belt']) and factors['belt_drop'] is None:
            return ('belt_drop','capture','matched_drop'),'밀폐 컨베이어 낙하점의 잔여 배출계수(g/톤)를 알려주세요. 같은 개방 낙하 조건의 포집률도 적용할 수 있습니다.',(MATCHED_DROP,)
        if (work['before']['truck'] or work['after']['truck']) and factors['road'] is None:
            return ('road',),'같은 도로의 재비산 계수(g/km)를 알려주세요. 자료가 있는 배기관과 낙하 배출은 먼저 표시했습니다.',()
    return (), '', ()


def _merge(prior,updates):
    fields = deepcopy(prior)
    if 'place' in updates and fields.get('place') not in (None,updates['place']):
        fields = {'mode':fields['mode']}
    if 'species' in updates and fields.get('species') not in (None,updates['species']):
        for key in ('tail','road','truck_drop','belt_drop'):
            fields.pop(key,None)
    if any(key in updates and fields.get(key) not in (None,updates[key]) for key in ('month','public_basis')):
        for key in ('matched_public','mass','after_mass'):
            fields.pop(key,None)
        if 'public_basis' in updates and fields.get('public_basis') not in (None,updates['public_basis']):
            for key in ('payload','truck_drop','belt_drop','coal_ref','ap42','moisture','silt','matched_drop','capture'):
                fields.pop(key,None)
    if 'after_mass' in updates and 'same_mass' not in updates:
        fields.pop('same_mass',None)
    if updates.get('same_mass') and 'after_mass' not in updates:
        fields.pop('after_mass',None)
    fields.update(updates)
    return fields


def try_respond(previous,text,regions,*,config=None):
    old = previous or {}
    active = old.get('route')==KIND and not re.search(RESET,text)
    opening = OPEN.search(text) if BELT.search(text) else None
    if not (active or opening) or EXIT.search(text):
        return None
    place,quote,issue = _place(text,regions)
    prior = old['fields'] if active else {}
    pending = tuple((old.get('pending_recheck') or {}).get('keys',())) if active else ()
    if not (opening or 'place' in pending or re.search(r'지역\s*(?:은|을|:)',text)):
        place,quote,issue = None,None,None

    from .conversation import new_state

    saved = deepcopy(old or new_state())
    archive_result(saved)
    question = ((saved['question']+'\n' if active else '')+text)[-4000:]
    state = new_state()
    state.update(route=KIND,fields=deepcopy(prior),question=question,revision=saved['revision']+1,history=saved['history'],
                 messages=[*saved['messages'][-38:],dict(role='user',content=text)])

    def finish(summary,keys=(),prompt='',choices=()):
        if keys:
            state['pending_recheck'] = dict(keys=list(keys),prompt=prompt,origin='model_missing_input')
            state['clarification'] = dict(prompt=prompt,choices=list(choices),reason='이송 경계와 장부 기준, 고장 중 배차 조건을 맞춥니다.')
        state['messages'].append(dict(role='assistant',content=' '.join(filter(None,(summary,prompt)))))
        return state

    def hold(prompt):
        if active and old.get('result'):
            state.update(result=old['result'],result_revision=result_revision(old))
        return finish('',pending or ('conditions',),prompt)

    try:
        if issue:
            return hold(str(issue))
        proposed = _extract(text,prior,pending,place,quote,opening)
        if not proposed:
            return None
        updates = {key:row['value'] for key,row in proposed.items()}
        fields = _merge(prior or {'mode':'compare'},updates)
        accepted = select(text,list(proposed.values()),'원문에서 평가 기간, 처리량과 물질, 이송 경계와 계수 적용 조건을 확인하세요. 공개 장부의 입고·출고·재고는 서로 다른 항목입니다.',config) if config is not None else []
        result = build(fields,question)
        work = result['document']['work']
        following = _next(fields,work,result['document']['public'])
    except ProviderError as error:
        state['extraction'] = dict(message=text,interpreter='llm_rejected',failure_code=error.code,ai_updates={},applied_fields={})
        return hold('AI가 이번 입력을 확인하지 못했습니다. 바꿀 조건과 단위를 다시 알려주세요.')
    except (ValueError,OSError) as error:
        return hold(str(error) if isinstance(error,ValueError) else '보령 공개 장부가 이 실행 환경에 없습니다. 실제 이송 구간의 처리량을 직접 입력해 주세요.')
    state.update(fields=fields,result=result)
    if accepted:
        state['interpreter'] = 'compatible_llm'
        state['extraction'] = dict(message=text,interpreter='compatible_llm',ai_updates=updates,applied_fields=updates,
            proposals=[dict(key=row['key'],value=row['value'],quote=row['quote'],status='accepted',reason='원문의 작업 경계와 단위 확인') for row in accepted])
    return finish(result['summary'],*following)
