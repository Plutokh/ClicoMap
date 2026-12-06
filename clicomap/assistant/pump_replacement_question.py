"""Resolve pump operating boundaries and preserve the other side on follow-ups."""

from copy import deepcopy
import re

from clicomap.planning.pump_replacement import AP42, ARMS, COMMON, ELIGIBLE, FRESH, SAME_DUTY, SPECS, SPECIES, ZERO, assess
from clicomap.reporting.pump_replacement import KIND, build

from .conversation_state import archive_result, result_revision
from .extraction_grounding import FOLLOWUP_CLAUSE, number_value
from .provider import ProviderError
from .road_distance_range_question import _place
from .source_selection import select
from .sweeping_service_question import RESET, SCALAR
from .sweeping_trial_question import _values


FACILITY = re.compile(r'하수\s*(?:처리(?:장|시설)?|시설|펌프장)|중계\s*펌프장')
PUMP = re.compile(r'고정\s*(?:식|장비)|이동\s*(?:식|형)?\s*펌프|펌프.{0,15}(?:교체|정전|운영|연료|비상|양정|전력)')
OTHER = re.compile(r'다른\s*(?:주제|정책)|(?:항만|버스|보일러|자동차|굴착기|화물차|지게차).{0,15}(?:비교|계산|교체)')
MODE = {
    'fuel':r'(?:연료|경유|유류).{0,10}(?:구입|구매|계약|재고).{0,40}(?:기록|검증|확인|무엇)|(?:장비별|실사용).{0,15}(?:수지|재고)',
    'monsoon':r'장마(?:철)?|우기|집중\s*가동',
    'power':r'(?:전력량|소비전력|전기\s*사용량|수동력).{0,15}(?:계산|알려|얼마|보여|궁금)|(?:요구\s*)?유량.{0,25}(?:전)?양정.{0,30}(?:전력|동력)',
    'emergency':r'(?:정전|비상).{0,30}(?:가동|조건|대안|배출|유지|최소|충족)',
    'priority':r'우선\s*(?:순위|교체)|(?:평소|평상시).{0,24}(?:비교|바꾸|검토)',
}
METER = r'(?:m\s*[³3]|㎥)'
UNITS = {'L':r'리터|[lLℓ]', 'L/일':r'(?:리터|[lLℓ])\s*(?:/|매)\s*일',
         'g/L':r'g\s*/\s*(?:리터|[lLℓ])','hp':r'hp|마력','대':'대','원':'원','일':'일',
         'm³/h':rf'{METER}\s*/\s*(?:h|시간)','m':'m|미터','%':'%|퍼센트',
         'kg/m³':rf'kg\s*/\s*{METER}','h':'h|시간'}
EQUIP = {'fixed':r'고정\s*(?:식|장비)(?:\s*(?:엔진|펌프|장비))?',
         'mobile':r'이동\s*(?:식|형)?(?:\s*(?:엔진|펌프|장비))?'}
NAMES = {
    'used':r'(?:기존\s*)?(?:실제\s*사용(?:량)?|실사용(?:량)?|운전\s*사용량)(?:\s*(?:연료|경유))?',
    'per_day':r'(?:기존\s*)?(?:일평균|하루\s*평균)(?:\s*(?:연료|경유))?(?:\s*사용량)?',
    'start':r'기초\s*재고', 'in':r'(?:실제\s*)?입고(?:량)?',
    'end':r'기말\s*재고', 'out':r'(?:비운전\s*반출|이관·누출)(?:량)?',
    'factor':r'(?:기존\s*)?(?:직접\s*)?(?:배출\s*)?계수',
    'hp':r'(?:기존\s*)?(?:엔진\s*)?정격(?:\s*출력)?',
    'new_used':r'(?:교체\s*후|대안)\s*(?:실사용(?:량)?|예상\s*사용량|연료(?:량)?)',
    'new_factor':r'(?:교체\s*후|대안)\s*(?:배출\s*)?계수',
    'eligible':r'(?:교체\s*안\s*)?정전(?:\s*중)?\s*가동(?:\s*(?:확인|가능))?(?:\s*(?:수|대수))?',
    'cost':r'(?:교체\s*안\s*)?(?:평가\s*기간\s*)?(?:추가\s*)?(?:비용|사업비)',
}
GENERAL = {
    'days':r'(?:공통\s*)?(?:평가|비교|장마|우기)\s*(?:기간)?',
    'reserve':r'정전\s*(?:중|시)?\s*(?:필요\s*(?:수|대수)|최소\s*가동\s*대수)',
    'purchased':r'(?:시설\s*전체\s*)?(?:연료|경유|유류)(?:\s*계약)?\s*(?:구매|구입)\s*(?:량)?',
    'flow':r'(?:요구|설계)\s*유량','head':r'전\s*양정','eff':r'(?:펌프·전동기\s*)?종합\s*효율',
    'density':r'(?:유체|하수|물)\s*밀도','hours':r'(?:전기\s*)?펌프\s*(?:총\s*)?운전\s*시간',
}
POWER_FOLLOWUP = {'flow':r'유량', 'eff':r'효율', 'hours':r'(?:운전\s*)?시간'}
RESERVE = re.compile(rf'(?:정전(?:이|\s*중|\s*시|이\s*나도)?[^.,\n]{{0,18}})?최소\s*(?P<n>{SCALAR}|한|두|세)\s*대')
SERVICE_WORDS = r'(?:두\s*(?:안|대안)(?:\s*모두)?|둘\s*다)?\s*(?:같은|동일한|동일)\s*배수\s*(?:서비스|조건|업무)'
NEGATED = re.compile(r'\s*(?:하)?(?:지\s*(?:않|못)|안\s*(?:해|합|됨|돼)|(?:로|라고)?\s*(?:보기\s*어렵|확인\s*불가))')
UNCONFIRMED = re.compile(r'\s*(?:하|할|한다면)?\s*(?:나요|는지|수\s*있(?:나|을지)|수\s*없(?:나|을지)|[?？])')


