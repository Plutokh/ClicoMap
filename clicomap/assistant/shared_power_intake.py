"""Ground physical, fiscal, and evidence inputs in a named operating window."""

import re

from clicomap.planning.shared_power import field_spec

from .extraction_grounding import ALIASES,MONEY_NUM,NEG,NUM,number_value


_HARBOR=re.compile(r'항만\s*전기화|육상\s*(?:전원|전력)|선박\s*(?:전력|전원|접안)|\bAMP\b',re.I)
_VEHICLE=re.compile(r'차량|충전기?|전기차|저공해차')
_SHARED=re.compile(r'(?:같은|공동|공유|공통)\s*(?:전력|수전|인입|변압기)|전력\s*(?:인입|공급)\s*(?:용량|한도)')
NEW=re.compile(r'새\s*질문|처음부터|다른\s*정책')
FOLLOW=re.compile(r'수전|인입|전력|용량|요금|선박|충전|부하|단가|야간|낮|예산|운영일|운영\s*시간|증빙|접속|연결비|근거|kWh',re.I)
_NATIVE={'한':1,'두':2,'세':3,'네':4,'다섯':5,'여섯':6,'일곱':7,'여덟':8,'아홉':9,'열':10}
_COUNT=rf'(?P<count>{NUM}|{"|".join(_NATIVE)})'
_BOUND=re.compile(r'(?<![A-Za-z0-9.])-?\d+(?:[,.]\d+)*(?!\d|[,.]\d)')
_NATIVE_QTY=re.compile(rf'(?<![가-힣])(?:{"|".join(_NATIVE)})\s*(?:척|대|일)(?![가-힣])')
_SEP=r'\s*(?:(?:은|는|이|가|을|를|:|=)\s*)?'
_VALUE=rf'(?P<value>{MONEY_NUM})'
_MONEY=rf'{_VALUE}\s*(?P<money>원|억(?=$|[\s.,;!?]|에서|으로|을|이하|까지))'
_SPECIES='|'.join(f'(?P<{key.replace(".","_")}>{alias})' for key,alias in ALIASES.items())
_SPEC=re.compile(rf'(?<![A-Za-z0-9])(?:{_SPECIES})(?![A-Za-z0-9]|\.\d)',re.I)
_SLOT=re.compile(r'(?<![가-힣])(?P<slot>(?:평일\s*)?(?:낮|주간)|야간|밤)\s*(?:의\s*)?'
                 r'(?:(?:[:：]\s*)|(?=(?:기존|기저|인입|한도|운영\s*시간|변경|전력량|단가|요금|선박|차량|동시\s*(?:접속|연결)|부하\s*근거)))')
