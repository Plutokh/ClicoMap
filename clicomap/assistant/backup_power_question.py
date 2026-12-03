"""Intake for building generator tests, diesel fallback and outage availability."""

from copy import deepcopy
import re

from clicomap.reporting.backup_power import CHOICES, KIND, build
from clicomap.scenarios.backup_power import FACTORS, NUMBERS
from clicomap.scenarios.backup_power_logs import event_id
from .conversation_state import archive_result, result_revision
from .extraction_grounding import NEG, NUM, number_value
from .provider import ProviderError
from .region_intake import is_region_reply, resolve
from .shore_cost_boundary_question import ATTACH, TAIL
from .source_selection import select


OPEN = re.compile(r'비상\s*발전(?:기|설비)|경유\s*발전기')
MARINE = re.compile(r'선박|선내|정박|선박용|해상\s*보조\s*엔진')
RESET = re.compile(r'새\s*질문|처음부터|다른\s*(?:건물|정책|발전기|시설)')
TEST = re.compile(r'시험\s*운전|정기\s*점검|의무\s*점검|연간\s*(?:경유|연료)')
OUTAGE = re.compile(r'정전|필수\s*부하|연속\s*(?:공급|운영|가동)|독립\s*운전|가용\s*시간')
RECORDS = re.compile(r'운전\s*기록|운행\s*일지|운전\s*일지|점검\s*기록')
DAILY = re.compile(r'하루.{0,14}(?:어느\s*시간|시간별|시간대)|시간대별.{0,12}(?:배출|경유|연료|감축)|시간대\s*\d{1,2}:\d{2}')
DAILY_ROW = re.compile(r'시간대\s*(\d{1,2}):(\d{2})\s*[~∼–-]\s*(\d{1,2}):(\d{2})\s*[:：=]\s*')
HYBRID = re.compile(r'경유\s*(?:발전기\s*)?(?:병행|보완)|(?:배터리|저장\s*장치).{0,25}(?:모자라|모자란|부족).{0,24}경유\s*발전기')
NO_HYBRID = re.compile(r'경유\s*(?:병행|보완)(?:은|를)?\s*(?:제외|빼|없이)')
PURE_ONLY = re.compile(r'태양광(?:과|·)\s*배터리만')
HYBRID_COMPARE = re.compile(r'(?:경유|디젤)\s*(?:발전기|백업|병행|보완).{0,28}(?:비교|차이)|비교.{0,25}(?:경유|디젤)')
NEEDS_BOTH = re.compile(r'(?:감축\s*효과|시험\s*운전).{0,36}(?:정전|가용\s*시간).{0,15}(?:같이|함께|동시)')
SINGLE = re.compile(r'정전을?\s*(?:한|단일)\s*구간으로|단일\s*구간으로')
AP42 = re.compile(r'AP[\s-]*42\s*(?:공개\s*)?(?:배출\s*)?계수\s*(?:를|로)?\s*(?:적용|사용|써)',re.I)
NO_AP42 = re.compile(r'현장\s*(?:배출)?계수만|AP[\s-]*42.{0,12}(?:빼|제외|적용하지)',re.I)
EEA = re.compile(r'(?:EMEP\s*/\s*EEA|EMEP|EEA)\s*(?:공개\s*|참고\s*|배출\s*)*(?:계수|값)\s*(?:를|로)?\s*(?:적용|사용|써)',re.I)
KR_CAP = r'(?:국내\s*)?(?:자동차용\s*(?:등급\s*)?|품질\s*기준\s*)?경유\s*(?:품질\s*)?(?:기준\s*)?(?:상한|최댓값)'
REFERENCE_REPLY = r'\s*(?:하지|할지|할까|할\s*수\s*있|해도\s*되|하면\s*되나요)'
ENGINE = re.compile(r'경유\s*(?:발전기|엔진)|연료\s*(?:는|:)?\s*경유')
POLLUTANT_NAMES = {'PM2.5':'PM2.5','초미세먼지':'PM2.5','PM10':'PM10','NOX':'NOx','SOX':'SOx',
                   'SO2':'SOx','SO₂':'SOx','황산화물':'SOx','이산화황':'SOx','CO':'CO','NMVOC':'NMVOC'}
