"""Extract amount, funding payer and seasonal emission conditions for a port comparison."""

from copy import deepcopy
import re

from clicomap.planning.port_budget import INTEGERS, SPECS, assess, missing
from clicomap.reporting.port_budget import KIND, build
from clicomap.reporting.shore_cost_boundary import format_value

from .conversation_state import archive_result, result_revision
from .extraction_grounding import MONEY_NUM, NEG, NUM, number_value
from .provider import ProviderError
from .region_intake import is_region_reply, resolve
from .shore_cost_boundary_question import ATTACH, TAIL
from .source_selection import select


SHORE = r'육상\s*(?:전력|전원)(?:공급설비)?|정박\s*(?:선박(?:용)?\s*)?(?:전원|전력)|\bAMP\b'
WIND = r'방풍\s*(?:망|벽)|방진\s*(?:망|벽)'
PROJECT = re.compile(rf'(?P<shore>{SHORE})|(?P<wind>{WIND})',re.I)
SEASON = re.compile(r'(?P<rest>겨울\s*(?:외|이외)|비겨울)|(?P<winter>겨울(?:철)?)')
RESET = re.compile(r'새\s*질문|처음부터|다른\s*(?:부두|항만|야적장)')
PORT = re.compile(r'당진항|평택항|군산항|울산항|포항항|인천항|부산항|광양항')
THIRD = re.compile(r'(?:전기\s*)?하역\s*(?:차|장비|차량)|살수차|집진설비|도로\s*청소')
INSTALL = '공공 설치비 예산'
PROGRAM = '기간 전체 공공예산'
GOALS = {'NOx':'NOx 감축 우선','PM10':'직접 PM10 감축 우선'}
PROFILES = {'coal_pile':'AP-42 무피각 석탄 더미 적용','coal_dust':'AP-42 콘크리트 위 미세 석탄분진 적용'}
SHIP_PROFILES = {tier:f'EPA C3 중속 보조디젤 MGO/MDO Tier {tier} 적용' for tier in ('I','II','III')}
SHIP_BASIS = re.compile(r'\bC3\b.{0,35}중속.{0,20}보조.{0,15}(?:MGO|MDO)',re.I)
REFERENCE_REQUEST = re.compile(r'(?:EPA|참고\s*계수|공개\s*(?:계수|참고값)).{0,80}(?:적용|사용|써)(?!\s*(?:하?지|할까))',re.I)
REFERENCE_REPLY = re.compile(r'(?:공개|문헌)\s*(?:참고\s*)?(?:값|계수|수치)|대용값')
TIER = re.compile(r'\bTier\s*(III|II|I)\b',re.I)
SCOPE_RULES = {'install':r'공공\s*설치비\s*(?:예산|기준)|설치비\s*(?:에만|만|한도|한으로)',
               'program':r'기간\s*전체\s*공공\s*예산|공공\s*총예산|운영비(?:까지|도|를)?\s*(?:포함|합산)(?!\s*하지)'}
