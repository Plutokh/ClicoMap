"""Ground gas-connection and insulation comparisons in the current conversation."""

from copy import deepcopy
import re

from clicomap.data_access.household_gas_tariffs import reference
from clicomap.planning.gas_connection import COUNTS, FIELDS, JECHON, KIND, assess, validate
from clicomap.reporting.gas_connection import build
from .conversation_state import archive_result, result_revision
from .extraction_grounding import MONEY_NUM, number_value
from .provider import ProviderError
from .region_intake import is_region_reply, resolve
from .source_selection import select


NUM = r'(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?'
COUNT = rf'{NUM}|한|두|세|네|다섯|여섯|일곱|여덟|아홉|열'
WORDS = dict(zip('한 두 세 네 다섯 여섯 일곱 여덟 아홉 열'.split(),range(1,11),strict=True))
SEP = r'\s*(?:은|는|이|가|을|를|:|=)?\s*'
OPEN = re.compile(r'도시\s*가스.{0,16}(?:연결|인입|공급관)|(?:공동|공용)\s*(?:가스\s*)?(?:배관|공급관)')
RESET = re.compile(r'새\s*(?:대화|질문)|처음부터|다른\s*정책')
UNITS = {key:'가구|세대' for key in COUNTS} | {'connected_buildings':'동'}
FORMS = {
    'homes':r'(?<!변경안\s)(?:기준안\s*)?(?:신규|새로)\s*(?:가스\s*)?(?:연결|인입)(?:할|하는|\s*대상)?\s*(?:가구|세대)(?:\s*수)?',
    'revised_homes':r'변경(?:안|\s*후)(?:\s*(?:신규\s*)?(?:가스\s*)?연결\s*(?:가구|세대)(?:\s*수)?)?',
    'insulated':r'단열\s*(?:시공|설치|대상)(?:\s*(?:가구|세대)\s*(?:수)?)?',
    'vacant':r'(?:단열\s*(?:대상|가구)\s*중\s*)?(?:공실|빈집)(?:\s*(?:가구|세대)\s*(?:수)?)?',
    'shared':r'(?<!변경안\s)(?:기준안\s*)?(?:신규\s*구간\s*)?(?:공용|공동)\s*(?:가스\s*)?배관\s*(?:고정비|설치비)',
    'revised_shared':r'변경(?:안|\s*후)\s*(?:공용|공동)\s*(?:가스\s*)?배관\s*(?:고정비|견적|설치비)',
    'in_home':r'가구당\s*(?:가스\s*)?인입\s*(?:개별\s*)?공사비',
    'ins_capex':r'가구당\s*단열\s*(?:시공비|공사비)',
    'gas_opex':r'(?:공용|공동)\s*배관\s*연간\s*(?:유지\s*관리비|운영비)',
    'ins_opex':r'가구당\s*단열\s*연간\s*(?:유지\s*관리비|운영비)',
    'eligible_homes':r'조례\s*(?:적용|적격)(?:\s*가정)?\s*(?:가구|세대)(?:\s*수)?',
    'eligible_charge':r'(?:적격\s*)?가구당\s*추가\s*시설\s*분담금',
    'awarded':r'가스\s*연결\s*(?:확정\s*)?(?:시비|시\s*지원)(?:\s*총액)?',
    'ins_awarded':r'단열\s*(?:확정\s*)?지원\s*총액',
    'occupied_heat':r'거주\s*가구당\s*연간\s*(?:유효\s*)?난방열',
    'vacant_heat':r'(?:공실|빈집)\s*가구당\s*연간\s*(?:유효\s*)?난방열',
    'loss':r'단열\s*(?:후\s*)?난방열\s*(?:감소율|절감률)',
    'old_eta':r'기존\s*난방\s*효율', 'gas_eta':r'도시\s*가스\s*보일러\s*효율',
    'old_price':r'기존\s*난방\s*연료\s*(?:사용량\s*)?단가', 'gas_price':r'(?:도시\s*)?가스\s*연료\s*(?:사용량\s*)?단가',
}
SUPPORT = re.compile(r'시\s*지원|자부담|연료비\s*절감|조례')
FOCUS_SPLIT = re.compile(r'(?:한|가구\s*당|세대\s*당)\s*(?:가구\s*)?(?:부담|비용)|가구가?\s*(?:줄|늘)|가구\s*수\s*변경')
GAS_RATE = re.compile(r'(?:공표|공개)\s*(?:도시\s*)?가스\s*(?:요금|단가)(?:을|를)?\s*(?:적용(?!하지)|사용(?!하지)|써)')
ORDINANCE = re.compile(r'(?:제천(?:시)?\s*)?조례\s*(?:지원\s*)?상한(?:을|으로)?\s*(?:적용(?!하지)|사용(?!하지)|써)')
PIPE = re.compile(r'(?:같은|동일(?:한)?)\s*(?:공용\s*)?(?:배관(?:\s*구간)?|구간)\s*(?:유지|그대로)|배관(?:은|을)?\s*(?:같게|그대로|유지)')
HOMES = re.compile(r'(?:가스\s*)?연결(?:과|·| 및)\s*단열(?:은|이)?\s*(?:기준안\s*)?(?:같은|동일한)\s*(?:가구|세대)|(?:기준안\s*)?동일\s*가구\s*비교')
COHORT_CHANGE = re.compile(rf'연결\s*(?:대상(?:이|을)?\s*)?({NUM})\s*(?:가구|세대)\s*에서\s*({NUM})\s*(?:가구|세대)(?:로|으로)?')