POLLUTANT = re.compile(r'(?<![A-Za-z0-9])(?:PM\s*2\.5|PM\s*10|NOx|SOx|SO[₂2]|NMVOC|CO(?![₂2]))(?![A-Za-z0-9])'
                       r'|초미세\s*먼지|황산화물|이산화황',re.I)
L = r'(?:L|ℓ|리터)(?![A-Za-z])'
KW = r'kW(?![A-Za-z/])'
KWH = r'kWh(?![A-Za-z/])'
TEST_FUEL = r'(?:연간\s*)?(?:시험|점검)\s*운전\s*(?:경유|연료(?:량)?|사용량|소모량)(?:\s*(?:사용량|소모량))?'
FACTOR_NAMES = {'PM2.5':r'(?:PM\s*2\.5|초미세\s*먼지)', 'SOx':r'(?:SOx|SO[₂2]|황산화물|이산화황)'}
SPECS = {
    'test_before': (rf'(?:기준|기존|대체\s*전)\s*{TEST_FUEL}',rf'{L}(?:\s*/\s*년)?'),
    'test_after': (rf'(?:대안|변경|대체\s*후)\s*{TEST_FUEL}',rf'{L}(?:\s*/\s*년)?'),
    'hours': (r'(?:정전(?:\s*(?:목표(?:\s*시간)?|시간|기간))?|(?:비상\s*발전은?|최대\s*연속\s*운영))(?:\s*(?:최대|총))?', r'시간'),
    'load': (r'(?:필수|중요|핵심)\s*(?:전기\s*)?부하', KW),
    'pv': (r'(?:(?:정전\s*중|야간)\s*)?태양광(?:\s*(?:출력|발전\s*출력))?', KW),
    'capacity': (r'배터리\s*(?:정격\s*)?용량|ESS\s*용량', KWH),
    'inverter': (r'(?:배터리\s*)?(?:최대\s*)?방전\s*출력|인버터(?:\s*출력)?', KW),
    'initial': (r'(?:정전\s*)?(?:시작|초기)\s*(?:충전율|SOC)', r'%'),
    'floor': (r'(?:최저|최소|하한)\s*(?:충전율|SOC)', r'%'),
    'eta': (r'방전\s*효율', r'%'),
    'charge_kw': (r'(?:배터리\s*)?(?:최대\s*)?충전\s*출력', KW),
    'charge_eta': (r'충전\s*효율', r'%'),
    'generator': (r'경유\s*발전기\s*(?:유효\s*)?(?:전기\s*)?출력', KW),
    'fuel': (r'(?:정전\s*중\s*)?(?:사용\s*가능한|남은)\s*경유|정전\s*연료\s*한도', rf'{L}(?!\s*/)'),
    'burn': (r'발전\s*전력당\s*경유\s*사용량|경유\s*소비율|경유\s*연료\s*원단위', rf'{L}\s*/\s*kWh'),
    'engine_hp': (r'(?:경유\s*)?엔진\s*정격\s*축\s*출력|정격\s*축\s*출력', r'hp(?![A-Za-z])'),
    'thermal_kw': (r'(?:엔진\s*)?(?:정격\s*)?열\s*입력',r'kW(?:열|th)?(?![A-Za-z/])'),
    'sulfur_ppm': (r'(?:경유(?:의)?\s*)?황\s*함(?:유)?량',r'(?:ppm|mg\s*/\s*kg)(?![A-Za-z])'),
    'density': (r'(?:경유(?:의)?\s*)?밀도',rf'kg\s*/\s*{L}'),
    **{key:(rf'{FACTOR_NAMES.get(name,name)}\s*(?:현장\s*)?(?:(?:배출\s*)?계수)?',rf'g\s*/\s*{L}')
       for name,key in FACTORS.items()},
}
SIDE_FUEL = re.compile(r'(?:기준|기존|대안|변경|대체\s*[전후])(?:의)?\s*'
                       r'(?:(?:경유|연료|발전기|엔진)(?:의)?\s*){0,2}(?:황\s*함(?:유)?량|밀도)')