NEGATED_SCOPE = re.compile(r'\s*(?:은|는|이|가)?\s*(?:아니|아닙|말고|제외)')
KWH = r'(?:kWh|MWh|GWh)\s*/\s*년'
NOX = r'(?:g\s*/\s*kWh|kg\s*/\s*MWh)(?![A-Za-z]|\s*축)'
MPS = r'm\s*/\s*s(?![A-Za-z])'
AREA = r'm[²2]|㎡'
KRW = r'원(?!\s*/)'
OPEX = r'원\s*/\s*년'
MASS = r'(?:kg|톤|t)\s*/\s*년'
COMMON = {
    'budget':(r'(?:(?:기간\s*전체|전체)\s*)?공공\s*(?:설치비\s*)?(?:총\s*)?예산|예산\s*한도|설치비\s*에만',KRW),
    'years':(r'평가\s*기간|(?:공공\s*)?비용\s*기간',r'년'),
    'energy':(rf'(?:{SHORE})?\s*연간\s*대체\s*전력량',KWH),
    'ship_factor':(r'선내\s*전기\s*생산\s*(?:기준\s*)?NOx\s*(?:배출\s*)?계수',NOX),
    'efficiency':(r'선내\s*발전\s*효율',r'%'),
    'grid_factor':(r'소비단\s*전력\s*NOx\s*(?:배출\s*)?계수',NOX),
    'area':(r'(?:야적장\s*)?노출\s*표면적',AREA),
    'threshold':(r'임계\s*마찰속도',MPS),
    'minimum_nox':(r'(?:(?:연간\s*)?NOx\s*(?:최소\s*목표|목표|최소)|최소\s*NOx)',MASS),
    'minimum_pm10':(r'(?:(?:연간\s*)?(?:직접\s*)?PM10\s*(?:최소\s*목표|목표|최소)|최소\s*(?:직접\s*)?PM10)',MASS),
}
PUBLIC_INSTALL = r'공공\s*(?:부담\s*)?설치\s*(?:비|부담(?:금|액)?)'
COST = {
    'capex':(r'(?:전체|총)\s*설치비|설치비',KRW),
    'public':(PUBLIC_INSTALL,KRW),
    'private':(r'(?:선사|민간)\s*(?:설치\s*)?(?:부담금|부담)|자부담(?:금)?',KRW),
    'pct':(r'(?:선사|민간)\s*(?:설치\s*)?(?:부담률|부담)|자부담(?:률)?',r'%'),
    'opex':(r'연간\s*공공\s*운영비',OPEX),
}
WEATHER = {
    'events':(r'(?:독립\s*)?교란\s*(?:구간(?:\s*수)?|횟수)',r'회'),
    'before':(r'(?:설치|보강)\s*전\s*(?:표면\s*)?마찰속도',MPS),
    'after':(r'(?:설치|보강)\s*후\s*(?:표면\s*)?마찰속도',MPS),
}
NO_PRIVATE = re.compile(r'(?:자부담(?:금)?|(?:민간|선사)\s*(?:설치\s*)?부담)(?:이|은|는)?\s*(?:없음|없고|없어요|없습니다|없이)')
PRIVATE_SIGNAL = re.compile(r'선사\s*(?:설치\s*)?부담(?:이|은|는)?\s*(?:있어|있습|있음)')
MODE_TOKENS = {
    'evidence':r'같은\s*자료에서|공개\s*(?:자료|근거|사례)|실측\s*자료|설치\s*전후.{0,40}확인',
    'wind':r'(?:겨울|강풍).{0,32}(?:우선\s*순위가\s*달라|먼지가\s*많이|따로\s*계산)|풍식\s*(?:효과|계산)|계절별\s*풍식',
    'compare':r'예산.{0,20}(?:비교|안에서|순위|다시)|조합을?\s*(?:계산|비교)|(?:함께|동시)\s*시행|(?:한\s*숫자로|물질을)\s*합치지',
}


def _numeric(text, key, expression, unit):
    number = MONEY_NUM if unit in (KRW,OPEX) else NUM
    for match in re.finditer(rf'(?:{expression}){ATTACH}(?P<value>{number})\s*(?P<unit>{unit})',text,re.I):
        if re.match(NEG,text[match.end():]) or re.match(r'\s*(?:아니고|아닙니다|인가요|인지|일까요)',text[match.end():]):
            continue
        if key.endswith('_capex') and re.search(r'공공\s*(?:부담\s*)?$',text[:match.start()]):
            continue
        if re.match(TAIL,text[match.end():]):
            raise ValueError(SPECS[key][0]+'의 값을 하나로 알려주세요.')
        value = number_value(match['value'])
        symbol = match['unit'].split('/')[0].strip().lower()
        if unit==KWH:
            value *= {'kwh':1,'mwh':1000,'gwh':1_000_000}[symbol]
        if unit==MASS and symbol in ('톤','t'):
            value *= 1000
        if key in INTEGERS and int(value)==value:
            value = int(value)
        yield value, match[0]


def _parts(text, pattern):
    matches = list(pattern.finditer(text))
    return [(match.lastgroup,text[match.end():matches[i+1].start() if i+1<len(matches) else len(text)])
            for i,match in enumerate(matches)]