_PORT=re.compile(r'선박|접안\s*선박|AMP',re.I)
_ROAD=re.compile(r'차량|차량\s*충전|전기차|충전기')
_TECH={'ship':_PORT,'vehicle':_ROAD}
_TARIFF=re.compile(r'여름\s*(?:철\s*)?(?:피크|최대\s*부하)\s*요금|(?:피크|전기)\s*요금.{0,20}(?:인상|오르)|요금\s*(?:인상|변경)')
_DEMAND=re.compile(r'(?:최대\s*수요|수요전력)\s*(?:요금|단가)|수요\s*요금|기본\s*요금[^.!?\n]{0,16}(?:바뀌|변경|인상)')
_CAPACITY=re.compile(r'(?:필요한|필요)\s*(?:설비|인입|전력)\s*용량|(?:낮|주간).{0,25}(?:야간|밤).{0,30}(?:용량|부하|여유)')
_EVIDENCE=re.compile(r'운영자\s*(?:가\s*)?제출\s*(?:자료|원장)|실제\s*(?:피크|최대)\s*부하.{0,22}(?:확인|검증)|계량.{0,12}(?:근거|기록)')
_SEPARATE=re.compile(r'(?:낮과\s*야간|두\s*구간)(?:은|는|이)?\s*(?:서로\s*)?(?:겹치지\s*않|별개|분리)')
_OVERLAP=re.compile(r'(?:낮과\s*야간|두\s*구간)(?:은|는|이)?\s*(?:서로\s*)?(?:겹칩니다|겹치는|중복됩니다)')
_CONSTANT=re.compile(r'(?:모든\s*)?(?:접속|장치|가동\s*중\s*부하)(?:은|는|이)?[^.?!\n]{0,22}(?:구간\s*)?(?:내내|동안)\s*(?:같은|명시한|최대|일정한)\s*(?:부하|전력)(?:로|을|가)?')
_VARIABLE=re.compile(r'(?:접속|장치|충전|전력|부하)(?:은|는|이|가)?[^.!?\n]{0,16}(?:구간|시간대|가동\s*중)[^.!?\n]{0,12}(?:변동|일정하지\s*않|달라집니다)')
_SEPARATE_FEEDERS=re.compile(r'(?:같은|공동)\s*(?:전력\s*설비|수전점|인입)[^.?!\n]{0,22}(?:쓰지\s*않|공유하지\s*않|별개|아닙니다)|(?:서로\s*)?다른\s*수전점')
_CONFIRM_FEEDER=re.compile(r'(?:같은|공동)\s*수전점(?:을\s*씁니다|입니다|에서\s*가동)')
_CLEAR=re.compile(r'변경\s*(?:요금|단가)(?:는|를|은|을)?\s*(?:취소|제외|지우|빼)|기존\s*단가\s*만\s*(?:다시|비교|보여)')
_ZERO_FEES=re.compile(r'(?:기타|추가)\s*(?:연결비|운영비|접속비)(?:는|은|이)?\s*(?:없|0원)')
_ENERGY_SCOPE=re.compile(r'(?:추가\s*)?전력량\s*요금(?:만|\s*(?:기준|예산))')
_OPERATING_SCOPE=re.compile(r'(?:증분|추가)\s*운영비(?:만|\s*(?:기준|예산))|전력량\s*요금과\s*(?:기타\s*)?연결비')


def starts(text):
    return bool(_HARBOR.search(text) and _VEHICLE.search(text) and _SHARED.search(text))


def follows(text):
    return bool(FOLLOW.search(text) or _SPEC.fullmatch(text.rstrip('.?!').strip()))


def label(key):
    extra={'region_name':'전력 설비 지역','species':'직접 감축 물질','scope':'예산 범위','constant_power':'접속 내내 같은 부하 가정',
           'fees_zero':'기타 연결비 없음','tariff_review':'전력량요금 변경 비교','demand_review':'최대수요 요금 질문',
           'clear_tariff':'변경 단가 제외','intent':'먼저 볼 분석','overlap':'시간대가 겹치는지','shared_supply':'공동 인입 경계',
           'feeder_shared':'같은 수전점 사용 여부'}
    if key.endswith(':source'):
        return ('낮' if key.startswith('day:') else '야간')+' 부하 자료 출처'
    return extra[key] if key in extra else field_spec(key)[0]


def _match(phrase,unit):
    return re.compile(rf'(?:{phrase}){_SEP}{unit}',re.I)