def _extract(text,prior,pending,place,quote,opening):
    items = {}

    def set_value(key,value,span,label):
        if key in items and items[key]['value']!=value:
            raise ValueError(f'{label}에 적용할 값을 하나로 알려주세요.')
        items[key] = dict(key=key,value=value,quote=span,label=label)

    def mark(key,value,pattern,label):
        if match:=re.search(pattern,text,re.I):
            if value:
                tail = text[match.end():]
                if denied:=NEGATED.match(tail):
                    set_value(key,False,match[0]+denied[0],label)
                    return
                if UNCONFIRMED.match(tail):
                    return
            set_value(key,value,match[0],label)

    def read(key,label,pattern,unit):
        canonical = re.escape(label).replace(r'\ ',r'\s+')
        for value,span in _values(text,rf'{pattern}|{canonical}',UNITS[unit]):
            set_value(key,value,span,label)

    if place:
        set_value('place',place['name'],quote,'대상 지역')
    mode = None
    if opening or re.search(r'[?？]|보여|알려|비교|검토',text):
        for name,pattern in MODE.items():
            if match:=re.search(pattern,text):
                mode = name
                set_value('mode',mode,match[0],'요청한 비교 범위')
                break
    if opening and not prior and mode is None:
        set_value('mode','priority',opening[0],'요청한 비교 범위')
    for key,alias in GENERAL.items():
        label,unit,*_ = COMMON[key]
        if prior.get('mode')=='power' and mode in (None,'power') and key in POWER_FOLLOWUP:
            alias = f'{alias}|{FOLLOWUP_CLAUSE}{POWER_FOLLOWUP[key]}'
        read(key,label,alias,unit)
    if match:=RESERVE.search(text):
        raw = match['n']
        amount = {'한':1,'두':2,'세':3}[raw] if raw in ('한','두','세') else number_value(raw)
        if '정전' in text or 'reserve' in pending or 'reserve' in prior:
            set_value('reserve',amount,match[0],'정전 중 필요한 수')
    scope = re.search(r'비교\s*기간\s*(?:은|:)?\s*(?P<year>20[0-9]{2})\s*년(?:\s*(?:전체|연간))?',text)
    if scope:
        set_value('period',scope['year']+'년 연간',scope[0],'공통 평가기간')
    elif 'days' in items:
        token = items['days']['quote']
        prefix = '장마 ' if '장마' in token or '우기' in token or mode=='monsoon' else ''
        set_value('period',f"{prefix}{items['days']['value']:g}일",token,'공통 평가기간')
    elif match:=re.search(r'\b연간\s*(?:비교|기준|전체)|(?:비교|평가)\s*기간\s*(?:은|:)?\s*1\s*년',text):
        set_value('period','연간',match[0],'공통 평가기간')
    for species in SPECIES:
        token = re.escape(species).replace('PM',r'PM\s*')
        if match:=re.search(rf'(?<![A-Za-z0-9]){token}(?![A-Za-z0-9]|\.\d)',text,re.I):
            set_value('species',species,match[0],'직접배출 물질')
    mark('same_duty',True,rf'{SERVICE_WORDS}\s*(?:를|을)?\s*(?:유지|로\s*비교|로\s*가정|입니다)',SAME_DUTY)
    mark('same_duty',False,r'(?:배수\s*서비스|배수\s*조건)(?:는|가)?\s*(?:서로\s*)?(?:다릅|달라)',SAME_DUTY)
    mark('criteria_met',True,r'(?:정전\s*가동\s*대수는\s*)?유량[·,\s]+(?:전)?양정[·,\s]+기동\s*시간[·,\s]+지속\s*시간을?\s*모두\s*충족',ELIGIBLE)
    mark('criteria_met',False,r'정전\s*가동\s*(?:조건|대수)(?:는|를)?\s*(?:아직\s*)?(?:미확인|검증하지\s*않|확인하지\s*않)','정전 가동 검증 보류')
    mark('fresh_water',True,r'물과\s*비슷한\s*밀도\s*(?:1[,.]?000\s*kg\s*/\s*(?:m[³3]|㎥)\s*)?(?:참고값\s*)?(?:적용|사용|으로)',FRESH)
    for arm,pattern in EQUIP.items():
        label = ARMS[arm]
        for key,alias in NAMES.items():
            name,unit,*_ = SPECS[key]
            optional_species = r'(?:\s*(?:PM10|PM2\.5|NOx|CO|SOx))?' if key.endswith('factor') else ''
            read(arm+'_'+key,label+' '+name,rf'{pattern}{optional_species}\s+{alias}',unit)
        if arm+'_used' in pending:
            read(arm+'_used',label+' 기존 사용연료',pattern,'L')
        mark(arm+'_electric',True,rf'{pattern}\s+(?:교체\s*후\s*)?(?:현장\s*연소\s*없는\s*)?(?:전동식|순수\s*전기식)(?:으로\s*교체|입니다)',label+' '+ZERO)
        mark(arm+'_electric',False,rf'{pattern}\s+(?:교체\s*후|대안)\s*(?:에도\s*)?경유\s*(?:계속|사용)',label+' 교체 후 경유 사용')
        mark(arm+'_ap42',True,rf'{pattern}\s+(?:후처리\s*없는|무후처리)\s*산업용\s*경유\s*엔진(?:에)?\s*AP-42(?:\s*§3\.3)?\s*(?:참고값\s*)?적용',label+' '+AP42)
    if not items and len(pending)==1 and pending[0] in COMMON:
        key = pending[0]
        label,unit,*_ = COMMON[key]
        if m:=re.fullmatch(rf'\s*({SCALAR})\s*(?:{UNITS[unit]})(?:입니다|이에요)?\s*[.。]?\s*',text,re.I):
            set_value(key,number_value(m[1]),m[0],label)
    return items


