"""Ground explicit proposals in spans/units and capture bounded extraction facts."""
from contextlib import contextmanager
from contextvars import ContextVar
import math
import re

_SINK=ContextVar('clicomap_extraction_audit',default=None)
UNSIGNED_NUM=r'(?:\d[\d,.]*|[영공일이삼사오육칠팔구십백천]+)(?:[영공일이삼사오육칠팔구십백천만억조\d,.]*)'
NUM=r'-?'+UNSIGNED_NUM
MONEY_NUM=NUM+r'(?:\s+[영공일이삼사오육칠팔구십백천만억조\d,.]+)*'
VALUE_ATTACHMENT = r'\s*(?:(?:은|는|이|가|를|을|만|도|:|=)\s*)?'
FOLLOWUP_CLAUSE = r'(?:^|(?<=[,，.;\n]))\s*(?:(?:그럼|그러면|이번에는|이번엔)\s+)?'
DAILY_COST_BASIS=r'(?:일당|매일|하루(?:\s*당)?|(?:1\s*)?일(?:\s*당)?)'
ALIASES={'NOx':r'NO[xₓ]|질소산화물','SOx':r'SO[xₓ]|황산화물','PM2.5':r'PM[- ]?2\.5|직접\s*초미세먼지|초미세먼지',
    'VOC':r'VOCs?|휘발성\s*유기화합물','NH3':r'NH[3₃]|암모니아','CO':r'CO(?!2)|일산화탄소',
    'PM10':r'PM[- ]?10','TSP':r'TSP|총부유먼지|총먼지','BC':r'BC|블랙카본'}
_SPECIES_MENTION = r'(?<![A-Za-z])(?:'+'|'.join(ALIASES.values())+r')(?![A-Za-z\d])'
_ADDITIVE_DISPLAY = re.compile(
    rf'{_SPECIES_MENTION}\s*(?:만\s*말고|만이\s*아니라|뿐(?:만)?\s*아니라|외에|에\s*더해)'
    rf'\s*[,:·]?\s*{_SPECIES_MENTION}\s*(?:도|까지)\s*'
    r'(?:얼마|어떻게|보고|보여|알려|확인|계산|배출|감축|줄)',re.I)
NEG=r'\s*(?:이|가|은|는|을|를)?\s*(?:아니라|아닌|말고|제외|빼고|보다는|보다)'
BUS_QUANTITY_SUBJECT = r'(?:버스(?:\s*(?:에\s*)?(?:배출(?:가스)?\s*)?저감\s*장치)?|차량\s*장치)'
_REDUCTION_EFFECT = r'(?:감축|저감)\s*(?:량|효과)'
_MAX_REDUCTION_EFFECT = re.compile(
    rf'{_REDUCTION_EFFECT}\s*[을를이가은는]?\s*(?:가장|제일)\s*(?:크게|큰|높게|높은)'
    rf'|(?:가장|제일)\s*(?:큰|높은)\s*{_REDUCTION_EFFECT}'
)
_EXCLUDED_EFFECT = re.compile(
    r'\s*(?:(?:내는|하는)\s*게\s*|(?:지원\s*)?조합\s*)?'
    r'(?:(?:목표|목적|기준)\s*)?[이가은는을를]?\s*(?:아니|말고|제외|빼고|보다는)'
)
_GOAL_NOUN = r'목표(?:량)?(?:만|은|는|을|를)?'
_MINIMUM_CUE = r'(?:최소|적어도)'
MASS_GOAL_ROLE = rf'{VALUE_ATTACHMENT}(?:{_MINIMUM_CUE}\s*(?:감축\s*)?(?:{_GOAL_NOUN}\s*)?|(?:감축\s*)?{_GOAL_NOUN}\s*)'


@contextmanager
def capture_audit():
    """Optional per-call proposal log; never contains provider configuration."""
    rows=[];token=_SINK.set(rows)
    try:yield rows
    finally:_SINK.reset(token)


def _safe(value):
    if isinstance(value,str):
        value=re.sub(r'(?i)\bsk-[A-Za-z0-9_-]{5,}|\bBearer\s+\S+','[비밀값 제거]',value)
        value=re.sub(r'(?i)(api[_ -]?key\s*[:=]\s*)\S+',r'\1[비밀값 제거]',value)
        return value[:240]
    if type(value) is float and not math.isfinite(value):return '[유한하지 않은 숫자]'
    return value if type(value) in (int,float,bool) or value is None else '[형식 확인 필요]'