def _measure(unit):
    if unit.startswith('원/'):
        return r'원\s*/\s*'+unit[2:]
    if unit=='kWh/년':
        return r'kWh(?:\s*/\s*년)?'
    return unit


def _collect(text, old, opening, place, region):
    rows = {}

    def add(key,value,quote,label=None):
        if key in rows and rows[key]['value']!=value:
            raise ValueError((label or FIELDS[key][0])+'에 적용할 값을 하나로 알려주세요.')
        rows[key]=dict(key=key,value=value,quote=quote.strip(),label=label or FIELDS[key][0])

    if place:
        place_token = place.split()[-1]
        add('place',place,place_token if place_token in text else text)
        add('region',region,place_token if place_token in text else text,'대상 지역 식별')
    if match := COHORT_CHANGE.search(text):
        add('homes',number_value(match[1]),match[0])
        add('revised_homes',number_value(match[2]),match[0])
    elif old.get('fields',{}).get('homes') and (match:=re.fullmatch(
        rf'(?:연결\s*(?:대상|가구)(?:을|를|은|는)?\s*)?({NUM})\s*(?:가구|세대)\s*(?:으)?로\s*(?:줄이면|줄여(?:줘)?|늘리면|늘려(?:줘)?|바꾸면|바꿔(?:줘)?|다시\s*계산(?:해줘)?)[.!?]?',text
    )):
        add('revised_homes',number_value(match[1]),match[0])
    if match := re.search(rf'(?:건물\s*)?({COUNT})\s*동(?:은|이)?\s*(?:기존|이미)\s*(?:도시\s*)?가스\s*연결|기존\s*(?:도시\s*)?가스\s*연결\s*(?:건물\s*)?({COUNT})\s*동',text):
        amount = match[1] or match[2]
        add('connected_buildings',WORDS[amount] if amount in WORDS else number_value(amount),match[0])
    if match := re.search(rf'({NUM})\s*(?:가구|세대)(?:의|를)?\s*단열',text):
        add('insulated',number_value(match[1]),match[0])
    for key,label in FORMS.items():
        unit=UNITS.get(key,_measure(FIELDS[key][1]))
        if key in ('gas_opex','ins_opex'):
            unit=r'원(?:\s*/\s*년)?'
        num=MONEY_NUM if unit.startswith('원') else NUM
        for match in re.finditer(rf'{label}{SEP}({num})\s*(?:{unit})(?![\dA-Za-z])',text,re.I):
            prefix=text[:match.start()]
            if key in ('homes','shared') and re.search(r'변경(?:안|\s*후)\s*$',prefix):
                continue
            value=number_value(match[1])
            tail=text[match.end():]
            edit=re.match(rf'\s*에서\s*({num})\s*(?:{unit})(?:으)?로',tail,re.I)
            if edit:
                value=number_value(edit[1])
            elif re.match(r'\s*(?:~|–|또는|이상|이하)',tail):
                raise ValueError(FIELDS[key][0]+'에 적용할 값을 하나로 알려주세요.')
            validate(key,value)
            add(key,value,match[0]+(edit[0] if edit else ''))

    if match := GAS_RATE.search(text):
        add('use_gas_rate',True,match[0],'해당 공급권역의 공개 가스요금 선택')
    if match := ORDINANCE.search(text):
        add('ordinance',True,match[0],'제천 조례 지원 상한 선택')
    if match := PIPE.search(text):
        add('same_pipe',True,match[0],'공용 배관 고정비가 변하지 않는 비교')
    if match := HOMES.search(text):
        add('same_homes',True,match[0],'기준안 신규 연결·단열 가구 동일 조건')

    prompt = old.get('clarification') or {}
    target = prompt.get('field')
    if target in FIELDS and target!='place' and not rows:
        unit = UNITS.get(target,_measure(FIELDS[target][1]))
        number = MONEY_NUM if unit.startswith('원') else NUM
        if match:=re.fullmatch(rf'({number})\s*(?:{unit})(?:요|입니다|이요)?[.!]?',text,re.I):
            amount=number_value(match[1])
            validate(target,amount)
            add(target,amount,match[0])
    if 'revised_homes' in rows:
        add('focus','split',rows['revised_homes']['quote'],'연결 가구 수 변경 전후 비교')
    elif opening:
        match = FOCUS_SPLIT.search(text)
        role = 'split' if match else None
        if not match and (match:=SUPPORT.search(text)):
            role='support'
        if not match and (match:=re.search(r'빈집|공실',text)):
            role='vacancy'
        if role:
            add('focus',role,match[0],'비교 목적')
        elif match:=OPEN.search(text):
            add('focus','cost',match[0],'공동 배관·단열 비용 비교')
    return list(rows.values())