_KW=rf'{_VALUE}\s*(?P<power>kW|MW)(?![A-Za-z])'
_KWH=rf'{_VALUE}\s*(?P<power>kWh|MWh)(?![A-Za-z])'
_PRICE=rf'{_VALUE}\s*원\s*/\s*(?:kWh|킬로와트시)(?![A-Za-z])'
_GLOBAL={
    'limit':_match(r'(?:(?:공동|공통|전체)\s*)?(?:전력\s*)?인입\s*(?:한도|용량|상한)',_KW),
    'budget':_match(r'(?:총\s*)?예산(?:\s*한도)?',_MONEY),
    'days':_match(r'(?:반복\s*)?(?:운영일(?:\s*수)?|가동일\s*수|사업\s*기간)',rf'{_VALUE}\s*일'),
}
_SLOT_FIELDS={
    'base':_match(r'(?:기존|기저|기준)\s*부하',_KW),
    'limit':_match(r'(?:전력\s*)?인입\s*(?:한도|용량|상한)|부하\s*한도',_KW),
    'hours':_match(r'운영\s*시간|가동\s*시간|구간\s*길이',rf'{_VALUE}\s*시간'),
    'changed':_match(r'(?:변경|새|인상\s*후)\s*(?:전력량\s*)?(?:단가|요금)',_PRICE),
    'tariff':_match(r'(?:기존\s*)?(?:전력량\s*(?:단가|요금)|전기\s*단가|단가)',_PRICE),
    'ship_cap':_match(r'(?:선박\s*)?동시\s*(?:접속|연결)(?:\s*(?:상한|한도|최대))?',rf'{_COUNT}\s*척'),
}
_CHANGE_TARIFF=re.compile(rf'(?:전력량\s*(?:단가|요금)|전기\s*단가|단가){_SEP}{_PRICE}\s*(?:으)?로\s*(?:올리|인상|내리|변경)',re.I)
_TECH_FIELDS={
    'peak':_match(r'(?:(?:척|대|단위)당\s*)?(?:최대\s*(?:부하|전력)|피크\s*(?:부하|전력)|접속\s*전력)',_KW),
    'energy':_match(r'(?:(?:척|대|단위)당\s*)?(?:에너지|전력량|사용량|소비전력량)',_KWH),
    'fee':_match(r'(?:(?:척|대|단위)당\s*)?(?:기타\s*)?(?:접속비|연결비|운영비)',rf'{_VALUE}\s*원'),
}
_MASS=re.compile(rf'\s*(?:직접\s*)?(?:순)?(?:감축(?:량)?\s*)?{_SEP}{_VALUE}\s*(?P<mass>kg|㎏|톤|t)(?![A-Za-z0-9]|\s*/)',re.I)
_CUT=re.compile(r'\s*(?:~|∼|이상|이하|초과|미만|에서\s*(?=\d))')


def _number(raw):
    info=raw.groupdict()
    if info.get('count'):
        value=info['count']
        return _NATIVE[value] if value in _NATIVE else number_value(value)
    value=number_value(info['value'])
    if info.get('power','').lower().startswith('m') or info.get('mass','').lower() in ('t','톤'):
        value*=1000
    return value*1e8 if info.get('money')=='억' else value