def record(key,value=None,quote=None,status='ignored',reason='',*,known=False):
    sink=_SINK.get()
    if sink is None or len(sink)>=160:return
    row=dict(key=key if known else 'unsupported',status=status,reason=_safe(reason))
    if known:row.update(value=_safe(value),quote=_safe(quote))
    sink.append(row)


def number_value(token):
    """Arabic/Korean mixed amount, e.g. 1억5천만 ->150000000."""
    t=re.sub(r'[\s,]','',token)
    if not t:raise ValueError('숫자를 확인하세요.')
    negative=t.startswith('-');t=t.lstrip('-')
    if re.fullmatch(r'\d+(?:\.\d+)?',t):return (-1 if negative else 1)*float(t)
    digits={'영':0,'공':0,'일':1,'이':2,'삼':3,'사':4,'오':5,'육':6,'칠':7,'팔':8,'구':9}
    small={'십':10,'백':100,'천':1000};large={'만':10000,'억':100000000,'조':1000000000000}
    parts=re.findall(r'\d+(?:\.\d+)?|[영공일이삼사오육칠팔구십백천만억조]',t)
    if ''.join(parts)!=t:raise ValueError('숫자 단위를 확인하세요.')
    total=section=0.;current=None
    for part in parts:
        if part in digits:current=float(digits[part])
        elif part in small:
            section+=(1 if current is None else current)*small[part];current=None
        elif part in large:
            total+=(section+(1 if current is None and section==0 else current or 0))*large[part];section=0.;current=None
        else:current=float(part)
    return (-1 if negative else 1)*(total+section+(current or 0))


def money_amounts(text):
    units=r'(원|억(?=$|[^\d가-힣]|으로|을|는|이하|까지|에서))'
    return [number_value(m[1])*(100 if m[2]=='억' else 1e-6)
            for m in re.finditer('('+MONEY_NUM+r')\s*'+units,text) if not re.match(NEG,text[m.end():])]


def find_money(text,label):
    if '예산' in label:label='(?:'+label+r'|가용\s*(?:금액|자금)|쓸\s*수\s*있는\s*돈|투입\s*가능\s*(?:금액|자금)|사용\s*가능\s*(?:금액|자금))'
    m=re.search(label+r'\s*(?:(?:은|이|가|을|를|는|:|=|만|딱|최대|총|약|상한|정확히|한도)\s*)*('+MONEY_NUM+r')\s*(원|억)',text)
    if not m:return None
    tail=text[m.end():]
    if m[2]=='억' and tail and not re.match(r'\s|[,.;!?]|말고|아니라|대신|이아니라|가아니라|으로|을|는|이하|까지|에서',tail):return None
    correction=re.match(r'\s*(?:이|가|은|는)?\s*(?:아니라|말고|대신)\s*',tail)
    if correction:
        remaining=tail[correction.end():]
        direct=find_money(remaining,label)
        return direct if direct is not None else find_money('값'+remaining,'값')
    if re.match(r'\s*에서',tail):
        remaining=re.sub(r'^\s*에서\s*','',tail)
        target=re.match('('+MONEY_NUM+r')\s*(원|억)\s*(?:으로|로)',remaining)
        if target is not None:return number_value(target[1])*(100 if target[2]=='억' else 1e-6)
        # “예산 1억에서 동시 시행” gives the available budget; a second
        # amount without an explicit change still needs range clarification.
        if re.match(MONEY_NUM+r'\s*(?:원|억)',remaining):return None
    if re.fullmatch(r'[영공일이삼사오육칠팔구]',m[1]) and m[2]=='원':return None
    return number_value(m[1])*(1e8 if m[2]=='억' else 1)/1e6


