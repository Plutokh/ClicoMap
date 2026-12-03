"""Ground recovery rates, concurrent loads, and same-boundary meters in dialogue."""

from copy import deepcopy
import re

from clicomap.planning.industrial_waste_heat import BACKUP, COMPATIBLE, INPUTS, KIND, POLICIES, SAME_METER, SHARED, missing
from clicomap.reporting.industrial_waste_heat import build

from .conversation_state import archive_result, result_revision
from .extraction_grounding import NEG, number_value
from .provider import ProviderError
from .region_intake import city_label, resolve
from .source_selection import select


INDUSTRY = re.compile(r'제철|제강|철강|소결|열연|고로|전로|산업\s*보일러|공단')
HEAT = re.compile(r'폐열|배열\s*회수|버려지는\s*열')
OPEN = re.compile(r'폐열|배열\s*회수|증기\s*배관')
LEDGER = re.compile(r'열\s*사용\s*계약서|계약(?:서|량).{0,35}계량|계량[기량]?.{0,35}(?:실적|대조|정산)')
ALLOCATE = re.compile(r'(?:중복.{0,10}(?:계상|계산|집계|피하)|(?:어떻게|기준|비율).{0,10}배분|배분.{0,12}(?:방식|비교))')
OUTAGE = re.compile(r'(?:공급|폐열).{0,20}(?:정지|중단|멈|끊)|(?:중단|정지).{0,24}(?:백업|기존|효과)|백업.{0,16}(?:때문|얼마|대체)')
RECOVERY = re.compile(r'회수율.{0,42}(?:절감|차이|비교(?:해|하|[.!?]|$)|늘(?:면|리면))|(?:LNG|천연가스).{0,22}(?:절감|비교)')
NUM = r'-?(?:[\d영공일이삼사오육칠팔구십백천만억조]|(?<=\d)[.,](?=\d))+'
SEP = r'\s*(?:을|를|이|가|은|는|:|=)?\s*'
PCT = r'(?:%|퍼센트)'
HOURS = r'(?:시간|[hH])'
SITE_A = r'(?:사용처\s*[Aa１1]|수요처\s*[Aa１1]|[Aa１1]\s*(?:번\s*)?(?:사용처|수요처)|첫째\s*(?:사용처|수요처))'
SITE_B = r'(?:사용처\s*[Bb２2]|수요처\s*[Bb２2]|[Bb２2]\s*(?:번\s*)?(?:사용처|수요처)|둘째\s*(?:사용처|수요처))'
TWO = re.compile(r'(?:사용처|수요처)(?:는|가|는 총)?\s*(?:둘|두\s*곳|2\s*곳)|(?:두|2)\s*(?:곳|개)?\s*(?:사용처|수요처)')
ONE = re.compile(r'(?:사용처|수요처)(?:는|가)?\s*(?:한\s*곳|1\s*곳|하나)|(?:한|1)\s*(?:곳|개)?\s*(?:사용처|수요처)')
RECOVERY_PAIR = re.compile(rf'(?:폐열\s*)?회수율{SEP}({NUM})\s*{PCT}\s*(?:와|과|에서|→|대비|vs\.?)\s*({NUM})\s*{PCT}',re.I)
STOPPED = re.compile(rf'(?:공급(?:이|은)?\s*)?(?:연(?:간)?\s*)({NUM})\s*{HOURS}\s*(?:동안\s*)?(?:중단|멈|정지|끊)',re.I)
FLAGS = (
    ('shared',True,re.compile(r'같은\s*(?:증기|열)\s*배관.{0,18}(?:연결|공유|씁|사용)|공통\s*(?:증기|열)\s*배관.{0,15}(?:연결|공유|사용)'),'공통 공급원'),
    ('shared',False,re.compile(r'각각\s*다른\s*(?:증기|열|공급)\s*배관|공통\s*배관.{0,8}(?:없|아니)'),'별도 공급원'),
    ('backup',True,re.compile(r'(?:부족한|나머지)\s*(?:유효\s*)?열.{0,20}(?:기존|같은)\s*(?:LNG\s*)?보일러.{0,27}(?:전량|모두|전부)'),'기존 보일러 유지'),
    ('backup',False,re.compile(r'(?:기존|백업)\s*(?:LNG\s*)?보일러.{0,15}(?:용량\s*부족|전량.{0,8}못|공급을\s*못)'),'백업 열공급 부족'),
    ('compatible',True,re.compile(r'온도.{0,8}압력.{0,12}(?:공급\s*)?시간.{0,15}(?:충족|같이\s*맞|모두\s*맞)'),'공급 조건 충족'),
    ('compatible',False,re.compile(r'(?:온도|압력|시간).{0,10}(?:조건을?\s*)?(?:못\s*맞|안\s*맞|맞지\s*않)'),'공급 조건 불일치'),
    ('same_meter',True,re.compile(r'(?:같은|동일한)\s*(?:정산\s*)?기간.{0,10}(?:같은\s*)?인도\s*(?:열량|지점|경계)'),'같은 계량 기간과 인도 경계'),
    ('same_meter',False,re.compile(r'(?:정산\s*기간|인도\s*(?:지점|경계)|계량\s*경계).{0,12}(?:다르|달라|같지\s*않)'),'기간 또는 인도 경계 불일치'),
)
ALLOCATION = (
    ('a',re.compile(rf'{SITE_A}(?:에|가|부터|를)?\s*(?:먼저|우선)')),
    ('b',re.compile(rf'{SITE_B}(?:에|가|부터|를)?\s*(?:먼저|우선)')),
    ('proportional',re.compile(r'(?:동시\s*)?(?:유효\s*)?(?:열\s*)?수요량?(?:에|의)?\s*(?:비례|비율).{0,10}(?:배분|나눠|공급)')),
)
RULES = {
    'source':r'(?:회수\s*전\s*)?(?:가용\s*폐열|회수\s*대상\s*폐열)\s*(?:출력|용량)|회수\s*전\s*폐열',
    'base_rate':r'(?:기준|기존)\s*(?:폐열\s*)?회수율',
    'alt_rate':r'(?:비교|대안|변경\s*후)\s*(?:폐열\s*)?회수율',
    'loss':r'(?:공통\s*)?(?:증기\s*|열\s*)?배관\s*(?:열\s*)?손실률',
    'hours':r'(?:수요(?:가\s*있는|\s*발생)\s*(?:평가|운영)?\s*시간|동시\s*수요\s*(?:평가\s*)?시간)',
    'window_hours':r'전체\s*평가\s*기간(?:\s*시간)?',
    'stopped':r'(?:전체\s*)?(?:폐열\s*)?(?:공급\s*)?(?:중단|정지)\s*시간',
    'overlap':r'(?:수요(?:와|가)?\s*겹(?:친|치는|친\s*공급)\s*(?:공급\s*)?(?:중단\s*)?(?:시간|건)?|실제\s*겹침\s*시간)',
    'load_a':rf'{SITE_A}(?:의)?\s*(?:대표\s*)?(?:유효\s*)?(?:열\s*(?:부하|수요)|수요)',
    'load_b':rf'{SITE_B}(?:의)?\s*(?:대표\s*)?(?:유효\s*)?(?:열\s*(?:부하|수요)|수요)',
    'eta_common':r'(?:공통\s*)?(?:LNG|가스)\s*보일러\s*공통\s*(?:열)?효율|공통\s*(?:LNG\s*)?보일러\s*(?:열)?효율',
    'eta_a':rf'{SITE_A}(?:의)?\s*(?:LNG\s*)?보일러\s*(?:열)?효율',
    'eta_b':rf'{SITE_B}(?:의)?\s*(?:LNG\s*)?보일러\s*(?:열)?효율',
    'nox_common':r'(?:LNG\s*)?(?:보일러\s*)?공통\s*NOx\s*(?:배출\s*)?계수',
    'nox_a':rf'{SITE_A}(?:의)?\s*(?:LNG\s*)?NOx\s*(?:배출\s*)?계수',
    'nox_b':rf'{SITE_B}(?:의)?\s*(?:LNG\s*)?NOx\s*(?:배출\s*)?계수',
    'contract':r'계약서(?:상)?\s*(?:예상\s*)?(?:총\s*)?(?:인도\s*)?열량|계약서\s*예상\s*총\s*인도열',
    'meter_total':r'(?:사용처\s*)?(?:합산|합계|전체)\s*(?:계량\s*)?(?:인도열|사용량|열량)',
    'meter_a':rf'{SITE_A}(?:의)?\s*(?:계량\s*)?(?:인도열|계량값)',
    'meter_b':rf'{SITE_B}(?:의)?\s*(?:계량\s*)?(?:인도열|계량값)',
    'meter_header':r'(?:공통\s*배관|공용\s*헤더)(?:\s*사용처)?(?:\s*인도\s*경계)?(?:\s*(?:의|에서))?\s*계량\s*(?:열량|값)',
}
UNITS = {'%':PCT,'시간':HOURS,'MW':r'(?P<power>MW|kW)(?!h)','MWh':r'(?P<energy>MWh|kWh)',
         'kg/MWh':r'(?P<factor>kg\s*/\s*MWh|g\s*/\s*(?:kWh|MWh))'}
