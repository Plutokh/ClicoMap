"""Bind selected operating months and paired stack masses without inferring them from output."""

import re

from clicomap.planning.power_dispatch import WINTER, field_key, field_label

from .extraction_grounding import NEG, NUM, number_value
from .shore_cost_boundary_question import ATTACH, TAIL


POLLUTANTS = {'NOx': r'NO\s*x|질소산화물', 'SOx': r'SO\s*x|황산화물'}
TOPIC = re.compile(r'석탄\s*(?:화력|발전)|화력\s*발전|발전\s*(?:소|본부).{0,25}(?:호기|감발|출력)')
ACTION = re.compile(r'감발|(?:출력|발전량)\s*(?:을|이|은)?\s*(?:낮[추춰춘출]|제한|조정|줄[이여인일]|감축|삭감)|상한\s*제약')
ENDPOINT = re.compile(r'(?:' + '|'.join(POLLUTANTS.values()) + r'|굴뚝.{0,12}배출)', re.I)
OTHER_SCOPE = re.compile(r'하역|정비\s*일정|주변\s*(?:대기)?\s*농도|건강\s*편익|전국|대체\s*발전|전력\s*계통|'
                         r'(?:다른\s*(?:지역|발전소)|LNG\s*(?:복합\s*)?발전).{0,28}(?:메우|대신|대체|보충|충당)')
MONTH = re.compile(r'(?<![\d-])(?:(\d{1,2})\s*월?\s*(?:~|∼|–|부터)\s*)?(\d{1,2})\s*월(?!\s*\d{1,2}\s*일)')
YEAR = re.compile(r'(20\d{2})\s*년')
EXCLUDE = re.compile(r'\s*(?:은|는|이|가|을|를)?\s*(?:제외|빼|말고|아닌)')
ONLY = re.compile(r'\s*(?:에|로|으로)?\s*만')
MONTH_JOIN = re.compile(r'\s*(?:와|과|및|·|,|그리고)\s*')
SCHEDULE = re.compile(r'시행|감발|적용|비교|제외|빼|포함|추가|바[꿔꾸]|변경|정정')
REPLACE = re.compile(r'\s*(?:으로|로)\s*(?:바[꿔꾸]|변경|정정|대체)')
UNIT = re.compile(r'(?:검토|대상)?\s*(?:발전소\s*)?전체\s*호기|#?\s*\d{1,2}\s*호기')
SITE = re.compile(r'신보령\s*(?:발전\s*(?:본부|소)|화력)?|보령\s*(?:발전\s*(?:본부|소)|화력)|[가-힣]{2,18}(?:발전본부|발전소)')
SIDE = {'before': r'기준|기존|감발\s*전|미적용', 'after': r'대안|감발\s*후|감발\s*시|적용'}
MASS_UNIT = r'kg|킬로그램|톤|t'
MASS_VALUE = re.compile(rf'({NUM})\s*({MASS_UNIT})(?![A-Za-z/])', re.I)
QUANTITY = re.compile(rf'(?:(?P<species>{"|".join(POLLUTANTS.values())})\s*(?:의\s*)?)?'
                      rf'(?P<side>{"|".join(SIDE.values())})(?:\s*(?:총\s*)?배출(?:량)?)?'
                      rf'{ATTACH}(?P<value>{NUM})\s*(?P<unit>{MASS_UNIT})(?![A-Za-z/])', re.I)
SCOPE = re.compile(r'같은\s*호기\s*(?:·|,|및|와|과)\s*(?:같은\s*)?월(?:의)?\s*(?:전체\s*)?(?:굴뚝\s*)?(?:배출량|질량)|'
                   r'같은\s*호기.{0,6}동일한\s*기간.{0,10}(?:배출량|질량)')
AFFIRM = re.compile(r'\s*(?:입니다|이에요|예요|맞습니다|이\s*맞|으로\s*(?:보|비교))')
DIFFERENT = re.compile(r'(?:같은\s*호기|같은\s*월).{0,28}(?:아닙니다|아니에요|아니예요)|(?:호기|월)(?:가|이|은|는)\s*(?:서로\s*)?다(?:릅|르|른|르다|라요)')
OTHER_UNITS = re.compile(r'\d\s*(?:ppm|mg\s*/\s*[NS]?m[3³])|(?:감발률|출력\s*(?:감소|제한|감축)).{0,20}\d\s*%',re.I)
PAIR_SEPARATOR = re.compile(r'\s*(?:[,·/;→]|에서|에서\s*대비|과|와|및)?\s*')


def matches(text):
    return bool(TOPIC.search(text) and ACTION.search(text) and ENDPOINT.search(text) and not OTHER_SCOPE.search(text))


def _months(marker):
    last = int(marker[2])
    first = int(marker[1] or last)
    if not 1<=first<=12 or not 1<=last<=12:
        raise ValueError('시행 월을 1월부터 12월 사이로 알려주세요.')
    return list(range(first,last+1)) if first<=last else [*range(first,13),*range(1,last+1)]