_LIST_NUMBER = r'-?(?:(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?:[십백천]\d*)*|[영공일이삼사오육칠팔구십백천]+|한|두|세|네|다섯)'
_LIST_LINK = r'또는|혹은|이나|[나과와]|(?:이)?랑|및|,(?!\d{3}(?!\d))|，'
_SHARED_UNIT_PREFIX = rf'(?P<unitless>(?:{_LIST_NUMBER}\s*(?:{_LIST_LINK})\s*)+)'
_SHARED_UNIT_PART = re.compile(rf'(?P<omitted>{_LIST_NUMBER})\s*(?:{_LIST_LINK})\s*')
_YEAR_NUMBER = NUM+r'|한|두|세|네|다섯'
_NATIVE_YEARS = dict(zip(('한','두','세','네','다섯'),range(1,6)))
_MASS_UNIT = r'kg|킬로그램|㎏|톤|t(?![a-z])'
_MASS_NUMBER = rf'({NUM})\s*({_MASS_UNIT})'
_MONEY_SCALE = re.compile(r'(?P<coefficient>\d+(?:\.\d+)?|[영공일이삼사오육칠팔구])(?P<scale>[십백천]?만|억|조)?')
_TOTAL_BUDGET = re.compile(
    r'(?<![가-힣])(?:공공지원금\s*(?:예산|총액|합계)|총\s*지출\s*한도|총\s*예산|예산)'
    +VALUE_ATTACHMENT+r'(?:(?:총|최대|상한|한도)\s*)?'+_SHARED_UNIT_PREFIX+r'?(?P<number>'+MONEY_NUM+r')\s*(?P<unit>원|억)')
_EVALUATION_YEARS = re.compile(
    r'(?<![가-힣])(?:(?:평가|비교|분석)\s*(?:기간|연수)|기간)'+VALUE_ATTACHMENT+
    _SHARED_UNIT_PREFIX+r'?(?<!\d)(?P<number>'+_YEAR_NUMBER+r')\s*(?P<unit>년)(?!도)')
_OTHER_DURATION = re.compile(
    r'(?:준비|설치|시공|공사|시범|시행|운영|가동|사용|유예|중단|지원|보조|회수|효과\s*지연)\s*(?:의\s*)?$')
POLICY_FUND_PREFIXES = {
    'vehicle': r'(?:차량|버스|화물차)\s*(?:(?:지원|사업)\s*)?(?:의\s*)?',
    'boiler': r'보일러\s*(?:(?:지원|사업)\s*)?(?:의\s*)?',
}
_PARTIAL_BUDGET = re.compile(
    r'(?:국비|시비|구비|도비|군비|지방비|자부담|사업별|정책별|대안별|연간|매년|각\s*연도|'
    rf'(?:{"|".join(POLICY_FUND_PREFIXES.values())})(?:(?:전용|총|전체)\s*)?|'
    r'(?:\d{4}\s*년|\d+\s*차\s*년(?:도)?|첫\s*해|둘째\s*해|셋째\s*해))\s*(?:의\s*)?$')
_REPLACE_VALUE = re.compile(r'\s*(?:은|는|이|가)?\s*(?:아니라|아니고|말고|대신)\s*')
_FROM_VALUE = re.compile(r'\s*에서\s*')
_TO_VALUE = re.compile(r'\s*(?:으로|로)')
_RESTATE_VALUE = re.compile(
    r'(?:^|[.,;!?\n])\s*(?:아니(?:요)?\s*[,，]?|정정(?:하면|할게요|합니다|하겠습니다)|'
    r'최종(?:으로|\s*확정한)?|확정한)\s*[,，.。]?\s*$')
_REDUCTION_ROLE = (
    rf'{VALUE_ATTACHMENT}(?:{_MINIMUM_CUE}\s*(?:(?:감축|저감)\s*)?(?:{_GOAL_NOUN}\s*)?|'
    rf'(?:(?:감축|저감)\s*)?{_GOAL_NOUN}\s*(?:{_MINIMUM_CUE}\s*)?)'
)
_SPECIES_BY_MASS_KEY = {key+'_minimum_tonnes':species for key,species in (
    ('nox','NOx'),('sox','SOx'),('pm25','PM2.5'),('voc','VOC'),('nh3','NH3'),('co','CO'),('pm10','PM10'),('tsp','TSP'),('bc','BC'))}
_REDUCTION_LIMITS = {
    key:re.compile(r'(?<![a-z])(?:'+ALIASES[species]+')'+_REDUCTION_ROLE+_SHARED_UNIT_PREFIX+
                   rf'?(?P<number>{NUM})\s*(?P<unit>{_MASS_UNIT})',re.I)
    for key,species in _SPECIES_BY_MASS_KEY.items()
}
_MASS_SCOPE = re.compile(r'(?:시설별|사업장별|사업별|후보별|대안별|연간|매년|첫\s*해|둘째\s*해|셋째\s*해|'
                         r'\d{4}\s*년|\d+\s*차\s*년도?)\s*(?:의\s*)?$')