PROFILE = re.compile(r'정전\s*구간\s*(\d{1,2})\s*(?:번)?\s*[:：=]\s*')
CHOICE_INPUTS = {
    'island': (r'독립\s*운전(?:이|은|을)?\s*(?:은|는|이|가|:)?\s*(?:가능|됩니다)(?!\s*(?:한가|할까|할지|하지|할까요|[?？]))',
               r'독립\s*운전(?:이|은|을)?\s*(?:은|는|이|가|:)?\s*(?:불가|안\s*됩|못\s*합|할\s*수\s*없)'),
    'uncontrolled': (r'후처리(?:가|는)?\s*(?:없|미\s*설치)|무\s*후처리|무\s*방지',
                     r'후처리(?:가|는)?\s*(?:있|적용|설치)|(?:DPF|SCR)\s*(?:장착|설치|적용)'),
}
BOOL_LABELS = {'island':'정전 중 독립운전','uncontrolled':'무후처리 경유 엔진','ap42':'AP-42 공개계수',
               'eea':'EMEP/EEA 공개계수','kr_diesel':'국내 경유 품질 상한',
               'site_only':'현장 배출계수만 사용',
               'diesel':'경유 연료','intent':'검토 범위','pollutant':'배출 물질','region':'평가 지역',
               'co_pollutants':'함께 계산하는 배출 물질','hybrid':'경유 병행',
               'profile':'정전 구간별 부하와 태양광','single':'단일 구간 전환','hourly':'기준·대안 시간대별 경유',
               'events':'목적별 발전기 일지','event_year':'일지 확인 연도','baseline_log_year':'기준 연간 시험운전 전체를 일지로 확인'}
EVENT = re.compile(r'(?:운전\s*일지\s*|일지\s*)?(20\d{2}-\d{2}-\d{2})[,\s]+'
                   r'(\d{1,2}):(\d{2})\s*(?:[~∼–-]|부터)\s*(\d{1,2}):(\d{2})\s*')
EVENT_PURPOSE = {
    'test':r'(?:정기\s*|의무\s*)?(?:시험\s*운전|점검\s*운전)',
    'outage':r'실제\s*정전|비상\s*운전|정전\s*(?:대응|운전)',
    'other':r'기타\s*운전|최대수요\s*제어',
    'unknown':r'(?:운전\s*)?(?:목적|용도)\s*(?:미확인|미분류)',
}
EVENT_YEAR = re.compile(r'(?:운전\s*)?일지\s*(?:확인|평가|대상)?\s*연도'+ATTACH+r'(20\d{2})\s*년')
BASELINE_LOG = re.compile(r'(20\d{2})\s*년\s*(?:전체\s*)?시험\s*운전\s*(?:일지|원장|기록)(?:을|를|이|은)?'
                          r'.{0,18}(?:전체|전부).{0,18}기준\s*연간\s*시험\s*운전.{0,12}(?:쓰|써|사용|적용)')
EVENT_EXAMPLE = '같은 발전기의 일지를 붙여 넣으면 시험·정전·기타 운전을 따로 합산합니다. 예: 일지 2025-02-01 09:30–10:00 시험운전: 경유 4L, 발전량 12kWh'


def _numeric(text,label,unit):
    return list(re.finditer(rf'(?:{label}){ATTACH}(?P<amount>{NUM})\s*(?:{unit})',text,re.I))


