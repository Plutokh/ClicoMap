"""Extract only market electrification inputs grounded in the user's wording."""

import re

from clicomap.planning.market_electrification import FUELS, SPECS

from .extraction_grounding import MONEY_NUM, number_value


PLACE = re.compile(r'야시장|전통시장|시장\s*(?:노점|가판)|노점|포장\s*마차')
MARKET_CONTEXT = re.compile(r'야시장|전통시장|시장\s*(?:노점|가판|골목)|전기\s*인입|배터리|연료\s*(?:구매\s*)?영수증')
ENERGY = re.compile(r'전기|배터리|인입|연료|숯|충전|영수증')
FOLLOWUP = re.compile(r'개장|노점|인입|견적|배터리|전력|전기|충전|LPG|숯|연료|영수증|재고|반품|타용도|다른\s*용도|임차|기본(?:료|요금)|배출계수|대체율', re.I)
RESET = re.compile(r'새\s*질문|처음부터|다른\s*(?:사업|정책|지역|시장)')
FOCUS = (
    ('ledger', re.compile(r'영수증|(?:연료|LPG|숯)\s*장부|반출입\s*장부|재고\s*차|연료\s*구매\s*기록',re.I)),
    ('days', re.compile(r'개장일.{0,32}(?:늘|줄|바꿔|비교)|(?:일|일간)\s*에서.{0,14}일')),
    ('emissions', re.compile(r'골목.{0,15}배출|발전\s*(?:쪽|배출)|직접\s*배출|전력.{0,15}배출\s*분리')),
    ('cost', re.compile(r'인입.{0,50}(?:배터리|임차).{0,14}(?:비교|비용)|기본\s*(?:요금|료).{0,9}(?:별도|포함)')),
)
FUEL_ONLY = re.compile(r'\s*(?P<fuel>LPG|액화석유가스|숯|목탄)(?:\s*(?:입니다|이에요|예요|이요|요))?[.!]?\s*', re.I)
FUEL_NAMED = re.compile(r'(?:장부\s*연료|연료\s*장부|장부\s*대상)\s*(?:은|는|를|:)??\s*(?P<fuel>LPG|액화석유가스|숯|목탄)',re.I)
FUEL_OF_LEDGER = re.compile(r'(?P<fuel>LPG|액화석유가스|숯|목탄)\s*(?:연료\s*)?(?=구매\s*(?:량|기록|합계)|장부)',re.I)
SPECIES = {'pm2.5':'PM2.5','pm10':'PM10','nox':'NOx','so2':'SO2','so₂':'SO2',
           'voc':'VOC','co':'CO','co2':'CO2','co₂':'CO2','초미세먼지':'PM2.5'}
PARTICLE = re.compile(r'(?<![a-zA-Z0-9])(?:PM\s*2\.5|PM\s*10|NOx|SO[2₂]|VOC|CO[2₂]?)(?![a-zA-Z0-9])|초미세먼지',re.I)
EMISSIONS_NEED = re.compile(r'감축(?:량|이|도|은|과|과의)?|배출량\s*(?:차이|비교|변화)')
SEP = r'\s*(?:(?:은|는|이|가|을|를|:|=)\s*)?'
VALUE = rf'(?P<amount>{MONEY_NUM})'
DAYS_PAIR = re.compile(rf'(?:야시장\s*)?(?:개장|영업|운영)\s*(?:일수|일)\s*(?:은|을|을\s*기존)?\s*(?:여름철\s*)?'
                       rf'(?P<old>{MONEY_NUM})\s*일\s*(?:에서|→)\s*(?P<new>{MONEY_NUM})\s*일')
_BARE = re.compile(r'(?<![A-Za-z\d.])[-+]?\d+(?:[,.]\d+)*(?!\d|[,.]\d)')
_TIMED = re.compile(r'\s*(?:월|연)?\s*\d[\d,.]{0,16}(?:\s*[억만천백십]){0,4}'
                    r'\s*(?:[a-zA-Z가-힣%/·³₂]{1,16})?\s*(?:입니다|이에요|예요|이요|요)?[.!]?\s*')
_UNCLEAR = re.compile(r'\s*(?:[~∼]|부터\s*\d|에서\s*\d|이상|이하|미만|초과|(?:은|는)?\s*(?:아니라|말고|대신))')
_FEES = re.compile(r'(?P<separate>(?:월\s*)?(?:전기\s*)?기본\s*(?:요금|료)(?:은|는|를|도)?\s*(?:별도|제외))'
                   r'|(?P<include>(?:월\s*)?(?:전기\s*)?기본\s*(?:요금|료)(?:은|는|를|도)?\s*(?:포함|합산))')
_BUNDLE = re.compile(r'(?:배터리\s*)?임차료(?:에|는|가)?\s*(?:충전\s*)?(?:전기비|충전비|전기료|전력비)(?:가|를|는)?\s*'
                      r'(?:(?P<separate>별도|미포함|불포함|포함\s*안)|(?P<included>포함))|'
                      r'(?P<before>충전\s*(?:전기비|비용|비|전기료)(?:는|가)?\s*별도)')