_MASS_QUALIFIER = re.compile(r'\s*(?:/|당|이하|미만|초과|보다는|보다)')
_MASS_FLOOR = re.compile(r'\s*이상(?!\s*(?:으로|에|은|의))')
_MONEY_VALUE = rf'({MONEY_NUM})\s*(원|억)(?![\d.])'
_BARE_LIMITS = {
    'budget_million':re.compile(_MONEY_VALUE),
    'years':re.compile(r'('+_YEAR_NUMBER+r')\s*(년)(?!도)'),
}
_BARE_MASS = re.compile(_MASS_NUMBER,re.I)
_SECOND_LIMIT = re.compile(
    r'\s*(?:일\s*때\s*)?\s*(?P<link>또는|혹은|이나|[나과와]|(?:이)?랑|및|[,，]|[~∼〜–]|에서|부터|'
    r'(?:[은는이가]\s*)?(?:말고|대신|아니라|아니고))\s*')
_MONEY_LIST_COMMA = re.compile(r'(?<=[억원]),')
_SEPARATE_LIMIT_CASE = re.compile(
    r'^\s*(?:일\s*때\s*)?(?:(?:으로|으?로는|은|는|을|를|이라면|이면|의)\s*)?'
    r'(?:각각|따로|나란히|둘\s*다|(?:두|세|여러)\s*(?:경우|시나리오|예산|안)|둘을\s*나란히)')


def separate_limit_cases(text):
    return bool(_SEPARATE_LIMIT_CASE.match(text))


def reduction_limits(text):
    """Collect absolute reduction targets, excluding amounts with a separate basis."""
    return {
        key:[match for match in pattern.finditer(text)
             if not _MASS_SCOPE.search(text[max(0,match.start()-20):match.start()])
             and not _MASS_QUALIFIER.match(text,match.end())]
        for key,pattern in _REDUCTION_LIMITS.items()
    }


def maximizes_reduction_effect(text):
    """Recognize a request for the largest reduction even in a short source quote."""
    return any(not _EXCLUDED_EFFECT.match(text, match.end())
               for match in _MAX_REDUCTION_EFFECT.finditer(text))


def without_reduction_limits(text):
    """Keep the cost objective independent of a pollutant's minimum reduction."""
    spans = sorted(match.span() for pattern in _REDUCTION_LIMITS.values() for match in pattern.finditer(text))
    start = 0
    parts = []
    for first,last in spans:
        parts.append(text[start:first])
        start = last
    parts.append(text[start:])
    return ' '.join(parts)


def _tonnes(amount,unit):
    return amount/1000 if unit.lower() in ('kg','킬로그램','㎏') else amount


def reduction_limit_reply(text):
    match = re.fullmatch(r'\s*'+_MASS_NUMBER+r'\s*(?:이상)?\s*(?:이요|요|입니다|이에요|예요|으?로(?:요)?)?[.!]?\s*',text,re.I)
    return _tonnes(number_value(match[1]),match[2]) if match else None


def _separate_money_tokens(pattern,text,match):
    # A comma inside 70,000,000 is a thousands separator. A comma after
    # 억/원 inside a greedy money match starts the next alternative.
    if (comma:=_MONEY_LIST_COMMA.search(text,match.start(),match.end())) and (
            first:=pattern.match(text,match.start(),comma.start())):
        return first
    return match


def _limit_value(key,number,unit):
    try:
        value = _NATIVE_YEARS[number] if number in _NATIVE_YEARS else number_value(number)
    except ValueError:
        return None
    if key=='budget_million':
        value *= 100 if unit=='억' else .000001
        return round(value,6) if math.isfinite(value) else None
    if not math.isfinite(value):
        return None
    if key=='years':
        return value if abs(value)<100 else None
    return _tonnes(value,unit)


def _shared_money_number(omitted,number,unit):
    scale = _MONEY_SCALE.fullmatch(re.sub(r'[\s,]','',number)+('억' if unit=='억' else ''))
    if not scale:
        return None
    suffix = scale['scale'] or ''
    if omitted[-1] in '십백천':
        if suffix.startswith(omitted[-1]):
            suffix = suffix[1:]
        elif suffix!='만':
            return None
    elif suffix not in ('','만') and re.match(r'\d{1,3}(?:,\d{3})|\d{4}',omitted):
        right = scale['coefficient']
        if not re.match(r'\d{4}',right):
            return None
    return omitted+suffix