def _daily_fuel(text):
    markers=list(DAILY_ROW.finditer(text))
    rows=[]
    for i,match in enumerate(markers):
        h1,m1,h2,m2=map(int,match.groups())
        if m1>=60 or m2>=60:
            raise ValueError('시각의 분은 00~59 사이로 알려주세요.')
        clause=text[match.end():markers[i+1].start() if i+1<len(markers) else len(text)]
        row=dict(start=60*h1+m1,end=60*h2+m2)
        for key,side in (('before','기준'),('after','대안')):
            values = _numeric(clause,rf'{side}\s*(?:경유|연료량|연료)(?:\s*사용량)?',rf'{L}(?!\s*/)')
            values = [item for item in values if not re.match(NEG,clause[item.end():])]
            if len(values)!=1 or re.match(TAIL,clause[values[0].end():]):
                raise ValueError('각 시간대에서 기준과 대안 경유를 각각 L 단위로 알려주세요. 예: 시간대 10:00~11:00: 기준 경유 18L, 대안 경유 4L')
            row[key]=number_value(values[0]['amount'])
        rows.append(row)
    if len({(row['start'],row['end']) for row in rows})!=len(rows):
        raise ValueError('같은 시간대는 한 번만 입력해 주세요.')
    return rows, text[markers[0].start():] if markers else ''


def _event_rows(text):
    markers = list(EVENT.finditer(text))
    rows = {}
    for index,match in enumerate(markers):
        day,h1,m1,h2,m2 = match.groups()
        end = markers[index+1].start() if index+1<len(markers) else len(text)
        clause = text[match.end():end]
        if int(m1)>59 or int(m2)>59:
            raise ValueError('일지 시작·종료 시각의 분을 확인해 주세요.')
        category = next(((key,found) for key,pattern in EVENT_PURPOSE.items()
                         if (found:=re.match(pattern,clause)) and not re.match(NEG,clause[found.end():])),None)
        if category is None:
            raise ValueError('각 일지의 목적을 시험운전, 실제 정전, 기타 운전, 목적 미확인 중 하나로 입력해 주세요.')
        key,purpose = category
        row = dict(date=day,start=int(h1)*60+int(m1),end=int(h2)*60+int(m2),purpose=key)
        clause = clause[purpose.end():]
        for measurement,label,unit in (('fuel',r'(?:경유|연료)(?:\s*(?:사용량|소모량))?',rf'{L}(?!\s*/)'),
                                       ('generation',r'(?:발전전력량|발전량|발전\s*전력량)',KWH)):
            values = _numeric(clause,label,unit)
            accepted = {number_value(found['amount']) for found in values if not re.match(NEG,clause[found.end():])}
            absent = re.search(rf'(?:{label})\s*(?:미기록|미확인|확인\s*필요)',clause)
            if len(accepted)>1 or accepted and absent:
                raise ValueError('한 일지의 경유와 발전량은 각각 한 값으로 알려주세요.')
            if accepted:
                row[measurement] = accepted.pop()
            elif absent:
                row[measurement] = None
        identifier = event_id(row)
        if identifier in rows:
            raise ValueError('같은 날짜·시각의 일지는 한 번만 입력해 주세요.')
        rows[identifier] = row
    return list(rows.values()),text[markers[0].start():] if markers else ''