def _inputs(text,pending,previous):
    items = {}

    def put(key,value,quote,description=None):
        name = description or SPECS[key][0]
        if key in items and items[key]['value']!=value:
            raise ValueError(name+'에 사용할 값 하나를 알려주세요.')
        items[key] = dict(key=key,value=value,quote=quote,label=name)

    def read(clause,key,pattern):
        for value,quote in _numeric(clause,key,*pattern):
            put(key,value,quote)

    for key,pair in COMMON.items():
        read(text,key,pair)
    if previous and 'budget' not in items:
        read(text,'budget',(r'(?:공공\s*)?예산',KRW))
    for token,expression in SCOPE_RULES.items():
        for match in re.finditer(expression,text):
            if not NEGATED_SCOPE.match(text,match.end()):
                put('scope',token,match[0],'공공예산의 지출 범위')
    projects = _parts(text,PROJECT)
    if not projects:
        expected = {key.split('_')[0] for key in pending if key.endswith(('_capex','_public','_private','_pct','_opex'))}
        if len(expected)==1:
            projects = [(expected.pop(),text)]
    for name,clause in projects:
        for field,pair in COST.items():
            read(clause,name+'_'+field,pair)
        if match := NO_PRIVATE.search(clause):
            put(name+'_private',0,match[0])
        if name=='shore' and (match:=PRIVATE_SIGNAL.search(clause)):
            put('shore_payer',True,match[0],'선사 설치부담 존재')

    seasons = _parts(text,SEASON)
    if not seasons:
        expected = {key.split('_')[0] for key in pending if key.endswith(('_events','_before','_after'))}
        if len(expected)==1:
            seasons = [(expected.pop(),text)]
    for season,clause in seasons:
        for field,pair in WEATHER.items():
            read(clause,season+'_'+field,pair)
    for key,pattern in (('coal_pile',r'무피각\s*석탄\s*더미'),('coal_dust',r'콘크리트\s*위\s*미세\s*석탄\s*분진')):
        if match:=re.search(rf'AP[\s-]*42\s*{pattern}\s*(?:적용|사용|써)(?!\s*(?:하?지|할까))',text,re.I):
            put('profile',key,match[0],'AP-42 표면 대용값')
    if 'ship_factor' not in items and (basis:=SHIP_BASIS.search(text)) and REFERENCE_REQUEST.search(text):
        for tier_match in TIER.finditer(text):
            start,end = min(basis.start(),tier_match.start()),max(basis.end(),tier_match.end())
            put('ship_tier',tier_match[1].upper(),text[start:end],'EPA 인증 등급별 선내 NOx 대용값')
    elif 'ship_factor' not in items and 'ship_tier' in previous and not REFERENCE_REQUEST.search(text):
        for tier_match in TIER.finditer(text):
            if re.match(r'\s*(?:으로|로)\s*(?:바꿔|변경|정정)',text[tier_match.end():]):
                put('ship_tier',tier_match[1].upper(),tier_match[0],'EPA 인증 등급별 선내 NOx 대용값')
    if match:=re.search(r'순\s*NOx|계통\s*(?:배출)?\s*포함',text,re.I):
        put('nox_basis','net',match[0],'NOx의 계산 경계')
    elif match:=re.search(r'직접\s*NOx|항만\s*내\s*NOx',text,re.I):
        put('nox_basis','direct',match[0],'NOx의 계산 경계')
    for material,key in ((r'NOx','NOx'),(r'(?:직접\s*)?PM10','PM10')):
        if match:=re.search(rf'{material}\s*(?:감축(?:량)?\s*)?(?:(?:을|를|이)\s*)?(?:우선|최대|먼저)',text,re.I):
            put('objective',key,match[0],'우선 감축 물질')
    if 'objective' not in items and (match:=re.search(r'한\s*숫자로\s*합치지|물질별로\s*따로|별도로\s*비교',text)):
        put('objective',None,match[0],'물질별 비교')
    return list(items.values())


def _merge(previous, items):
    changes = {item['key']:item['value'] for item in items}
    if 'region' in changes and previous.get('region') not in (None,changes['region']):
        previous = {'mode':previous.get('mode','compare')}
    fields = {**previous,**changes}
    if {'objective','minimum_nox','minimum_pm10'}&changes.keys():
        fields['decision_policy'] = 'requested_impacts'
    for a,b in (('threshold','profile'),('ship_factor','ship_tier'),('shore_private','shore_pct'),('wind_private','wind_pct')):
        if a in changes and b not in changes:
            fields.pop(b,None)
        if b in changes and a not in changes:
            fields.pop(a,None)
    for key in ('shore_private','shore_pct'):
        if key in changes and changes[key]==0 and 'shore_payer' not in changes:
            fields.pop('shore_payer',None)
        if changes.get('shore_payer') and fields.get(key)==0 and key not in changes:
            fields.pop(key)
    if fields.get('shore_payer') and (fields.get('shore_private')==0 or fields.get('shore_pct')==0):
        raise ValueError('선사 부담이 있다고 하셨습니다. 설치부담 금액이나 비율을 확인해 주세요.')
    return fields


