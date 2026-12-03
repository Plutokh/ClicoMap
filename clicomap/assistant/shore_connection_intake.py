"""Ground the time and electricity shares used in a berth-level shore power review."""

import re

from .extraction_grounding import NEG, NUM, number_value


TIME = rf'(?P<value>{NUM})\s*(?:시간|h)(?![A-Za-z])'
ANNUAL = r'(?P<annual>연(?:간)?\s*)?'
PARTICLE = r'\s*(?:은|는|이|가|을|를|:)?\s*'
CONNECTION = r'(?:육상\s*(?:전력|전원)\s*)?접속'
MEASURED = r'실제(?:로)?|실측|계측'
CONNECTED_HOURS = rf'(?:{CONNECTION}(?:한|된)?|육상\s*(?:전력|전원)(?:을|를)?\s*연결(?:한|된))\s*시간'
CONNECTED_TOTAL = rf'{CONNECTION}\s*(?:(?:시간|기록)(?:의)?\s*)?(?:합계|총합|합산(?:값)?)'
ACTUAL_LABEL = rf'(?:(?:{MEASURED})\s*(?:{CONNECTED_HOURS}|{CONNECTED_TOTAL})|{CONNECTION}\s*기록)'
ACTUAL_PARTICLE = r'\s*(?:은|는|이|가|을|를|도|:)?\s*'
POSSIBLE = (
    re.compile(rf'{CONNECTION}\s*가능\s*시간{PARTICLE}{ANNUAL}{TIME}',re.I),
    re.compile(rf'{ANNUAL}{TIME}\s*(?:동안\s*)?(?:(?:전기|전력)(?:를|을)?\s*(?:쓸|사용할)|{CONNECTION}할)\s*수\s*있',re.I),
)
ACTUAL = (
    re.compile(rf'(?P<annual_prefix>연(?:간)?\s*)?{ACTUAL_LABEL}{ACTUAL_PARTICLE}{ANNUAL}{TIME}',re.I),
    re.compile(rf'{ANNUAL}{TIME}\s*실제로?\s*{CONNECTION}(?:했|한|합)',re.I),
)
PLANNED = (
    re.compile(rf'(?:예상|계획|가정)\s*{CONNECTION}(?:할)?\s*시간{PARTICLE}{ANNUAL}{TIME}',re.I),
    re.compile(rf'{ANNUAL}{TIME}{PARTICLE}(?:예상|계획)한?\s*{CONNECTION}\s*시간(?:입니다|이에요|예요)',re.I),
)
PLAN_TAIL = re.compile(r'\s*(?:으?로|이라고)?\s*(?:가정|예상|계획)')
RECLASSIFIED = (
    re.compile(
        rf'(?:앞서\s*(?:입력한|말한)\s*)?{CONNECTION}\s*시간{PARTICLE}(?:이미\s*)?'
        rf'(?:{MEASURED})\s*{CONNECTED_HOURS}(?:만)?\s*'
        r'(?:(?:합친|더한|모은)\s*(?:거예요|것입니다|값입니다|값이에요)|입니다|이에요|예요)(?=[\s.,!]|$)'
    ),
    re.compile(
        rf'(?:아까|앞서|이전에?)\s*(?:(?:말한|입력한|적은)\s*)?{TIME}{PARTICLE}'
        rf'(?:(?:{MEASURED})\s*{CONNECTED_HOURS}|{CONNECTION}\s*기록)(?:의)?\s*'
        r'(?:연간\s*)?(?:합계|합산값|총합)(?:입니다|이에요|예요)(?=[\s.,!]|$)', re.I
    ),
)
ALL_POSSIBLE = re.compile(
    rf'(?:가능한\s*{CONNECTION}\s*시간|{CONNECTION}\s*가능\s*시간|가능\s*시간)'
    r'(?:(?:을|은)?\s*(?:전부|모두|전체|그대로))?(?:를|을)?\s*(?:사용하는\s*경우|시나리오로)\s*'
    r'(?:사용|비교|계산|검토|가정)(?:해\s*(?:줘요?|주세요)|합니다|할게요)?[.!?]?'
)
GRID_GUIDANCE = re.compile(
    r'(?:어느|어떤)\s*(?:지역|범위|전력망).{0,18}(?:발전\s*계수|배출\s*계수|원단위)|'
    r'(?:발전\s*계수|전력\s*배출\s*계수).{0,18}(?:어느|어떤)\s*(?:지역|범위|전력망)'
)
SEPARATE = re.compile(
    r'(?:항만|현장|선박|선내).{0,14}직접\s*배출.{0,35}(?:전력|발전).{0,30}(?:따로|구분|별도)'
)
ENERGY = r'(?:전체\s*)?(?:선내\s*)?(?:전기\s*수요|전력\s*수요|소비\s*전력(?:량)?|전력\s*사용량)'
SHARE_FIRST = re.compile(rf'(?P<value>{NUM})\s*%{PARTICLE}{ENERGY}(?:의)?\s*(?:비중|몫)')
ENGINE_ENERGY = re.compile(
    rf'{ENERGY}\s*(?:의|중|에서)?\s*(?P<value>{NUM})\s*%\s*'
    r'(?:만|를|을|는|은)?\s*보조\s*엔진(?:으로|이|에서|이\s*계속)?\s*(?:(?:전기|전력)(?:를|을)?\s*)?(?:공급|담당)'
)
ENGINE_SUBJECT = re.compile(
    rf'보조\s*엔진(?:은|이|도)\s*(?:계속\s*)?{ENERGY}\s*(?:의|중|에서)?\s*'
    rf'(?P<value>{NUM})\s*%\s*(?:만|를|을)?\s*(?:공급|담당)'
)
EXPLICIT_SHARES = (ENGINE_ENERGY, ENGINE_SUBJECT, SHARE_FIRST)
SHARE_CONFIRM = re.compile(
    rf'^(?:그\s*비율(?:은|이)?\s*)?{ENERGY}(?:의)?\s*(?:비중|몫|비율)(?:이에요|입니다|이요|요)[.!]?$'
)
AMBIGUOUS_SHARE = re.compile(
    rf'보조\s*엔진(?:은|을|이|도)?\s*(?P<value>{NUM})\s*%\s*(?:계속\s*)?'
    r'(?:돌리|가동|운전)|'
    rf'(?P<supplied>{NUM})\s*%\s*(?:만|는|를|을)?\s*보조\s*엔진(?:에서|으로|이)\s*(?:전기(?:를)?|전력(?:을)?)\s*공급'
)
OTHER_SHARE = re.compile(
    rf'(?P<value>{NUM})\s*%{PARTICLE}(?:운전|가동|접속)\s*시간(?:의)?\s*(?:비중|비율)|'
    rf'(?P<other>{NUM})\s*%{PARTICLE}(?:정격\s*부하|선박\s*(?:수|척수))(?:\s*(?:비중|비율))?'
)
PARTIAL_OPERATION = re.compile(r'냉동\s*화물|보조\s*엔진.{0,22}(?:끄지|정지하지|일부\s*가동)')
AFTER_NUMBER = re.compile(r'\s*(?:(?:이|가|은|는)?\s*(?:이상|이하|미만|초과|부터)|[~～–]\s*\d)')
OTHER_PERIOD = re.compile(r'(?:지난|이번|다음)\s*달|월간|일간|주간|\d{1,2}\s*월\s*(?:에만|의|기준)')
UNRESOLVED = re.compile(r'\s*(?:(?:하)?지\s*않|아닙니다|아니에요|는지|인지|을까요|일까요)')
CONNECTION_FIELDS = ('availability_review','possible_hours','possible_hours_annual','hours_annual',
                     'use_all_possible','retained_pending_pct')


