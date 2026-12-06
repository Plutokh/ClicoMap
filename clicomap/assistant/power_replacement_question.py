"""Read the explicitly requested replacement generation boundary and its inputs."""

from decimal import Decimal
import re

from clicomap.planning.power_replacement import INPUTS

from .extraction_grounding import NEG, NUM, number_value
from .power_dispatch_question import ACTION, POLLUTANTS, TOPIC
from .shore_cost_boundary_question import ATTACH, TAIL


NATIONAL = re.compile(r'전국|전력\s*계통|대체\s*발전|다른\s*(?:지역|발전소).{0,28}(?:메우|대체|충당)')
REVIEW = re.compile(r'가동\s*기록|실제\s*급전|전력계통\s*자료|공개.{0,16}(?:자료|원단위|계수)|반대\s*방향')
FUEL = r'LNG(?:\s*복합)?|천연가스|석탄|태양광|풍력|재생에너지'
METER_OK = re.compile(r'같은\s*시간(?:대)?(?:[에의]|[·, ])*\s*(?:같은\s*)?송전단\s*기준(?:입니다|이에요|으로\s*(?:보|비교))')
METER_BAD = re.compile(r'시간대(?:가|는)?\s*(?:서로\s*)?다르|송전단\s*(?:기준(?:이|은)?\s*)?(?:아니|말고|제외)')
DEMAND = re.compile(r'나머지(?:는|를)?\s*(?:전부\s*)?수요\s*(?:절감|감축|감소)(?:으로|로)?\s*(?:충당|대체|처리|해요|입니다)')
REFERENCE = re.compile(r'서인천\s*(?:발전본부\s*)?(?:복합\s*)?(?P<unit>[1-8])\s*CC\s*(?P<year>20\d{2})년\s*'
                       r'(?P<month>1[012]|[1-9])월\s*(?:공개\s*)?(?:평균\s*)?원단위(?:를|로)?\s*(?:대용값|대용)으로\s*적용',re.I)
REFERENCE_OFF = re.compile(r'(?:공개\s*(?:월평균\s*)?(?:원단위|대용값)|대용값)(?:을|은|는|를)?\s*'
                           r'(?:제외|빼|적용하지\s*(?:말|않)|사용하지\s*(?:말|않))')
WINDOW = re.compile(rf'(?P<mw>{NUM})\s*MW\s*(?:를|을|씩)?\s*(?P<hours>{NUM})\s*(?:시간|h)\s*(?:동안\s*)?'
                    r'(?:감발|줄[이여]|덜\s*(?:발전|가동))',re.I)
REPEATED = re.compile(r'매일|평일마다|하루(?:에|당)?|매주|주\s*\d+\s*일|반복')
HALF = re.compile(r'(?:LNG(?:\s*발전)?|대체\s*발전)(?:이|가|은|는|으로|로)?\s*(?:딱\s*)?절반(?:만)?\s*(?:메우|충당|대체|으로)')
KEEP = re.compile(r'(?:이전|기존|앞서\s*입력한)?\s*(?:석탄|현장)\s*(?:직접\s*)?감축량(?:을|은|는)?\s*(?:그대로|유지)')


def matches(text):
    return bool(TOPIC.search(text) and ACTION.search(text) and NATIONAL.search(text) and
                re.search(r'배출|NOx|SOx|질소산화물|황산화물|대체\s*발전',text,re.I))


def crosses_boundary(text):
    return bool(NATIONAL.search(text) and re.search(r'대체\s*발전|LNG|전국\s*(?:순)?배출',text,re.I))


def _quantity(value,unit,increase=False):
    converted = number_value(value)
    multiplier = {'gwh':1000,'kwh':.001,'kw':.001,'톤':1000,'kg/kwh':1000,'g/mwh':.001}.get(unit.lower(),1)
    if increase:
        converted = -abs(converted)
    return float(Decimal(str(converted))*Decimal(str(multiplier)))