def _values(text,pending):
    items = {}

    def put(key,value,quote):
        label = NUMBERS[key][0] if key in NUMBERS else BOOL_LABELS[key]
        if key in items and items[key]['value']!=value:
            raise ValueError(f'{label}에 적용할 값 하나를 알려주세요.')
        items[key] = dict(key=key,value=value,quote=quote,label=label)

    def number(match,key,clause):
        tail = clause[match.end():]
        if re.match(NEG,tail):
            return None
        if re.match(TAIL,tail) or key in ('test_before','test_after') and re.match(r'\s*/\s*(?:일|회|h|월|분|시간)',tail,re.I):
            raise ValueError(NUMBERS[key][0]+'을 같은 집계 범위의 숫자 하나로 알려주세요.')
        return number_value(match['amount'])

    markers = list(PROFILE.finditer(text))
    plain = text[:markers[0].start()] if markers else text
    for key,(label,unit) in SPECS.items():
        clause = plain if markers and key in ('hours','load','pv') else text
        for match in _numeric(clause,label,unit):
            if (amount := number(match,key,clause)) is not None:
                put(key,amount,match[0])
    for match in _numeric(text,SPECS['thermal_kw'][0],r'MW(?:열|th)?(?![A-Za-z/])'):
        if (amount := number(match,'thermal_kw',text)) is not None:
            put('thermal_kw',amount*1000,match[0])
    for match in _numeric(text,SPECS['density'][0],r'kg\s*/\s*m[³3](?![A-Za-z])'):
        if (amount := number(match,'density',text)) is not None:
            put('density',amount/1000,match[0])
    daily,quote=_daily_fuel(text)
    if daily:
        put('hourly',daily,quote)
    events,quote = _event_rows(text)
    if events:
        put('events',events,quote)
    if year:=EVENT_YEAR.search(text):
        put('event_year',year[1],year[0])
    if complete:=BASELINE_LOG.search(text):
        tail = text[complete.end():]
        if (re.match(r'\s*(?:도\s*(?:되|돼|괜찮)|는지|려면|할\s*수|하면\s*되|할지)',tail)
                or re.search(r'누락|일부만|빠졌|못\s*(?:구|확인)|불완전',text)):
            raise ValueError('제공한 일지는 목적별 부분합으로 표시했습니다. 기준 연간 연료에 적용하려면 그 해의 모든 시험운전 기록이 있는지 먼저 확인해 주세요.')
        if not re.match(NEG,tail):
            put('baseline_log_year',complete[1],complete[0])
    if markers:
        profile=[]
        for index,marker in enumerate(markers):
            stop = markers[index+1].start() if index+1<len(markers) else len(text)
            clause = text[marker.end():stop]
            row = dict(segment=int(marker[1]))
            for key,(label,unit) in {'hours':(r'길이|지속(?:\s*시간)?|구간\s*시간',r'시간'),
                                     'load':SPECS['load'],'pv':SPECS['pv']}.items():
                matches = _numeric(clause,label,unit)
                if not matches and key=='hours':
                    first = re.match(rf'\s*(?P<amount>{NUM})\s*시간',clause)
                    matches = [first] if first else []
                values = {value for match in matches if (value:=number(match,key,clause)) is not None}
                if len(values)>1:
                    raise ValueError(f"정전 구간 {row['segment']}의 {NUMBERS[key][0]}을 하나로 알려주세요.")
                if values:
                    row[key] = values.pop()
            if not row.keys()-{'segment'}:
                raise ValueError('정전 구간의 지속시간·필수 부하·태양광 중 입력할 조건을 알려주세요.')
            profile.append(row)
        if len({row['segment'] for row in profile})!=len(profile):
            raise ValueError('같은 정전 구간 번호는 한 번만 적어 주세요.')
        put('profile',profile,text[markers[0].start():])
    if match := SINGLE.search(text):
        put('single',True,match[0])
    for key,(yes,no) in CHOICE_INPUTS.items():
        positive = re.search(yes,text,re.I)
        negative = re.search(no,text,re.I)
        if negative:
            put(key,False,negative[0])
        elif positive and not re.match(r'\s*(?:한가|할지|아니|하지|[?？])',text[positive.end():]):
            put(key,True,positive[0])
    if match := ENGINE.search(text):
        if not re.match(r'\s*(?:가|는|이|를)?\s*(?:아니라|아니고)',text[match.end():]):
            put('diesel',True,match[0])
    if match := re.search(r'현장\s*(?:배출)?계수만',text):
        put('site_only',True,match[0])
    elif match := NO_AP42.search(text):
        put('ap42',False,match[0])
    elif match := AP42.search(text):
        if not re.match(REFERENCE_REPLY,text[match.end():]):
            put('ap42',True,match[0])
    if match := re.search(r'(?:EMEP\s*/\s*EEA|EMEP|EEA).{0,15}(?:빼|제외|적용하지)',text,re.I):
        put('eea',False,match[0])
    elif (match := EEA.search(text)) and not re.match(REFERENCE_REPLY,text[match.end():]):
        put('eea',True,match[0])
    if match := re.search(rf'{KR_CAP}\s*(?:을|를)?\s*(?:제외|빼|적용하지)',text):
        put('kr_diesel',False,match[0])
    elif (match := re.search(rf'{KR_CAP}\s*(?:을|를)?\s*(?:적용|사용|써)',text)) and not re.match(REFERENCE_REPLY,text[match.end():]):
        put('kr_diesel',True,match[0])
    positive = [match for match in POLLUTANT.finditer(text) if not re.match(NEG,text[match.end():])]
    if positive:
        kinds = list(dict.fromkeys(POLLUTANT_NAMES[re.sub(r'\s+','',match[0]).upper()] for match in positive))
        put('pollutant',kinds[0],positive[0][0])
        if len(kinds)>1:
            put('co_pollutants',kinds[1:],text[positive[0].start():positive[-1].end()])
    if match := NO_HYBRID.search(text):
        put('hybrid',False,match[0])
    elif match := HYBRID.search(text):
        put('hybrid',True,match[0])
    elif (match:=HYBRID_COMPARE.search(text)) and (PURE_ONLY.search(text) or re.search(r'전량\s*교체|전부\s*교체',text)):
        put('hybrid',True,match[0])
    elif match:=PURE_ONLY.search(text):
        put('hybrid',False,match[0])
    if not items:
        # An unlabelled answer has one meaning only when exactly one pending field uses that unit.
        bare = {}
        for key in set(pending).intersection(SPECS):
            if match:=re.fullmatch(rf'(?P<amount>{NUM})\s*(?:{SPECS[key][1]})\s*(?:입니다|이에요|이요|요)?[.!]?',text,re.I):
                bare[key] = (number_value(match['amount']),match[0])
        if len(bare)==1:
            key,(value,quote) = bare.popitem()
            put(key,value,quote)
        elif len(bare)>1:
            raise ValueError('이 단위를 쓰는 입력이 두 가지 이상입니다. 항목 이름과 값을 함께 알려주세요.')
    return list(items.values())