def _next(fields,work):
    def need(keys,prompt,choices=()):
        return keys,prompt,choices

    mode = fields['mode']
    if 'place' not in fields:
        return need(('place',),'어느 지역의 하수 시설인가요?')
    if mode=='power':
        if missing:=tuple(key for key in ('flow','head') if key not in fields):
            return need(missing,'같은 운전점의 요구 유량(m³/h)과 전양정(m)을 알려주세요.')
        if work['power'] is None:
            return need(('density','fresh_water'),'유체 밀도(kg/m³)가 있나요? 물과 비슷한 밀도를 가정할 수 있습니다.',(FRESH,))
        if work['power']['electrical'] is None:
            return need(('eff',),'그 운전점의 펌프·전동기 종합효율(%)이 얼마인가요?')
        if work['power']['energy'] is None:
            return need(('hours',),'전력 사용량도 보려면 평가기간의 펌프 운전시간을 알려주세요.')
        return (), '', ()
    if mode=='emergency' or 'reserve' in fields:
        if 'reserve' not in fields:
            return need(('reserve',),'정전 중 계속 가동해야 하는 장비가 최소 몇 대인가요?')
        if not fields.get('criteria_met'):
            return need(('criteria_met',),'요구 유량·전양정, 허용 기동 지연과 지속시간을 모두 검증한 대수인가요?',(ELIGIBLE,))
        if missing:=tuple(arm+'_eligible' for arm in ARMS if arm+'_eligible' not in fields):
            return need(missing,'고정식 교체안과 이동식 교체안 각각에서 정전 중 조건을 충족하는 가동 대수를 알려주세요.')
    if mode!='fuel' and 'period' not in fields:
        return need(('days','period'),'어떤 공통 기간을 볼까요? 장마 일수 또는 비교 연도를 알려주세요.')
    for arm,row in work['rows'].items():
        if row['used'] is None:
            label = ARMS[arm]
            if mode=='fuel':
                keys = tuple(arm+'_'+key for key in ('used','start','in','end','out') if arm+'_'+key not in fields)
                return need(keys,f'{label} 장비의 같은 기간 실사용량(L)이 있나요? 없으면 기초·기말 재고, 장비 실제 입고량, 비운전 반출량을 알려주세요.')
            return need((arm+'_used',arm+'_per_day'),f"{fields['period']} {label} 장비의 기존 연료 실사용량(L)을 알려주세요. 일평균을 쓰려면 같은 기간의 L/일 자료가 필요합니다.")
    if mode=='fuel':
        return (), '', ()
    if not fields.get('same_duty'):
        return need(('same_duty',),'고정식 교체안과 이동식 교체안이 같은 기간에 같은 배수 서비스를 제공하나요?',(SAME_DUTY,))
    if 'species' not in fields:
        return need(('species',),'어떤 직접배출 물질을 비교할까요?',tuple(SPECIES))
    for arm,label in ARMS.items():
        row = work['rows'][arm]
        if row['rate'] is None:
            choices = (label+' '+AP42,) if fields['species'] in ('PM10','NOx','CO') else ()
            return need((arm+'_factor',arm+'_hp',arm+'_ap42'),f'{label} 기존 장비의 같은 물질 배출계수(g/L)가 있나요? 공개 AP-42를 선택할 경우 무후처리 산업용 경유 엔진인지와 정격을 확인해 주세요.',choices)
        if row['after'] is None:
            return need((arm+'_new_used',arm+'_new_factor',arm+'_electric'),
                        f'{label} 교체 후 연료 사용량(L)과 배출계수(g/L), 또는 현장 연소가 없는 전동식인지 알려주세요.',(label+' '+ZERO,))
    return (), '', ()


