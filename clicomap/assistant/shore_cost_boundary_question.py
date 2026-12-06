"""Ground energy and money in a single vessel-service comparison."""

from copy import deepcopy
import re

from clicomap.reporting.shore_cost_boundary import GWANGYANG_TENDERS, KIND, LABELS, TIME_TOTALS, build, missing

from .conversation_state import archive_result, result_revision
from .extraction_grounding import MONEY_NUM, NEG, NUM, VALUE_ATTACHMENT as ATTACH, number_value
from .provider import ProviderError
from .source_selection import select


LAND = r'육상\s*(?:전력|전원)|\bAMP\b'
BOUNDARY = r'손익\s*분기|임계\s*(?:값|단가|요금)|어느\s*(?:시점|수준|가격).{0,15}부터|언제부터.{0,20}비싸|얼마(?:를|부터|까지|면|가\s*넘)|비용.{0,10}같아지'
COST_SIGNAL = r'단가|요금|연료비|운영비|운전비|발전비|비싸|저렴'
PORT = re.compile(r'(?<![가-힣])([가-힣]{2,9}항)(?=$|\s|에서|의|은|이|에|과|도|[.,])')
PRICE_YEAR = re.compile(r'(?:모든\s*가격|가격\s*(?:기준(?:\s*연도)?|연도)|두\s*(?:비용|단가)의\s*기준)\s*(?:은|는|:)?\s*((?:19|20|21)\d{2})\s*년')
SAME = '같은 선박·기간·공급 전력입니다.'
SAME_SERVICE = re.compile(r'(?:같은|동일한)\s*선박\s*(?:·|,|과|에서|의|및|과\s*같은|의\s*같은|\s)\s*(?:같은\s*)?기간(?:에|에서)?\s*(?:·|,|과|에서|및|\s)\s*(?:같은\s*)?(?:공급\s*전력|전력\s*(?:서비스|공급|량)?|전기\s*서비스)')
REUSE = re.compile(r'(?:앞서|이전|아까|직전|방금|기존)\s*(?:에\s*)?(?:계산|분석|조건)|(?:이|같은)\s*조건(?:으로|에서)')
RESET = re.compile(r'새\s*질문|처음부터|새\s*시나리오|다른\s*(?:선박|항만|부두)')
FEE_WORD = r'기본료|수요\s*요금|접속료|세금|추가\s*운영비|전체\s*운영비|기타\s*운영비'
FEES = re.compile(rf'(?:{FEE_WORD}).{{0,35}}(?:포함|함께|합산|까지|전부|반영)(?!\s*(?:하지|하지는|말고|없이))')
DROP_FEES = re.compile(rf'(?:{FEE_WORD}).{{0,32}}(?:빼고|제외|포함하지|합산하지|반영하지)')
ENERGY_ONLY = '연료비와 전력량 요금만 비교'
TENDER_COST = re.compile(r'운영\s*(?:[·ㆍ및과]\s*)?관리\s*(?:용역|비)|운영\s*비|기초\s*금액|용역\s*사업비')
TENDER_EVIDENCE = re.compile(r'공고|나라장터|공개\s*(?:자료|참고|근거)|기초\s*금액|운영.{0,8}관리\s*용역')
TENDER_YEAR = re.compile(r'(?<!\d)(20\d{2})\s*년')
TENDER_YEAR_EDIT = re.compile(r'(?:공고\s*)?(?:연도(?:를|만|는)?\s*)?20\d{2}\s*년'
                              r'\s*(?:에는|은|요|으로(?:\s*바꿔\s*(?:줘|주세요)?)?|기준)?[.?!]?')