def _intent(text, fields, updates):
    old = fields.get('intent')
    if 'baseline_log_year' in updates:
        return ('both' if old in ('outage','both') or fields.get('hours') or fields.get('profile') else 'annual'),text
    if updates.keys() & {'events','event_year'}:
        return 'logs',text
    if daily:=DAILY.search(text):
        return 'hourly',daily[0]
    if (records := RECORDS.search(text)) and re.search(r'비상\s*운전|점검|시험',text) and re.search(r'분리|구분|검증|확인',text):
        return 'logs', records[0]
    if match := NEEDS_BOTH.search(text):
        return 'both',match[0]
    annual = TEST.search(text)
    outage = OUTAGE.search(text) or HYBRID.search(text) or (HYBRID_COMPARE.search(text) if 'hybrid' in updates else None)
    if narrow := re.search(r'(시험\s*운전|정전)\s*만',text):
        return ('annual' if narrow[1].startswith('시험') else 'outage'),narrow[0]
    if annual and outage or annual and old in ('outage','both') or outage and old in ('annual','both'):
        return 'both',(outage or annual)[0]
    if annual:
        return 'annual',annual[0]
    if outage:
        return 'outage',outage[0]
    if old=='logs':
        if {'test_before','test_after'}&updates.keys():
            return 'annual',text
        if {'load','pv','generator','capacity','profile','island'}&updates.keys():
            return 'outage',text
    return old,None


