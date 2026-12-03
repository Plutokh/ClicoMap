"""Collect explicit alleys, first-year costs and comparable observation inputs."""

import re

from clicomap.planning.alley_policy import INPUTS

from .active_reply import defer_duplicate, one_purpose
from .extraction_grounding import MONEY_NUM, number_value


REPLAY='현재 골목 정책 조건으로 다시 계산해줘'
RESET=re.compile(r'새\s*질문|처음부터|다른\s*(?:사업|정책)')
PRINTING=re.compile(r'인쇄\s*(?:거리|골목|업|소|공정|시설)?')
COOKING=re.compile(r'식당|음식점|조리|튀김')
PLACE=re.compile(r'골목|인쇄\s*거리|상가\s*밀집')
CONTINUATION=re.compile(r'^\s*(?:그럼|그러면|같은 골목|이 골목|그 골목|두 사업)')
PURPOSES=(
    ('wind',re.compile(r'저풍속|(?:바람|풍속).{0,18}(?:약|저녁|주간)|저녁.{0,24}(?:바람|풍속)')),
    ('evidence',re.compile(r'(?:휘발성\s*물질|VOC).{0,16}측정.{0,35}(?:PM\s*2\.5|초미세먼지).{0,12}측정|표지물질.{0,10}(?:측정|관측)',re.I)),
    ('indicators',re.compile(r'(?:성과|지표|단위).{0,28}(?:합치지|따로|각각|별개|나눠)|지표.{0,8}비교')),
    ('budget',re.compile(r'예산|첫해.{0,20}지원|지원\s*(?:가능|범위|골목)')),
)
PURPOSE_TARGETS=tuple((mode,re.compile(pattern,re.I)) for mode,pattern in (
    ('wind',r'저풍속|(?:잠잠한|약한)\s*(?:바람|저녁)|바람[^.!?\n]{0,25}(?:잠잠|약한|주간|저녁)|풍속\s*비교'),
    ('evidence',r'전후\s*관측|표지물질\s*(?:관측|측정)|농도\s*검증'),
    ('indicators',r'(?:물질별|오염물질별)\s*(?:성과|효과|감축)|지표\s*비교'),
    ('budget',r'첫해\s*예산|지원\s*조합|지원\s*골목\s*상한'),
))
AMOUNT=rf'(?P<value>[-−]?{MONEY_NUM})'
UNITS={'원':r'원', '골목':r'골목(?:\s*곳)?', 'kg/년':r'kg(?:\s*/\s*년)?', 'm/s':r'm\s*/\s*(?:s|초)',
       'µg/m³':r'[µμu]g\s*/\s*(?:m[³3]|㎥)', 'ppb':r'ppb\b'}
SEP=r'\s*(?:은|는|가|이|을|를|:|=)?\s*'
END=r'(?:입니다|이에요|예요|이요|로요|요)?[.!]?'
BARE=re.compile(rf'\s*{AMOUNT}\s*(?:[A-Za-z가-힣µμ³/]+)?\s*{END}\s*',re.I)
UNCERTAIN=re.compile(r'^\s*(?:[~∼]|(?:에서|부터|또는)\s*\d|이상|이하|미만|초과|(?:이|가|은|는)?\s*(?:아니라|아니고|말고|아닙니다)|하지\s*않)')
PATTERNS={
    'budget':r'(?:첫해|1차년도|1년차)\s*(?:(?:시비|구비|공공지원금|총사업비)\s*)?예산',
    'site_cap':r'(?:첫해\s*)?(?:지원\s*)?골목\s*(?:상한|한도|최대)',
    'print_cost':r'인쇄(?:소)?\s*(?:개선\s*)?(?:첫해\s*)?비용',
    'cook_cost':r'(?:식당|음식점|조리)\s*(?:개선\s*)?(?:첫해\s*)?비용',
    'print_voc':r'인쇄(?:소)?\s*(?:직접\s*)?VOC\s*감축(?:량)?',
    'cook_pm':r'(?:식당|조리)\s*(?:직접\s*)?(?:PM\s*2\.5|초미세먼지)\s*감축(?:량)?',
    'wind_cut':r'저풍속\s*(?:비교\s*)?(?:기준|상한|문턱)',
    'day_wind':r'주간\s*풍속','evening_wind':r'저녁\s*풍속',
    'day_street':r'주간\s*골목\s*PM\s*2\.5','evening_street':r'저녁\s*골목\s*PM\s*2\.5',
    'day_background':r'주간\s*배경\s*PM\s*2\.5','evening_background':r'저녁\s*배경\s*PM\s*2\.5',
    'voc_before':r'(?:시행\s*)?전\s*VOC\s*표지물질','voc_after':r'(?:시행\s*)?후\s*VOC\s*표지물질',
    'pm_before':r'(?:시행\s*)?전\s*(?:관측\s*)?PM\s*2\.5','pm_after':r'(?:시행\s*)?후\s*(?:관측\s*)?PM\s*2\.5',
}
MATCHERS={key:re.compile(rf'(?:{label}){SEP}{AMOUNT}\s*(?:{UNITS[INPUTS[key][1]]})(?!\s*/)',re.I)
          for key,label in PATTERNS.items()}
