"""Ground explicit proposals in spans/units and capture bounded extraction facts."""
from contextlib import contextmanager
from contextvars import ContextVar
import math
import re

_SINK=ContextVar('clicomap_extraction_audit',default=None)
NUM=r'-?(?:\d[\d,.]*|[영공일이삼사오육칠팔구십백천]+)(?:[영공일이삼사오육칠팔구십백천만억조\d,.]*)'
MONEY_NUM=NUM+r'(?:\s+[영공일이삼사오육칠팔구십백천만억조\d,.]+)*'
ALIASES={'NOx':r'NOx|질소산화물','SOx':r'SOx|황산화물','PM2.5':r'PM[- ]?2\.5|직접\s*초미세먼지|초미세먼지',
    'VOC':r'VOCs?|휘발성\s*유기화합물','NH3':r'NH3|암모니아','CO':r'CO(?!2)|일산화탄소',
    'PM10':r'PM[- ]?10','TSP':r'TSP|총부유먼지|총먼지','BC':r'BC|블랙카본'}
NEG=r'\s*(?:이|가|은|는|을|를)?\s*(?:아니라|아닌|말고|제외|빼고|보다는|보다)'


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
    values=[number_value(m[1])/1e6 for m in re.finditer('('+MONEY_NUM+r')\s*원',text) if not re.match(NEG,text[m.end():])]
    values.extend(number_value(m[1])*100 for m in re.finditer('('+MONEY_NUM+r')\s*억(?![\d가-힣])',text) if not re.match(NEG,text[m.end():]))
    return values


def find_money(text,label):
    if '예산' in label:label='(?:'+label+r'|가용\s*(?:금액|자금)|쓸\s*수\s*있는\s*돈|투입\s*가능\s*(?:금액|자금)|사용\s*가능\s*(?:금액|자금))'
    m=re.search(label+r'\s*(?:(?:은|이|을|는|:|=|만|딱|최대|총|약|상한|정확히|한도)\s*)*('+MONEY_NUM+r')\s*(원|억)',text)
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
        return None if target is None else number_value(target[1])*(100 if target[2]=='억' else 1e-6)
    if re.fullmatch(r'[영공일이삼사오육칠팔구]',m[1]) and m[2]=='원':return None
    return number_value(m[1])*(1e8 if m[2]=='억' else 1)/1e6


def physical_values(key,text,context=''):
    t=text.replace('m³','m3').replace('㎥','m3');n='('+NUM+')';patterns=[];factor=1.
    if key in ('bus_capacity','bus_quantity','boiler_capacity','boiler_quantity'):
        noun=r'(?:버스|차량\s*장치)' if key.startswith('bus') else r'보일러'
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
    physical={'bus_capacity','boiler_capacity','bus_quantity','boiler_quantity','daily_km','speed_kmh','annual_gas_m3','reference_efficiency','lead_days'}
    if key in physical:
        values=physical_values(key,quote,text)
        return None if not values else any(math.isclose(value,v,rel_tol=1e-9,abs_tol=1e-9) for v in values)
    if key=='budget_million':
        budget=find_money(text,r'(?:예산|총지출\s*한도|공공지원금\s*(?:총액|합계)?)')
        if budget is None:return False
        values=money_amounts(quote)
        return math.isclose(value,budget,rel_tol=1e-9,abs_tol=1e-9) and any(math.isclose(value,v,rel_tol=1e-9,abs_tol=1e-9) for v in values)
    elif key.endswith('_minimum_tonnes') or key=='minimum_tonnes':
        role=re.sub(r'최소\s*(?:비용|지원금)|(?:비용|지원금)\s*최소','',quote)
        if not re.search(r'최소|목표|달성|이상|필요|줄이|줄여|감축(?:하고|해야|해|할)',role):return False
        mapping={'nox':'NOx','sox':'SOx','pm25':'PM2.5','voc':'VOC','nh3':'NH3','co':'CO','pm10':'PM10','tsp':'TSP','bc':'BC'}
        if key!='minimum_tonnes':
            expected=mapping.get(key.removesuffix('_minimum_tonnes'))
            named=set(positive_species(quote)) or set(positive_species(text))
            if expected is not None and named!={expected}:return False
        values=[number_value(m[1])*(.001 if m[2].lower()=='kg' else 1) for m in re.finditer('('+NUM+r')\s*(kg|t(?![a-z])|톤)',quote,re.I) if not re.match(NEG,quote[m.end():])]
        # Even a literal old number is not current evidence after “말고 …”.
        if key!='minimum_tonnes' and expected:
            target=re.search('(?:'+ALIASES[expected]+r')\s*(?:을|를)?\s*(?:최소\s*(?:감축\s*)?(?:목표\s*)?|감축\s*목표\s*|목표\s*)('+NUM+r')\s*(kg|t(?![a-z])|톤)',text,re.I)
            if target is not None:
                canonical=corrected_mass(text,target)
                if canonical is None or not math.isclose(value,canonical,rel_tol=1e-9,abs_tol=1e-9):return False
    elif key in ('days','lead_days'):values=[number_value(m[1]) for m in re.finditer('('+NUM+r')\s*일',quote)]
    elif key in ('years','year','base_year','price_year'):values=[number_value(m[1]) for m in re.finditer('('+NUM+r')\s*년',quote)]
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


def priority_species(text):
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
    if chosen:return [s for _,s in sorted(chosen)]
    targets=[]
    for start,end,species in spans:
        if re.match(r'\s*(?:을|를)?\s*(?:최소|감축\s*목표|목표)\s*'+NUM+r'\s*(?:kg|t|톤)',text[end:],re.I):targets.append(species)
    return targets


def corrected_mass(text,match):
    """A correction after a labelled target inherits the pollutant, not old mass."""
    n=number_value(match[1]);unit=match[2];tail=text[match.end():]
    correction=re.match(r'\s*(?:이|가|은|는|을|를)?\s*(?:아니라|말고|대신)\s*',tail)
    if correction:
        replacement=re.match(r'(?:최소\s*)?('+NUM+r')\s*(kg|t(?![a-z])|톤)',tail[correction.end():],re.I)
        if replacement is None:return None
        n=number_value(replacement[1]);unit=replacement[2]
    return n*(.001 if unit.lower()=='kg' else 1.)


def grounded_goal(value,quote,text=None):
    priorities=set(priority_species(text or quote))
    if len(priorities)==1 and value not in priorities:return False
    named=set(positive_species(quote))
    if value=='tradeoffs':return bool(re.search(r'대표\s*대안|절충|공동\s*목표|효과별\s*비교|트레이드오프',quote) or len(named)>1 and re.search(r'둘\s*다',quote)) and (not named or named=={'NOx','PM2.5'})
    return value in named