def _merge(fields, updates):
    proposed = {**fields,**updates}
    if updates.get('region') and fields.get('region') not in (None,updates['region']):
        proposed = updates.copy()
    for reference, alternate in (('ap42','eea'),('eea','ap42')):
        if updates.get(reference) and alternate not in updates:
            proposed.pop(alternate,None)
    if any(updates.get(key) for key in ('ap42','eea','kr_diesel')):
        if updates.get('site_only'):
            raise ValueError('현장 계수만 쓸지, 공개 참고값을 적용할지 하나를 골라 주세요.')
        proposed.pop('site_only',None)
    elif updates.get('site_only'):
        for key in ('ap42','eea','kr_diesel'):
            proposed.pop(key,None)
    if proposed.pop('single',False):
        proposed.pop('profile',None)
    if 'hourly' in updates and fields.get('region') in (None,proposed.get('region')):
        windows = {(row['start'],row['end']):row for row in (*fields.get('hourly',()),*updates['hourly'])}
        proposed['hourly'] = [windows[key] for key in sorted(windows)]
    if 'events' in updates:
        same_region = fields.get('region') in (None,proposed.get('region'))
        rows = {event_id(row):row for row in fields.get('events',())} if same_region else {}
        for row in updates['events']:
            identifier = event_id(row)
            rows[identifier] = {key:value for key,value in {**rows.get(identifier,{}),**row}.items() if value is not None}
        proposed['events'] = [rows[key] for key in sorted(rows)]
    if 'test_before' in updates and 'baseline_log_year' in updates:
        raise ValueError('기준 연간 시험운전에 일지 합계와 별도 연료값 중 하나를 적용해 주세요.')
    if 'test_before' in updates:
        proposed.pop('baseline_log_year',None)
    if 'baseline_log_year' in updates:
        proposed.pop('test_before',None)
    if 'profile' in proposed:
        profile = {row['segment']:row for row in fields.get('profile',())} if 'profile' in updates and 'region' not in updates else {}
        for row in proposed['profile']:
            idx = row['segment']
            profile[idx] = {**profile.get(idx,{}),**row}
        proposed['profile'] = [profile[idx] for idx in sorted(profile)]
        if {'load','pv'}&updates.keys() and 'profile' not in updates and proposed.get('island') is not False:
            raise ValueError('현재 정전은 여러 구간입니다. 바꿀 구간 번호를 붙이거나 “단일 구간으로” 지정해 주세요.')
    if set(updates)&{'generator','fuel','burn'} and 'hybrid' not in updates:
        proposed['hybrid'] = True
    if 'pollutant' in updates and 'co_pollutants' not in updates:
        proposed.pop('co_pollutants',None)
    if any(key in fields and fields[key]!=updates[key]
           for key in {'engine_hp','thermal_kw','uncontrolled'}&updates.keys()):
        for key in FACTORS.values():
            if key not in updates:
                proposed.pop(key,None)
    return proposed