QUALITATIVE={
    'scope':(
        ('city',r'(?:지자체\s*부담|시비|구비)(?:\s*기준|\s*예산|\s*부담만|(?=[.!?\s]*$))'),
        ('public',r'(?:전체\s*)?공공\s*지원금(?:\s*기준|\s*예산|(?=[.!?\s]*$))'),
        ('total',r'총\s*사업비(?:\s*기준|\s*예산|(?=[.!?\s]*$))'),
    ),
    'footprint':(
        ('same',r'(?:두\s*사업|두\s*시설).{0,10}같은\s*골목에서\s*(?:시행|실행|지원)'),
        ('different',r'(?:두\s*사업|두\s*시설).{0,12}(?:서로\s*)?다른\s*골목에서\s*(?:시행|실행|지원)'),
    ),
    'priority':(
        ('print',r'(?:인쇄\s*)?VOC\s*(?:감축\s*)?우선'),
        ('cook',r'(?:조리\s*)?(?:PM\s*2\.5|초미세먼지)\s*(?:감축\s*)?우선'),
    ),
    'wind_pair':(
        (True,r'(?:각\s*시간대의|주간과\s*저녁)\s*골목·?\s*(?:과\s*)?배경\s*(?:측정이\s*)?동시간대'),
        (False,r'골목.{0,18}배경.{0,10}(?:시간대가|측정\s*시각이)\s*(?:다름|달라|다릅니다)'),
    ),
    'measure_pair':(
        (True,r'전후\s*(?:같은|동일한)\s*지점.{0,8}(?:같은\s*)?시간대.{0,10}(?:같은\s*)?측정\s*(?:방법|방식)'),
        (False,r'전후\s*(?:측정\s*)?(?:지점|시간대|측정방법)(?:이|가)은?\s*(?:다름|달라|다릅니다)'),
    ),
}
ONE_ALLEY=re.compile(r'첫해(?:에는|는|에)?\s*한\s*골목만\s*지원')
MARKER=re.compile(r'(?:VOC\s*)?표지\s*물질(?:은|이|로|:)\s*(?P<name>[가-힣A-Za-z][가-힣A-Za-z0-9·-]{1,24})(?=\s|[.,!?]|$)',re.I)
WIND_LIMIT=re.compile(rf'{AMOUNT}\s*(?:{UNITS["m/s"]})\s*(?P<boundary>미만|이하)',re.I)


def names_project(text):
    return bool(PRINTING.search(text) and COOKING.search(text) and PLACE.search(text))


def opening(text, *, active=False):
    if active and (intent:=one_purpose(text,PURPOSE_TARGETS)):
        return intent
    same_subject = active and CONTINUATION.search(text)
    if not (names_project(text) or same_subject):
        return None
    return next(((mode,match[0]) for mode,pattern in PURPOSES if (match:=pattern.search(text))),None)


def _value(raw):
    return number_value(raw.replace('−','-'))


def numeric_reply(text, pending):
    if pending in INPUTS:
        if pending=='site_cap' and re.fullmatch(rf'\s*(?:한|하나)\s*골목\s*{END}\s*',text):
            return 1
        if match:=re.fullmatch(rf'\s*{AMOUNT}\s*(?:{UNITS[INPUTS[pending][1]]})\s*{END}\s*',text,re.I):
            return _value(match['value'])
    return None


def extract(text, pending=None, active=False, *, infer_purpose=True, questions=None):
    found={}
    def add(key,value,quote):
        if key in INPUTS and defer_duplicate(found,key,value,quote,INPUTS[key][0],questions):
            return
        if key in found and found[key]['value']!=value:
            raise ValueError('이 비교에 적용할 범위나 값이 두 가지입니다. 적용할 조건을 하나씩 알려주세요.')
        found[key]=dict(key=key,label=INPUTS[key][0] if key in INPUTS else key,value=value,quote=quote.strip())
    if (value:=numeric_reply(text,pending)) is not None:
        add(pending,value,text)
        return found
    if infer_purpose and (start:=opening(text,active=active)):
        add('mode',start[0],start[1])
    for key,matcher in MATCHERS.items():
        for match in matcher.finditer(text):
            if not UNCERTAIN.match(text[match.end():]):
                add(key,_value(match['value']),match[0])
    if match:=WIND_LIMIT.search(text):
        leading=text[max(0,match.start()-30):match.start()]
        if (anchor:=re.search(PATTERNS['wind_cut']+SEP+r'$',leading)) or (pending=='wind_cut' and not leading.strip()):
            phrase=(leading[anchor.start():] if anchor else '')+match[0]
            add('wind_cut',_value(match['value']),phrase)
            add('wind_inclusive',match['boundary']=='이하',phrase)
    for key,options in QUALITATIVE.items():
        for value,pattern in options:
            if match:=re.search(pattern,text,re.I):
                if not UNCERTAIN.match(text[match.end():]):
                    add(key,value,match[0])
    if match:=ONE_ALLEY.search(text):
        add('site_cap',1,match[0])
    if match:=MARKER.search(text):
        add('marker',re.sub(r'(?<=.{2})(?:입니다|이에요|예요)$','',match['name']),match[0])
    return found
