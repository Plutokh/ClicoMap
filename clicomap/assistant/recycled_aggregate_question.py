"""Ground recycled-aggregate calculations and the user's evidence policy."""

from copy import deepcopy
import re

from clicomap.planning.recycled_aggregate import (
    DISJOINT, DRY_WIND, INTEGER, KEYS, PAIRED, POLLUTANTS, PROVENANCE, RECORDS_ONLY, SCENARIO, SEQUENTIAL, SPECS, missing,
)
from clicomap.reporting.recycled_aggregate import KIND, build
from .conversation_state import archive_result, result_revision
from .extraction_grounding import MONEY_NUM, NEG, number_value
from .provider import ProviderError
from .region_intake import is_region_reply, resolve
from .shore_cost_boundary_question import ATTACH, TAIL
from .source_selection import select


SITE = r'(?:순환|재활용)\s*골재'
STOCK = r'야적|적치|쌓아|쌓은|더미'
RESET = r'새\s*(?:대화|질문)|처음부터|별개\s*(?:사례|사업)'
MISSING = r'결측|누락|기록하지\s*않|기록(?:이|은)?\s*없|유효일'
MIXED = r'다른\s*(?:현장|사업장)|여러\s*배출원|섞(?:일|이|인)|상풍|하풍'
COMBINE = r'합산|동시\s*시행|함께.{0,30}(?:효과|감축)|중복'
COST = r'설치비|운영비|총비용|설치\s*[·ㆍ및과와]\s*운영비|비용'
SCALAR = r'-?(?:(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?|[영공일이삼사오육칠팔구십백천]+)'
SETTLED = r'결산|정산(?:\s*기록)?|실제\s*지출'
MEASURED = r'실측|직접\s*측정|관측'
UNITS = {'개월':r'개월|달','원':r'원(?![\d\s]*/)','kg':r'kg(?!\s*/)|킬로그램(?!\s*/)',
         '%':r'%|퍼센트','일':r'일','회':r'회|번','m²':r'm[2²]|㎡|제곱미터',
         'm/s':r'm\s*/\s*s|미터\s*/\s*초','µg/m³':r'(?:µ|μ|u)g\s*/\s*m[³3]|마이크로그램\s*/\s*세제곱미터'}
ALIASES = {
    'months':r'비교\s*(?:운영\s*)?기간|평가\s*기간|운영\s*기간',
    'screen_install':r'(?:이동식\s*)?밀폐막\s*(?:의\s*)?설치비',
    'screen_operate':r'(?:이동식\s*)?밀폐막\s*(?:의\s*)?(?:기간\s*)?운영비',
    'mist_install':r'(?:작업\s*구역\s*)?(?:물\s*)?분무\s*(?:의\s*)?설치비',
    'mist_operate':r'(?:작업\s*구역\s*)?(?:물\s*)?분무\s*(?:의\s*)?(?:기간\s*)?운영비',
    'days':r'평가\s*작업일(?:수)?|전체\s*작업일(?:수)?',
    'wind_days':r'풍속\s*(?:기록\s*)?유효일(?:수)?',
    'moist_days':r'(?:골재\s*)?수분\s*(?:기록\s*)?유효일(?:수)?',
    'matched_days':r'(?:풍속과\s*수분\s*)?(?:동시|둘\s*다)\s*유효일(?:수)?',
    'upwind':r'상풍\s*(?:센서\s*농도|농도|PM\s*(?:10|2\.5))',
    'downwind':r'하풍\s*(?:센서\s*농도|농도|PM\s*(?:10|2\.5))',
}
FLAGS = {
    'disjoint':(DISJOINT,r'상하차와\s*표면\s*풍식은\s*중복\s*없는\s*같은\s*기간의\s*배출원'),
    'sequential':(SEQUENTIAL,r'같은\s*배출원에서\s*밀폐막[·,]\s*분무[·,]\s*높이\s*순서로\s*남은\s*배출\s*기준'),
    'wind_scope':(DRY_WIND,r'AP[\s-]*42\s*건조\s*표면\s*풍식\s*추정\s*적용'),
    'paired':(PAIRED,r'같은\s*입경[·,]\s*시각[·,]\s*평균시간의\s*상풍[·,]\s*하풍\s*관측'),
}