TENDER_PORT_EDIT = re.compile(r'(?:그럼\s*)?[가-힣]{2,9}항\s*(?:(?:은|에서는)요?|으로\s*(?:바꿔\s*줘)?)?[.?!]?')
VALUE = {
    'energy': (r'(?:청구\s*전력량|대체\s*전력량|육상전력\s*사용량|사용\s*전력량|전력량)', NUM, r'kWh(?![A-Za-z/])'),
    'fuel_cost': (r'대체\s*연료비|선내\s*(?:발전\s*)?연료비', MONEY_NUM, r'원(?!\s*/)'),
    'fuel_litres': (r'대체\s*연료량|선내\s*(?:발전\s*)?연료(?:량|\s*사용량)|연료\s*사용량', NUM, r'(?:L|ℓ|리터)(?![A-Za-z/])'),
    'fuel_rate': (r'(?:연료|경유)\s*(?:단가|가격|값)', MONEY_NUM, r'원\s*/\s*(?:L|ℓ|리터)(?![A-Za-z])'),
    'tariff': (r'(?:육상전력|전력|전기)\s*(?:변동\s*)?(?:단가|요금)', MONEY_NUM, r'원\s*/\s*kWh(?![A-Za-z])'),
    'ship_other': (r'선내\s*(?:추가|기타)\s*운영비', MONEY_NUM, r'원(?!\s*/)'),
    'shore_other': (r'육상(?:전력)?\s*(?:추가|기타)\s*(?:운영비|요금\s*합계)', MONEY_NUM, r'원(?!\s*/)'),
}
TAIL = r'\s*(?:(?:에서|부터|[~∼–]|또는)\s*\d|이상|이하|초과|미만|씩|오르|늘어|낮아|줄어)'
PER_PERIOD = r'\s*/\s*(?:년|월|일|h|시간|회)|\s*씩'
MISMATCH = r'\s*(?:(?:기준|조건)(?:은|이|가)?\s*)?(?:아니|아닙니다|가정하지|같지\s*않|다른)'
UNCLEAR = r'\s*(?:(?:기준|조건)(?:은|이|가)?\s*)?(?:말고|일까요|인가요|인지|[?？])'
TARIFF_REPLY = re.compile(rf'(?:(?:그럼|그러면)\s*)?(?:단가{ATTACH})?'
                          rf'(?P<amount>{MONEY_NUM})\s*원\s*/\s*kWh\s*'
                          r'(?:이면|면|으로|입니다|이에요|예요|이요|요)?[.?!]?',re.I)
TIME_BASIS = r'연간|월간|일간|하루|접안\s*1회'


def _inputs(text, pending):
    candidates = {}

    def add(key,value,quote,label=None):
        if key in candidates and candidates[key]['value']!=value:
            raise ValueError(f'{label or LABELS[key][0]}에 적용할 값 하나를 알려주세요.')
        candidates[key] = dict(key=key,value=value,quote=quote,label=label or LABELS[key][0])

    if port := PORT.search(text):
        add('port',port[1],port[0],'검토 항만')
    if len(set(re.findall(r'(?:19|20|21)\d{2}(?=\s*년)',text)))>1:
        raise ValueError('서로 다른 연도의 비용이 있습니다. 두 대안의 비용을 비교할 같은 가격 기준연도를 알려주세요.')
    if year := PRICE_YEAR.search(text) or (re.fullmatch(r'((?:19|20|21)\d{2})\s*년(?:입니다|이요|요)?[.!]?',text) if pending=='year' else None):
        add('year',int(year[1]),year[0])
    if match := TARIFF_REPLY.fullmatch(text):
        add('tariff',number_value(match['amount']),match[0])
    for key, (label,number,unit) in VALUE.items():
        time_prefix = rf'(?:(?P<period>{TIME_BASIS})\s*)?' if key in TIME_TOTALS else ''
        pattern = rf'{time_prefix}(?:{label}){ATTACH}(?P<amount>{number})\s*{unit}'
        matches = list(re.finditer(pattern,text,re.I))
        if pending==key or pending=='fuel_cost' and key in ('fuel_litres','fuel_rate'):
            bare = re.fullmatch(rf'(?P<amount>{number})\s*{unit}\s*(?:입니다|이에요|예요|이요|요)?[.!]?',text,re.I)
            if bare:
                matches.append(bare)
        for match in matches:
            tail = text[match.end():]
            if re.match(NEG,tail):
                continue
            if re.match(TAIL,tail) or key in ('fuel_cost','ship_other','shore_other','fuel_litres','energy') and re.match(PER_PERIOD,tail):
                raise ValueError(f'{LABELS[key][0]}을 같은 기간의 값 하나로 알려주세요.')
            add(key,number_value(match['amount']),match[0])
            if basis := match.groupdict().get('period'):
                basis = '일간' if basis=='하루' else re.sub(r'\s+',' ',basis)
                add(key+'_period',basis,match[0],LABELS[key][0]+'의 집계 기간')
    if text==SAME or (pending=='same_service' and re.fullmatch(r'(?:네|예|맞아요|동일해요)[.!]?',text)):
        add('same_service',True,text,'같은 선박·기간·공급 전력')
    elif same:=SAME_SERVICE.search(text):
        continuation = text[same.end():]
        if bad:=re.match(MISMATCH,continuation):
            add('same_service',False,same[0]+bad[0],'비교 범위가 다름')
        elif not re.match(UNCLEAR,continuation):
            add('same_service',True,same[0],'같은 선박·기간·공급 전력')
    elif mismatch:=re.search(r'기간(?:은|이)?\s*(?:다르|달라)|같지\s*않',text):
        add('same_service',False,mismatch[0],'비교 범위가 다름')
    if text==ENERGY_ONLY or DROP_FEES.search(text) or re.search(r'(?:에너지비|연료비와\s*전력량\s*요금)\s*만\s*(?:비교|계산)',text):
        if {'ship_other','shore_other'}.intersection(candidates) or FEES.search(text) or re.search(r'(?:기본료|수요\s*요금|접속료|세금)만\s*(?:빼|제외)',text):
            raise ValueError('사용할 범위의 선내·육상 추가 운영비 합계를 각각 확인해 주세요.')
        add('fee_scope','energy_only',text,'에너지비만 비교')
    elif (fee:=FEES.search(text)) or {'ship_other','shore_other'}.intersection(candidates):
        add('fee_scope','with_fees',fee[0] if fee else text,'입력한 추가 운영비 포함')
    return list(candidates.values())