def try_respond(previous,text,regions,*,config=None):
    old = previous or {}
    active = old.get('route')==KIND and not RESET.search(text)
    opening = bool(re.search(SHORE,text,re.I) and re.search(WIND,text) and re.search(r'예산|조합|우선순위|경쟁|함께|비교',text))
    if THIRD.search(text) or not (opening or active):
        return None
    if active and re.search(r'보일러|차량\s*운행\s*제한|내일.{0,15}농도|공공\s*건물\s*비상',text):
        return None

    from .conversation import new_state

    saved = deepcopy(old or new_state())
    archive_result(saved)
    fields = deepcopy(saved['fields']) if active else {}
    pending = tuple((old.get('pending_recheck') or {}).get('keys',())) if active else ()
    question = ((saved['question']+'\n추가 조건: ' if active else '')+text)[-4000:]
    state = new_state()
    state.update(route=KIND, fields=fields, revision=saved['revision']+1, history=saved['history'],
                 question=question,messages=[*saved['messages'][-38:],dict(role='user',content=text)])

    def reply(content,keys=(),prompt=''):
        if prompt:
            choices = [INSTALL,PROGRAM] if keys==('scope',) else list(GOALS.values()) if keys==('objective',) else []
            if 'threshold' in keys:
                choices.extend(PROFILES.values())
            if 'ship_factor' in keys:
                choices.extend(SHIP_PROFILES.values())
            state['clarification'] = dict(prompt=prompt,choices=choices,reason='같은 비용 범위와 물질별 효과를 확인합니다.')
        if keys:
            state['pending_recheck'] = dict(keys=list(keys),prompt=prompt,origin=KIND)
        state['messages'].append(dict(role='assistant',content='\n\n'.join(filter(None,(content,prompt)))))
        return state

    def hold(prompt):
        if active and old.get('result'):
            state.update(result=old['result'],result_revision=result_revision(old))
        return reply('',pending,prompt)

    try:
        code, issue = resolve(text,regions)
        if issue and (opening or re.search(r'지역|시군구',text)):
            return hold(str(issue))
        items = _inputs(text,pending,fields)
        mode,item = next(((mode,match[0]) for mode,pattern in MODE_TOKENS.items()
                          if (match:=re.search(pattern,text))), (None,None))
        if mode is None and any(turn['key'] in ('objective','scope','budget','minimum_nox','minimum_pm10') for turn in items):
            mode,item = 'compare',next(turn['quote'] for turn in items if turn['key'] in
                                       ('objective','scope','budget','minimum_nox','minimum_pm10'))
        if not active and mode is None:
            mode,item = 'compare',text
        if mode and fields.get('mode')!=mode:
            items.append(dict(key='mode',value=mode,quote=item,label='검토할 항목'))
        place = code and (opening or is_region_reply(text,code,regions))
        if place:
            name = next(row['name'] for row in regions if row['code']==code)
            items.append(dict(key='region',value=name,quote=text,label='검토 지역'))
        elif (port:=PORT.search(text)) and (opening or text.strip(' .!?')==port[0] or re.match(r'\s*(?:지역|항만|이번에는)',text)):
            items.append(dict(key='region',value=port[0],quote=port[0],label='검토 항만'))
        if not items:
            if active and (REFERENCE_REPLY.search(text) or re.search(r'예산|방풍망|육상전력|겨울|마찰속도|단가|운영비',text)):
                return hold(missing(fields,assess(fields))[1] or '어느 사업의 어떤 값을 바꿀지 단위와 함께 알려주세요.')
            return None
        proposed = _merge(fields,items)
        confirmed = select(text,items,'예산 범위와 사업별 전체 설치비·공공 설치부담·민간 부담·공공 운영비를 분리하세요. '
                           'MWh·GWh는 kWh로, 톤은 kg으로 환산했습니다. kg/MWh와 g/kWh의 계수 수치는 같습니다. '
                           'NOx와 직접 PM10은 별개이며 겨울과 나머지 기간의 교란 횟수 및 속도를 합쳐 추출하지 마세요.',
                           config) if config is not None else []
        result = build(proposed,question)
    except ProviderError as error:
        state['extraction'] = dict(message=text,interpreter='llm_rejected',failure_code=error.code,ai_updates={},applied_fields={})
        return hold('이번 입력을 AI가 확인하지 못했습니다. 적용할 조건과 단위를 다시 알려주세요.')
    except (ValueError,OverflowError) as error:
        return hold(str(error))
    state.update(fields=proposed,result=result)
    if confirmed:
        values = {item['key']:item['value'] for item in confirmed}
        state['extraction'] = dict(message=text,interpreter='compatible_llm',ai_updates=values,applied_fields=values,
                                   proposals=[dict(key=item['key'],value=item['value'],quote=item['quote'],
                                                   status='accepted',reason='조건과 단위를 원문에서 확인') for item in confirmed])
    summary = result['summary']
    if {item['key'] for item in items} & {'energy','ship_factor','ship_tier','efficiency','grid_factor'}:
        metric = next((row for row in result['metrics'] if row['label'].startswith('육상전력')), None)
        if metric and metric['label'] not in summary:
            summary += f" {metric['label']}은 {format_value(metric['value'])} {metric['unit']}입니다."
    return reply(summary,*missing(proposed,result['document']['work']))