def _items(text,pending,monitor):
    items = {}

    def add(key,value,quote,label):
        if key in items and items[key]['value']!=value:
            raise ValueError(label+'을 한 값으로 알려주세요.')
        items[key] = dict(key=key,value=value,quote=quote,label=label)

    for key,(label,unit) in SPECS.items():
        pattern = ALIASES.get(key,re.escape(label).replace(r'\ ',r'\s*'))
        actual = SETTLED if unit=='원' else MEASURED
        marker = rf'(?:(?P<prefix>{actual}){ATTACH})?' if key in PROVENANCE else ''
        suffix = rf'(?:\s*\((?P<suffix>{actual})\))?' if key in PROVENANCE else ''
        expression = rf"{marker}(?P<n>{MONEY_NUM if unit=='원' else SCALAR})\s*(?:{UNITS[unit]}){suffix}"
        matches = list(re.finditer(rf'(?:{pattern}){ATTACH}{expression}',text,re.I))
        if not matches and pending==(key,) and (match:=re.fullmatch(expression+r'\s*(?:입니다|이요|요)?[.!?]?',text,re.I)):
            matches.append(match)
        for match in matches:
            tail = text[match.end():]
            if re.match(NEG,tail):
                continue
            if re.match(TAIL,tail):
                raise ValueError(label+'을 한 값으로 알려주세요.')
            value = number_value(match['n'])
            add(key,int(value) if key in INTEGER and value.is_integer() else value,match[0],label)
            if key in PROVENANCE:
                scenario = re.match(r'\s*(?:(?:으)?로\s*)?(?:가정|예상|예시|시나리오)',tail)
                recorded = bool((match['prefix'] or match['suffix']) and not scenario)
                add('record_'+key,recorded,match[0]+(scenario[0] if scenario else ''),label+(' 현장 근거 표시' if recorded else ' 근거 확인 전'))
    for key,(label,pattern) in FLAGS.items():
        if match:=re.search(pattern,text,re.I):
            tail = re.match(rf'{NEG}|\s*(?:(?:하지|라고\s*보지|이)\s*(?:않|말)|취소|제외)',text[match.end():])
            add(key,not bool(tail),match[0]+(tail[0] if tail else ''),label)
    if pending and pending[0] in FLAGS and pending[0] not in items:
        if match:=re.fullmatch(r'(?:네[,\s]*)?(?:모두\s*)?(?:맞아요|맞습니다|같아요|같습니다|예|네)[.!]?',text):
            add(pending[0],True,match[0],FLAGS[pending[0]][0])
    if match:=re.search(r'(?:현장\s*)?(?:직접\s*측정(?:한)?\s*값|실측(?:값)?|결산값|직접\s*측정[·ㆍ]\s*결산값)\s*만',text):
        add('records_only',True,match[0],RECORDS_ONLY)
    if match:=re.search(r'(?:가정과\s*)?모형\s*추정(?:도|을)?\s*(?:허용|포함)|가정값(?:도|을)?\s*(?:허용|포함)',text):
        if not re.match(r'\s*(?:하지\s*않|하지\s*말)',text[match.end():]):
            add('records_only',False,match[0],SCENARIO)
    if monitor or {'upwind','downwind','paired'} & items.keys():
        for match in re.finditer(r'PM\s*(?:2\.5|10)(?!\d|\.\d)',text,re.I):
            if not re.match(NEG,text[match.end():]):
                add('pollutant',re.sub(r'\s+','',match[0]).upper(),match[0],'공통 입경')
    return items


