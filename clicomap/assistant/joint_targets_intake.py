"""Ground policy menu, floors and target changes in the current utterance."""

import re
from math import isfinite
from decimal import Decimal

from clicomap.planning.joint_targets import (AVERAGE_TARGET_PREFIX, SCOPES, SECTORS, SECTOR_UNITS,
                                             SPEND_RELATIONS, decision_parts, unpack)

from .extraction_grounding import (ALIASES, MONEY_NUM, NUM, limit_declarations, number_value, reduction_limit_reply,
                                  separate_limit_cases, shared_budget_limits)
from .dialogue_updates import Operation
from .structured_retry import Field
from .target_basis import RATE_DENOMINATOR, TARGET_NAME as _TARGET_NAME, framed_targets, goal_basis_prompt


_TYPES={'vehicle':r'차량|교통|버스', 'industrial':r'산업(?:시설|체)?|공장', 'shop':r'(?:소규모\s*)?상가|소상공인',
        'road':r'도로(?:\s*청소)?', 'port':r'항만', 'heating':r'난방', 'construction':r'공사장',
        'farm':r'농축산|축산', 'other':r'기타'}
_SECTOR=rf"(?:{'|'.join('(?:'+value+')' for value in _TYPES.values())})"
_SPECIES='|'.join(f'(?P<{key.replace(".","_")}>{alias})' for key,alias in ALIASES.items())
_SPEC=re.compile(rf'(?<![A-Za-z0-9])(?:{_SPECIES})(?![A-Za-z0-9.])',re.I)
_NUMBER=r'[-+]?\d+(?:[,.]\d+)+'
_DIGITS=re.compile(r'(?<![A-Za-z0-9])(?:'+_NUMBER+r'|[-+]?\d+)')
_NATIVE={'한':1,'두':2,'세':3,'네':4,'다섯':5,'여섯':6,'일곱':7,'여덟':8,'아홉':9,'열':10}
_COUNT=rf'(?:{NUM}|{"|".join(_NATIVE)})'
_NATIVE_QTY=re.compile(rf'(?<![가-힣])(?:{"|".join(_NATIVE)})\s*(?:곳|개소|척|구간|대)(?![가-힣])')
_NAME=r'[가-힣A-Za-z0-9][가-힣A-Za-z0-9· _-]{0,29}'
_HEADER=re.compile(rf'(?:^|[;\n]|(?<=[.?!])\s+)(?P<head>\s*(?P<sector>{_SECTOR})\s+(?P<name>{_NAME}?)\s*'
                   r'(?:[:：]|는(?=\s*(?:단위|대당|곳당|사업장당|한\s*(?:곳|대)에))))')
_VALUE=rf'(?P<value>{MONEY_NUM})'
_MONEY=rf'{_VALUE}\s*(?P<currency>원|억(?=$|[\s.,;!?/~∼]|에서|으로|을|과|와|이나|나|이하|이내|미만|이상|초과|부터|까지|이고|이며|이면|이라면|입니다|이에요|예요|이요|요|일\s*때|에(?=$|\s)))'
_SEP=r'\s*(?:(?:은|는|이|가|을|를|:|=)\s*)?'
_BUDGET=re.compile(rf'(?P<budget_label>(?:(?:총|가용)\s*)?예산(?:\s*(?:한도|상한|하한|범위))?|최소\s*지출(?:\s*금액)?)\s*만?{_SEP}{_MONEY}')
_BUDGET_CASE_NEXT=re.compile(rf'\s*(?:일\s*때\s*)?(?P<link>와|과|,|및|그리고|대(?=\s)|vs\.?|또는|혹은|이나|나)(?:\s*예산(?:\s*한도)?{_SEP})?\s*{_MONEY}',re.I)
_BUDGET_CASE_INTENT=re.compile(r'각각|따로|나란히|비교|나눠|나누어|달라|차이|(?:두|세|여러)\s*경우')
_BUDGET_CASE_TAIL=re.compile(r'^\s*(?:일\s*때\s*)?(?:을|를|은|는|의)?\s*')
_SINGLE_BUDGET_CASE=re.compile(r'^(?:중(?:에서)?\s*(?:하나|어느)|둘\s*중)')
_BUDGET_CHOICE='어느 예산을 적용할까요? 두 경우의 결과가 필요하면 각각 비교해 달라고 말씀해 주세요.'
_MONEY_LIST_COMMA=re.compile(r'(?<=[억원]),')
_SPEND_BOUND=re.compile(r'\s*(이하|이내|미만|이상|초과|부터|까지)(?=$|[\s.,;!?~∼]|으?로|이[고며요면]|이어|[은는도요](?=$|[\s.!?]))')
_SPEND_BOUND_KEYS={'이하':('budget','le'),'이내':('budget','le'),'까지':('budget','le'),'미만':('budget','lt'),
                   '이상':('budget_min','ge'),'부터':('budget_min','ge'),'초과':('budget_min','gt')}
_SPEND_COMPLEMENT={'le':('budget_min','gt'),'lt':('budget_min','ge'),'ge':('budget','lt'),'gt':('budget','le')}
_SECOND_SPEND_BOUND=re.compile(rf'\s*(?:[~∼,]\s*|(?:이며|이고|그리고|부터)\s+)?{_MONEY}(?=\s*(?:이하|이내|미만|까지|사이))')
_SPEND_RANGE=re.compile(rf'\s*[~∼]\s*{_MONEY}')
_SPOKEN_SPEND_RANGE=re.compile(rf'\s*에서\s*{_MONEY}\s*사이(?=$|[\s.,;!?]|으?로|에서|이고|이며|입니다)')
_UNSET_SPEND_MIN=re.compile(r'(?:최소\s*지출|(?:지출|예산)\s*하한)(?:\s*(?:기준|조건))?\s*(?:은|는|을|를|도)?\s*(?:해제|삭제|없애|빼|풀어)(?!\s*(?:하지|지)\s*(?:말|않))')
_PROHIBITED_BOUND=re.compile(r'\s*(?:은|는|도)?\s*(?:지출|사용|집행)?\s*(?:금지|불가)'
                             r'(?=$|[\s.,;!?]|으?로(?=$|\s)|하고(?=$|\s)|입니다(?=$|[\s.!?]))')
_NEGATED_BOUND=re.compile(r'\s*(?:으?로)?\s*(?:은|는|도|이면)?\s*(?:아니|말고|대신|안\s*(?:돼|되|됩)|'
                          r'(?:지출|사용|집행)?\s*(?:금지|불가)|(?:하|쓰|지출하|잡)(?:면\s*안|지\s*말))')
_AVAILABLE_BUDGET=re.compile(r'\s*(?:은|을|이)?\s*(?:이미\s*)?(?:확보|마련|배정받|있어요|있고|있습니다)')
_SPENDING_CAP=re.compile(rf'{_MONEY}\s*까지\s*(?:쓸|사용할|투입할)\s*수')
_YEARS=re.compile(rf'(?:(?:공통\s*)?(?:(?:평가|비교)\s*)?기간{_SEP}{_VALUE}\s*년|'
                  rf'(?P<short>{NUM})\s*년\s*(?:동안|간|으로\s*(?=계산|비교|평가))\s*(?:누적|비교|평가|기간)?)')
_SITE=re.compile(rf'(?:사업장\s*(?:의\s*)?(?:수|개수)|(?:산업과\s*)?상가\s*합계){_SEP}(?:(?:최대|상한)\s*)?(?P<count>{_COUNT})\s*(?:곳|개소|사업장)(?:\s*(?:으로|로|이하|까지|만))?')
_CAPACITY=re.compile(rf'(?:최대|가능\s*(?:수량|물량)|시공\s*상한){_SEP}(?P<count>{_COUNT})\s*(?P<unit>개소|곳|대|구간|척|건)')
_AVAILABLE=re.compile(rf'(?P<count>{_COUNT})\s*(?P<unit>개소|곳|대|구간|척|건)\s*(?:까지\s*(?:가능|집행)|상한|한도)')
_COST=re.compile(rf'(?:단위(?:당)?\s*(?:비용|사업비|지원금|지출)|(?:대|곳|사업장|구간|척|건)당\s*(?:비용|사업비|지원금)?|한\s*(?:곳|대)에){_SEP}{_MONEY}')
_EFFECT=re.compile(rf'\s*(?:단위당\s*)?(?:직접\s*)?(?:순)?(?:감축(?:량)?\s*)?{_SEP}(?:{_VALUE}\s*(?P<unit>kg|㎏|톤|t)(?![A-Za-z0-9])|(?P<unknown>미확보|미측정|자료\s*없음))',re.I)
SHORT_COEFFICIENT=re.compile(rf'{_EFFECT.pattern}(?:\s*/\s*(?P<each>대|곳|개소|구간|척|건))?'
                             r'\s*(?:입니다|이에요|예요|이요|요)?[.!]?',re.I)