def read(text, put, previous, opening):
    markers = list(MONTH.finditer(text))
    years = {int(m[1]) for m in YEAR.finditer(text) if not re.match(NEG,text[m.end():])}
    if len(years)>1 or re.search(r'20\d{2}-\d{2}(?:-\d{2})?|\d{1,2}\s*월\s*\d{1,2}\s*일',text):
        raise ValueError('월별 비교의 평가연도를 하나 정하고 시행 월을 알려주세요. 여러 해의 실적은 연도별로 확인해야 합니다.')
    if years:
        put('dispatch_year',years.pop(),text,'평가 연도')
    if (site:=SITE.search(text)) and not re.match(NEG,text[site.end():]):
        name = site[0].replace(' ','')
        if name.startswith(('보령발전','보령화력')):
            name = '보령발전본부'
        elif name.startswith('신보령'):
            name = '신보령발전본부'
        if name not in ('석탄발전소','화력발전소','대상발전소'):
            put('dispatch_site',name,site[0],'대상 발전소')
    units = [m[0].strip() for m in UNIT.finditer(text) if not re.match(NEG,text[m.end():])]
    if len(units)>1:
        raise ValueError('같은 기준·대안에 적용할 호기 하나 또는 발전소 전체 호기를 지정해 주세요.')
    if units:
        unit = '전체 호기' if '전체' in units[0] else f"{int(re.search(r'[0-9]+',units[0])[0])}호기"
        put('dispatch_unit',unit,units[0],'대상 호기')
    if different:=DIFFERENT.search(text):
        put('dispatch_basis',False,different[0],'호기·월 조건 불일치')
    elif (scope:=SCOPE.search(text)) and (affirm:=AFFIRM.match(text[scope.end():])):
        put('dispatch_basis',True,text[scope.start():affirm.end()],'동일 호기·월 배출량 확인')
    if opening or re.search(r'(?:만\s*(?:보|비교|계산|남겨)|물질\s*(?:선택|변경))',text) and not MASS_VALUE.search(text):
        species = [key for key,pattern in POLLUTANTS.items() if (m:=re.search(pattern,text,re.I)) and not re.match(NEG,text[m.end():])]
        if species:
            put('dispatch_species',species,text,'비교 배출 물질')

    has_mass = bool(MASS_VALUE.search(text))
    winter = re.search(r'겨울(?:철|마다)?',text)
    if has_mass:
        if not markers and (months:=previous.get('dispatch_months',())) and len(months)==1:
            _mass_rows(text,months[0],put)
        for index,marker in enumerate(markers):
            end = markers[index+1].start() if index+1<len(markers) else len(text)
            body = text[marker.end():end]
            if MASS_VALUE.search(body):
                months = _months(marker)
                if len(months)!=1:
                    raise ValueError('같은 kg이 여러 달에 적용되는지 추정하지 않습니다. 기준과 감발 적용값을 달마다 알려주세요.')
                _mass_rows(body,months[0],put)
    elif OTHER_UNITS.search(text):
        raise ValueError('출력 비율이나 굴뚝 농도를 월 감축량으로 환산하려면 운전·유량 자료가 필요합니다. 현재 비교에는 같은 호기·월의 기준과 감발 적용 배출량(kg)을 사용합니다.')

    if has_mass:
        # Mass labels do not replace the schedule. A separate “월만” or exclusion does.
        targets = set()
        for i,marker in enumerate(markers):
            tail = text[marker.end():]
            if ONLY.match(tail) or EXCLUDE.match(tail):
                targets.add(i)
                while i and MONTH_JOIN.fullmatch(text[markers[i-1].end():markers[i].start()]):
                    i -= 1
                    targets.add(i)
        if targets or not opening or winter or previous.get('dispatch_months'):
            markers = [marker for i,marker in enumerate(markers) if i in targets]
    elif markers and not (opening or SCHEDULE.search(text) or any(ONLY.match(text[m.end():]) for m in markers)):
        remainder = MONTH.sub('',text).strip()
        if not re.fullmatch(r'(?:\s|와|과|및|·|,|그리고|매년|입니다|이에요|예요|요|[.!?])*',remainder):
            markers = []

    if markers:
        included,excluded = [],[]
        for marker in markers:
            group = excluded if EXCLUDE.match(text[marker.end():]) else included
            group.extend(_months(marker))
        old = previous.get('dispatch_months',WINTER if winter or previous.get('dispatch_season')=='winter' else ())
        if len(markers)==2 and old and _replacement(text,*markers):
            before,after = (_months(marker) for marker in markers)
            if len(before)!=1 or len(after)!=1 or before[0] not in old:
                raise ValueError('바꿀 기존 시행 월과 새 시행 월을 하나씩 알려주세요.')
            included = [after[0] if month==before[0] else month for month in old]
        add = bool(re.search(r'월(?:도|을|를)?\s*(?:추가|포함)|월도\s*(?:함께|같이)',text))
        base = [*old,*included] if add else included or old
        selected = list(dict.fromkeys(month for month in base if month not in excluded))
        if not selected:
            raise ValueError('비교할 월을 하나 이상 알려주세요. 예를 들어 “12월과 2월만”입니다.')
        put('dispatch_months',selected,text,'감발 시행 월')
    elif opening and 'dispatch_months' not in previous and winter:
        put('dispatch_season','winter',winter[0],'겨울 기간')


def _replacement(text, before, after):
    separator = text[before.end():after.start()]
    tail = text[after.end():]
    return bool(re.fullmatch(r'\s*(?:을|를)\s*',separator) and REPLACE.match(tail)
                or re.fullmatch(r'\s*대신\s*',separator) and not ONLY.match(tail))


def _mass_rows(text, month, put):
    species,last_end = None,0
    for match in QUANTITY.finditer(text):
        if re.match(NEG,text[match.end():]):
            continue
        if match['species']:
            species = next(key for key,pattern in POLLUTANTS.items() if re.fullmatch(pattern,match['species'],re.I))
        elif not PAIR_SEPARATOR.fullmatch(text[last_end:match.start()]):
            species = None
        if not species:
            continue
        side = next(key for key,pattern in SIDE.items() if re.fullmatch(pattern,match['side']))
        if re.match(TAIL,text[match.end():]):
            raise ValueError(f'{field_label(month,species,side)}의 월 배출량 하나를 알려주세요.')
        mass = number_value(match['value']) * (1000 if match['unit'].lower() in ('톤','t') else 1)
        put(field_key(month,species,side),mass,match[0],field_label(month,species,side))
        last_end = match.end()