def _shared_values(key,match):
    number,unit = match['number'],match['unit']
    values = []
    for part in _SHARED_UNIT_PART.finditer(match['unitless'] or ''):
        omitted = part['omitted']
        if key=='budget_million':
            omitted = _shared_money_number(omitted,number,unit)
        values.append(_limit_value(key,omitted,'원' if key=='budget_million' else unit) if omitted is not None else None)
    return values


def _labelled_budgets(text):
    for raw in _TOTAL_BUDGET.finditer(text):
        raw = _separate_money_tokens(_TOTAL_BUDGET,text,raw)
        if not (_PARTIAL_BUDGET.search(text[max(0,raw.start()-24):raw.start()])
                or re.match(r'\s*/\s*(?:년|월|일|대|가구)|\s*씩',text[raw.end():])):
            yield raw


def _labelled_limits(text):
    years = (raw for raw in _EVALUATION_YEARS.finditer(text)
             if not raw[0].startswith('기간') or not _OTHER_DURATION.search(text[max(0,raw.start()-20):raw.start()]))
    return {'budget_million':_labelled_budgets(text),'years':years,**reduction_limits(text)}


def shared_budget_limits(text):
    """Find monetary lists whose first amounts inherit the final denomination."""
    for raw in _labelled_budgets(text):
        if raw['unitless']:
            values = [*_shared_values('budget_million',raw),_limit_value('budget_million',raw['number'],raw['unit'])]
            yield raw.span(),values


def _additional_limits(key,text,end):
    pattern = _BARE_LIMITS.get(key,_BARE_MASS)
    while True:
        floor = _MASS_FLOOR.match(text,end) if key in _REDUCTION_LIMITS else None
        link = _SECOND_LIMIT.match(text,floor.end() if floor else end)
        if not link:
            break
        match = pattern.match(text,link.end())
        if not match:
            break
        if key=='budget_million':
            match = _separate_money_tokens(pattern,text,match)
        value = _limit_value(key,*match.groups())
        tail = text[match.end():]
        if value is None or (key in _REDUCTION_LIMITS and _MASS_QUALIFIER.match(tail)):
            break
        if key=='budget_million' and re.match(
                r'\s*(?:/|씩|(?:[을를]\s*)?(?:설치|운영|초기|준비)\s*비)',tail):
            break
        if link['link']=='부터' and not re.match(r'\s*(?:까지|사이|범위)',tail):
            break
        replace = (_REPLACE_VALUE.fullmatch(link['link']) or
                   link['link']=='에서' and _TO_VALUE.match(tail))
        yield value,bool(replace),match.end()
        end = match.end()


def limit_declarations(text):
    """Collect repeated scalar inputs with their separate authored spans and current choices."""
    for key,matches in _labelled_limits(text).items():
        seen = 0
        values = []
        spans = []
        previous_end = None
        source_start = None
        for match in matches:
            omitted = _shared_values(key,match)
            value = _limit_value(key,match['number'],match['unit'])
            if value is None and not omitted:
                continue
            if source_start is None:
                source_start = match.start()
            if previous_end is not None:
                between = text[previous_end:match.start()]
                if (_REPLACE_VALUE.fullmatch(between) or _RESTATE_VALUE.search(between)
                        or _FROM_VALUE.fullmatch(between) and _TO_VALUE.match(text,match.end())):
                    values.clear()
                    source_start = match.start()
            previous_end = match.end()
            seen += 1+len(omitted)
            values.extend([*omitted,value])
            for option,replaces,end in _additional_limits(key,text,previous_end):
                if replaces:
                    values.clear()
                values.append(option)
                seen += 1
                previous_end = end
            spans.append((match.start(),previous_end))
        if seen>1:
            yield key,values,spans,(source_start,previous_end)


def repeated_limits(text, *, comparisons=None, alternatives=None):
    """Resolve repetitions of the same declared limit using normalized values."""
    result = {}
    for key,values,_,(start,end) in limit_declarations(text):
        result[key] = set(values)
        if alternatives is not None and len(result[key])>1 and None not in values:
            alternatives[key] = dict(values=values,quote=text[start:end].strip())
        if comparisons is not None and separate_limit_cases(text[end:]):
            comparisons.add(key)
    return result


