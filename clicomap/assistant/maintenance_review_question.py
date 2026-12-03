"""Keep cohort, coverage and budget assumptions aligned in maintenance discussions."""

from copy import deepcopy
import re

from clicomap.planning.maintenance_review import EQUAL_SHARE, INPUTS, KEEP_FIXED, KIND, MATCHED, missing
from clicomap.reporting.maintenance_review import build

from .conversation_state import archive_result, result_revision
from .extraction_grounding import MONEY_NUM, NEG, NUM, number_value, positive_species
from .provider import ProviderError
from .region_intake import city_label, is_region_reply, resolve
from .source_selection import select


CONTEXT = re.compile(r'방지시설.{0,20}공동\s*(?:관리|정비)|공동\s*(?:관리|정비)|도금\s*단지')
DROP = re.compile(r'중도\s*(?:이탈|탈퇴)|남은\s*(?:업체|사업장|공장)|(?:업체|사업장|곳).{0,14}(?:빠지|이탈|탈퇴)|(?:이탈|탈퇴).{0,12}(?:분담|비용|정지일|가동)')
SAMPLE = re.compile(r'(?:점검표|비점검일).{0,35}(?:편향|측정|표본|비교|대표)|선택\s*편향|표본\s*편향')
ACCESS = re.compile(r'(?:규모가\s*작|소규모|영세).{0,20}(?:지원에서|최소\s*지원|보장)|최소\s*보장|지원\s*하한')
RESET = re.compile(r'새\s*질문|처음부터|다른\s*(?:정책|단지|사업)')
OTHER = re.compile(r'버스|보일러|육상전력|전기로|폐차|차량\s*규제')
SEP = r'\s*(?:을|를|이|가|은|는|:|=)?\s*'
LOCAL = {'한':1,'두':2,'세':3,'네':4,'다섯':5,'여섯':6,'일곱':7,'여덟':8,'아홉':9,'열':10}
COUNT = rf'(?:{NUM}|{"|".join(LOCAL)})'
BUSINESSES = rf'(?P<value>{COUNT})\s*(?:곳|개소|개\s*(?:업체|사업장)|업체)'
EXIT_COUNT = re.compile(rf'{BUSINESSES}(?:이|가|은|는|만)?\s*(?:중도\s*)?(?:이탈|탈퇴|빠지)',re.I)
ELAPSED = re.compile(rf'(?:사업\s*)?(?:시작\s*)?({NUM})\s*개월\s*(?:후|뒤|째까지\s*완료|지나)',re.I)
YEAR_DURATION = re.compile(rf'(?:평가\s*기간|검토\s*기간|사업\s*기간){SEP}({NUM})\s*년(?!\s*\d+\s*월)')
CAP_FIRST = re.compile(rf'(?:정비비|지원(?:금)?|보조금)\s*(?:상한|한도){SEP}(?:업체|사업장)\s*당\s*({MONEY_NUM})\s*원')
MATCH_WORDS = re.compile(r'(?:같은|동일한)\s*업체.{0,18}(?:같은|동일한)?\s*기간.{0,32}(?:겹치지|중복\s*(?:이|은|는)?\s*없)')
MISMATCH = re.compile(r'(?:기간|대상|업체).{0,8}(?:다르|달라|같지\s*않)|중복(?:이|은|는)?\s*(?:있|됩|됐)|겹치는\s*(?:자료|날짜|기록).{0,5}있')
FIX_KEEP = re.compile(r'고정비(?:는|가|를)?\s*(?:그대로|유지|변동\s*없|같게)')
FIX_SHARE = re.compile(r'(?:균등\s*분담|균등하게\s*(?:나눠|분담)|똑같이\s*나눠)')
NO_KEEP = re.compile(r'고정비(?:는|가|를)?.{0,20}(?:유지하지\s*않|바뀌|달라)')
NO_SHARE = re.compile(r'균등.{0,14}(?:아니|하지\s*않)|시설\s*규모별\s*분담')
DAY_UNITS = r'(?:곳\s*[·ㆍ⋅]?\s*일|업체\s*[·ㆍ⋅]?\s*일|업체일)'
DAY = r'일(?:\s*/\s*(?:곳|업체)\s*[·ㆍ⋅]?\s*월)?'
UNITS = {
    '곳':r'(?:곳|개소|개\s*업체|업체)', '개월':'개월', '원':'원',
    '원/곳':r'원(?:\s*/\s*(?:곳|업체))?', '원/월':r'원(?:\s*/\s*월)?',
    '원/곳·월':r'원(?:\s*/\s*(?:곳|업체)\s*[·ㆍ⋅]?\s*월)?',
    '일/곳·월':DAY, '곳·일':DAY_UNITS, 'kg/곳·일':rf'kg\s*/\s*{DAY_UNITS}',
}
CHECKED = r'(?:점검표\s*있는\s*날|점검표(?:가)?\s*있는|점검일)(?:의)?'
UNCHECKED = r'(?:점검표\s*없는\s*날|점검표(?:가)?\s*없는|비점검일)(?:의)?'
RULES = {
    'business_count':r'(?:처음\s*)?참여\s*(?:업체|사업장|공장)\s*(?:수)?|(?:소규모\s*)?공장',
    'exits':r'중도\s*(?:이탈|탈퇴)\s*(?:업체|사업장|공장)?\s*(?:수)?',
    'months':r'평가\s*기간|검토\s*기간|사업\s*기간',
    'completed':r'이탈\s*전\s*완료\s*개월\s*수|이탈\s*전\s*가동\s*기간',
    'fixed_after':r'(?:이탈|탈퇴)\s*후\s*월\s*(?:공동\s*(?:정비)?\s*)?고정비',
    'fixed':r'월\s*(?:공동\s*(?:정비)?\s*)?고정비|공동\s*정비팀\s*월\s*고정비',
    'variable':r'(?:공통\s*)?(?:업체|사업장)\s*당\s*월\s*변동비',
    'down_before':r'(?:기준|기존|이탈\s*전)\s*(?:업체\s*당\s*)?월평균\s*(?:설비\s*)?정지일(?:수)?',
    'down_after':r'(?:이탈\s*후|남은\s*업체)\s*(?:업체\s*당\s*)?월평균\s*(?:설비\s*)?정지일(?:수)?',
    'checked':rf'{CHECKED}\s*(?:가동\s*)?(?:업체\s*[·ㆍ]?\s*일(?:\s*수)?|가동\s*일수)?',
    'unchecked':rf'{UNCHECKED}\s*(?:가동\s*)?(?:업체\s*[·ㆍ]?\s*일(?:\s*수)?|가동\s*일수)?',
    'checked_mean':rf'{CHECKED}\s*평균\s*배출량',
    'unchecked_mean':rf'{UNCHECKED}\s*평균\s*배출량',
    'unchecked_low':rf'{UNCHECKED}\s*평균\s*하한',
    'unchecked_high':rf'{UNCHECKED}\s*평균\s*상한',
    'eligible':r'적격\s*소규모\s*(?:업체|사업장)(?:\s*수)?|지원\s*자격을\s*충족한\s*소규모\s*업체',
    'budget':r'(?:지원\s*가능\s*)?(?:공공\s*|정비\s*지원\s*|총\s*)예산',
    'floor':r'(?:소규모\s*)?업체\s*당\s*(?:최소\s*보장액|최소\s*지원금|지원\s*하한)',
    'limit_krw':r'(?:업체|사업장)\s*당\s*(?:지원|정비비|보조금)\s*(?:한도|상한)',
}
CHOICES = {KEEP_FIXED:('keep_fixed',True),EQUAL_SHARE:('equal_share',True),MATCHED:('matched',True)}