REPLAY = '현재 야시장 전환 조건으로 계산해줘'


def _pattern(label, unit):
    return re.compile(rf'(?:{label}){SEP}{VALUE}\s*(?:{unit})', re.I)


SIMPLE_UNITS = {
    '곳': r'(?:곳|개소|점포)', '일': r'일(?![\d])', '개월': r'개월',
    'kWh/곳·일': r'kWh(?:\s*/\s*(?:곳(?:[·/]일)?|일))?',
    '원/곳': r'원(?:\s*/\s*(?:곳|점포))?', '원/곳·일': r'원(?:\s*/\s*(?:곳(?:[·/]일)?|일))?',
    '원/월': r'원(?:\s*/\s*월)?', '원/kWh': r'원\s*/\s*kWh',
    '%': r'(?:%|퍼센트)', 'kg': r'(?:kg|㎏)', 'kg/곳·일': r'(?:kg|㎏)(?:\s*/\s*(?:곳(?:[·/]일)?|일))?',
    'g/kg': r'g\s*/\s*kg', 'g/kWh': r'g\s*/\s*kWh',
}
PATTERNS = {
    'sites': r'(?:전환\s*)?(?:노점|점포|포장마차|매대)(?:\s*(?:수|대상))?',
    'earlier_days': r'(?:기존|비교\s*기준|기준)\s*(?:연간\s*)?(?:개장|영업|운영)\s*(?:일수|일)',
    'days': r'(?:대안\s*)?(?:연간\s*)?(?:개장|영업|운영)\s*(?:일수|일)',
    'load': r'노점\s*당\s*(?:하루|일일)\s*(?:공급\s*전력량|전력\s*사용량|전력량|사용\s*전력량)',
    'wire_quote': r'(?:노점|점포|곳)\s*당\s*(?:일회\s*)?(?:전기\s*)?인입\s*(?:공사\s*(?:견적|비용|비)?|견적|비용)',
    'rental': r'(?:노점|점포|곳)\s*당\s*(?:하루|일일)\s*(?:배터리\s*)?(?:임차|대여)\s*(?:료|비용|비)',
    'rate': r'(?:공통\s*)?(?:전기|전력)\s*(?:사용\s*)?단가',
    'wire_rate': r'인입\s*안\s*(?:전기|전력)\s*(?:사용\s*)?단가',
    'battery_rate': r'(?:배터리\s*(?:안\s*)?)?충전\s*(?:전기\s*)?단가',
    'efficiency': r'충전\s*(?:계량기에서\s*노점까지\s*)?(?:전체\s*)?효율|배터리\s*(?:충방전|왕복)\s*효율',
    'wire_monthly': r'인입\s*안\s*(?:전체\s*|총\s*)월\s*기본\s*(?:요금|료)',
    'battery_monthly': r'배터리\s*안\s*(?:전체\s*|총\s*)월\s*기본\s*(?:요금|료)',
    'wire_months': r'인입\s*안\s*계약\s*(?:개월\s*수|기간)?',
    'battery_months': r'배터리\s*안\s*계약\s*(?:개월\s*수|기간)?',
    'lpg': r'노점\s*당\s*(?:하루|일일)\s*(?:LPG|가스)(?:\s*사용량)?',
    'charcoal': r'노점\s*당\s*(?:하루|일일)\s*숯(?:\s*사용량)?',
    'lpg_factor': r'(?:LPG|가스)\s*(?:연소\s*)?(?:배출\s*)?계수',
    'charcoal_factor': r'숯\s*(?:연소\s*)?(?:배출\s*)?계수',
    'grid_factor': r'소비단\s*(?:전기|전력)\s*(?:배출\s*)?계수',
    'replaced': r'(?:기존\s*)?(?:연료\s*)?(?:전기\s*)?(?:대체율|전환율)',
    'purchases': r'(?:같은\s*기간\s*)?(?:(?:연료|LPG|숯)\s*)?구매\s*(?:량|합계)',
    'opening': r'(?:연료\s*)?(?:시작|기초)\s*재고(?:량)?',
    'closing': r'(?:연료\s*)?(?:종료|기말)\s*재고(?:량)?',
    'returns': r'(?:연료\s*)?(?:반품(?:\s*[·/와]\s*외부\s*이전)?|외부\s*이전)(?:량)?',
    'other': r'(?:다른\s*용도|타용도)(?:\s*사용량)?',
    'ledger_sites': r'(?:연료\s*)?(?:장부(?:의)?\s*(?:집계\s*)?|집계\s*)노점\s*(?:수)?',
}
_MATCHERS = {key:_pattern(pattern,SIMPLE_UNITS[SPECS[key][1]]) for key,pattern in PATTERNS.items()}
_ZERO = re.compile(r'(?P<returns>반품·?\s*(?:외부\s*이전)?|외부\s*이전)|(?P<other>타용도|다른\s*용도(?:\s*사용)?)')
_TEMPLATES = {
    'sites':'전환 노점','earlier_days':'비교 기준 개장일','rental':'노점당 하루 배터리 임차료',
    'wire_quote':'노점당 일회 인입 견적','returns':'연료 반품·외부 이전량','ledger_sites':'연료 장부의 집계 노점 수',
}