def physical_values(key,text,context=''):
    t=text.replace('m³','m3').replace('㎥','m3');n='('+NUM+')';patterns=[];factor=1.
    if key in ('bus_capacity','bus_quantity','boiler_capacity','boiler_quantity'):
        noun=BUS_QUANTITY_SUBJECT if key.startswith('bus') else r'보일러'
        patterns=[noun+r'\s*(?:(?:는|은|가|를|을|최대|상한|가능|대수|지원가능|정확히|총|:|까지)\s*)*'+n+r'\s*대']
    elif key=='daily_km':
        patterns=[r'(?:하루(?:에)?|매일|일평균\s*(?:주행거리)?)\s*'+n+r'\s*km',n+r'\s*km\s*/\s*(?:대/)?(?:일|day)']
        if text!=context and re.search(r'하루|매일|일평균',context):patterns.append(n+r'\s*km(?!\s*/\s*h)')
    elif key=='speed_kmh':patterns=[n+r'\s*(?:km\s*/\s*h|kph)',r'(?:시속|(?:평균)?속도)\s*'+n+r'\s*(?:km)?']
    elif key=='annual_gas_m3':
        annual=bool(re.search(r'연간|일\s*년|1\s*년|매년|연료량|m3\s*/\s*(?:대/)?년',t+' '+context))
        if annual:patterns=[n+r'\s*(?:N?m3|세제곱미터)']
    elif key=='reference_efficiency':
        patterns=[r'(?:기존|기준)\s*(?:보일러\s*)?(?:열)?효율\s*'+n+r'\s*%'];factor=.01
        values=[number_value(m[1])*factor for p in patterns for m in re.finditer(p,t,re.I)]
        values.extend(number_value(m[1]) for m in re.finditer(r'(?:기존|기준)\s*(?:보일러\s*)?(?:열)?효율\s*'+n+r'(?![\d.%])',t,re.I) if number_value(m[1])<=1)
        return values
    elif key=='lead_days':patterns=[r'(?:설치\s*)?(?:준비\s*(?:기간)?|소요\s*기간|착수\s*지연)\s*(?:는|은|이|가|:)?\s*'+n+r'\s*일']
    return [number_value(m[1])*factor for p in patterns for m in re.finditer(p,t,re.I)]