_FLOOR_TAIL=rf'\s*(?P<count>{_COUNT})\s*(?:곳|개소|대|구간|척|건)(?:은|는|을|를|이)?[^.;\n!?]{{0,30}}?(?:반드시\s*(?:포함|선택)|꼭\s*(?:포함|선택)|필수)'
_MANDATE=re.compile(rf'(?:포함\s*필수|반드시\s*(?:포함|선택)|꼭\s*(?:포함|선택))')
_RELEASE=r'\s*(?:(?:의|은|는|이)\s*)?(?:필수\s*(?:포함\s*)?|반드시\s*포함\s*)(?:조건\s*)?(?:은|는|을|를)?\s*(?:해제|제외|빼\s*줘|풀어)'
_GENERIC_FLOOR=re.compile(rf'(?P<sector>{_SECTOR})\s*(?:사업|사업장|시설)?'+_FLOOR_TAIL)
_SCOPE={'municipal':r'(?:시비|구비|지자체\s*부담)\s*(?:기준|만|예산)', 'public':r'공공\s*(?:지원금|부담)\s*(?:기준|예산|만)',
        'project':r'(?:전체\s*)?(?:총\s*사업비|전체\s*사업비|사업\s*전체\s*비용)\s*(?:기준|예산|로|으로)'}
_MIN=re.compile(r'(?:최소|하한)(?!\s*(?:예산|비용|지원금))')
_NAMED_TARGET=re.compile(rf'{_SEP}(?:{_TARGET_NAME}|최소){_EFFECT.pattern}',re.I)
_RELEASE_TARGET=re.compile(rf'{_SEP}{_TARGET_NAME}\s*(?:(?:은|는|을|를|도|만)\s*)?'
                           r'(?:해제|삭제|빼|없애|풀어)(?!\s*(?:하지|지)\s*(?:말|않))')
_MAXIMIZE=re.compile(r'\s*(?:을|를|은|는)?\s*(?:각각\s*|따로\s*|둘\s*다\s*)?'
                     r'(?:최대화|최우선|최대\s*감축(?:안)?|(?:최대한|최대로|가장\s*많이)\s*줄(?:이|여|일|인)?|'
                     r'감축(?:량)?(?:이|을|를)?\s*(?:우선|최대|가장\s*(?:많|큰)))')
_MIN_COST=re.compile(r'최소\s*(?:비용|사업비)|(?:비용|사업비)\s*최소(?:화)?|가장\s*적은\s*(?:총\s*)?사업비')
_OLD_GOAL=re.compile(r'\s*(?:안|기준)?\s*(?:(?:이|가|은|는|을|를)\s*)?\s*'
                     r'(?:대신|말고|에서|보다|이\s*아니|(?:하지|지)\s*(?:말|않))')
_SEPARATE=re.compile(r'각각|나란히|두\s*가지|둘\s*다')
_SEPARATE_OBJECTIVES=re.compile(r'각각|나란히|따로')
_SEPARATE_AFTER=re.compile(r'\s*(?:(?:안|결과|대안)\s*)?(?:을|를|이|은|는)?\s*(?:각각|나란히|따로)')
_SPECIES_JOIN=re.compile(r'\s*(?:와|과|이?랑|하고|및|그리고|,|·|/|ㆍ)\s*')
_SPECIES_ALT=re.compile(r'\s*(?:또는|혹은)\s*')
_OTHER_BOUND=re.compile(r'^\s*(?:~|∼|초과|미만|이하|상한|아니라|말고|대신)')
_REVIEW=re.compile(r'감축\s*계수.{0,30}(?:출처|근거|가정)|(?:출처|근거).{0,30}감축\s*계수')
_TRADE=re.compile(r'(?:총\s*효과|감축\s*최대).{0,40}(?:두|모든)\s*목표|(?:두|모든)\s*목표.{0,40}(?:총\s*효과|감축\s*최대)')
_SUBSET=re.compile(r'(?:지금\s*)?입력한\s*후보만\s*(?:비교|계산|평가)')
_KEEP=re.compile(r'(?:기존\s*)?예산(?:은|을|도)?\s*(?:그대로|유지)')
_OVERLAP=re.compile(r'(?:같은|동일한)\s*(?:배출원|사업장|시설|차량).{0,24}(?:겹|중복|함께|같이)|(?:효과|대상|후보).{0,15}중복')
_INDEPENDENT=re.compile(r'(?:각\s*후보|후보별)\s*(?:대상|배출원)(?:은|는|이)?\s*(?:서로\s*)?(?:다릅니다|독립)')
_NAMED_PARTICLE=r'\s*(?:(?:의|은|는|이|가|을|를|만|도)\s*)?'
_UNIT=r'개소|곳|대|구간|척|건'
_COST_BASIS_UNIT=rf'(?:{_UNIT}|인|명|가구|사업장|톤|년|월|개월|일|시간)'
_BUDGET_ROLE=re.compile(rf'\s*(?:(?P<unit>/\s*{_COST_BASIS_UNIT}(?=$|[\s.,;!?]|으?로|이[고며]|입니다|당|에)'
                        rf'|{_COST_BASIS_UNIT}당|단위당)|보다\s*(?:많|큰|높))')
_EACH=rf'(?:(?:(?P<each>{_UNIT})당|단위당)\s*)'
_PER=rf'(?:\s*/\s*(?P<per>{_UNIT})(?=$|[\s.,;:!?]|으?로|입니다|이에요|예요))?'
_PRICE_LABEL=r'단가|단위(?:당)?\s*(?:비용|사업비|지원금|지출)'
_EDIT_COST=re.compile(rf'(?=(?:{_PRICE_LABEL}|(?:{_UNIT})당|단위당))'
                      rf'(?:(?:{_PRICE_LABEL}){_NAMED_PARTICLE})?{_EACH}?'
                      rf'(?:(?:비용|사업비|지원금|단가){_NAMED_PARTICLE})?{_MONEY}{_PER}')
_EDIT_CAP=re.compile(rf'(?P<count>{_COUNT})\s*(?P<unit>{_UNIT})\s*(?:이하|까지만?\s*(?:가능|할\s*수|집행)|상한|한도)')
_EDIT_EFFECT=re.compile(rf'{_NAMED_PARTICLE}(?:(?:단위(?:당)?\s*)?(?:직접\s*)?(?:감축(?:량|값|계수)?|계수){_NAMED_PARTICLE})?'
                        rf'{_EACH}?{_EFFECT.pattern}{_PER}',re.I)
_GLOBAL_EDIT=re.compile(r'(?<![가-힣])(?:총\s*예산|예산(?:\s*한도)?|가용\s*예산|'
                        r'(?:공통\s*)?(?:평가|비교)\s*기간|사업장\s*(?:의\s*)?(?:수|개수))')
_CLAUSE_END=re.compile(r'[;!?\n]|(?<!\d)\.|\.(?!\d)|,(?!\d)|(?<!\d),')
_NOT_NEW_VALUE=re.compile(r'\s*(?:(?:은|는|이|가|을|를|인\s*걸)?\s*(?:말고|아니|아닌|대신)|'
                          r'(?:만큼\s*|더\s*)?(?:올리|올려|올랐|높이|높여|낮추|낮춰|줄이|줄여|줄었|늘려|늘리|늘었|내리|내려|내렸|감액|증액)|'
                          r'(?:으로|로)?\s*(?:변경|수정|바꾸)\s*하지\s*(?:말|않))')
_NEGATED_EDIT=re.compile(r'\s*(?:으로|로)?\s*(?:변경하|수정하|적용하|바꾸)지\s*(?:말|않)')
_NAMED_SIGNAL=re.compile(r'단가|비용|지원금|감축|계수|한도|상한|가능|대당|곳당|단위당|'
                         r'\d\s*(?:kg|㎏|톤|원|억|대|곳|구간|척|건)|미확보',re.I)
