"""Keep annual power utilization, unit tariffs and investment cash flows distinct."""

from copy import deepcopy
import re

from clicomap.reporting.shore_utilization import BASIS, COMMON, KIND, RATES, VIEW, build, missing

from .conversation_state import archive_result, result_revision
from .extraction_grounding import MONEY_NUM, NEG, NUM, number_value
from .provider import ProviderError
from .region_intake import is_region_reply, resolve
from .shore_cost_boundary_question import ATTACH, LAND, PORT, PRICE_YEAR, RESET, TAIL
from .source_selection import select


CHOICES = {
    'perspective': {'operator':'설비 운영자 기준으로 비교', 'ship':'선사 기준으로 비교'},
    'basis': {'operations':'연간 운영비만 비교', 'investment':'초기 투자비까지 포함해 비교'},
}
UTILIZATION = r'(?:사용|이용|가동|전환|접속)\s*(?:률|율)|(?:사용|이용)\s*비중'
BREAK_EVEN = r'손익|비용\s*회수|사업\s*성|수익\s*성|경제\s*성|본전|적자|흑자|채산'
SHIP = r'선사|선주'
OPERATOR = r'(?:설비|터미널|부두|항만)\s*(?:운영자|운영사)|운영자|운영사'
NON_ELECTRIC = r'횟수|항차|선박\s*수|접안\s*(?:시간|건수)|시간\s*이용률'
USE_ELECTRIC = r'전력량\s*(?:사용|이용|전환)\s*(?:률|율)'
YEAR_ONLY = re.compile(r'((?:19|20|21)\d{2})\s*년(?:입니다|이요|요)?[.!]?')
YEAR_TOKEN = re.compile(r'(?<!\d)(?:19|20|21)\d{2}\s*년')
NUMBERED = {
    'energy': (r'연간\s*(?:최대\s*(?:전환\s*)?전력량|전환\s*가능\s*전력량)', NUM, r'[kMG]Wh(?![A-Za-z/])'),
    'fixed': (r'연간\s*(?:추가\s*)?고정\s*(?:운영)?\s*비', MONEY_NUM, r'원(?:\s*/\s*년)?(?!\s*/)'),
    'capital': (r'(?:순\s*)?초기\s*(?:투자|설치)비', MONEY_NUM, r'원(?!\s*/)'),
    'years': (r'(?:투자\s*)?평가\s*기간', NUM, r'년'),
    'discount': (r'(?:연\s*)?할인율', NUM, r'%'),
    'usage': (UTILIZATION, NUM, r'%'),
}
RATE_WORDS = {
    'operator': {'income_rate':r'(?:전력\s*)?(?:판매\s*단가|판매가)', 'cost_rate':r'(?:변동비|조달(?:비)?)\s*단가'},
    'ship': {'income_rate':r'선내\s*발전\s*(?:회피|변동)?\s*(?:단가|비용)', 'cost_rate':r'육상\s*전력\s*(?:이용\s*)?(?:단가|요금)'},
}
RATE_UNIT = r'원\s*/\s*[kMG]Wh(?![A-Za-z])'
MULTIPLIER = {'kwh':1,'mwh':1_000,'gwh':1_000_000}


def _quantity(value,unit,key):
    amount = number_value(value)
    electric = re.search(r'[kMG]Wh',unit,re.I)
    if electric:
        multiplier = MULTIPLIER[electric[0].lower()]
        amount = amount*multiplier if key=='energy' else amount/multiplier
    if key=='years' and amount.is_integer():
        return int(amount)
    return amount


def _inputs(text, fields, pending, region, regions):
    result = {}

    def put(key,value,quote,label):
        if key in result and result[key]['value']!=value:
            raise ValueError(f'{label}에 적용할 값 하나를 알려주세요.')
        result[key] = dict(key=key,value=value,quote=quote,label=label)

    if region:
        name = next(row['name'] for row in regions if row['code']==region)
        put('region',dict(key=region,name=name),text,'검토 지역')
    elif port:=PORT.search(text):
        put('region',dict(key=port[1],name=port[1]),port[0],'검토 항만')
    perspective = fields.get('perspective')
    sources = [(key,match[0]) for key,word in (('operator',OPERATOR),('ship',SHIP))
               if (match:=re.search(word,text)) and not re.match(NEG,text[match.end():])]
    if len(sources)==1:
        perspective, quote = sources[0]
        put('perspective',perspective,quote,'비용 부담 주체')
    elif len(sources)>1:
        raise ValueError('설비 운영자와 선사의 단가와 투자비가 다릅니다. 이번에 평가할 주체 하나를 선택해 주세요.')
    if text==CHOICES['basis']['operations'] or re.search(r'운영비\s*만|투자비(?:는|를)?\s*(?:제외|빼고)',text):
        put('basis','operations',text,'연간 운영 수지')
    elif basis:=re.search(r'(?:투자|설치)비.{0,18}(?:포함|까지|회수)(?!\s*(?:하지|말고|없이))',text):
        put('basis','investment',basis[0],'초기 투자비 포함')
    if len({re.sub(r'\s','',item) for item in YEAR_TOKEN.findall(text)})>1:
        raise ValueError('비용과 단가를 같은 가격 기준 연도로 맞춰 주세요.')
    if year:=PRICE_YEAR.search(text) or (YEAR_ONLY.fullmatch(text) if pending=='year' else None):
        put('year',int(year[1]),year[0],COMMON['year'][0])
    for role, words in RATE_WORDS.items():
        if role==perspective:
            continue
        if any(re.search(rf'(?:{word}){ATTACH}{MONEY_NUM}\s*{RATE_UNIT}',text,re.I) for word in words.values()):
            raise ValueError('단가를 적용할 주체와 단가의 역할을 확인해 주세요. 설비 운영자는 판매·변동비, 선사는 선내 발전 회피·육상전력 단가를 입력합니다.')
    rates = {key:(word,MONEY_NUM,RATE_UNIT) for key,word in RATE_WORDS.get(perspective,{}).items()}
    labels = {**COMMON,**RATES.get(perspective,{})}
    for key,(word,number,unit) in {**NUMBERED,**rates}.items():
        matches = list(re.finditer(rf'(?:{word}){ATTACH}(?P<n>{number})\s*(?P<u>{unit})',text,re.I))
        if pending==key and (bare:=re.fullmatch(rf'(?P<n>{number})\s*(?P<u>{unit})\s*(?:입니다|이에요|예요|이요|요)?[.!]?',text,re.I)):
            matches.append(bare)
        for match in matches:
            tail = text[match.end():]
            if re.match(NEG,tail):
                continue
            if re.match(TAIL,tail):
                raise ValueError(f'{labels[key][0]}에 적용할 값 하나를 알려주세요.')
            known_denominator = 'energy' in fields or 'energy' in result
            if key=='usage' and (re.search(NON_ELECTRIC,text) or not known_denominator) and not re.search(USE_ELECTRIC,match[0]):
                raise ValueError('접안 횟수·시간과 전력량의 이용률은 다릅니다. 연간 최대 전환 전력량과 같은 범위에서 실제 이용할 전력량의 비율을 알려주세요.')
            put(key,_quantity(match['n'],match['u'],key),match[0],labels[key][0])
    if 'capital' in result and 'basis' not in result:
        put('basis','investment',result['capital']['quote'],'초기 투자비 포함')
    return list(result.values())