def _prior_fields(state,port):
    """Carry only matched values from a replayable same-service study."""
    old = state.get('result') or {}
    doc = old.get('document',{})
    request = doc.get('request',{})
    if (old.get('kind')!='shore' or request.get('profile_use')!='other_site_proxy'
            or request.get('fuel_method')!='part_load_curve'):
        return {}
    prior_port = PORT.search(old['adapter_request']['question'])
    if port and (not prior_port or prior_port[1]!=port):
        return {}
    value = doc['results'].get('fuel_cost_krw')
    year = doc.get('fuel_price_year')
    if value is None or year is None:
        return {}
    from .conversation_models import validate_result

    validate_result(old)
    native = dict(energy=doc['electricity_kwh'],fuel_cost=value,year=year)
    snapshot = doc['source_snapshot']
    source = snapshot['sources'][snapshot['engine']['source_id']]
    link = {'title': source.get('title','이전 계산의 H17/28 제조사 곡선'), 'url': source['url']}
    return dict(**native,same_service=True,prior={'revision':result_revision(state),'keys':list(native),'engine_source':link},
                **({'port':prior_port[1]} if prior_port else {}))


def _merge(fields,updates):
    kept = fields.copy()
    if 'port' in updates and fields.get('port') not in (None,updates['port']):
        kept = {key:fields[key] for key in ('fee_scope',) if key in fields}
    if 'year' in updates and kept.get('year') not in (None,updates['year']):
        for key in ('fuel_cost','fuel_rate','tariff','ship_other','shore_other'):
            kept.pop(key,None)
    changed_energy_period = 'energy_period' in updates and kept.get('energy_period') not in (None,updates['energy_period'])
    if changed_energy_period or ('energy' in updates and kept.get('energy') not in (None,updates['energy'])):
        for key in ('fuel_cost','fuel_litres','same_service','ship_other','shore_other'):
            kept.pop(key,None)
    if any(key in updates and kept.get(key) not in (None,updates[key])
           for key in ('fuel_cost_period','fuel_litres_period')):
        kept.pop('same_service',None)
    if 'fuel_cost' in updates and {'fuel_rate','fuel_litres'}.intersection(updates):
        raise ValueError('대체 연료비 합계 또는 대체 연료량과 연료 단가 중 하나로 확인해 주세요.')
    if 'fuel_cost' in updates:
        for key in ('fuel_rate','fuel_litres'):
            kept.pop(key,None)
    elif {'fuel_rate','fuel_litres'}.intersection(updates):
        kept.pop('fuel_cost',None)
    if updates.get('fee_scope')=='energy_only':
        for key in ('ship_other','shore_other'):
            kept.pop(key,None)
    if prior:=kept.get('prior'):
        inherited = [key for key in prior['keys'] if key in kept and key not in updates]
        if inherited:
            kept['prior'] = {**prior,'keys':inherited}
        else:
            kept.pop('prior')
    for key in TIME_TOTALS:
        if key not in kept or key in updates:
            kept.pop(key+'_period',None)
    return {**kept,**updates}