def _merge(prior,candidates,tariffs,today):
    updates = {row['key']:row['value'] for row in candidates}
    fields = deepcopy(prior)
    if 'region' in updates and prior.get('region') and updates['region']!=prior['region']:
        fields = {'focus':prior.get('focus','cost')}
    if 'gas_price' in updates:
        fields.pop('gas_reference',None)
    if 'revised_shared' in updates:
        if updates.get('same_pipe'):
            raise ValueError('같은 배관 고정비와 별도 변경안 견적 중 어느 값을 적용할지 알려주세요.')
        fields.pop('same_pipe',None)
    elif updates.get('same_pipe'):
        fields.pop('revised_shared',None)
    if fields.get('same_homes') and 'same_homes' not in updates and any(
        key in updates and updates[key]!=prior.get(key) for key in ('homes','insulated')
    ):
        fields.pop('same_homes',None)
    fields.update(updates)
    if updates.get('use_gas_rate'):
        if 'gas_price' in updates:
            raise ValueError('공표 가스요금과 직접 입력한 단가 중 어느 값을 적용할지 알려주세요.')
        rate = reference(tariffs,fields['region'],today,today) if tariffs and fields.get('region') else None
        if not rate:
            raise ValueError('이 지역의 공표 난방용 단가를 연결할 수 없습니다. 고지서의 사용량 단가(원/MJ)를 알려주세요.')
        fields.update(gas_reference=rate,gas_price=rate['krw_per_mj'])
    fields.pop('use_gas_rate',None)
    if fields.get('ordinance') and fields.get('region')!=JECHON:
        raise ValueError('해당 상한은 제천시 조례입니다. 적용할 지역과 지원 기준을 확인해 주세요.')
    return fields


def _heat_pending(f,w):
    if 'insulated' not in f:
        return 'insulated','공실을 포함해 단열을 시공할 가구는 몇 가구인가요?'
    if 'vacant' not in f:
        return 'vacant','그 시공 가구 중 기준 기간에 비어 있던 가구는 몇 가구인가요?'
    if w['occupied'] and 'occupied_heat' not in f:
        return 'occupied_heat','거주 가구당 연간 유효 난방열(kWh/년)을 알려주세요.'
    if f['vacant'] and 'vacant_heat' not in f:
        return 'vacant_heat','빈집 가구당 연간 유효 난방열(kWh/년)을 알려주세요. 실제 무난방이면 0으로 입력할 수 있습니다.'
    if 'loss' not in f:
        return 'loss','단열 후 난방열 감소율이나 검토할 절감 가정을 알려주세요.'
    return None,None