def read(text,put,opening,pending):
    if opening or re.search(r'물질\s*(?:변경|선택)|만\s*(?:봐|계산|비교)',text):
        named = [species for species,pattern in POLLUTANTS.items() if (m:=re.search(pattern,text,re.I)) and not re.match(NEG,text[m.end():])]
        if named:
            put('dispatch_species',named,text,'비교 물질')
    if (review:=REVIEW.search(text)) and not REFERENCE.search(text):
        put('replacement_review',True,review[0],'급전 자료 또는 배출 경계 검토')
    fuel = re.search(rf'대체\s*발전원(?:을|은|이|:)?\s*({FUEL})|({FUEL})\s*(?:(?:로|으로)|발전(?:으로|으로만|에|을|의))',text,re.I)
    if fuel and not re.match(NEG,text[fuel.end():]):
        value = fuel[1] or fuel[2]
        put('replacement_fuel','LNG' if value.upper().startswith('LNG') or value=='천연가스' else value,fuel[0],'대체 발전원')
    if (whole:=re.search(r'(?:전량|전부|모두)\s*(?:메우|대체|충당|발전|으로)',text)) and not re.match(NEG,text[whole.end():]):
        put('replacement_share',100,whole[0],'대체 발전 비율')
    if (half:=HALF.search(text)) and not re.match(NEG,text[half.end():]):
        put('replacement_share',50,half[0],'대체 발전 비율')
    if invalid:=METER_BAD.search(text):
        put('replacement_meter',False,invalid[0],'시간대·계량 경계 불일치')
    elif meter:=METER_OK.search(text):
        put('replacement_meter',True,meter[0],'같은 시간대·송전단 기준')
    elif tuple(pending)==('replacement_meter',) and re.fullmatch(r'(?:네|예|맞아요|맞습니다|그렇게\s*비교해\s*주세요)[.!]?',text):
        put('replacement_meter',True,text,'직전 질문의 같은 시간대·송전단 기준 확인')
    if demand:=DEMAND.search(text):
        put('replacement_demand',not bool(re.match(NEG,text[demand.end():])),demand[0],'나머지 전력의 수요 절감')
    if (keep:=KEEP.search(text)) and not re.search(r'(?:아니|말|않|안\s*써)',text[keep.end():keep.end()+13]):
        put('replacement_keep_local',True,keep[0].strip(),'직접 감축량 가정을 그대로 적용')
    proxy = REFERENCE.search(text)
    if (clear:=REFERENCE_OFF.search(text)) or (proxy and re.match(r'하지\s*(?:말|않)',text[proxy.end():])):
        put('replacement_proxy','',(clear or proxy)[0],'공개 대용값 해제')
    elif proxy:
        put('replacement_proxy',f"{proxy['year']}-{int(proxy['month']):02}|복합 {proxy['unit']}CC",proxy[0],'적용할 서인천 월평균 원단위')
        put('replacement_fuel','LNG',proxy[0],'대체 발전원')
    entries = {
        'replacement_mwh':(r'(?:감발|감소|줄어든)\s*전력량',r'GWh|MWh|kWh'),
        'replacement_mw':(r'(?:감발\s*출력|낮(?:\s*시간)?에\s*줄이는\s*출력|줄이는\s*출력)',r'MW|kW'),
        'replacement_hours':(r'감발\s*(?:합계\s*(?:시간)?|가동\s*시간|시행\s*시간|시간)',r'시간|h'),
        'replacement_share':(r'(?:대체\s*발전\s*(?:비율|비중)|대체율|LNG(?:\s*발전)?\s*(?:비중|는|가|로))',r'%'),
    }
    for p,pattern in POLLUTANTS.items():
        entries[f'local_{p}']=(rf'(?:석탄(?:\s*발전(?:소)?)?|태안(?:\s*발전소)?|현장)\s*(?:{pattern})'
                              r'\s*(?:직접\s*)?(?:감축(?:량)?|증가(?:량)?)',r'kg|톤')
        entries[f'factor_{p}']=(rf'(?:대체\s*발전|LNG)\s*(?:{pattern})\s*(?:배출\s*)?(?:계수|원단위)',r'kg/MWh|g/kWh|kg/kWh|g/MWh')
    if len(pending)==1 and (spec:=entries.get(pending[0])):
        key = pending[0]
        if bare:=re.fullmatch(rf'({NUM})\s*({spec[1]})\s*(?:입니다|이에요|에요|예요|이요|이야|요)?[.!]?',text,re.I):
            put(key,_quantity(bare[1],bare[2]),bare[0],INPUTS[key][0])
    for key,(label,unit) in entries.items():
        for match in re.finditer(rf'(?P<label>{label}){ATTACH}(?P<n>{NUM})\s*(?P<u>{unit})(?![A-Za-z/])',text,re.I):
            if re.match(NEG,text[match.end():]):
                continue
            if re.match(TAIL,text[match.end():]):
                raise ValueError(INPUTS[key][0]+'에 적용할 값 하나를 알려주세요.')
            value = _quantity(match['n'],match['u'],key.startswith('local_') and '증가' in match['label'])
            put(key,value,match[0],INPUTS[key][0])
    if (window:=WINDOW.search(text)) and not re.match(NEG,text[window.end():]):
        put('replacement_mw',number_value(window['mw']),window[0],'감발 출력')
        if repeat:=REPEATED.search(text):
            put('replacement_recurring',True,repeat[0],'시간은 한 번당 적용 · 합계 별도 확인')
        else:
            put('replacement_hours',number_value(window['hours']),window[0],'감발 합계 시간')