def try_respond(previous,text,regions,*,config=None):
    """Ask for the next unresolved physical input and keep accepted context by scope."""
    from .conversation import new_state

    old = previous or {}
    active = old.get('route')==KIND and not RESET.search(text)
    opening = OPEN.search(text) and (TEST.search(text) or OUTAGE.search(text) or HYBRID.search(text) or DAILY.search(text)
                                     or EVENT.search(text) or re.search(r'태양광|배터리|저장\s*장치|매연',text))
    if MARINE.search(text) or not active and not opening:
        return None
    if active and not opening and re.search(r'보일러|운행\s*제한|굴뚝|항만\s*육상|내일.{0,16}(?:농도|전망|예보)|건강\s*편익',text):
        return None
    saved = deepcopy(old or new_state())
    archive_result(saved)
    fields = deepcopy(saved['fields']) if active else {}
    pending = tuple((saved.get('pending_recheck') or {}).get('keys',())) if active else ()
    question = ((saved['question']+'\n추가 조건: ' if active else '')+text)[-4000:]
    state = new_state()
    state.update(route=KIND,fields=fields,revision=saved['revision']+1,history=saved['history'],
                 question=question,messages=[*saved['messages'][-38:],dict(role='user',content=text)])

    def reply(content='',keys=(),prompt=''):
        if prompt:
            choices = list(CHOICES.get(keys[0],())) if len(keys)==1 else []
            state['clarification'] = dict(prompt=prompt,choices=choices,reason='연간 시험운전과 정전 한 건의 입력·계산을 구분합니다.')
            if keys:
                state['pending_recheck'] = dict(keys=list(keys),prompt=prompt,origin=KIND)
        state['messages'].append(dict(role='assistant',content='\n\n'.join(filter(None,(content,prompt)))))
        return state

    def hold(prompt):
        if active and old.get('result'):
            state.update(result=old['result'],result_revision=result_revision(old))
        return reply(keys=pending,prompt=prompt)

    try:
        if re.search(r'이중\s*연료|혼소\s*엔진|혼합\s*연료',text):
            return hold('경유만 사용하는 엔진의 계수는 같은 연료 경계에서 적용합니다. 이중연료 엔진은 연료별 소비량과 해당 운전의 배출계수를 확인해 주세요.')
        code,problem = resolve(text,regions)
        if problem and (opening or re.search(r'평가\s*지역|시군구',text)):
            return hold(str(problem))
        if SIDE_FUEL.search(text):
            return hold('이 산식은 기준과 대안에서 같은 연료를 쓸 때 적용합니다. 양쪽에 공통으로 쓸 황함량과 밀도인지 확인해 주세요. 연료가 다르면 운전별 SO₂ 배출계수가 필요합니다.')
        items = _values(text,pending)
        if code and (opening or is_region_reply(text,code,regions)):
            name = next(row['name'] for row in regions if row['code']==code)
            items.append(dict(key='region',value=name,quote=text,label=BOOL_LABELS['region']))
        updates = {row['key']:row['value'] for row in items}
        selected = updates.get('pollutant')
        if (fields.get('co_pollutants') and selected in [fields['pollutant'],*fields['co_pollutants']]
                and 'co_pollutants' not in updates and FACTORS[selected] in updates
                and not re.search(rf'{re.escape(selected)}\s*만',text,re.I)):
            # An explicit coefficient edit updates its species and preserves the jointly selected scope.
            items = [row for row in items if row['key']!='pollutant']
            updates.pop('pollutant')
        intent,quote = _intent(text,fields,updates)
        if intent is None and opening:
            intent,quote = 'review',opening[0]
        if quote and fields.get('intent')!=intent:
            updates['intent'] = intent
            items.append(dict(key='intent',value=intent,quote=quote,label=BOOL_LABELS['intent']))
        if not items:
            return None
        proposed = _merge(fields,updates)
        proposed.setdefault('intent',intent)
        confirmed = select(text,items,'시험운전과 정전 한 건, 정격 축출력 hp와 전기 kW를 구분하세요. '
                           '명시된 조건만 확인하고 기록·필드 수치와 공개계수를 새로 만들지 마세요.',config) if config is not None else []
        result = build(proposed,question)
    except ProviderError as error:
        state['extraction'] = dict(message=text,interpreter='llm_rejected',failure_code=error.code,ai_updates={},applied_fields={})
        return hold('이번 문장의 값과 단위를 AI가 확인하지 못했습니다. 바꿀 조건만 다시 알려주세요.')
    except (ValueError,OverflowError) as error:
        return hold(str(error))
    state.update(fields=proposed,result=result)
    if confirmed:
        state['extraction'] = dict(message=text,interpreter='compatible_llm',ai_updates=updates,applied_fields=updates,
            proposals=[dict(key=row['key'],value=row['value'],quote=row['quote'],status='accepted',reason='원문과 단위가 일치')
                       for row in confirmed])
    work=result['document']['work']
    if proposed['intent']=='logs' and not proposed.get('events'):
        return reply(result['summary'],('events',),EVENT_EXAMPLE)
    return reply(result['summary'],work['pending'],work['prompt'])