def _positive(match, text):
    tail = text[match.end():]
    return not (re.match(NEG,tail) or UNRESOLVED.match(tail))


def has_possible_time(text):
    return any(_positive(match,text) for pattern in POSSIBLE for match in pattern.finditer(text))


def has_actual_time(text):
    return any(_positive(match,text) for pattern in ACTUAL for match in pattern.finditer(text))


def has_followup(text):
    return bool(GRID_GUIDANCE.search(text) or SEPARATE.search(text) or SHARE_CONFIRM.fullmatch(text)
                or has_actual_time(text) or any(pattern.search(text) for pattern in RECLASSIFIED)
                or any(pattern.search(text) for pattern in (*EXPLICIT_SHARES, OTHER_SHARE, AMBIGUOUS_SHARE))
                or ALL_POSSIBLE.fullmatch(text))


def _annual(match):
    return bool(match['annual'] or match.groupdict().get('annual_prefix'))


def clauses(text):
    from .dialogue_updates import _parts

    for part in _parts(text):
        yield from (clause.strip() for clause in re.split(r'(?:이고|이며)\s+',part))


def parse(text, previous, put, scenario_button):
    """Return only current-turn claims. The reducer reuses a prior value when explicitly confirmed."""
    captured = {}
    for role,patterns in (('possible',POSSIBLE),('actual',ACTUAL),('scenario',PLANNED)):
        field = 'possible_hours' if role=='possible' else 'hours'
        for pattern in patterns:
            for match in pattern.finditer(text):
                if not _positive(match,text):
                    continue
                plan = PLAN_TAIL.match(text[match.end():]) if role=='actual' else None
                basis = 'scenario' if plan else role
                label = {'possible':'접속 가능시간','actual':'실제 접속시간','scenario':'시나리오 접속시간'}[basis]
                numeric_end = match.end('value')
                if AFTER_NUMBER.match(re.sub(r'^\s*(?:시간|h)', '', text[numeric_end:], count=1, flags=re.I)):
                    raise ValueError(f'{label}은 이번에 적용할 시간 하나로 알려주세요.')
                quote = match[0]+plan[0] if plan else match[0]
                put(field,number_value(match['value']),quote,label)
                captured[field] = match
                if field=='hours':
                    put('hours_basis',basis,quote,label+' 기준')
                if _annual(match):
                    put(field+'_annual',True,match[0],label+' 연간 합계')
    if 'hours' in captured:
        same_annual_scope = (previous.get('possible_hours_annual') or previous.get('hours_annual')
                             or 'possible_hours' in captured and _annual(captured['possible_hours']))
        if same_annual_scope and any(captured['hours'][0] in clause and OTHER_PERIOD.search(clause)
                                     for clause in clauses(text)):
            raise ValueError('현재 검토는 연간 합계입니다. 같은 연간 집계의 접속시간을 알려주세요.')
    elif 'possible_hours' not in captured and ('hours' in previous or 'possible_hours' in previous):
        for pattern in RECLASSIFIED:
            match = pattern.search(text)
            if match and _positive(match,text):
                referred = previous.get('hours', previous.get('possible_hours'))
                if match.groupdict().get('value') and number_value(match['value']) != referred:
                    raise ValueError('앞서 적용한 접속시간과 다른 값입니다. 새로 적용할 실제 접속시간을 알려주세요.')
                put('hours_basis','actual',match[0],'앞선 접속시간을 실제 접속 합계로 확인')

    if (text==scenario_button or ALL_POSSIBLE.fullmatch(text)) and ('possible_hours' in previous or 'possible_hours' in captured):
        put('hours_basis','scenario',text,'접속 가능시간 전체를 쓰는 시나리오')

    if (match:=GRID_GUIDANCE.search(text)) and _positive(match,text):
        put('grid_basis_review',True,match[0],'공급망 배출계수의 적용 범위 확인')
    if (match:=SEPARATE.search(text)) and _positive(match,text):
        put('separate_emissions',True,match[0],'항만 현장과 전력 공급 배출을 구분')

    explicit = [match for pattern in EXPLICIT_SHARES for match in pattern.finditer(text) if _positive(match,text)]
    if explicit:
        for match in explicit:
            put('retained',number_value(match['value']),match[0],'남는 선내 발전의 전력량 비중')
    elif 'retained_pending_pct' in previous and SHARE_CONFIRM.fullmatch(text):
        put('retained_basis','electricity',text,'앞선 비율의 분모는 전체 선내 전기수요')
    else:
        match = OTHER_SHARE.search(text) or AMBIGUOUS_SHARE.search(text)
        if match and _positive(match,text):
            value = match['value'] or match.groupdict().get('other') or match.groupdict().get('supplied')
            put('retained_pending_pct',number_value(value),match[0],
                '전기수요 비중인지 확인할 보조엔진 비율')