def _merge(prior,updates):
    fields = deepcopy(prior)
    if 'place' in updates and fields.get('place') not in (None,updates['place']):
        fields = {'mode':fields.get('mode','priority')}
    period_changed = 'period' in updates and fields.get('period') not in (None,updates['period'])
    if period_changed:
        if assess(fields)['rank_ready']:
            fields['previous_period'] = {key:value for key,value in fields.items() if key!='previous_period'}
        for key in ('days','same_duty','hours','criteria_met','purchased'):
            fields.pop(key,None)
        for arm in ARMS:
            for key in ('used','per_day','start','in','end','out','new_used','eligible','cost'):
                fields.pop(arm+'_'+key,None)
    if 'species' in updates and fields.get('species') not in (None,updates['species']):
        fields.pop('previous_period',None)
        for arm in ARMS:
            for key in ('factor','new_factor'):
                fields.pop(arm+'_'+key,None)
    for arm in ARMS:
        if updates.get(arm+'_electric'):
            fields.pop(arm+'_new_used',None)
            fields.pop(arm+'_new_factor',None)
        if arm+'_per_day' in updates and arm+'_used' not in updates:
            for key in ('used','start','in','end','out'):
                fields.pop(arm+'_'+key,None)
        if any(arm+'_'+key in updates for key in ('start','in','end','out')) and arm+'_used' not in updates:
            fields.pop(arm+'_used',None)
            fields.pop(arm+'_per_day',None)
    fields.update(updates)
    return fields


def try_respond(previous,text,regions,*,config=None):
    old = previous or {}
    active = old.get('route')==KIND and not re.search(RESET,text)
    opening = FACILITY.search(text) if PUMP.search(text) else None
    if not (active or opening) or OTHER.search(text):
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
            state['clarification'] = dict(prompt=prompt,choices=list(choices),reason='같은 서비스의 배출과 정전 가동을 비교합니다.')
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
        fields = _merge(prior or {'mode':'priority'},updates)
        accepted = select(text,list(proposed.values()),'장비 종류와 사용량, 공개계수 적용 조건, 정전 대수를 각각 확인하세요. 구매량을 실사용으로 고르지 마세요.',config) if config is not None else []
        result = build(fields,question)
    except ProviderError as error:
        state['extraction'] = dict(message=text,interpreter='llm_rejected',failure_code=error.code,ai_updates={},applied_fields={})
        return hold('AI가 이번 입력을 확인하지 못했습니다. 바꿀 조건과 단위를 다시 알려주세요.')
    except ValueError as error:
        return hold(str(error))
    state.update(fields=fields,result=result)
    if accepted:
        state['interpreter'] = 'compatible_llm'
        state['extraction'] = dict(message=text,interpreter='compatible_llm',ai_updates=updates,applied_fields=updates,
            proposals=[dict(key=row['key'],value=row['value'],quote=row['quote'],status='accepted',reason='원문의 장비와 단위 확인') for row in accepted])
    return finish(result['summary'],*_next(fields,result['document']['work']))