def _pending(f,w):
    if 'place' not in f:
        return 'place','어느 지역에서 공동 가스 연결과 단열을 검토하나요?'
    focus=f.get('focus','cost')
    if focus in ('cost','split','support') and 'homes' not in f:
        return 'homes','이미 연결된 건물은 신규 공용 배관 구간에서 빼고 봅니다. 새로 가스를 연결할 가구는 몇 가구인가요?'
    if focus=='split':
        if 'revised_homes' not in f:
            return 'revised_homes','변경안에서 새로 연결할 가구 수를 알려주세요.'
        if 'shared' not in f:
            return 'shared','기준안의 신규 구간 공용 배관 고정비를 알려주세요. 같은 배관을 유지하는지, 변경안 견적이 따로 있는지도 알려주세요.'
        if 'revised_shared' not in f and not f.get('same_pipe'):
            return 'revised_shared','가구 수가 바뀌어도 같은 배관과 고정비를 유지하나요? 견적이 달라지면 변경안 공용 배관 고정비를 알려주세요.'
        return None,None
    if focus=='vacancy':
        return _heat_pending(f,w)
    if focus=='support' and f.get('ordinance') and w['ceiling'] is None:
        return 'eligible_homes','조례 상한을 계산하려면 가구별 산정 단위를 확인한 적용 가구 수와 적격 가구당 추가 시설분담금을 알려주세요.'
    if 'shared' not in f:
        return 'shared','신규 구간의 주민 부담 공용 배관 고정비를 알려주세요. 가구별 인입 공사비는 따로 계산합니다.'
    if 'in_home' not in f:
        return 'in_home','가구당 가스 인입 개별 공사비를 알려주세요.'
    if 'insulated' not in f:
        return 'insulated','단열 시공 대상은 공실까지 포함해 몇 가구인가요?'
    if focus=='support':
        if 'awarded' not in f and w['ceiling'] is None:
            return 'awarded','확정된 시 지원 총액이 있나요? 제천은 조건을 확인한 가구에 대해 ‘제천 조례 상한 적용’을 선택할 수도 있습니다.'
        key,prompt=_heat_pending(f,w)
        if key:
            return key,prompt
        if 'old_eta' not in f:
            return 'old_eta','기존 연료가 유효 난방열로 바뀌는 효율(%)을 알려주세요.'
        if 'old_price' not in f:
            return 'old_price','기존 난방 연료의 사용량 단가(원/kWh)를 알려주세요.'
        if not f.get('same_homes'):
            return 'same_homes','가스 연결과 단열이 같은 가구인지 확인해 주세요. 서로 다른 가구라면 각 사업의 연료비 기준량이 따로 필요합니다.'
        if w['gas'] is None:
            return 'gas_price','도시가스 보일러 효율과 가스 사용량 단가를 알려주세요. ‘공개 가스요금 적용’으로 공표 단가를 사용할 수 있습니다.'
        return None,None
    if 'ins_capex' not in f:
        return 'ins_capex','가구당 단열 공사비를 알려주세요.'
    if 'gas_opex' not in f or 'ins_opex' not in f:
        return 'gas_opex','반복비는 공용 배관 연간 유지관리비와 가구당 단열 연간 유지관리비를 알려주세요. 연료비는 별도로 계산합니다.'
    return None,None


def try_respond(previous,text,regions,*,config=None,tariffs=None,today):
    from .conversation import new_state

    old = previous or new_state()
    opening = bool(OPEN.search(text) and re.search(r'단열',text))
    active = old.get('route')==KIND and not RESET.search(text)
    if not (opening or active):
        return None
    prior = old['fields'] if active else {}
    state = deepcopy(old)
    code, issue=resolve(text,regions)
    place = next((row['name'] for row in regions if row['code']==code),None)
    if active and place and not (opening or is_region_reply(text,code,regions) or '지역' in text):
        place=None
    try:
        candidates = _collect(text,old if active else {},opening,place,code)
        replay=active and text.splitlines()[0]=='확인한 배관·단열 조건으로 다시 계산'
        if not candidates and not replay:
            return None
        if issue and not (place or prior.get('place')):
            raise ValueError(str(issue))
        fields = _merge(prior,candidates,tariffs,today)
        selected = select(text,candidates,'가스 신규·기존 연결, 단열 시공·공실, 주민 공사비와 시 지원의 범위를 확인하세요.',config) if config and candidates else []
        target,prompt = _pending(fields,assess(fields))
        question=(((old.get('question') or '')+'\n추가 조건: ' if active else '')+text)[-4000:]
        result = build(fields,question,prompt)
    except (ValueError,ProviderError) as exc:
        message = str(exc) if isinstance(exc,ValueError) else 'AI가 이번 조건을 확인하지 못했습니다. 적용할 항목을 다시 알려주세요.'
        mode = 'llm_rejected' if isinstance(exc,ProviderError) else 'local'
        extraction = dict(message=text,interpreter=mode,read_only=True,applied_fields={})
        if isinstance(exc,ProviderError):
            extraction['failure_code']=exc.code
        state.update(route=KIND,fields=prior,revision=old['revision']+1,view_request='대화',interpreter=mode,extraction=extraction,
                     result_revision=result_revision(old) if old.get('result') else None,
                     clarification=dict(prompt=message,choices=[],reason='배관과 단열의 입력 범위 확인'),
                     messages=[*old['messages'][-38:],dict(role='user',content=text),dict(role='assistant',content=message)])
        return state
    archive_result(state)
    for key in ('view_request','pending_recheck'):
        state.pop(key,None)
    mode = 'compatible_llm' if selected else 'local'
    changes={row['key']:row['value'] for row in candidates}
    extraction = dict(message=text,interpreter=mode,applied_fields=changes)
    if selected:
        extraction.update(ai_updates=changes,proposals=[dict(key=r['label'],value=r['value'],quote=r['quote'],status='accepted',reason='원문과 단위 확인') for r in selected])
    else:
        extraction['local_updates']=changes
    state.update(route=KIND,fields=fields,question=question,result=result,revision=old['revision']+1,interpreter=mode,
                 extraction=extraction,clarification=dict(prompt=prompt,field=target,choices=[],reason='계산에 필요한 다음 조건') if prompt else None,
                 messages=[*old['messages'][-38:],dict(role='user',content=text),
                           dict(role='assistant',content='\n\n'.join(filter(None,(result['summary'],prompt))))])
    return state