OVERLAP_VALUE = re.compile(rf'{RULES["overlap"]}{SEP}{NUM}\s*{HOURS}',re.I)
CHOICES = {SHARED:('shared',True),COMPATIBLE:('compatible',True),BACKUP:('backup',True),SAME_METER:('same_meter',True),
           **{label:('policy',value) for label,value in POLICIES.items()}}


def _place(text,regions):
    code,issue = resolve(text,regions)
    if code:
        label=next(row['name'] for row in regions if row['code']==code)
        return dict(code=code,name=label),None
    city=city_label(text,regions)
    return (dict(name=city[0],whole=True),None) if city else (None,issue)


def _fields(text,prior,pending,place):
    found={}

    def add(key,value,quote,label=None):
        if key in found and found[key]['value']!=value:
            raise ValueError((label or INPUTS[key][0])+'의 값을 한 가지로 확인해 주세요.')
        found[key]=dict(key=key,value=value,quote=quote,label=label or INPUTS[key][0])

    if place:
        alias=place['name'].split()[-1]
        add('place',place,alias if alias in text else text,'열원·수요처 소재 지역')
    pair=RECOVERY_PAIR.search(text)
    if pair and not re.match(NEG,text[pair.end():]):
        add('base_rate',number_value(pair[1]),pair[0])
        add('alt_rate',number_value(pair[2]),pair[0])
    elif (rate:=re.search(rf'(?:폐열\s*)?회수율{SEP}({NUM})\s*{PCT}',text)) and not re.match(NEG,text[rate.end():]):
        prefix=text[max(0,rate.start()-12):rate.start()]
        if not re.search(r'(?:기준|기존|비교|대안|변경\s*후)\s*$',prefix):
            if 'alt_rate' in prior:
                raise ValueError('기준 회수율과 비교 회수율 중 어느 값을 바꿀지 알려주세요.')
            add('base_rate',number_value(rate[1]),rate[0])
    overlap_spans = [match.span() for match in OVERLAP_VALUE.finditer(text)]
    for key,pattern in RULES.items():
        unit=INPUTS[key][1]
        value=rf'(?P<value>{NUM})\s*{UNITS[unit]}(?![A-Za-z\d]|\s*/)'
        matches=list(re.finditer(rf'(?:{pattern}){SEP}{value}',text,re.I))
        if not matches and pending==[key] and (bare:=re.fullmatch(rf'{value}(?:입니다|이에요|요)?[.!]?',text,re.I)):
            matches=[bare]
        for val in matches:
            if key=='stopped' and any(lo<=val.start()<hi for lo,hi in overlap_spans):
                continue
            if re.match(NEG,text[val.end():]):
                continue
            if re.match(r'\s*(?:[~∼–]|이상|이하|미만|초과)',text[val.end():]):
                raise ValueError(INPUTS[key][0]+'을 하나의 값으로 알려주세요.')
            amount=number_value(val['value'])
            qualifier=next((val.groupdict().get(k) for k in ('power','energy','factor') if val.groupdict().get(k)),None)
            if qualifier and re.sub(r'\s','',qualifier.lower()) in ('kw','kwh','g/mwh'):
                amount/=1000
            add(key,int(amount) if amount.is_integer() else amount,val[0])
    if 'stopped' not in found:
        for stop in STOPPED.finditer(text):
            if not any(lo<=stop.start()<hi for lo,hi in overlap_spans) and not re.match(NEG,text[stop.end():]):
                add('stopped',number_value(stop[1]),stop[0])
    for count,pattern in ((1,ONE),(2,TWO)):
        if (hit:=pattern.search(text)) and not re.match(NEG,text[hit.end():]):
            add('users',count,hit[0],'사용처 수')
    if 'users' in pending and (number:=re.fullmatch(r'(한|하나|1|두|둘|2)\s*(?:곳|개)?(?:입니다|이에요|이요|요)?[.!]?',text)):
        add('users',1 if number[1] in ('한','하나','1') else 2,text,'사용처 수')
    for label,(key,choice) in CHOICES.items():
        if re.search(rf'(?:^|[.\n]\s*){re.escape(label)}(?=[.\n]|$)',text):
            add(key,choice,label,label)
    for key,val,pattern,label in FLAGS:
        if (match:=pattern.search(text)) and not re.match(NEG,text[match.end():]):
            add(key,val,match[0],label)
    if found.get('shared',{}).get('value') and 'users' not in found and 'users' not in prior:
        add('users',2,found['shared']['quote'],'사용처 수')
    if 'users' not in found and 'users' not in prior and found.keys() & {'load_b','meter_b'}:
        key='load_b' if 'load_b' in found else 'meter_b'
        add('users',2,found[key]['quote'],'두 번째 사용처가 명시됨')
    if prior.get('users')==1 and found.get('shared',{}).get('value') and 'users' not in found:
        raise ValueError('한 곳으로 기록돼 있습니다. 두 사용처의 공통 배관을 뜻하는지 확인해 주세요.')
    for policy,pattern in ALLOCATION:
        if (rule:=pattern.search(text)) and not re.match(NEG,text[rule.end():]):
            add('policy',policy,rule[0],'공급 부족 시 배분')
    if (nox:=re.search(r'NOx|질소산화물',text,re.I)) and not prior.get('wants_nox'):
        add('wants_nox',True,nox[0],'NOx 비교 요청')
    return found