def _fields(text,known,pending,location,location_quote):
    found = {}

    def add(key,value,quote,label=None):
        if key in found and found[key]['value']!=value:
            raise ValueError((label or INPUTS[key][0])+'의 적용값을 하나만 알려주세요.')
        found[key] = dict(key=key,value=value,quote=quote,label=label or INPUTS[key][0])

    if location:
        add('place',location,location_quote,'대상 지역')
    spans = []
    for key,lead in RULES.items():
        _,unit,_,_ = INPUTS[key]
        numeric = MONEY_NUM if unit.startswith('원') else COUNT if unit=='곳' else NUM
        value_rule = rf'(?P<value>{numeric})\s*{UNITS[unit]}(?!\s*/|[A-Za-z])'
        matches = list(re.finditer(rf'(?:{lead}){SEP}{value_rule}',text,re.I))
        if not matches and pending==[key] and (item:=re.fullmatch(rf'{value_rule}(?:이에요|입니다|요|이요)?[.!]?',text,re.I)):
            matches = [item]
        for match in matches:
            if any(lo<=match.start() and match.end()<=hi for lo,hi in spans) or re.match(NEG,text[match.end():]):
                continue
            if re.match(r'\s*(?:~|∼|–|부터|이하|이상|미만|초과)',text[match.end():]):
                raise ValueError(INPUTS[key][0]+'의 적용값을 하나만 알려주세요.')
            raw = match['value'].strip()
            value = LOCAL[raw] if raw in LOCAL else number_value(raw)
            add(key,int(value) if value==int(value) else value,match[0])
            spans.append(match.span())
    if (exits:=EXIT_COUNT.search(text)) and not re.match(NEG,text[exits.end():]):
        value = exits['value']
        add('exits',LOCAL[value] if value in LOCAL else number_value(value),exits[0])
    if (elapsed:=ELAPSED.search(text)) and not re.match(NEG,text[elapsed.end():]):
        add('completed',number_value(elapsed[1]),elapsed[0])
    if (duration:=YEAR_DURATION.search(text)) and not re.match(NEG,text[duration.end():]):
        add('months',12*number_value(duration[1]),duration[0])
    if (cap:=CAP_FIRST.search(text)) and not re.match(NEG,text[cap.end():]):
        add('limit_krw',number_value(cap[1]),cap[0])
    for key,negative,affirmative,label in (
            ('keep_fixed',NO_KEEP,FIX_KEEP,'이탈 전후 고정비 동일'),
            ('equal_share',NO_SHARE,FIX_SHARE,'활성 참여 업체끼리 고정비 균등 분담'),
            ('matched',MISMATCH,MATCH_WORDS,'가동일 자료의 대상·기간·중복 기준')):
        if (m:=negative.search(text)) and (key!='matched' or known.get('mode')=='sampling' or SAMPLE.search(text)):
            add(key,False,m[0],label)
        elif (m:=affirmative.search(text)) and not re.match(NEG,text[m.end():]):
            add(key,True,m[0],label)
    if text in CHOICES:
        key,value = CHOICES[text]
        add(key,value,text,text)
    if known.get('mode')=='sampling' or SAMPLE.search(text):
        species = [s for s in positive_species(text) if s in ('NOx','PM2.5','PM10','TSP','CO','VOC')]
        if so2:=re.search(r'SO[₂2](?!\d)|이산화황',text,re.I):
            if not re.match(NEG,text[so2.end():]):
                species.append('SO2')
        if len(set(species))>1:
            raise ValueError('점검표 유무별로 같은 물질을 비교합니다. 먼저 볼 물질 하나를 알려주세요.')
        if species:
            add('species','총먼지' if species[0]=='TSP' else species[0],text,'배출물질')
    return found