_INCREASE=r'늘리|늘려|늘렸|높이|높여|높였|올리|올려|올렸|증액|증가|추가|더해|더하'
_DECREASE=r'줄이|줄여|줄였|낮추|낮춰|낮췄|내리|내려|내렸|감액|감소|빼고|빼\s*줘'
_DELTA_END=rf'\s*(?P<approx>정도\s*)?(?:만큼\s*|더\s*)?(?:(?P<up>{_INCREASE})|(?P<down>{_DECREASE}))'
_DELTA=re.compile(_DELTA_END)
_DELTA_NEGATED=re.compile(r'(?:하?(?:지는|지|진)|고\s*싶지|려\s*하지)\s*(?:말|않)')
_CAPACITY_LABEL=r'(?:가능\s*(?:수량|물량)|시공\s*상한|수량\s*상한|최대\s*수량)'
_CAPACITY_DELTA=re.compile(rf'(?:(?P<label>{_CAPACITY_LABEL}){_NAMED_PARTICLE})?(?P<count>{_COUNT})\s*(?P<unit>{_UNIT})(?={_DELTA_END})')
_COEFFICIENT_LABEL=r'(?:단위(?:당)?\s*)?(?:직접\s*)?(?:감축(?:량|값|계수)?|계수)'
_PERCENT=rf'(?P<percent>{NUM})\s*(?:%|퍼센트)(?!\s*(?:[pP]|포인트))'
_CANDIDATE_PERCENT=re.compile(rf'(?P<label>{_PRICE_LABEL}|{_CAPACITY_LABEL}){_NAMED_PARTICLE}{_PERCENT}(?={_DELTA_END})')
_EFFECT_PERCENT=re.compile(rf'{_NAMED_PARTICLE}(?:{_COEFFICIENT_LABEL}{_NAMED_PARTICLE})?(?:각각\s*|모두\s*)?{_PERCENT}(?={_DELTA_END})')
_BUDGET_PERCENT=re.compile(rf'(?:총\s*예산|예산(?:\s*한도)?|가용\s*예산){_SEP}{_PERCENT}(?={_DELTA_END})')
_UNBOUND_RATIO=re.compile(r'(?<![가-힣])(?:절반|반|(?:두|세)\s*배)\s*으?로(?![가-힣])')
_UNSPECIFIED_EFFECT=re.compile(rf'{_COEFFICIENT_LABEL}{_NAMED_PARTICLE}{_PERCENT}(?={_DELTA_END})')
_EDIT_REFERENCE_BREAK=re.compile(r'[;!?\n]|(?<!\d)\.|\.(?!\d)|,(?!\d)|(?<!\d),|(?<=고)\s+|\s+(?:그리고|이어서)\s+')
_DIFFERENT_CASE=re.compile(r'새\s*(?:대화|분석|사례)|별개\s*(?:질문|분석|사례)|다른\s*(?:지역|사업|후보|장치|시설|차량)')
_REFERENCE_CONFLICT=re.compile(r'대신|말고|아니[라면]|(?:새|신규)\s*(?:후보|장치|시설|사업)|(?:바꾸|늘리|줄이)지\s*(?:말|않)')
_REFERENCE_CAPACITY=re.compile(rf'(?:설치\s*(?:가용\s*(?:수량|물량)|가능한?\s*(?:곳|사업장|수량|물량))|'
                               rf'{_CAPACITY_LABEL}|최대){_NAMED_PARTICLE}(?P<count>{_COUNT})\s*(?P<unit>{_UNIT})(?![A-Za-z0-9])')
_REFERENCE_SET=re.compile(r'\s*으?로\s*(?:바꾸|바꿔|정하|정해|변경하|변경해|수정하|수정해|맞추|맞춰|제한하|제한해|'
                          rf'적용하|적용해|가정하|가정해|해\s*줘|해\s*주세요|{_INCREASE}|{_DECREASE})')
_REFERENCE_CAP=re.compile(r'\s*(?:까지만|까지로)(?![가-힣])')
_ABSOLUTE_REPLY_TAIL=r'\s*(?:으?로\s*)?(?:입니다|이에요|예요|이요|요|해\s*주세요|해\s*줘)?\s*[.!?]?$'
_AMOUNT_REPLY=re.compile(rf'^(?:(?P<price>{_PRICE_LABEL}){_NAMED_PARTICLE})?(?:{_EACH})?'
                         rf'{_MONEY}(?:\s*/\s*(?P<per>{_UNIT}))?{_ABSOLUTE_REPLY_TAIL}')
_CAPACITY_REPLY=re.compile(rf'^(?:{_CAPACITY_LABEL}{_NAMED_PARTICLE})?(?P<count>{_COUNT})\s*(?P<unit>{_UNIT}){_ABSOLUTE_REPLY_TAIL}')
_YEARS_REPLY=re.compile(rf'^(?P<count>{_COUNT})\s*년{_ABSOLUTE_REPLY_TAIL}')
_MASS_REPLY=re.compile(rf'^(?:{_COEFFICIENT_LABEL}{_NAMED_PARTICLE})?(?:{_EACH})?'
                       rf'{_VALUE}\s*(?P<unit>kg|㎏|톤|t)(?:\s*/\s*(?P<per>{_UNIT}))?{_ABSOLUTE_REPLY_TAIL}',re.I)
_AVERAGE_AMOUNT_REPLY=re.compile(rf'{_EFFECT.pattern}{RATE_DENOMINATOR.pattern}{_ABSOLUTE_REPLY_TAIL}',re.I)
_CONFIRM_BOUNDARY=re.compile(r'\s*(?:[!?;\n。！？]|(?<!\d)\.|\.(?!\d)|,(?!\d))\s*'
                             r'|(?:으로|로)\s*(?:하되|하고)\s+|(?:이고|이며)(?:\s*,\s*|\s+)|(?<=까지)\s+쓰고\s+'
                             r'|(?<=확보했|마련했)고\s+|(?<=금지)하고\s+')
_BUDGET_LINK=re.compile(rf'\s*에\s+(?=(?:{_PRICE_LABEL}|{_CAPACITY_LABEL}|{_COEFFICIENT_LABEL}|{_EACH}|각각|따로|별도|{_SPEC.pattern}))',re.I)
_SEPARATE_REPLY=re.compile(r'(?:각각|따로|별도)(?:\s*(?:계산|비교|보여\s*주|보여\s*줘|봐\s*줘)(?:해\s*줘|해\s*주세요)?)?')
NEW=re.compile(r'새\s*질문|처음부터')
FOLLOW=re.compile(r'목표|예산|지출|기간|기준|비용|후보|필수|포함|최대|상한|감축|사업장|다시\s*계산|근거|중복|겹',re.I)


def topics(text):
    return [(key,match[0]) for key,pattern in _TYPES.items() if (match:=re.search(pattern,text))]


def starts(text):
    opening=_HEADER.split(text,maxsplit=1)[0]
    return len(topics(opening))>=2 and bool(_MIN.search(opening) and len(list(_SPEC.finditer(opening)))>=2
           or _SITE.search(opening) or _REVIEW.search(opening) or _TRADE.search(opening))


def _menu_markers(text,known):
    registered={''.join(name.split()) for name in known}
    return [marker for marker in _HEADER.finditer(text)
            if not (marker['head'].endswith('는') and ''.join((marker['sector']+marker['name']).split()) in registered)]


def has_menu(text,known=()):
    return bool(_menu_markers(text,known))


def label(key):
    if key.startswith(AVERAGE_TARGET_PREFIX):
        return key.split(':',1)[1]+' 연평균 최소 감축 목표(kg/년)'
    if key.startswith('candidate:'):
        _,name,field=key.split(':')
        if field.startswith('source_'):
            return name+' '+field.removeprefix('source_')+' 계수 출처'
        detail={'sector':'정책 종류','cost':'단위 비용(원)','capacity':'가능 수량','unit':'실행 단위',
                'effect_basis':'감축계수 기간','evidence':'계수 유형','source':'제시 자료'}
        return name+' '+detail.get(field,field+' 직접 감축(kg/단위)')
    if key.startswith('target:'):
        return key.split(':')[1]+' 최소 감축 목표(kg)'
    if key.startswith('floor:'):
        return key.split(':')[1]+' 필수 실행량'
    if key.startswith('required:'):
        return SECTORS[key.split(':')[1]]+' 필수 후보 이름 확인'
    if key.startswith('topic:'):
        return SECTORS[key.split(':')[1]]+' 후보 검토'
    return {'budget':'예산(원)','budget_cases':'비교할 예산 상한들(원)','budget_min':'최소 지출(원)','budget_relation':'예산 상한 적용 방식',
            'budget_min_relation':'지출 하한 적용 방식','years':'공통 평가 기간(년)','site_cap':'사업장 수 상한', 'scope':'비용 범위',
            'review':'후보별 계수 출처 보기','trade':'동시 목표와 물질별 감축 최대 비교',
            'partial_menu':'입력한 후보만 비교','overlap':'후보의 배출원 중복 여부','region_name':'평가 지역',
            'keep_budget':'앞서 정한 예산 금액 유지','decision':'조합을 고르는 기준'}.get(key,key)


def _kg(raw):
    return None if raw['unknown'] else number_value(raw['value'])*(1000 if raw['unit'].lower() in ('t','톤') else 1)