def _tender_review(previous, text, *, config, today):
    from .conversation import new_state

    saved = deepcopy(previous or new_state())
    archive_result(saved)
    old = saved['fields'] if saved.get('route') == KIND and saved['fields'].get('review_tender') else {}
    state = new_state()
    state.update(route=KIND,revision=saved['revision']+1,history=saved['history'],question=text,
                 fields=dict(old or {'review_tender':True,'port':'광양항'}),
                 messages=[*saved['messages'][-38:],dict(role='user',content=text)])

    def reply(prompt, choices=()):
        if choices or not state['result']:
            state['clarification'] = dict(prompt=prompt,choices=list(choices),reason='항만별 용역의 공고 연도를 확인합니다.')
        state['messages'].append(dict(role='assistant',content=prompt))
        return state

    port = PORT.search(text)
    if port and port[1] not in ('광양항','여수광양항'):
        return reply('이 운영·관리 용역 공고의 적용 범위는 광양항입니다. 해당 항만의 용역 공고 또는 공표 비용을 알려주세요.')
    years = {int(match[1]) for match in TENDER_YEAR.finditer(text)}
    available = [year for year,row in sorted(GWANGYANG_TENDERS.items()) if row['published'] <= today]
    if len(years) > 1:
        return reply('먼저 확인할 공고 한 해를 골라 주세요.', [f'{year}년' for year in available])
    year = next(iter(years), old.get('tender_year'))
    if year not in available:
        prompt = '어느 해의 운영·관리 용역 공고를 확인할까요?' if year is None else f'{year}년에 해당하는 공고 사업비는 현재 근거에서 확인되지 않습니다.'
        return reply(prompt, [f'{supported}년' for supported in available])
    proposals = []
    if port:
        proposals.append(dict(key='port',label='검토 항만',value='광양항',quote=port[0]))
    if years:
        proposals.append(dict(key='tender_year',label='용역 공고 연도',value=year,quote=TENDER_YEAR.search(text)[0]))
    try:
        grounded = select(text,proposals,'질문에서 요청한 항만과 용역 공고 연도를 확인하세요.',config) if config and proposals else []
    except ProviderError as error:
        state['extraction'] = dict(message=text,interpreter='llm_rejected',failure_code=error.code,ai_updates={},applied_fields={})
        if old and previous.get('result'):
            state.update(result=previous['result'],result_revision=result_revision(previous))
        prompt = '공고 연도를 이번 입력에서 확인하지 못했습니다. 적용할 연도를 다시 알려주세요.'
        state['clarification'] = dict(prompt=prompt,choices=[f'{supported}년' for supported in available],reason='공고 연도 원문 확인')
        return reply(prompt,state['clarification']['choices'])
    state['fields']['tender_year'] = year
    state['result'] = build(state['fields'],text)
    if grounded:
        values = {row['key']:row['value'] for row in grounded}
        state['extraction'] = dict(message=text,interpreter='compatible_llm',ai_updates=values,applied_fields=values,
                                   proposals=[dict(key=row['key'],value=row['value'],quote=row['quote'],status='accepted',
                                                   reason='원문에서 항목을 확인') for row in grounded])
    return reply(state['result']['summary']+' 월평균은 예산 환산이며 실제 지급액과 선사 전기요금은 별도로 확인합니다.')