def _merge(fields, updates):
    keep = fields.copy()
    if 'region' in updates and fields.get('region') not in (None,updates['region']):
        keep = {key:fields[key] for key in ('perspective','basis') if key in fields}
    if 'perspective' in updates and keep.get('perspective') not in (None,updates['perspective']):
        for key in ('energy','usage','income_rate','cost_rate','fixed','capital'):
            keep.pop(key,None)
    if 'year' in updates and keep.get('year') not in (None,updates['year']):
        for key in ('income_rate','cost_rate','fixed','capital'):
            keep.pop(key,None)
    if updates.get('basis')=='operations':
        if 'capital' in updates:
            raise ValueError('연간 운영만 비교할지 초기 투자비도 포함할지 선택해 주세요.')
        for key in ('capital','years','discount'):
            keep.pop(key,None)
    return {**keep,**updates}


def try_respond(previous,text,regions,*,config=None):
    old = previous or {}
    active = old.get('route')==KIND and not RESET.search(text)
    opening = re.search(LAND,text,re.I) and re.search(UTILIZATION,text) and re.search(BREAK_EVEN,text)
    if not (opening or active):
        return None
    region, issue = resolve(text,regions)
    pending = next(iter((old.get('pending_recheck') or {}).get('keys',())),None) if active else None
    follow = active and (any(re.search(word,text,re.I) for word,_,_ in NUMBERED.values()) or
              any(re.search(word,text,re.I) for words in RATE_WORDS.values() for word in words.values()) or
              re.search(rf'{OPERATOR}|{SHIP}|운영비\s*만|(?:초기\s*)?투자비',text) or PRICE_YEAR.search(text) or
              YEAR_TOKEN.search(text) and re.search(r'가격|단가|운영비|비용',text) or
              re.search(rf'(?:{NON_ELECTRIC}).{{0,20}}{NUM}\s*%',text) or
              pending and re.match(NUM,text) or PORT.search(text) or region and is_region_reply(text,region,regions))
    if not (opening or active and follow):
        return None
    if not re.search(LAND,text,re.I) and re.search(r'보일러|노선버스|방지시설|미세먼지\s*농도|도로\s*먼지',text):
        return None
    from .conversation import new_state

    saved = deepcopy(old or new_state())
    archive_result(saved)
    fields = deepcopy(saved['fields']) if active else {}
    state = new_state()
    question = ((saved['question']+'\n추가 조건: ' if active else '')+text)[-4000:]
    state.update(route=KIND,fields=fields,revision=saved['revision']+1,history=saved['history'],
                 question=question,messages=[*saved['messages'][-38:],dict(role='user',content=text)])

    def reply(summary,field=None,prompt=None):
        if prompt:
            state['clarification'] = dict(prompt=prompt,choices=list(CHOICES.get(field,{}).values()),
                                          reason='비용 부담 주체와 연간 전환 가능 전력의 범위를 맞춥니다.')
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
        candidates = _inputs(text,fields,pending,region,regions)
        updates = {row['key']:row['value'] for row in candidates}
        if re.search(rf'(?:{NON_ELECTRIC}).{{0,20}}{NUM}\s*%',text) and 'usage' not in updates:
            return hold('접안 횟수·시간 비율을 전력량 이용률로 적용할 수 없습니다. 연간 전환 가능 전력량 중 실제 사용할 전력량의 비율을 알려주세요.')
        if not updates and not opening:
            return hold(missing(fields)[1] or '바꿀 값과 단위를 알려주세요.')
        proposed = _merge(fields,updates)
        explicit_choice = any(text in translations.values() for translations in CHOICES.values())
        confirmed = select(text,candidates,'육상전력의 부담 주체, 연간 최대 전환 전력량, 단가와 고정비, 실제 이용률을 원문에서 확인하세요.',
                           config) if candidates and config and not explicit_choice else []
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