def coefficient_slot(work):
    mode,foci=decision_parts(work['decision'])
    count={'separate':len(foci),'compare':len(foci)+1}.get(mode,1)
    gaps={(name,detail) for plan in work['plans'][:count] for name,steps in plan['blocking'].items() for detail in steps}
    if len(gaps)==1:
        (name,detail),=gaps
        if detail.endswith(' 계수'):
            pollutant=detail.removesuffix(' 계수')
            return f'candidate:{name}:{pollutant}',work['rows'][name].get('unit')
    return None


def short_coefficient(text):
    return SHORT_COEFFICIENT.fullmatch(text) or _MASS_REPLY.fullmatch(text)


def confirmation_boundaries(text):
    """Split connected replies at complete conditions, preserving quoted spans."""
    species=list(_SPEC.finditer(text))
    list_commas={(left.end(),right.start()) for left,right in zip(species,species[1:])
                 if re.fullmatch(r'\s*,\s*',text[left.end():right.start()])}
    limit_spans=[(raw.start(),cases[1]) for raw in _BUDGET.finditer(text) if (cases:=_budget_cases(text,raw))]
    limit_spans.extend(span for _,_,spans,_ in limit_declarations(text) for span in spans)
    limit_spans.extend(span for _,span,_,_ in framed_targets(text))
    stops={raw.span() for raw in _CONFIRM_BOUNDARY.finditer(text)
           if raw.span() not in list_commas and not any(start<=raw.start()<end for start,end in limit_spans)}
    stops.update(link.span() for raw in _BUDGET.finditer(text) if (link:=_BUDGET_LINK.match(text,raw.end())))
    return sorted(stops)


def separate_reply_species(text):
    """Return the pollutants the user explicitly asked to compare separately."""
    species=list(_SPEC.finditer(text))
    if species:
        if (len(species)<2 or species[0].start()!=0 or any(
                not _SPECIES_JOIN.fullmatch(text[left.end():right.start()]) for left,right in zip(species,species[1:]))):
            return None
        text=text[species[-1].end():].strip()
        text=re.sub(r'^(?:은|는|을|를)\s*','',text)
    if _SEPARATE_REPLY.fullmatch(text):
        return tuple(dict.fromkeys(raw.lastgroup.replace('_','.') for raw in species))
    return None


def _confirmed_value(key,value,text):
    return dict(key=key,label=label(key),value=value,quote=text)


def coefficient_answer(key,unit,raw,text):
    source=raw.groupdict()
    if any(_execution_unit(source.get(role)) not in (None,unit) for role in ('each','per')):
        return None
    if source.get('unknown'):
        return _confirmed_value(key,None,text)
    value=number_value(raw['value'])
    if raw['unit'].lower() not in ('t','톤'):
        return _confirmed_value(key,value,text)
    return {**_confirmed_value(key,value*1000,text),'unit':f'kg/{unit}',
            'conversion':dict(value=value,unit=f'톤/{unit}',factor=1000)}


def _money(raw):
    return number_value(raw['value'])*(1e8 if raw['currency']=='억' else 1)


def _budget_cases(text,raw):
    if '예산' not in raw['budget_label'] or raw['budget_label'].endswith(('하한','범위')):
        return None
    if (comma:=_MONEY_LIST_COMMA.search(text,raw.start(),raw.end())) and (first:=_BUDGET.match(text,raw.start(),comma.start())):
        raw=first
    amounts=[_money(raw)]
    end=raw.end()
    disjunction=False
    while True:
        comma=_MONEY_LIST_COMMA.search(text,end+1)
        if not (item:=_BUDGET_CASE_NEXT.match(text,end,comma.start() if comma else len(text))):
            break
        amounts.append(_money(item))
        end=item.end()
        disjunction |= item['link'] in ('또는','혹은','이나','나')
    if len(amounts)==1:
        return None
    tail=_BUDGET_CASE_TAIL.sub('',text[end:],count=1)
    if _SPEND_BOUND.match(text,end) or _BUDGET_ROLE.match(text,end) or _NEGATED_BOUND.match(tail):
        return None
    compared=(not _SINGLE_BUDGET_CASE.match(tail) and (not disjunction or separate_limit_cases(text[end:]))
              and bool(_BUDGET_CASE_INTENT.search(tail) or _BUDGET_CASE_INTENT.search(text,0,raw.start())))
    return [int(value) if float(value).is_integer() else value for value in amounts],end,compared


def _count(raw):
    return _NATIVE[raw] if raw in _NATIVE else number_value(raw)


def _named_parts(text,known,*,subject=None):
    if not known:
        return
    by_compact={}
    for name in known:
        by_compact.setdefault(''.join(name.split()),[]).append(name)
    patterns=[re.escape(name) for name in sorted(known,key=lambda value:(-len(value),value))]
    patterns.extend(r'[ \t]*'.join(map(re.escape,name)) for name in sorted(by_compact,key=len,reverse=True)
                    if len(by_compact[name])==1)
    names='|'.join(patterns)
    anchored=re.compile(rf'(?<![가-힣A-Za-z0-9])(?P<name>{names})'
                        r'(?=$|[\s.,;:!?·]|(?:의|은|는|이|가|을|를|만|도)(?=$|[\s.,;:!?]))')
    mentions=[]
    for match in anchored.finditer(text):
        raw=match['name']
        name=raw if raw in known else by_compact[''.join(raw.split())][0]
        mentions.append((name,*match.span()))
    field_start=re.match(rf'(?:{_PRICE_LABEL}|{_CAPACITY_LABEL}|최대|(?:{_UNIT})당|단위당)',text)
    if subject in known and (field_start or _SPEC.match(text)) and (not mentions or mentions[0][1]>0):
        mentions.insert(0,(subject,0,0))
    for index,(name,start,offset) in enumerate(mentions):
        end=mentions[index+1][1] if index+1<len(mentions) else len(text)
        for pattern in (_GLOBAL_EDIT,_CLAUSE_END):
            if boundary:=pattern.search(text,offset,end):
                end=boundary.start()
        if start!=offset or end>offset:
            yield name,start,offset,text[offset:end]


def candidate_followup(text,known):
    if NEW.search(text) or _DIFFERENT_CASE.search(text):
        return False
    return any(_NAMED_SIGNAL.search(tail) and (_DIGITS.search(tail) or '미확보' in tail
                                             or _NATIVE_QTY.search(tail) or _UNBOUND_RATIO.search(tail))
               for _,_,_,tail in _named_parts(text,known))


def amendment_answer(key,text,known):
    """Bind a standalone value only to the field a draft is currently asking for."""
    if key in SPEND_RELATIONS:
        if (raw:=_AMOUNT_REPLY.fullmatch(text)) and not any(raw[key] for key in ('price','each','per')):
            return _confirmed_value(key,_money(raw),text)
        return None
    if key=='years':
        raw=_YEARS_REPLY.fullmatch(text)
        return _confirmed_value(key,_count(raw['count']),text) if raw else None
    if key.startswith(('target:',AVERAGE_TARGET_PREFIX)):
        if (key.startswith(AVERAGE_TARGET_PREFIX) and (rate:=_AVERAGE_AMOUNT_REPLY.fullmatch(text))
                and not rate['unknown']):
            return _confirmed_value(key,_kg(rate),text)
        tonnes=reduction_limit_reply(text)
        return _confirmed_value(key,tonnes*1000,text) if tonnes is not None else None
    _,name,slot=key.split(':',2)
    row=known[name]
    unit=row.get('unit') or SECTOR_UNITS.get(row['sector'])
    if slot=='capacity':
        if (raw:=_CAPACITY_REPLY.fullmatch(text)) and _execution_unit(raw['unit'])==unit:
            return _confirmed_value(key,_count(raw['count']),text)
    elif slot=='cost':
        if (raw:=_AMOUNT_REPLY.fullmatch(text)) and all(_execution_unit(raw[key]) in (None,unit) for key in ('each','per')):
            return _confirmed_value(key,_money(raw),text)
    elif raw:=_MASS_REPLY.fullmatch(text):
        return coefficient_answer(key,unit,raw,text)
    return None


def is_amendment_amount(text):
    return reduction_limit_reply(text) is not None or any(
        pattern.fullmatch(text) for pattern in (_AMOUNT_REPLY,_CAPACITY_REPLY,_MASS_REPLY,_YEARS_REPLY,_AVERAGE_AMOUNT_REPLY))


def _execution_unit(unit):
    return '곳' if unit=='개소' else unit