def try_respond(previous,text,regions,*,config=None):
    from .conversation import new_state

    old = previous or {}
    active = old.get('route')==KIND and not RESET.search(text)
    carry = old.get('route')=='maintenance_support' and not RESET.search(text)
    dropout,sampling,access = DROP.search(text),SAMPLE.search(text),ACCESS.search(text)
    mode_match = dropout or sampling or access
    if not active and not (mode_match and (CONTEXT.search(text) or carry)):
        return None
    if not CONTEXT.search(text) and OTHER.search(text):
        return None
    prior = deepcopy(old.get('fields',{})) if active or carry else {}
    mode = 'dropout' if dropout else 'sampling' if sampling else 'access' if access else prior.get('mode')
    if mode is None:
        return None
    pending = list((old.get('pending_recheck') or {}).get('keys',())) if active else []
    code,issue = resolve(text,regions) if regions else (None,None)
    city = city_label(text,regions) if not code else None
    name = next((row['name'] for row in regions if row['code']==code),None) if code else city[0] if city else None
    place = (dict(name=name,code=code) if code else dict(name=name,whole=True)) if name else None
    alias = name.split()[-1] if name else ''
    quote = next((part for part in (name,alias,alias.removesuffix('시').removesuffix('군').removesuffix('구')) if part and part in text),text)
    location_only = code and is_region_reply(text,code,regions) or city and text.rstrip('.!?') in (city[1],city[1]+'입니다')
    if not (mode_match or location_only or issue or text in CHOICES or len(pending)==1 and re.match(COUNT,text)
            or any(pattern.search(text) for pattern in (ELAPSED,EXIT_COUNT,YEAR_DURATION,CAP_FIRST,MATCH_WORDS,MISMATCH,FIX_KEEP,FIX_SHARE,NO_KEEP,NO_SHARE))
            or any(re.search(lead,text,re.I) for lead in RULES.values())
            or re.fullmatch(r'(?:NOx|SO[₂2]|PM10|PM2\.5|VOC|CO|총먼지)(?:입니다|로|요)?[.!]?',text,re.I)):
        return None
    saved = deepcopy(old or new_state())
    archive_result(saved)
    state = new_state()
    question = ((saved['question']+'\n' if active or carry else '')+text)[-4000:]
    state.update(route=KIND,question=question,revision=saved['revision']+1,history=saved['history'],fields=prior,
                 messages=[*saved['messages'][-38:],dict(role='user',content=text)])

    def reply(summary,keys,prompt,choices):
        if prompt:
            state['clarification'] = dict(prompt=prompt,choices=list(choices),reason='같은 업체·기간·사용 범위의 값을 비교합니다.')
            if keys:
                state['pending_recheck'] = dict(keys=keys,prompt=prompt,origin=KIND)
        state['messages'].append(dict(role='assistant',content='\n\n'.join(filter(None,(summary,prompt)))))
        return state

    def hold(prompt,keys=None):
        if (active or carry) and old.get('result'):
            state.update(result=old['result'],result_revision=result_revision(old))
        if carry:
            state['route'] = old['route']
        elif 'mode' not in prior:
            state['fields'] = {'mode':mode}
        choices = (old.get('clarification') or {}).get('choices',()) if keys is None and active else ()
        return reply('기존 입력을 유지했습니다.' if active or carry else '',pending if keys is None else keys,prompt,choices)

    if issue and not city:
        return hold(str(issue),['place'])
    try:
        found = _fields(text,prior,pending,place,quote)
        if mode!=prior.get('mode'):
            found['mode'] = dict(key='mode',value=mode,quote=mode_match[0],label='이번에 비교할 목적')
        if not found and not mode_match:
            return hold('바꿀 항목 이름과 값, 단위를 알려주세요.')
        changes = {key:row['value'] for key,row in found.items()}
        prior_place = prior.get('place',{}).get('name') or prior.get('region_name')
        base = prior.copy() if not place or prior_place in (None,place['name']) else {}
        if changes.get('keep_fixed'):
            if 'fixed_after' in changes:
                return hold('이탈 후 고정비는 계약 금액을 새로 적용할지, 기존 계약을 유지할지 하나로 알려주세요.')
            base.pop('fixed_after',None)
        if 'fixed_after' in changes:
            base.pop('keep_fixed',None)
        if changes.get('species') and base.get('species') not in (None,changes['species']):
            for key in ('checked_mean','unchecked_mean','unchecked_low','unchecked_high','matched'):
                base.pop(key,None)
        if 'unchecked_mean' in changes:
            for key in ('unchecked_low','unchecked_high'):
                base.pop(key,None)
        if {'unchecked_low','unchecked_high'} & changes.keys() and 'unchecked_mean' not in changes:
            base.pop('unchecked_mean',None)
        proposed = {'mode':mode,**base,**changes}
        approved = (select(text,list(found.values()),'공동정비의 이탈 시점과 유지 비용, 점검표 포함 여부, 지원 상한과 최소 보장액을 원문에서 구분하세요.',
                           config) if config and found and text not in CHOICES else [])
        result = build(proposed,question)
    except ProviderError as error:
        state['extraction'] = dict(message=text,interpreter='llm_rejected',failure_code=error.code,ai_updates={},applied_fields={})
        return hold('AI가 이번 입력을 확인하지 못했습니다. 적용할 항목 이름과 단위를 알려주세요.')
    except ValueError as error:
        return hold(str(error))
    state.update(fields=proposed,result=result)
    if approved:
        state['extraction'] = dict(message=text,interpreter='compatible_llm',ai_updates=changes,applied_fields=changes,
            proposals=[dict(key=row['key'],value=row['value'],quote=row['quote'],status='accepted',reason='원문 항목·단위 확인')
                       for row in approved])
    return reply(result['summary'],*missing(proposed))