def extract(text,*,opening=False):
    items={}
    spans=[]

    def keep(key,value,start,end,*,check=False):
        if check and (_CUT.match(text,end) or re.match(NEG,text[end:])):
            raise ValueError(label(key)+'에 적용할 값 하나를 알려주세요.')
        if key in items and value!=items[key]['value']:
            raise ValueError(label(key)+'에 적용할 값 또는 범위를 한 가지로 알려주세요.')
        items[key]=dict(key=key,label=label(key),value=value,quote=text[start:end].strip())
        spans.append((start,end))

    def put(key,value,raw,offset=0,**kw):
        keep(key,value,offset+raw.start(),offset+raw.end(),**kw)

    if opening and (raw:=_SHARED.search(text)):
        put('shared_supply',True,raw)
    for value,pattern in ((False,_SEPARATE_FEEDERS),(True,_CONFIRM_FEEDER)):
        if raw:=pattern.search(text):
            put('feeder_shared',value,raw)
    if re.search(r'\d\s*(?:kVA|MVA)(?![A-Za-z])',text,re.I):
        raise ValueError('변압기의 kVA 용량은 현장 역률과 설비 운영 한도를 확인한 뒤 유효 인입 한도 kW로 알려주세요.')
    if re.search(r'(?<![A-Za-z0-9])(?:CO[2₂]|이산화탄소|O[3₃]|오존)(?![A-Za-z0-9])',text,re.I):
        raise ValueError('연결 세션당 직접 감축량이 있는 물질을 하나 알려주세요. 예를 들어 NOx 또는 PM10입니다.')
    for raw in _SPEC.finditer(text):
        put('species',raw.lastgroup.replace('_','.'),raw)
    for key,pattern,value in (('scope',_ENERGY_SCOPE,'energy'),('scope',_OPERATING_SCOPE,'operating'),
                              ('constant_power',_CONSTANT,True),('constant_power',_VARIABLE,False),('fees_zero',_ZERO_FEES,True),('clear_tariff',_CLEAR,True),
                              ('tariff_review',_TARIFF,True),('demand_review',_DEMAND,True),
                              ('overlap',_OVERLAP,True),('overlap',_SEPARATE,False)):
        if raw:=pattern.search(text):
            if key=='constant_power' and re.match(r'\s*(?:유지되지|가동하지\s*않|사용하지\s*않|운영하지\s*않|달라)',text[raw.end():]):
                value=False
            put(key,value,raw)
    for intent,pattern in (('evidence',_EVIDENCE),('capacity',_CAPACITY),('tariff',_TARIFF),('tariff',_DEMAND)):
        if raw:=pattern.search(text):
            put('intent',intent,raw)
            break
    markers=list(_SLOT.finditer(text))
    before=text[:markers[0].start()] if markers else text
    for key,pattern in _GLOBAL.items():
        for raw in pattern.finditer(before):
            put(key,_number(raw),raw,check=True)
    for index,marker in enumerate(markers):
        slot='night' if marker['slot'] in ('야간','밤') else 'day'
        stop=markers[index+1].start() if index+1<len(markers) else len(text)
        offset=marker.end()
        piece=text[offset:stop]
        used=[]
        if raw:=_CHANGE_TARIFF.search(piece):
            put(slot+':changed',_number(raw),raw,offset)
            used.append(raw.span())
        for field,pattern in _SLOT_FIELDS.items():
            for raw in pattern.finditer(piece):
                if any(raw.start()<end and raw.end()>start for start,end in used):
                    continue
                put(slot+':'+field,_number(raw),raw,offset,check=True)
                used.append(raw.span())
        if raw:=re.search(r'(?:기존\s*)?부하\s*(?:근거|출처)\s*[:=]\s*([^,;.!?\n]{1,90})',piece):
            put(slot+':source',raw[1].strip(),raw,offset)
        devices=sorted((raw.start(),raw.end(),name) for name,pattern in _TECH.items() for raw in pattern.finditer(piece))
        for item,(_,start,device) in enumerate(devices):
            end=devices[item+1][0] if item+1<len(devices) else len(piece)
            local=piece[start:end]
            prefix=f'{slot}:{device}:'
            unit='척' if device=='ship' else '대'
            counts=_match(r'(?:접속\s*)?(?:최대|가용\s*(?:접속\s*)?수|가능\s*(?:대수|수량|척수))',rf'{_COUNT}\s*{unit}')
            for field,pattern in (('count',counts),*_TECH_FIELDS.items()):
                for raw in pattern.finditer(local):
                    put(prefix+field,_number(raw),raw,offset+start,check=True)
            for species in _SPEC.finditer(local):
                if raw:=_MASS.match(local,species.end()):
                    keep(prefix+'effect',_number(raw),offset+start+species.start(),offset+start+raw.end(),check=True)
    for raw in (*_BOUND.finditer(text),*_NATIVE_QTY.finditer(text)):
        if not any(start<=raw.start() and raw.end()<=end for start,end in spans):
            raise ValueError('값을 낮/야간과 선박/차량에 연결해 주세요. kW는 최대 부하, kWh는 사용량, 원/kWh는 전력량 단가입니다.')
    return items