def _calculate_edit(key,old,operand,*,percent,unit):
    action='scale' if percent else 'offset'
    amount=1+Decimal(str(operand))/100 if percent else Decimal(str(operand))
    slot=key.rsplit(':',1)[-1]
    integer=slot in ('budget','cost','capacity')
    if old is None or percent and old<=0:
        raise ValueError(label(key)+'의 현재 기준값이나 변경 후 최종값을 알려주세요.')
    typed=Field(key,label(key),'',kind='integer' if integer else 'number')
    value=Operation(action,str(amount),'',(key,)).value(typed,old)
    if integer and value < (1 if slot=='cost' else 0):
        raise ValueError(label(key)+'의 적용 범위에 맞는 최종값을 알려주세요.')
    return value,dict(action=action,base=old,operand=float(amount),unit=unit)


def _binding_options(known,base,pairs,value,quote,*,percent=False,absolute=False,tonnes=None):
    choices={}
    for name,slot in pairs:
        key=f'candidate:{name}:{slot}'
        row=known[name]
        unit=row.get('unit') or SECTOR_UNITS.get(row['sector'])
        if not unit:
            continue
        suffix={'cost':f'원/{unit}','capacity':unit}.get(slot,f'kg/{unit}')
        item=dict(key=key,label=label(key),value=value,quote=quote,unit=suffix)
        if tonnes is not None:
            item['conversion']=dict(value=tonnes,unit=f'톤/{unit}',factor=1000)
        if not absolute:
            try:
                final,operation=_calculate_edit(key,base.get(key),value,percent=percent,unit=suffix)
            except ValueError:
                continue
            item.update(value=final,operation=operation)
        choices[key]=item
    return choices


def _species_heads(text):
    """Keep coordinated pollutant names attached to the number after the list."""
    mentions=list(_SPEC.finditer(text))
    first=0
    alternative=False
    for index,species in enumerate(mentions):
        if index:
            join=text[mentions[index-1].end():species.start()]
            if _SPECIES_ALT.fullmatch(join):
                alternative=True
            elif not _SPECIES_JOIN.fullmatch(join):
                first=index
                alternative=False
        slots=tuple(dict.fromkeys(item.lastgroup.replace('_','.') for item in mentions[first:index+1]))
        yield mentions[first].start(),species.end(),slots,alternative


def _reference_amounts(text):
    for anchor,end,slots,alternative in _species_heads(text):
        if alternative:
            continue
        if (mass:=_EDIT_EFFECT.match(text,end)) and not mass['unknown']:
            units={_execution_unit(token) for token in (mass['each'],mass['per']) if token}
            if len(units)==1:
                tonnes=number_value(mass['value']) if mass['unit'].lower() in ('t','톤') else None
                yield anchor,mass.end(),slots,units.pop(),_kg(mass),tonnes,False
        elif ratio:=_EFFECT_PERCENT.match(text,end):
            yield anchor,ratio.end(),slots,None,number_value(ratio['percent']),None,True
    for cost in _EDIT_COST.finditer(text):
        units={_execution_unit(token) for token in (cost['each'],cost['per']) if token}
        if len(units)==1:
            yield cost.start(),cost.end(),('cost',),units.pop(),_money(cost),None,False
    for cap in _REFERENCE_CAPACITY.finditer(text):
        yield cap.start(),cap.end(),('capacity',),_execution_unit(cap['unit']),_count(cap['count']),None,False
    for ratio in _CANDIDATE_PERCENT.finditer(text):
        slot='cost' if re.fullmatch(_PRICE_LABEL,ratio['label']) else 'capacity'
        yield ratio.start(),ratio.end(),(slot,),None,number_value(ratio['percent']),None,True


def unbound_references(text,known,base,*,subject=None):
    """Find references with an explicit field, compatible unit and edit in the original text."""
    if NEW.search(text) or _DIFFERENT_CASE.search(text):
        return
    mentions=list(_named_parts(text,known,subject=subject))
    site_limits=[raw.span() for raw in _SITE.finditer(text)]
    for anchor,amount_end,slots,unit,value,tonnes,percent in sorted(_reference_amounts(text),key=lambda row:row[0]):
        slot=slots[0]
        if slot=='capacity' and any(first<=anchor<last for first,last in site_limits):
            continue
        direction=_DELTA.match(text,amount_end)
        assignment=_REFERENCE_SET.match(text,amount_end) or (slot=='capacity' and _REFERENCE_CAP.match(text,amount_end))
        action=direction or assignment
        if (not action or _NEGATED_EDIT.match(text,amount_end) or _DELTA_NEGATED.match(text,action.end())
                or direction and (direction['approx'] or value<0)
                or slot=='cost' and assignment and value<=0
                or slot=='capacity' and not percent and (int(value)!=value or assignment and value<0)
                or percent and (not direction or direction['down'] and value>100)
                or re.match(r'\s*/', text[action.end():])):
            continue
        stop=action.end()
        start=max((marker.end() for marker in _EDIT_REFERENCE_BREAK.finditer(text,0,anchor)),default=0)
        reference=text[start:anchor].strip()
        if (not re.fullmatch(r'[가-힣A-Za-z][가-힣A-Za-z \t·_-]{1,47}',reference)
                or _REFERENCE_CONFLICT.search(text[start:stop])
                or _SPEC.search(reference)
                or re.search(r'연간|기간\s*(?:누적|합계)|목표\s*|하한|기준\s*값',reference)
                or any(begin>=start and end<=anchor for _,begin,end,_ in mentions)):
            continue
        eligible=[name for name,row in known.items()
                  if unit is None or (row.get('unit') or SECTOR_UNITS.get(row['sector']))==unit]
        quote=text[start:stop].strip()
        operand=-value if direction and direction['down'] else value
        choices=[_binding_options(known,base,[(name,field) for name in eligible],operand,quote,
                                  absolute=not direction,percent=percent,tonnes=tonnes if not direction else None)
                 for field in slots]
        if all(choices):
            for options in choices:
                yield start,stop,reference,options


def _park_references(text,references,recheck,used):
    """Confirm identical descriptions once when their fields share eligible candidates."""
    by_reference={}
    for start,end,reference,options in references:
        by_reference.setdefault(reference,[]).append((start,end,options))

    def park(reference,start,end,options,linked=None):
        binding=dict(kind='candidate',reference=reference,options=options)
        if linked:
            binding['linked']=linked
        recheck(f'binding:{text[start:end].strip()}',f'“{reference}”는 현재 등록된 어느 후보인가요?',start,end,(start,end),
                binding=binding)

    for reference,group in by_reference.items():
        candidates=[{key.split(':',2)[1]:item for key,item in options.items()} for _,_,options in group]
        shared=set(candidates[0]).intersection(*candidates[1:])
        if not shared and len({(start,end) for start,end,_ in group})<len(group):
            raise ValueError(f'“{reference}”의 물질별 기준값을 모두 확인할 수 있는 후보를 알려주세요.')
        if len(group)==1 or not shared:
            for start,end,options in group:
                park(reference,start,end,options)
            continue
        start,end,_=group[0]
        options={item['key']:item for name,item in candidates[0].items() if name in shared}
        linked={item['key']:[later[name] for later in candidates[1:]] for name,item in candidates[0].items() if name in shared}
        park(reference,start,end,options,linked)
        used.extend((start,end) for start,end,_ in group[1:])