def grounded_numeric(key,value,quote,text):
    """True/False or None when no grounded physical span was supplied."""
    if type(value) not in (int,float) or not math.isfinite(value):return False
    if key in ('boiler_quantity','unit_support_krw','budget_million'):
        from .capacity_intake import edit_amount_candidates
        from .report_attachment import selected_rows, support_amount_candidates, support_count_text, support_plan_candidate

        fields={key:value}
        wording = text
        if selected_rows(text):
            text = support_count_text(text)
            if quote not in text:
                return False
            if key == 'boiler_quantity':
                plan = support_plan_candidate(text)
                if plan and plan['quote'] == quote:
                    return plan['value'] == value
            elif any(candidate['quote'] == quote for candidate in support_amount_candidates(text,fields,keys=(key,))):
                return True
            wording = text.partition('\n\n')[2] if selected_rows(text) else text
        if key != 'budget_million':
            candidates=edit_amount_candidates(wording,fields,{})
            if key == 'unit_support_krw' or candidates:
                return any(candidate['quote']==quote for candidate in candidates)
    from .conversation_parse import RATE_FIELDS, SPECIES_KEYS, species_rate_matches
    from .short_comparison import COST_KEYS, owned_costs

    if key in COST_KEYS:
        owned,issues=owned_costs(text)
        if owned or issues:
            candidate=owned.get(key)
            return not issues and candidate is not None and quote==candidate[1] and math.isclose(value,candidate[0])
        label = {
            'investment':r'초기비(?:용)?|설치비|준비비',
            'operating':DAILY_COST_BASIS+r'\s*운영비',
            'savings':DAILY_COST_BASIS+r'\s*절감액',
        }.get(key)
        if label:
            term = '(?:'+label+')'
            quoted = find_money(quote,term)
            current = find_money(text,term)
            return quoted is not None and quoted==current and math.isclose(value,quoted)

    if key in RATE_FIELDS:
        name = key.removeprefix('industrial_').removeprefix('vehicle_').removesuffix('_pct')
        species = next(item for item,alias in SPECIES_KEYS.items() if alias==name)
        matches = species_rate_matches(quote,species)
        if matches:
            return any(math.isclose(value,-abs(float(m[2])) if '증가' in m[0] else float(m[2]),rel_tol=1e-9,abs_tol=1e-9)
                       for m in matches if not re.match(NEG,quote[m.end():]))
        if re.fullmatch(r'\s*\d+(?:\.\d+)?\s*%.*',quote):
            values = [float(n) for n in re.findall(r'(\d+(?:\.\d+)?)\s*%',quote)]
            return len(values)==1 and math.isclose(value,values[0],rel_tol=1e-9,abs_tol=1e-9)
        return None
    physical={'bus_capacity','boiler_capacity','bus_quantity','boiler_quantity','daily_km','speed_kmh','annual_gas_m3','reference_efficiency','lead_days'}
    if key in physical:
        values=physical_values(key,quote,text)
        return None if not values else any(math.isclose(value,v,rel_tol=1e-9,abs_tol=1e-9) for v in values)
    repeated = repeated_limits(text).get(key) if key in ('budget_million','years') or key in _REDUCTION_LIMITS else None
    if repeated is not None and (len(repeated)!=1 or None in repeated
                                 or not math.isclose(value,next(iter(repeated)),rel_tol=1e-9,abs_tol=1e-9)):
        return False
    if key=='budget_million':
        budget=next(iter(repeated)) if repeated else find_money(text,r'(?:예산|총지출\s*한도|공공지원금\s*(?:총액|합계)?)')
        if budget is None:
            from .novice_language import budget as implicit_budget

            budget=implicit_budget(text)
        if budget is None:return False
        values=money_amounts(quote)
        return math.isclose(value,budget,rel_tol=1e-9,abs_tol=1e-9) and any(math.isclose(value,v,rel_tol=1e-9,abs_tol=1e-9) for v in values)
    elif key.endswith('_minimum_tonnes') or key=='minimum_tonnes':
        role=re.sub(r'최소\s*(?:비용|지원금)|(?:비용|지원금)\s*최소','',quote)
        if not re.search(rf'{_MINIMUM_CUE}|목표|달성|이상|필요|줄이|줄여|감축(?:하고|해야|해|할)',role):return False
        if key!='minimum_tonnes':
            expected=_SPECIES_BY_MASS_KEY.get(key)
            named=set(positive_species(quote)) or set(positive_species(text))
            if expected is not None and named!={expected}:return False
        values=[_tonnes(number_value(m[1]),m[2]) for m in re.finditer(_MASS_NUMBER,quote,re.I)
                if not re.match(NEG,quote[m.end():])]
        # Even a literal old number is not current evidence after “말고 …”.
        if repeated is None and key!='minimum_tonnes' and expected:
            target=re.search('(?:'+ALIASES[expected]+')'+MASS_GOAL_ROLE+'('+NUM+r')\s*(kg|t(?![a-z])|톤)',text,re.I)
            if target is not None:
                canonical=corrected_mass(text,target)
                if canonical is None or not math.isclose(value,canonical,rel_tol=1e-9,abs_tol=1e-9):return False
    elif key == 'days':
        from .traffic_intake import short_period

        calendar_day = r'(?<!\d)(?:\d{4}\s*년\s*)?\d{1,2}\s*월\s*\d{1,2}\s*일(?!\d|\s*(?:간|동안))'
        quote = re.sub(calendar_day, ' ', quote)
        text = re.sub(calendar_day, ' ', text)
        if not quote.strip() or quote not in text:
            return False
        annual = r'(?:^|\s)연(?:간)?\s*('+NUM+r')\s*일'
        quoted_horizon = re.search(r'(?:평가|시행|정책)\s*기간|일\s*(?:동안|간)|하루|이틀|사흘|나흘|닷새|일주일', quote)
        if re.search(annual,quote) or not quoted_horizon and any(
                math.isclose(value, number_value(m[1])) for m in re.finditer(annual,text)):
            return False
        quoted, quote_issue = short_period(quote)
        current, current_issue = short_period(text)
        return not (quote_issue or current_issue) and quoted is not None and quoted == current and math.isclose(value, quoted)
    elif key in ('years','year','base_year','price_year'):
        years_token = NUM+r'|한|두|세|네|다섯' if key=='years' else NUM
        values = [(_NATIVE_YEARS[m[1]] if m[1] in _NATIVE_YEARS else number_value(m[1]))
                  for m in re.finditer('('+years_token+r')\s*년',quote)]
    else:
        units={'area_m2':'m2','height_m':r'm(?![23])','volume_m3':'m3','hours':'시간',
            'base_cadr':'m3/h','policy_cadr':'m3/h','base_power_w':'W','policy_power_w':'W','tariff':'원'}
        if key in units:values=[number_value(m[1]) for m in re.finditer('('+NUM+r')\s*'+units[key],quote,re.I)]
        else:values=[float(m[1]) for m in re.finditer(r'(?<![\d.A-Za-z])(-?\d+(?:\.\d+)?)(?![\d.A-Za-z])',quote)]
    return any(math.isclose(value,v,rel_tol=1e-9,abs_tol=1e-9) for v in values)