def try_respond(previous,text,*,config=None,today):
    previous = previous or {}
    active = previous.get('route')==KIND and not RESET.search(text)
    prior_shore = (previous.get('result') or {}).get('kind')=='shore' and REUSE.search(text) and not RESET.search(text)
    opening = re.search(BOUNDARY,text) and re.search(COST_SIGNAL,text) and (re.search(LAND,text,re.I) or prior_shore)
    prior_tender = active and previous['fields'].get('review_tender')
    tender_request = re.search(LAND,text,re.I) and TENDER_COST.search(text) and TENDER_EVIDENCE.search(text)
    tender_opening = '광양항' in text and tender_request
    tender_followup = prior_tender and (TENDER_PORT_EDIT.fullmatch(text) or TENDER_YEAR_EDIT.fullmatch(text) or tender_request)
    if not opening and (tender_opening or tender_followup):
        return _tender_review(previous,text,config=config,today=today)
    active = active and not prior_tender
    pending = next(iter((previous.get('pending_recheck') or {}).get('keys',())),None) if active else None
    follow = (pending=='same_service' and re.fullmatch(r'(?:네|예|맞아요|동일해요)[.!]?',text)
              or text==ENERGY_ONLY or SAME_SERVICE.search(text) or FEES.search(text) or DROP_FEES.search(text) or PRICE_YEAR.search(text) or TARIFF_REPLY.fullmatch(text)
              or any(re.search(label,text,re.I) for label,_,_ in VALUE.values())
              or pending in VALUE and re.match(NUM,text) or pending=='year' and re.fullmatch(r'\d{4}\s*년(?:입니다|이요|요)?[.!]?',text)
              or PORT.search(text) or re.search(r'기간(?:은|이)?\s*(?:다르|달라)|같지\s*않',text))
    if not (opening or active and follow):
        return None
    if not re.search(LAND,text,re.I) and re.search(r'보일러|노선버스|방지시설|미세먼지\s*농도|도로\s*먼지',text):
        return None
    from .conversation import new_state

    saved = deepcopy(previous or new_state())
    archive_result(saved)
    fields = deepcopy(saved['fields']) if active else {}
    state = new_state()
    question = ((saved['question']+'\n추가 조건: ' if active else '')+text)[-4000:]
    state.update(route=KIND,fields=fields,revision=saved['revision']+1,history=saved['history'],
                 question=question,messages=[*saved['messages'][-38:],dict(role='user',content=text)])

    def reply(summary,prompt=None,field=None):
        if prompt:
            choices = [SAME] if field=='same_service' else [ENERGY_ONLY] if field in ('ship_other','shore_other') else []
            state['clarification'] = dict(prompt=prompt,choices=choices,reason='같은 기간과 공급 전력의 비용으로 비교합니다.')
            if field:
                state['pending_recheck'] = dict(keys=[field],prompt=prompt,origin=KIND)
        state['messages'].append(dict(role='assistant',content='\n\n'.join(filter(None,(summary,prompt)))))
        return state

    def hold(prompt):
        if active and previous.get('result'):
            state.update(result=previous['result'],result_revision=result_revision(previous))
        return reply('기존 입력을 유지했습니다.' if active else '',prompt,pending)

    try:
        candidates = _inputs(text,pending)
        updates = {candidate['key']:candidate['value'] for candidate in candidates}
        if active and not updates and not opening:
            return hold('바꿀 비용이나 전력량을 단위와 함께 알려주세요.')
        if not active and prior_shore:
            fields = _prior_fields(previous,updates.get('port'))
        proposed = _merge(fields,updates)
        grounded = select(text,candidates,'선내에서 절감되는 연료비와 육상전력 요금을 구분하세요. 단가, 합계와 단위를 원문에서 확인하세요.',
                          config) if config and candidates and text not in (SAME,ENERGY_ONLY) else []
        result = build(proposed,question)
    except ProviderError as error:
        state['extraction'] = dict(message=text,interpreter='llm_rejected',failure_code=error.code,ai_updates={},applied_fields={})
        return hold('입력의 AI 확인에 실패했습니다. 적용할 값과 단위를 다시 알려주세요.')
    except (ValueError,OverflowError) as error:
        return hold(str(error))
    state.update(fields=proposed,result=result)
    if grounded:
        state['extraction'] = dict(message=text,interpreter='compatible_llm',ai_updates=updates,applied_fields=updates,
            proposals=[dict(key=row['key'],value=row['value'],quote=row['quote'],status='accepted',reason='원문에서 항목과 단위를 확인')
                       for row in grounded])
    field,prompt = missing(proposed)
    return reply(result['summary'],prompt,field)