def label(key):
    if key in SPECS:
        return SPECS[key][:2]
    return ({
        'region_name':'검토 지역','focus':'검토 목적','ledger_fuel':'장부 연료','pollutant':'배출 비교 물질',
        'fees':'월 기본요금 반영','rental_includes_charge':'임차료의 충전비 포함 여부',
        'needs_emissions':'개장일별 배출 비교',
    }[key], '')


def numeric_template(key):
    title,unit = label(key)
    return f'{_TEMPLATES.get(key,title)} {{0:g}}{unit}'


def opening(text):
    return bool(PLACE.search(text) and MARKET_CONTEXT.search(text) and ENERGY.search(text) and
                re.search(r'전기|배터리|인입|충전|연료\s*영수증',text))


def short_reply(text, pending):
    if pending in SPECS:
        unit = SPECS[pending][1]
        raw = re.fullmatch(rf'\s*{VALUE}\s*(?:{SIMPLE_UNITS[unit]})\s*(?:입니다|이에요|예요|이요|요|로요)?[.!]?\s*',text,re.I)
        if raw:
            return number_value(raw['amount'])
        if pending in ('returns','other') and re.fullmatch(r'없(?:음|습니다|어요|다)[.!]?',text.strip()):
            return 0
    if pending=='ledger_fuel' and (raw:=FUEL_ONLY.fullmatch(text)):
        return 'charcoal' if raw['fuel'] in ('숯','목탄') else 'lpg'
    return None


def looks_numeric(text):
    return bool(_TIMED.fullmatch(text))


def extract(text, *, pending=None, previous=None):
    restored = short_reply(text,pending)
    if restored is not None:
        return {pending:dict(key=pending,label=label(pending)[0],value=restored,quote=text.strip())}
    result, used = {}, []

    def keep(key,value,raw):
        if key in result and value!=result[key]['value']:
            raise ValueError(label(key)[0]+' 값이 둘 이상입니다. 적용할 값을 하나 알려주세요.')
        result[key] = dict(key=key,label=label(key)[0],value=value,quote=raw[0].strip())
        used.append(raw.span())

    if pair:=DAYS_PAIR.search(text):
        keep('earlier_days',number_value(pair['old']),pair)
        keep('days',number_value(pair['new']),pair)
    occupied = used.copy()
    values = [(m,key) for key,pattern in _MATCHERS.items() for m in pattern.finditer(text)]
    for raw,key in sorted(values,key=lambda entry:(entry[0].start(),-len(entry[0][0]))):
        if any(raw.start()<end and raw.end()>start for start,end in occupied):
            continue
        if _UNCLEAR.match(text,raw.end()):
            raise ValueError(label(key)[0]+'을 한 값으로 확인해 주세요.')
        keep(key,number_value(raw['amount']),raw)
        occupied.append(raw.span())
    for raw in _ZERO.finditer(text):
        tail=text[raw.end():]
        if re.match(r'\s*(?:은|는|이|가)?\s*없(?:음|습니다|어요|다)(?=[.!?,\s]|$)',tail):
            end=raw.end()+re.match(r'\s*(?:은|는|이|가)?\s*없(?:음|습니다|어요|다)',tail).end()
            result[raw.lastgroup]=dict(key=raw.lastgroup,label=label(raw.lastgroup)[0],
                                       value=0,quote=text[raw.start():end])
    for raw in _FEES.finditer(text):
        keep('fees',raw.lastgroup,raw)
    for raw in _BUNDLE.finditer(text):
        keep('rental_includes_charge',raw.lastgroup=='included',raw)
    for raw in (*FUEL_NAMED.finditer(text),*FUEL_OF_LEDGER.finditer(text)):
        keep('ledger_fuel','charcoal' if raw['fuel'] in ('숯','목탄') else 'lpg',raw)
    for raw in PARTICLE.finditer(text):
        compact=re.sub(r'\s+','',raw[0].lower())
        keep('pollutant',SPECIES[compact],raw)
    for focus,pattern in FOCUS:
        if (raw:=pattern.search(text)) and (not previous or focus!='cost' or previous.get('focus')!='days'):
            keep('focus',focus,raw)
            break
    if (result.get('focus',{}).get('value')=='days' or previous and previous.get('focus')=='days') and (raw:=EMISSIONS_NEED.search(text)):
        keep('needs_emissions',True,raw)
    for raw in _BARE.finditer(text):
        if not any(start<=raw.start() and raw.end()<=end for start,end in used):
            raise ValueError('숫자 옆에 어떤 항목인지와 단위를 함께 적어 주세요.')
    return result