def positive_species(text):
    out=[]
    for species,alias in ALIASES.items():
        for m in re.finditer(r'(?<![A-Za-z])(?:'+alias+r')(?![A-Za-z\d])',text,re.I):
            if re.match(NEG,text[m.end():]):continue
            out.append((m.start(),species))
    return [s for _,s in sorted(out)]


def priority_species(text, *, include_targets=True):
    """Only a species' own clause may assign priority, not a later display noun."""
    spans=[]
    for species,alias in ALIASES.items():
        spans.extend((m.start(),m.end(),species) for m in re.finditer(r'(?<![A-Za-z])(?:'+alias+r')(?![A-Za-z\d])',text,re.I)
            if not re.match(NEG,text[m.end():]))
    spans.sort();chosen=[]
    for i,(start,end,species) in enumerate(spans):
        stop=spans[i+1][0] if i+1<len(spans) else len(text)
        tail=re.split(r'[,;。!?\n]|그리고|다만|추가로',text[end:stop],maxsplit=1)[0]
        match=re.match(r'\s*(?:을|를|의|은|는)?\s*(?:(?:순)?감축량\s*)?(?:최우선|우선|최대(?:로|한)?|가장\s*(?:많이|중요)|먼저|1순위|주\s*목표)',tail)
        if match and not re.match(NEG,tail[match.end():]):chosen.append((start,species));continue
        if re.match(r'\s*(?:을|를)?\s*(?:줄이는|감축하는).{0,12}(?:중요|우선)',tail):chosen.append((start,species));continue
        if re.match(r'\s*(?:의\s*)?(?:(?:순)?(?:저감|감축)(?:량|효과)?\s*)?(?:에\s*)?초점을?\s*(?:맞|두)',tail):chosen.append((start,species));continue
        if re.search(r'(?:최우선|우선|1순위|주\s*목표|대표\s*물질)\s*(?:은|는|:|으로)?\s*$',text[max(0,start-18):start]):chosen.append((start,species))
    if chosen or not include_targets:return [s for _,s in sorted(chosen)]
    targets=[]
    for start,end,species in spans:
        if re.match(MASS_GOAL_ROLE+NUM+r'\s*(?:kg|t(?![a-z])|톤)',text[end:],re.I):targets.append(species)
    return targets


def display_species(text):
    """Identify a request to show several species without picking a ranking criterion."""
    named = list(dict.fromkeys(positive_species(text)))
    if len(named) < 2 or priority_species(text):
        return []
    if re.search(r'절충|트레이드오프|공동\s*목표|효과별\s*비교|대표\s*대안|'
                 r'(?:최대|최소|목표|최적화|우선|1순위)', text):
        return []
    simultaneous = re.search(r'(?:같이|함께|둘\s*다|모두|각각|나란히)\s*(?:보고|보여|볼|표시|알려|계산|비교|확인|보고서)',text)
    return named if simultaneous or _ADDITIVE_DISPLAY.search(text) else []


def corrected_mass(text,match):
    """A correction after a labelled target inherits the pollutant, not old mass."""
    n=number_value(match[1]);unit=match[2];tail=text[match.end():]
    correction=re.match(r'\s*(?:이|가|은|는|을|를)?\s*(?:아니라|말고|대신)\s*',tail)
    if correction:
        replacement=re.match(rf'(?:{_MINIMUM_CUE}\s*)?('+NUM+r')\s*(kg|t(?![a-z])|톤)',tail[correction.end():],re.I)
        if replacement is None:return None
        n=number_value(replacement[1]);unit=replacement[2]
    return n*(.001 if unit.lower()=='kg' else 1.)


def grounded_goal(value,quote,text=None):
    priorities=set(priority_species(text or quote))
    if len(priorities)==1 and value not in priorities:return False
    named=set(positive_species(quote))
    if value=='tradeoffs':return bool(re.search(r'대표\s*대안|절충|공동\s*목표|효과별\s*비교|트레이드오프',quote) or len(named)>1 and re.search(r'둘\s*다',quote)) and (not named or named=={'NOx','PM2.5'})
    return value in named