def _named_updates(text,known,put,used,recheck,base,references,*,subject=None):
    def reserved(coverage):
        return any(begin<=coverage[0] and coverage[1]<=finish for begin,finish,_,_ in references)

    for name,start,offset,part in _named_parts(text,known,subject=subject):
        used.append((start,offset))
        row=known[name]
        unit=row.get('unit') or SECTOR_UNITS.get(row['sector'])
        prefix=f'candidate:{name}:'

        def edit(slot,value,first,end,each=None,*,per=None,percent=False):
            key=prefix+slot
            direction=_DELTA.match(part,end)
            stop=direction.end() if direction else end
            coverage=(offset+first,offset+stop)
            if reserved(coverage):
                return False
            if _NEGATED_EDIT.match(part,end) or direction and _DELTA_NEGATED.match(part,stop):
                used.append(coverage)
                return False
            prompt=None
            if unit and any(_execution_unit(token) not in (None,unit) for token in (each,per)):
                prompt=f'{name}의 실행 단위는 {unit}입니다. {label(key)}의 최종값과 단위를 확인해 주세요.'
            elif re.match(r'\s*(?:/|당|마다)',part[end:]):
                prompt=f'{label(key)}의 적용 단위와 기간을 확인해 주세요.'
            elif _OTHER_BOUND.match(part[end:]) or (not direction and _NOT_NEW_VALUE.match(part,end)):
                prompt=f'{label(key)}에 적용할 최종값 하나와 단위를 알려주세요.'
            details=None
            if direction and not prompt:
                suffix={'cost':f'원/{unit}','capacity':unit}.get(slot,f'kg/{unit}')
                try:
                    if not unit or value is None or value<0 or direction['approx'] or re.search(r'연간|기간\s*누적',part[:first]):
                        raise ValueError(f'{label(key)}의 적용 단위와 최종값을 알려주세요.')
                    value,details=_calculate_edit(key,base.get(key),value if direction['up'] else -value,
                                                  percent=percent,unit=suffix)
                except ValueError as error:
                    prompt=str(error)
            if prompt:
                recheck(key,prompt,start,offset+stop,coverage)
                return False
            put(key,value,start,offset+stop,coverage=coverage,operation=details)
            return True

        for raw in _EDIT_COST.finditer(part):
            edit('cost',_money(raw),*raw.span(),raw['each'],per=raw['per'])
        for raw in (*_CAPACITY.finditer(part),*_EDIT_CAP.finditer(part)):
            applied=edit('capacity',_count(raw['count']),*raw.span(),raw['unit'])
            if applied and 'unit' not in row:
                put(prefix+'unit','곳' if raw['unit']=='개소' else raw['unit'],start,offset+raw.end(),
                    coverage=(offset+raw.start(),offset+raw.end()))
        for raw in _CAPACITY_DELTA.finditer(part):
            if (raw['label'] or re.fullmatch(_NAMED_PARTICLE,part[:raw.start()])) and not any(
                    begin<=offset+raw.start() and offset+raw.end()<=end for begin,end in used):
                edit('capacity',_count(raw['count']),*raw.span(),raw['unit'])
        for raw in _CANDIDATE_PERCENT.finditer(part):
            slot='cost' if re.fullmatch(_PRICE_LABEL,raw['label']) else 'capacity'
            edit(slot,number_value(raw['percent']),*raw.span(),percent=True)
        for anchor,end,slots,alternative in _species_heads(part):
            if raw:=_EDIT_EFFECT.match(part,end):
                if alternative:
                    raise ValueError(f'{name}에서 바꿀 물질을 하나로 정하거나 모두에 적용할지 알려주세요.')
                for slot in slots:
                    edit(slot,_kg(raw),anchor,raw.end(),raw['each'],per=raw['per'])
            elif raw:=_EFFECT_PERCENT.match(part,end):
                if alternative:
                    raise ValueError(f'{name}에서 바꿀 물질을 하나로 정하거나 모두에 적용할지 알려주세요.')
                for slot in slots:
                    edit(slot,number_value(raw['percent']),anchor,raw.end(),percent=True)
        for raw in _UNSPECIFIED_EFFECT.finditer(part):
            direction=_DELTA.match(part,raw.end())
            coverage=(offset+raw.start(),offset+direction.end())
            if reserved(coverage) or any(begin<=coverage[0] and coverage[1]<=end for begin,end in used):
                continue
            if _DELTA_NEGATED.match(part,direction.end()):
                used.append(coverage)
                continue
            pct=number_value(raw['percent'])*(1 if direction['up'] else -1)
            quote=text[start:coverage[1]].strip()
            options=_binding_options(known,base,[(name,slot) for slot in row['effects']],pct,quote,percent=True)
            if not options or pct< -100 or re.search(r'연간|기간\s*누적',part[:raw.start()]):
                raise ValueError(f'{name}에서 변경할 물질과 적용할 최종값을 알려주세요.')
            recheck(f'binding:{quote}',f'{name}에서 어느 물질의 감축계수를 바꿀까요?',start,coverage[1],coverage,
                    binding=dict(kind='species',options=options))
        for raw in _UNBOUND_RATIO.finditer(part):
            if _NEGATED_EDIT.match(part,raw.end()):
                continue
            targets=[(match.end(),slot) for pattern,slot in ((_PRICE_LABEL,'cost'),(_CAPACITY_LABEL,'capacity'))
                     for match in re.finditer(pattern,part[:raw.start()])]
            targets.extend((item.end(),item.lastgroup.replace('_','.')) for item in _SPEC.finditer(part[:raw.start()]))
            if not targets:
                raise ValueError(f'{name}에서 비율을 적용할 조건과 최종값을 알려주세요.')
            first,slot=max(targets)
            key=prefix+slot
            coverage=(offset+raw.start(),offset+raw.end())
            operand=100 if '두' in raw[0] else 200 if '세' in raw[0] else -50
            suffix={'cost':f'원/{unit}','capacity':unit}.get(slot,f'kg/{unit}')
            try:
                if (not unit or not re.fullmatch(_NAMED_PARTICLE,part[first:raw.start()])
                        or re.search(r'연간|기간\s*누적',part[:first])
                        or (direction:=_DELTA.match(part,raw.end())) and bool(direction['up'])!=(operand>0)):
                    raise ValueError(f'{label(key)}에 적용할 최종값과 단위를 알려주세요.')
                value,details=_calculate_edit(key,base.get(key),operand,percent=True,unit=suffix)
            except ValueError as error:
                recheck(key,str(error),start,offset+raw.end(),coverage)
            else:
                put(key,value,start,offset+raw.end(),coverage=coverage,operation=details)


def _effects(text):
    for species in _SPEC.finditer(text):
        raw=_EFFECT.match(text,species.end())
        if raw:
            yield species.lastgroup.replace('_','.'),raw,species.start()


def _checked(text,end):
    if _OTHER_BOUND.match(text[end:]):
        raise ValueError('범위나 상한이 섞여 있습니다. 계산에 적용할 값과 조건을 항목마다 하나씩 알려주세요.')


def _decision(header):
    mentions=list(_SPEC.finditer(header))
    maxima=[]
    for index,mention in enumerate(mentions):
        raw=_MAXIMIZE.match(header,mention.end())
        if raw is None or _OLD_GOAL.match(header,raw.end()):
            continue
        first=index
        while first and _SPECIES_JOIN.fullmatch(header[mentions[first-1].end():mentions[first].start()]):
            first-=1
        maxima.extend((item.lastgroup.replace('_','.'),item.start(),raw.end()) for item in mentions[first:index+1])
    costs=[raw for raw in _MIN_COST.finditer(header) if not _OLD_GOAL.match(header,raw.end())]
    if not maxima and not costs:
        return None
    priorities=list(dict.fromkeys(item[0] for item in maxima))
    if len(priorities)>1:
        if len(priorities)>4:
            raise ValueError('최대 감축안을 비교할 물질을 네 가지까지 알려주세요.')
        start=min(start for _,start,_ in maxima)
        end=max(end for _,_,end in maxima)
        separate=(_SEPARATE_OBJECTIVES.search(header,start,end) or _SEPARATE_AFTER.match(header,end)
                  or re.search(r'(?:각각|따로)\s*$',header[:start]))
        if separate:
            if costs and _SEPARATE.search(header):
                return 'decision','compare:'+','.join(priorities),min(start,costs[-1].start()),max(end,costs[-1].end())
            after=_SEPARATE_AFTER.match(header,end)
            return 'decision','separate:'+','.join(priorities),start,after.end() if after else end
    if len(priorities)>1 or maxima and costs and not _SEPARATE.search(header):
        values=[f'max:{item}' for item in priorities]+(['min_cost'] if costs else [])
        values.append(('compare:' if costs else 'separate:')+','.join(priorities))
        ranges=[(start,end) for _,start,end in maxima]+[raw.span() for raw in costs]
        return 'decision_options',values,min(start for start,_ in ranges),max(end for _,end in ranges)
    if not maxima:
        return 'decision','min_cost',*costs[-1].span()
    species,start,end=maxima[-1]
    if costs:
        return 'decision','compare:'+species,min(start,costs[-1].start()),max(end,costs[-1].end())
    return 'decision','max:'+species,start,end


def decision_label(value):
    if value=='min_cost':
        return '최소비용'
    mode,_,species=value.partition(':')
    names='·'.join(species.split(','))
    if mode=='compare':
        return f'{names} 최대 감축안과 최소비용안 각각'
    return f'{names} 각각 최대 감축' if mode=='separate' else f'{names} 최대 감축'