def _merge(prior,changes):
    fields=prior.copy()
    if 'place' in changes and fields.get('place') not in (None,changes['place']):
        fields={}
    if any(key in fields and key in changes and fields[key]!=changes[key] for key in ('hours','window_hours','stopped')):
        fields.pop('overlap',None)
    if changes.get('users')==1:
        for key in ('shared','policy','load_b','eta_b','nox_b','meter_b','meter_total'):
            fields.pop(key,None)
    return {**fields,**changes}


def try_respond(previous,text,regions,*,config=None):
    from .conversation import new_state

    old=previous or {}
    active=old.get('route')==KIND and not re.search(r'새\s*질문|다른\s*정책|처음부터',text)
    industry=INDUSTRY.search(text)
    opening=industry and HEAT.search(text)
    if not (opening or active):
        return None
    if active and not opening and re.search(r'전기\s*버스|도로\s*청소|배미\s*수영장|육상\s*전력|석탄\s*발전',text):
        return None
    prior=deepcopy(old['fields']) if active else {}
    pending=list((old.get('pending_recheck') or {}).get('keys',())) if active else []
    location=text[:industry.start()] if opening else (text if re.fullmatch(r'[가-힣 ]{2,24}(?:입니다|이에요)?[.!?]?',text) else '')
    place,issue=_place(location,regions) if location and regions else (None,None)
    ledger,allocation,outage,recovery=(p.search(text) for p in (LEDGER,ALLOCATE,OUTAGE,RECOVERY))
    if not (opening or place or issue or ledger or allocation or outage or recovery or ONE.search(text) or TWO.search(text)
            or RECOVERY_PAIR.search(text) or STOPPED.search(text) or any(choice in text for choice in CHOICES)
            or any(p.search(text) for _,_,p,_ in FLAGS) or any(p.search(text) for _,p in ALLOCATION)
            or any(re.search(p,text,re.I) for p in RULES.values()) or re.search(r'회수율|NOx|질소산화물',text,re.I)
            or len(pending)==1 and re.match(NUM,text) or 'users' in pending and re.match(r'^(?:한|하나|두|둘|[12]\s*곳)',text)):
        return None
    saved=deepcopy(old or new_state())
    archive_result(saved)
    state=new_state()
    question=((saved['question']+'\n' if active else '')+text)[-4000:]
    state.update(route=KIND,fields=prior,revision=saved['revision']+1,history=saved['history'],question=question,
                 messages=[*saved['messages'][-38:],dict(role='user',content=text)])

    def reply(summary,keys,prompt,choices):
        if prompt:
            state['clarification']=dict(prompt=prompt,choices=list(choices),reason='공통 공급량과 수요처별 사용량을 같은 경계에서 대조합니다.')
            if keys:
                state['pending_recheck']=dict(keys=keys,prompt=prompt,origin=KIND)
        state['messages'].append(dict(role='assistant',content='\n\n'.join(filter(None,(summary,prompt)))))
        return state

    def hold(prompt):
        if active and old.get('result'):
            state.update(result=old['result'],result_revision=result_revision(old))
        return reply('이미 확인한 조건은 유지했습니다.' if active else '',pending,prompt,
                     (old.get('clarification') or {}).get('choices',()) if active else ())

    if issue:
        return hold(str(issue))
    try:
        candidates=_fields(text,prior,pending,place)
        signal=ledger or allocation or outage or recovery or opening
        purpose=('ledger' if ledger else
                 'allocation' if allocation else 'outage' if outage or not active and 'stopped' in candidates else
                 'recovery' if recovery else prior.get('focus','recovery'))
        if signal and purpose!=prior.get('focus'):
            candidates['focus']=dict(key='focus',value=purpose,quote=signal[0],label='비교 목적')
        if not candidates:
            return hold('변경할 조건과 함께 값 또는 배분 방식을 알려주세요.')
        changes={key:row['value'] for key,row in candidates.items()}
        confirmed={'focus':purpose,**_merge(prior,changes)}
        accepted=(select(text,list(candidates.values()),'회수율과 배관손실, 설비 정지와 겹침시간, 공통 열원과 사용처 계량 경계를 확인하세요.',
                         config) if config and text not in CHOICES else [])
        result=build(confirmed,question)
    except ProviderError as error:
        state['extraction']=dict(message=text,interpreter='llm_rejected',failure_code=error.code,ai_updates={},applied_fields={})
        return hold('이번 입력을 AI가 확인하지 못했습니다. 적용할 항목과 값을 다시 알려주세요.')
    except ValueError as error:
        return hold(str(error))
    state.update(fields=confirmed,result=result)
    if accepted:
        state['extraction']=dict(message=text,interpreter='compatible_llm',ai_updates=changes,applied_fields=changes,
                                 proposals=[dict(key=row['key'],value=row['value'],quote=row['quote'],status='accepted',reason='원문 항목·단위 확인')
                                            for row in accepted])
    return reply(result['summary'],*missing(confirmed,result['document']['work']))