def try_respond(previous,text,regions,*,config=None):
    old = previous or {}
    active = old.get('route')==KIND and not re.search(RESET,text)
    opening = bool(re.search(SITE,text) and re.search(STOCK,text))
    if not (active or opening):
        return None
    if not opening and re.search(r'보일러|학교\s*운동장|항만|선박|내일.{0,15}농도|세륜장',text):
        return None
    from .conversation import new_state

    saved = deepcopy(old or new_state())
    fields = saved['fields'].copy() if active else {}
    pending = tuple((old.get('pending_recheck') or {}).get('keys',())) if active else ()
    question = ((saved['question']+'\n추가 조건: ' if active else '')+text)[-4000:]
    archive_result(saved)
    state = new_state()
    state.update(route=KIND,fields=fields,revision=saved['revision']+1,history=saved['history'],question=question,
                 messages=[*saved['messages'][-38:],dict(role='user',content=text)])

    def reply(summary,keys=(),prompt=''):
        if prompt:
            options = [FLAGS[keys[0]][0]] if keys and keys[0] in FLAGS else list(POLLUTANTS) if keys==('pollutant',) else []
            if keys==('disjoint',):
                options.append(SEQUENTIAL)
            state['clarification'] = dict(prompt=prompt,choices=options,reason='현장의 같은 공정·기간과 자료의 근거를 확인합니다.')
        if keys:
            state['pending_recheck'] = dict(keys=list(keys),prompt=prompt,origin=KIND)
        state['messages'].append(dict(role='assistant',content='\n\n'.join(filter(None,(summary,prompt)))))
        return state

    def hold(prompt):
        if active and old.get('result'):
            state.update(result=old['result'],result_revision=result_revision(old))
        return reply('',pending,prompt)

    try:
        code,issue = resolve(text,regions)
        region = next((r['name'] for r in regions if r['code']==code),None)
        region = region if opening or '지역은' in text or code and is_region_reply(text,code,regions) else None
        if issue and '지역은' in text:
            return hold(str(issue))
        reset_site = bool(region and fields.get('region') not in (None,region)
                          or re.search(r'(?:다른|새)\s*(?:야적장|적치장)(?:으로|로)\s*(?:바꿔|옮겨|검토)',text))
        mode = fields.get('mode','cost')
        items = _items(text,() if reset_site else pending,mode=='monitor')
        if region:
            items['region'] = dict(key='region',value=region,quote=text,label='대상 지역')
        if set(KEYS['monitor']) & items.keys() or 'paired' in items or re.search(MIXED,text) and re.search(r'먼지|농도|상풍|하풍',text):
            mode = 'monitor'
        elif set(KEYS['coverage']) & items.keys() or re.search(MISSING,text) and re.search(r'풍속|수분|동시\s*유효',text):
            mode = 'coverage'
        elif 'wind_scope' in items or set(KEYS['wind']) & items.keys():
            mode = 'wind'
        elif 'sequential' in items or set(KEYS['sequence']) & items.keys() or re.search(r'잔여량|남은\s*배출\s*기준',text):
            mode = 'sequence'
        elif 'disjoint' in items or set(KEYS['combined']) & items.keys() or re.search(COMBINE,text):
            mode = 'combined'
        elif set(KEYS['cost']) & items.keys() or re.search(COST,text):
            mode = 'cost'
        if mode!=fields.get('mode'):
            items['mode'] = dict(key='mode',value=mode,quote=text,label='비교 목적')
        if not items:
            return None
        edits = {key:item['value'] for key,item in items.items()}
        proposed = {'records_only':fields['records_only']} if reset_site and 'records_only' in fields else {} if reset_site else fields.copy()
        observed = set(proposed.get('observed',()))
        if 'pollutant' in edits and proposed.get('pollutant') not in (None,edits['pollutant']):
            for key in ('upwind','downwind','paired'):
                proposed.pop(key,None)
                observed.discard(key)
        if edits.get('paired') is not True and {'upwind','downwind'} & edits.keys():
            proposed.pop('paired',None)
        for key in edits.keys() & PROVENANCE:
            observed.discard(key)
            if edits.pop('record_'+key,False):
                observed.add(key)
        proposed.update(edits,observed=sorted(observed),mode=mode)
        accepted = select(text,list(items.values()),'순환골재 야적의 설치·기간 운영비, 상하차와 표면 풍식, '
                          '동시 유효일과 합산 농도를 구분하세요. 근거 확인 전 숫자는 결산 또는 실측으로 표시하지 않습니다.',config) if config is not None else []
        result = build(proposed,question)
    except ProviderError as error:
        state['extraction'] = dict(message=text,interpreter='llm_rejected',failure_code=error.code,ai_updates={},applied_fields={})
        return hold('AI가 이번 변경 조건을 확인하지 못했습니다. 바꿀 항목과 단위 및 실측 여부를 알려주세요.')
    except (ValueError,OverflowError) as error:
        return hold(str(error))
    state.update(fields=proposed,result=result)
    if accepted:
        applied = {item['key']:item['value'] for item in accepted}
        state['extraction'] = dict(message=text,interpreter='compatible_llm',ai_updates=applied,applied_fields=applied,
                                   proposals=[dict(key=item['key'],value=item['value'],quote=item['quote'],
                                                   status='accepted',reason='원문 자료 범위 및 단위 대조') for item in accepted])
    return reply(result['summary'],*missing(proposed))