def extract(text,known,*,opening=False,continuing=False,base=None,reviews=None,subject=None):
    items,used={},[]
    base=base or {}

    def recheck(key,prompt,start,end,coverage,*,binding=None,limit_options=None,basis_recheck=False,basis_amount=None):
        if reviews is None:
            raise ValueError(prompt)
        used.append(coverage)
        items.pop(key,None)
        reviews[key]=dict(prompt=prompt,quote=text[start:end].strip())
        if binding:
            reviews[key]['binding']=binding
        if limit_options:
            reviews[key]['limit_options']=limit_options
        if basis_recheck:
            reviews[key]['basis_recheck']=True
        if basis_amount is not None:
            reviews[key]['basis_amount']=basis_amount

    def put(key,value,start,end,*,coverage=None,operation=None):
        if reviews is not None and key in reviews:
            used.append(coverage or (start,end))
            return
        if key in items and value!=items[key]['value']:
            if reviews is not None and (key.startswith('candidate:') or key in SPEND_RELATIONS):
                first=items[key]['quote']
                recheck(key,label(key)+'의 값이 둘입니다. 최종값 하나를 알려주세요.',start,end,coverage or (start,end))
                reviews[key]['quote']=first+' / '+reviews[key]['quote']
                return
            raise ValueError(label(key)+'에 사용할 조건 하나를 알려주세요.')
        items[key]=dict(key=key,label=label(key),value=value,quote=text[start:end].strip())
        if operation:
            items[key]['operation']=operation
        if key not in ('decision','decision_options'):
            used.append(coverage or (start,end))

    def budget_edit(raw,value,*,percent=False):
        start,end=raw.span()
        direction=_DELTA.match(header,end)
        if _NEGATED_EDIT.match(header,end) or direction and _DELTA_NEGATED.match(header,direction.end()):
            used.append((start,direction.end() if direction else end))
            return
        if direction:
            end=direction.end()
            if base.get('budget_cases'):
                recheck('budget','새로 비교할 예산 금액들이나 적용할 단일 예산을 알려주세요.',start,end,(start,end))
                return
            try:
                if value<0 or direction['approx']:
                    raise ValueError('총예산의 증감 방향과 변경 후 금액을 확인해 주세요.')
                value,details=_calculate_edit('budget',base.get('budget'),value if direction['up'] else -value,
                                              percent=percent,unit='원')
            except ValueError as error:
                recheck('budget',str(error),start,end,(start,end))
                return
            put('budget',value,start,end,operation=details)
        elif _NOT_NEW_VALUE.match(header,end):
            recheck('budget','변경 후 총예산을 알려주세요.',start,end,(start,end))
        else:
            _checked(header,end)
            put('budget',value,start,end)

    def spending_basis_needs_review(raw,key):
        if not (role:=_BUDGET_ROLE.match(header,raw.end())):
            return False
        prompt=('예산은 선택한 기간 전체의 합계로 알려주세요.' if role['unit']
                else '지출 조건을 금액과 함께 “이상”, “초과”, “이하” 또는 “미만”으로 알려주세요.')
        recheck(key,prompt,raw.start(),role.end(),(raw.start(),role.end()))
        return True

    def declared_bound(raw,bound,*,implied=None):
        key,relation=_SPEND_BOUND_KEYS[bound[1]] if bound else implied
        start,end=raw.start(),bound.end() if bound else raw.end()
        if spending_basis_needs_review(raw,key):
            return None
        prohibition=_PROHIBITED_BOUND.match(header,end) if bound else None
        if prohibition and not _NEGATED_BOUND.match(header,prohibition.end()):
            key,relation=_SPEND_COMPLEMENT[relation]
            end=prohibition.end()
        elif _NEGATED_BOUND.match(header,end):
            recheck('budget','최종적으로 적용할 예산 상한과 금액을 알려주세요.',start,end,(start,end))
            return None
        if implied and key!=implied[0]:
            recheck('budget','최종적으로 적용할 예산 상한과 금액을 알려주세요.',start,end,(start,end))
            return None
        if key=='budget_min' and not implied and _AVAILABLE_BUDGET.match(header,end):
            recheck('budget','확보하신 예산 중 이번 계산에 적용할 지출 상한을 알려주세요.',start,end,(start,end))
            return None
        put(key,_money(raw),start,end)
        put(SPEND_RELATIONS[key][0],relation,start,end)
        return key

    def declared_budget(raw):
        end=raw.end()
        wording=raw['budget_label']
        implied=(('budget_min','ge') if '하한' in wording or wording.startswith('최소') else
                 ('budget','le') if wording.endswith(('한도','상한')) else None)
        if spending_basis_needs_review(raw,implied[0] if implied else 'budget'):
            return
        bound=_SPEND_BOUND.match(header,end)
        if not bound and (unresolved:=re.match(r'\s*(?:이상|초과|미만|이하|이내)',header[end:])):
            stop=end+unresolved.end()
            recheck(implied[0] if implied else 'budget','최종적으로 적용할 예산 경계와 금액을 알려주세요.',
                    raw.start(),stop,(raw.start(),stop))
            return
        if not bound and not implied and (second:=_SPOKEN_SPEND_RANGE.match(header,end) or _SPEND_RANGE.match(header,end)):
            if spending_basis_needs_review(second,'budget'):
                used.append(raw.span())
                return
            upper=_SPEND_BOUND.match(header,second.end())
            stop=upper.end() if upper else second.end()
            if _NEGATED_BOUND.match(header,stop) or upper and _SPEND_BOUND_KEYS[upper[1]][0]!='budget':
                recheck('budget','최종적으로 적용할 예산 범위를 알려주세요.',raw.start(),stop,(raw.start(),stop))
                return
            declared_bound(raw,None,implied=('budget_min','ge'))
            declared_bound(second,upper,implied=('budget','le'))
        elif bound or implied and implied[0]=='budget_min':
            key=declared_bound(raw,bound,implied=implied)
            if key=='budget_min' and bound and (second:=_SECOND_SPEND_BOUND.match(header,bound.end())):
                declared_bound(second,_SPEND_BOUND.match(header,second.end()),implied=('budget','le'))
        elif continuing:
            budget_edit(raw,_money(raw))
        else:
            _checked(header,end)
            put('budget',_money(raw),*raw.span())

    markers=_menu_markers(text,known)
    header_end=markers[0].start('head') if markers else len(text)
    header=text[:header_end]
    budget_spans=[]
    for span,values in shared_budget_limits(header):
        start,end=span
        budget_spans.append(span)
        boundary=_SPEND_BOUND.match(header,end)
        other_basis=_BUDGET_ROLE.match(header,end)
        won=[amount*1_000_000 for amount in values if amount is not None]
        amounts=[round(amount) for amount in won] if len(won)==len(values) and all(map(isfinite,won)) else []
        if amounts and len(set(amounts))>1 and separate_limit_cases(header[end:]) and not (boundary or other_basis):
            put('budget_cases',amounts,start,end)
        elif amounts and len(set(amounts))==1 and not (boundary or other_basis):
            put('budget',amounts[0],start,end)
        else:
            prompt=_BUDGET_CHOICE if amounts else '비교할 예산을 각 금액의 단위까지 적어 주세요.'
            recheck('budget',prompt,start,end,span,limit_options=amounts if not (boundary or other_basis) else None)

    periods_and_goals={}
    candidate_parts=[(offset,offset+len(part)) for _,_,offset,part in _named_parts(header,known,subject=subject)]
    for species,span,amounts,frame in framed_targets(header):
        start,end=span
        if any(first<=start<last for first,last in candidate_parts):
            continue
        key='target:'+species
        periods_and_goals.setdefault(key,[]).append(span)
        if frame in ('cumulative','average'):
            field=AVERAGE_TARGET_PREFIX+species if frame=='average' else key
            if len(set(amounts))==1:
                put(field,amounts[0],start,end)
            else:
                recheck(field,f'{label(field)}에 적용할 값을 하나만 알려주세요.',start,end,span,limit_options=amounts)
        else:
            recheck(key,goal_basis_prompt(species,frame),start,end,span,basis_recheck=True,
                    basis_amount=amounts[0] if frame=='annual' else None)
    for key,values,spans,(start,end) in sorted(limit_declarations(header),key=lambda declaration:declaration[3]):
        if key=='budget_million':
            continue
        if key!='years' and any(first<=span[0]<last for span in spans for first,last in candidate_parts):
            continue
        field='years' if key=='years' else 'target:'+next(
            species for species in ALIASES if species.lower().replace('.','')==key.removesuffix('_minimum_tonnes'))
        if any(first<last and begin<end_at for first,end_at in spans
               for begin,last in periods_and_goals.get(field,())):
            continue
        options=[value*(1 if key=='years' else 1000) for value in values] if None not in values else []
        if options and len(set(options))==1:
            put(field,options[0],start,end,coverage=spans[0])
        else:
            recheck(field,f'{label(field)}에 적용할 값을 하나만 단위와 함께 알려주세요.',start,end,spans[0],limit_options=options)
        periods_and_goals[field]=spans
        used.extend(spans[1:])

    case_end=0
    for raw in _BUDGET.finditer(header):
        if raw.start()<case_end or any(start<=raw.start()<end for start,end in budget_spans):
            continue
        if cases:=_budget_cases(header,raw):
            amounts,case_end,compared=cases
            if not compared:
                recheck('budget',_BUDGET_CHOICE,raw.start(),case_end,(raw.start(),case_end),limit_options=amounts)
            else:
                put('budget_cases',amounts,raw.start(),case_end)
        else:
            declared_budget(raw)
    if 'budget_cases' in items and 'budget' in items:
        raise ValueError('여러 경우의 예산을 비교할지 단일 예산으로 계산할지 확인해 주세요.')
    for key,pattern,convert in (('years',_YEARS,lambda raw:number_value(raw['value'] or raw['short'])),
                                ('site_cap',_SITE,lambda raw:_count(raw['count']))):
        for raw in pattern.finditer(header):
            if any(start<=raw.start()<end for start,end in periods_and_goals.get(key,())):
                continue
            _checked(header,raw.end())
            if key=='site_cap' and re.match(r'\s*이상',header[raw.end():]):
                raise ValueError('사업장 수의 상한을 적용할 수 있습니다. 원하는 최대 사업장 수를 알려주세요.')
            put(key,convert(raw),*raw.span())
    for key,pattern in _SCOPE.items():
        for raw in re.finditer(pattern,header):
            put('scope',key,*raw.span())
    for key,pattern,value in (('review',_REVIEW,True),('trade',_TRADE,True),('partial_menu',_SUBSET,True),('keep_budget',_KEEP,True),
                              ('overlap',_OVERLAP,True),('overlap',_INDEPENDENT,False)):
        if raw:=pattern.search(header):
            put(key,value,*raw.span())
    if opening:
        for key,name in topics(header):
            raw=re.search(re.escape(name),header)
            put('topic:'+key,True,*raw.span())
    if continuing:
        for raw in _UNSET_SPEND_MIN.finditer(header):
            put('budget_min',None,*raw.span())
        for raw in _BUDGET_PERCENT.finditer(header):
            budget_edit(raw,number_value(raw['percent']),percent=True)
        references=[(start,end,reference,options) for start,end,reference,options in unbound_references(header,known,base,subject=subject)
                    if not any(start<last and first<end for first,last in used)] if reviews is not None else []
        _named_updates(header,known,put,used,recheck,base,references,subject=subject)
        for raw in _SPENDING_CAP.finditer(header):
            put('budget',_money(raw),*raw.span())
        if decision:=_decision(header):
            put(*decision)
        for species in _SPEC.finditer(header):
            key='target:'+species.lastgroup.replace('_','.')
            if any(start<=species.start()<end for start,end in periods_and_goals.get(key,())):
                continue
            if raw:=_RELEASE_TARGET.match(header,species.end()):
                put(key,None,species.start(),raw.end())
            elif raw:=_NAMED_TARGET.match(header,species.end()):
                if raw['unknown']:
                    raise ValueError(label(key)+'에 사용할 수치와 단위를 확인해 주세요.')
                _checked(header,raw.end())
                put(key,_kg(raw),species.start(),raw.end())
    for clause in re.finditer(r'[^;!?\n]+',header):
        phrase=clause[0]
        lower=_MIN.search(phrase)
        for species,raw,start in _effects(phrase):
            if any(begin<=clause.start()+start and clause.start()+raw.end()<=end for begin,end in used):
                continue
            tail=phrase[raw.end():]
            explicit=re.match(r'\s*(?:이상|최소)',tail) or re.search(r'최소\s*$',phrase[:start])
            if not (explicit or lower and lower.end()<=start):
                continue
            if re.search(r'(?:상한|최대|배출량)\s*$',phrase[:start]) or raw['unknown']:
                raise ValueError('물질별 최소 직접 감축 목표를 확인해 주세요.')
            _checked(phrase,raw.end())
            put('target:'+species,_kg(raw),clause.start()+start,clause.start()+raw.end())
    declared_names=set(known)|{marker['name'].strip() for marker in markers}
    found_floor=False
    for name in sorted(declared_names,key=lambda item:(-len(item),item)):
        if released:=re.search(rf'(?<![가-힣A-Za-z0-9]){re.escape(name)}{_RELEASE}',header):
            put('floor:'+name,0,*released.span())
            found_floor=True
        for raw in re.finditer(rf'(?<![가-힣A-Za-z0-9]){re.escape(name)}{_FLOOR_TAIL}',header):
            if re.match(r'\s*(?:하지\s*말|해제|제외)',header[raw.end():]):
                raise ValueError('후보를 빼려는 것인지 필수 포함 조건만 해제할 것인지 확인해 주세요.')
            if any(raw.start()>=start and raw.end()<=end for start,end in used):
                continue
            put('floor:'+name,_count(raw['count']),*raw.span())
            found_floor=True
    if _MANDATE.search(header) and not found_floor:
        if raw:=_GENERIC_FLOOR.search(header):
            sector=next(key for key,pattern in _TYPES.items() if re.fullmatch(pattern,raw['sector']))
            put('required:'+sector,True,*raw.span())
        else:
            raise ValueError('필수로 포함할 후보를 이름과 수량으로 알려주세요. 예를 들어 “A공장 1곳을 반드시 포함”입니다.')
    for index,marker in enumerate(markers):
        name=marker['name'].strip()
        sector=next(key for key,pattern in _TYPES.items() if re.fullmatch(pattern,marker['sector']))
        prefix=f'candidate:{name}:'
        start=marker.end()
        part=text[start:markers[index+1].start('head') if index+1<len(markers) else len(text)]
        put(prefix+'sector',sector,*marker.span('head'))
        for raw in _COST.finditer(part):
            _checked(part,raw.end())
            put(prefix+'cost',_money(raw),start+raw.start(),start+raw.end())
        for raw in (*_CAPACITY.finditer(part),*_AVAILABLE.finditer(part)):
            _checked(part,raw.end())
            put(prefix+'capacity',_count(raw['count']),start+raw.start(),start+raw.end())
            put(prefix+'unit','곳' if raw['unit']=='개소' else raw['unit'],start+raw.start(),start+raw.end())
        for basis,pattern in (('annual',r'(?:단위당\s*)?연간\s*(?:직접\s*)?(?:감축|계수)'),('period',r'(?:단위당\s*)?(?:기간\s*누적|기간\s*합계)\s*(?:직접\s*)?감축')):
            if raw:=re.search(pattern,part):
                put(prefix+'effect_basis',basis,start+raw.start(),start+raw.end())
        effects=list(_effects(part))
        for species,raw,index_at in effects:
            _checked(part,raw.end())
            put(prefix+species,_kg(raw),start+index_at,start+raw.end())
        for raw in re.finditer(r'(?:계수\s*)?(?:근거|출처)\s*[:=]?\s*([^,;\n.!?]{1,90})',part):
            source=raw[1].strip()
            if not effects:
                raise ValueError(name+'의 출처를 연결할 감축계수와 단위를 함께 알려주세요.')
            decided=None if source in ('가정','사용자 가정') else source
            for species,_,_ in effects:
                put(prefix+'source_'+species,decided,start+raw.start(),start+raw.end())
    if continuing and reviews is not None:
        _park_references(header,references,recheck,used)
    species_spans=[raw.span() for raw in _SPEC.finditer(text)]
    for raw in (*_DIGITS.finditer(text),*_NATIVE_QTY.finditer(text)):
        if not any(start<=raw.start() and raw.end()<=end for start,end in (*used,*species_spans)):
            raise ValueError('어느 조건의 숫자인지와 단위를 확인해 주세요. 후보 조건은 이름 뒤에 단위 비용·가능 수량·감축량을 적을 수 있습니다.')
    for amount,(relation,_) in SPEND_RELATIONS.items():
        if reviews is not None and amount in reviews:
            items.pop(relation,None)
    return items


def changed_basis_reviews(items,base):
    """Invalidate relative amounts whose cost or measurement frame changed."""
    candidates=unpack(base)[0]
    scope=items.get('scope',{}).get('value',base.get('scope'))!=base.get('scope')
    period=items.get('years',{}).get('value',base.get('years'))!=base.get('years')
    reviews={}
    for key,item in items.items():
        if not item.get('operation'):
            continue
        if key=='budget':
            incompatible=scope or period
        else:
            _,name,slot=key.split(':',2)
            incompatible=(slot=='cost' and (scope or period) or period and slot!='capacity'
                          and candidates[name].get('effect_basis','period')!='annual')
        if incompatible:
            reviews[key]=dict(prompt=f'바뀐 비용 범위 또는 기간에 맞는 {label(key)}의 최종값을 알려주세요.',quote=item['quote'])
    return reviews