def merge(previous, updates, proposed):
    """Resolve confirmed roles without carrying a declared possibility into actual use."""
    proposed['availability_review'] = True
    proposed.pop('hold_scope',None)
    if proposed.get('hours_basis')=='available':
        proposed.pop('hours',None)
        proposed.pop('hours_basis',None)
    if 'possible_hours' in updates:
        if previous.get('use_all_possible') and 'hours_basis' not in updates:
            proposed.pop('hours',None)
            proposed.pop('hours_basis',None)
            proposed.pop('hours_annual',None)
            proposed.pop('use_all_possible',None)
    if updates.get('hours_basis')=='scenario':
        if 'hours' not in updates:
            proposed['hours'] = proposed['possible_hours']
            proposed.pop('hours_annual',None)
            proposed['use_all_possible'] = True
        else:
            proposed.pop('use_all_possible',None)
    elif (updates.get('hours_basis')=='actual' and 'hours' not in updates
          and ('hours' not in previous or previous.get('use_all_possible'))):
        proposed['hours'] = proposed.pop('possible_hours')
        if proposed.pop('possible_hours_annual',False):
            proposed['hours_annual'] = True
        proposed.pop('use_all_possible',None)
    elif updates.get('hours_basis')=='actual':
        proposed.pop('use_all_possible',None)
    if 'hours' in updates and 'hours_annual' not in updates:
        if proposed.get('possible_hours_annual') or previous.get('hours_annual'):
            proposed['hours_annual'] = True
        else:
            proposed.pop('hours_annual',None)

    if proposed.pop('retained_basis',None)=='electricity':
        proposed['retained'] = proposed.pop('retained_pending_pct')
    elif 'retained' in updates:
        proposed.pop('retained_pending_pct',None)
    elif 'retained_pending_pct' in updates:
        proposed.pop('retained',None)


def clear_availability(fields):
    for field in CONNECTION_FIELDS:
        fields.pop(field,None)
