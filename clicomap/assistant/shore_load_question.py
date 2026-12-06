"""Use a site's own connection hours, average load and matched NOx factors."""

from copy import deepcopy
from decimal import Decimal
from math import isclose, isfinite
import re

from clicomap.data_access.shore_grid_reference import LOSS_2025, SOX_BASIS, references
from clicomap.planning import shore_vessel_reference

from .conversation_state import archive_result, result_revision
from .evidence_intake import CONFIRM as ALLOW_PROXY, extract as evidence_preference
from .extraction_grounding import ALIASES, MONEY_NUM, NEG, NUM, number_value
from .provider import ProviderError
from . import shore_connection_intake as connection
from .source_selection import select


KIND = 'shore_load'
LAND = r'육상\s*(?:전력|전원)|\bAMP\b'
POWER = r'평균\s*(?:(?:선내\s*)?전기\s*부하|축\s*출력|부하)'
LOAD_ROLES = r'(?:선내\s*)?전기\s*(?:부하|수요)|(?:보조\s*엔진\s*)?축\s*출력'
LOAD_BASIS_REPLY = re.compile(
    r'(?:(?:그\s*(?:부하|수치|값)|(?:평균\s*)?부하)\s*(?:는|은|이|가|:)\s*)?'
    rf'(?:(?:{LOAD_ROLES})\s*(?:이|가)?\s*(?:아니고|아니라|말고)\s*)?'
    rf'(?P<role>{LOAD_ROLES})\s*(?:기준)?\s*'
    r'(?:입니다|이에요|예요|이요|요|으로(?:요|\s*(?:하고|하되|(?:적용)?해\s*(?:줘요?|주세요))))?[.!]?'
)
NUMBER = rf'({NUM})'
ACTUAL = r'실제\s*(?:육상\s*전력\s*)?접속(?:한|된)?\s*(?:시간|기록)|접속시간.{0,22}(?:실제|실측)|접속\s*기록'
AVAILABLE = r'쓸\s*수|가능|계획|가정'
NEW = r'새\s*질문|처음부터|나라호|다른\s*(?:항만|선박)'
ELECTRIC = '평균 부하는 선내 전기 부하입니다'
SHAFT = '평균 부하는 보조엔진 축출력입니다'
USE_AVAILABLE = '가능한 접속시간을 시나리오로 사용'
USE_ALL_HOURS = '입력한 전력 사용시간 전체를 육상전력 접속시간으로 가정'
GRID_MENU = '전력 공급 NOx의 공개 발전소 참고값 보기'
GRID_SOX_MENU = '전력 공급 NOx·SOx의 공개 발전소 참고값 보기'
GRID_SOX_TERM = r'SO[xX₂2]|황\s*산화물|이산화황'
VESSEL_MENU = '보조엔진 배출의 공개 참고값 보기'
VESSEL_CO_VOC = re.compile(r'(?<![A-Za-z])(?:CO(?![A-Za-z0-9₂])|VOC(?:s)?(?![A-Za-z]))|일산화탄소|휘발성\s*유기\s*화합물', re.I)
SULFUR_CAP_CHOICE = '2022년 이후 국내 배출규제해역의 법정 상한을 연료 시나리오로 적용'
SULFUR_CAP_COMMAND = re.compile(
    r'(?:2022\s*년\s*이후\s*)?(?:국내\s*)?(?:황산화물\s*)?배출\s*규제\s*해역(?:의)?\s*'
    r'(?:연료(?:유)?\s*)?(?:황\s*함유량\s*법정|법정(?:\s*황\s*함유량)?)\s*상한(?:값|치)?\s*'
    r'(?:을|으로|으로만)?\s*(?:연료\s*시나리오로|가정값으로|참고값으로)?\s*'
    r'(?:적용|사용|계산|추정)(?:해\s*(?:줘|주세요))?[.!]?'
)
VESSEL_CHOICES = {tier: f'EPA C3 중속 보조엔진 MGO/MDO Tier {tier} 참고값 적용'
                  for tier in shore_vessel_reference.NOX_BY_TIER}
VESSEL_COMMAND = re.compile(
    r'(?:EPA\s*)?C3\s*(?:선박\s*)?(?:의\s*)?중속\s*보조\s*(?:디젤\s*)?엔진\s*'
    r'(?:MGO(?:\s*/\s*MDO)?|MDO)\s*Tier\s*(III|II|I)\s*'
    r'(?:공개\s*)?(?:참고값|대용값)(?:을)?\s*(?:으로\s*)?(?:적용|사용)(?:해\s*줘|해\s*주세요)?[.!]?',
    re.I,
)
SULFUR_LABEL = r'(?:선박\s*|사용\s*)?연료(?:유)?(?:의)?\s*황\s*함유량'
SULFUR_PATTERN = re.compile(rf'{SULFUR_LABEL}\s*(?:은|는|이|을|:)?\s*{NUMBER}\s*(%|ppm)(?![A-Za-z])', re.I)
SULFUR_RANGE = re.compile(rf'{SULFUR_LABEL}\s*(?:은|는|이|을|:)?\s*{NUMBER}\s*(?:%|ppm)?\s*[~～–-]\s*\d', re.I)
OTHER_VESSEL_PROFILE = re.compile(
    r'(?:보조\s*엔진|연료(?:유)?|선박).{0,24}?(LNG|HFO|중유|메탄올|수소|암모니아|고속|저속|C[12])'
    r'\s*(?:으로|로)?\s*(?:(?:사용|변경|전환)(?:해|할|합니다|\s+중)|바꿔|바꾸면|입니다|이에요|예요)', re.I)
GRID_COMMAND = re.compile(
    r'(?P<year>20\d{2})\s*년\s*(?P<plant>[가-힣]{2,8}?)(?:\s*발전소)?\s*공개\s*'
    rf'(?:NOx|질소산화물)?\s*(?:[·,와과]|및)?\s*(?P<sox>{GRID_SOX_TERM})?\s*'
    r'(?:원단위|계수)(?:를)?\s*대용값(?:으로)?\s*(?:적용|사용)(?:해\s*줘|해\s*주세요|할게요)?(?=\s*(?:$|[.!;,\n]))',
    re.I,
)
METHOD = '전기수요 = 평균 선내 전기부하 × 접속시간. 육상전력은 전기수요에서 계속 보조엔진으로 공급하는 몫을 뺀 값입니다. NOx 순감축 = 현장 대체 배출량 − 소비단 전력 공급 배출량.'
DEMAND_METHOD = ('선내 전력수요 = 평균 전기부하 × 전력 사용시간. 육상전력 사용량 = 평균 전기부하 × 실제 또는 가정한 접속시간 × 육상전력 공급 비중. '
                 'NOx 순감축 = 해당 공급량에서의 보조엔진 대체 배출량 − 소비단 전력 공급 배출량.')
SUPPLY_SCOPE = {'title':'미국 EPA 육상전력 기술평가 2022 · 5장 전력 공급 범위',
                'url':'https://nepis.epa.gov/Exe/ZyPURL.cgi?Dockey=P1016C86.TXT'}
GRID_METHOD = ('접속한 부두에 전력을 공급하는 계통의 같은 기간 소비단 NOx 계수를 사용합니다. '
               '연간 전력 사용에 배출을 배분할 때는 공급망 평균을, 사업으로 늘어난 전력의 영향을 평가할 때는 시간대별 한계배출을 확인합니다. '
               '발전단 계수만 있으면 송배전 손실을 한 번 반영합니다. 공개 발전소 원단위는 공급 가정을 비교하는 대용값입니다.')
SPLIT_METHOD = ('같은 육상전력 사용량에 선박 보조엔진 계수와 소비단 전력 계수를 각각 곱합니다. '
                '항만의 직접 대체량과 발전 배출을 따로 표시하고, 순감축은 두 값의 차이로 계산합니다.')
BERTH_USE = re.compile(rf'(?P<load>{NUM})\s*kW\s*(?:로|의)\s*(?P<hours>{NUM})\s*시간\s*(?:동안\s*)?'
                       r'전기(?:를)?\s*(?:쓰|쓴|사용|공급)|(?P<duration>'+NUM+r')\s*시간\s*(?:동안\s*)?'
                       rf'(?P<power>{NUM})\s*kW\s*(?:의\s*)?전기(?:를)?\s*(?:쓰|쓴|사용|공급)',re.I)
ANNUAL_TOTAL = r'(?:접속|전력\s*사용|접안)\s*시간(?:은|이|는|을)?\s*(?:한\s*해|1\s*년|연간)\s*(?:전체\s*)?(?:합|합계|총합)'
UNIT_QUESTION = r'kg\s*/\s*MWh.{0,35}kWh|kWh.{0,35}kg\s*/\s*MWh'
ENERGY_REQUEST = r'(?:필요한\s*총\s*전력량|선내\s*전력\s*수요|전기\s*사용량|kWh|보조엔진|(?:전력망|계통|선박).{0,18}(?:배출|NOx))'
DEMAND_SCOPE = r'선박|보조\s*엔진|선내'
FACTOR_TO_G_KWH = {'g/kWh':1,'kg/MWh':1,'kg/kWh':1000,'g/MWh':.001}
FLEET_COUNT = re.compile(rf'{NUMBER}\s*척(?!당)')
FLEET_TOTAL = re.compile(rf'(?:모두\s*)?(?:합쳐(?:서)?|합계(?:는|가)?|합산(?:하면)?|통틀어|총)\s*{NUMBER}\s*시간')
FLEET_EACH = re.compile(rf'(?:척당|한\s*척당|선박마다|배마다|각각)\s*(?:접안\s*|정박\s*)?(?:시간은\s*)?{NUMBER}\s*시간')
FLEET_LOAD = re.compile(rf'(?P<basis>척당\s*(?:동일한\s*)?|모든\s*선박의\s*동일한\s*|(?:접안\s*)?시간\s*가중)\s*'
                        rf'(?:평균\s*)?(?:전기\s*부하\s*)?(?:는|가|:)?\s*(?P<load>{NUM})\s*kW(?![A-Za-z])',re.I)
CONNECTED_LOAD = re.compile(rf'접속\s*(?:중|시간\s*가중)\s*(?:평균\s*)?전기\s*부하\s*(?:은|가|:)?\s*{NUMBER}\s*kW(?![A-Za-z])',re.I)
EQUIPMENT = r'(?:하역\s*)?장비(?:의)?\s*전동화'
BERTH_ONLY = re.compile(r'(?:정박\s*(?:중\s*)?(?:전력|전원)|육상\s*(?:전력|전원)|선박\s*(?:전력|전원))\s*만')
EXCLUDE_EQUIPMENT = re.compile(rf'{EQUIPMENT}.{{0,24}}(?:제외|빼\s*줘)(?!\s*(?:하지|하지는))')
SAME_RATE = re.compile(r'(?:같은|동일한)\s*접속률|접속률(?:은|을|만)?\s*(?:유지|그대로)')
AGGREGATE_CORRECTION = re.compile(r'(?:선박별|척당|배마다|한\s*척).{0,22}(?:아니라|대신|말고).{0,25}(?:합계|합쳐|합산|통틀어|총)')
AGGREGATE_TOTAL = re.compile(r'(?:선박군|선박|배)\s*(?:전체\s*)?(?:(?:접안|정박|접속)\s*시간\s*)?(?:합계|합쳐|합산|통틀어|총)')
BERTH_TIME_ROLE = re.compile(r'전력\s*사용\s*시간|(?:전체\s*)?(?:접안|정박)(?:\s*중)?\s*(?:한\s*)?(?:전체\s*)?(?:사용\s*)?시간|머문\s*시간')
CONNECTED_TIME_ROLE = re.compile(r'(?:실제\s*)?접속(?:한|된)?\s*시간')
CONNECTION_RATE = re.compile(rf'(?:접안(?: 중)?\s*시간\s*(?:대비|중)\s*)?(?:접속률|시간\s*기준\s*접속\s*비율)\s*(?:은|을|이|로|:)?\s*{NUMBER}\s*%',re.I)
TIME_RATE = re.compile(r'접안(?:\s*중)?\s*시간\s*(?:대비|중)|시간\s*기준\s*접속\s*비율')
CALL_RATE = re.compile(r'입항\s*(?:횟수|건수)|접안\s*(?:횟수|건수)|선박\s*수\s*기준')
RATE_PAIR = re.compile(
    rf'(?:접속률|연결\s*비율)(?:은|는|이|을|:)?\s*(?P<a>{NUM})\s*%'
    rf'\s*(?:와|과|및|랑|/|대비|,|대|vs[.]?)\s*(?P<b>{NUM})\s*%',re.I)
RATE_COMPARE = re.compile(r'비교|각각|대안|시나리오|(?:일|했을)\s*때|경우')
RATE_TIME_ANSWER = re.compile(r'접안\s*시간\s*(?:대비|비율|기준)|(?:총\s*)?시간\s*(?:기준|비율)')
RATE_CALL_ANSWER = re.compile(rf'(?:{CALL_RATE.pattern})(?:\s*(?:대비|기준|비율))?')
RATE_TIME_CHOICE = '전체 접안시간 중 접속한 시간 비율'
RATE_CALL_CHOICE = '전체 접안 횟수 중 접속한 횟수 비율'
UNCONNECTED_ENGINE = re.compile(
    r'(?:미접속|(?:접속|신청)하지\s*않(?:은|는)|접속\s*안\s*한)\s*(?:선박|배)'
    r'.{0,15}?보조\s*엔진(?:을|이)?\s*(?:계속|그대로)\s*(?:가동|운전|사용|썼|돌렸)')
TARIFF = re.compile(rf'(?:육상\s*)?(?:전기|전력)\s*(?:변동\s*)?(?:단가|요금)\s*(?:은|는|이|만|를|:)?\s*({MONEY_NUM})\s*원\s*/\s*kWh(?![A-Za-z])',re.I)
TARIFF_REPLACEMENT = re.compile(rf'\s*(?:이|가|는|은)?\s*(?:아니라|아니고|말고|대신)\s*({MONEY_NUM})\s*원\s*/\s*kWh(?![A-Za-z])',re.I)

SPECS = {
    'load': ('평균 부하', 'kW', 1_000_000),
    'fleet_count': ('선박 수', '척', 100_000),
    'shore_load_kw': ('접속 중 평균 전기부하', 'kW', 1_000_000),
    'hours': ('접속시간', '시간', 100_000_000),
    'possible_hours': ('접속 가능시간', '시간', 100_000_000),
    'shore_hours': ('육상전력 접속시간', '시간', 100_000_000),
    'aggregate_hours_pending': ('구분이 필요한 선박군 합산 시간', '선박·시간', 100_000_000),
    'connection_rate_pct': ('접안시간 대비 접속률', '%', 100),
    'tariff_krw_kwh': ('육상전력 전력량 단가', '원/kWh', 1_000_000),
    'engine_load_pct': ('보조엔진 운전 부하율', '%', 100),
    'efficiency': ('축→전기 발전효율', '%', 100),
    'retained': ('전체 전기수요 중 남는 선내 발전 비중', '%', 100),
    'retained_pending_pct': ('분모 확인이 필요한 보조엔진 비율', '%', 100),
    'ship_nox': ('보조엔진 전기 생산 기준 NOx 계수', 'g/kWh', 1000),
    'grid_nox': ('육상전력 소비단 NOx 계수', 'g/kWh', 1000),
    'grid_loss_pct': ('송배전 손실률', '%', 100),
    'ship_sulfur_pct': ('선박 연료 황함유량', '질량%', 0.5),
}


def _updates(text, previous, *, demand_mode=False, fleet=False, scope_review=False, availability=False):
    items = {}

    def put(key, value, quote, label=None):
        if key in items and items[key]['value'] != value:
            raise ValueError(f'{label or SPECS[key][0]}에 값이 여러 개 있습니다. 이번 계산에 적용할 하나의 값을 알려주세요.')
        items[key] = dict(key=key, value=value, quote=quote, label=label or SPECS[key][0])

    if availability:
        connection.parse(text,previous,put,USE_AVAILABLE)
    if scope_review:
        pair = RATE_PAIR.search(text)
        if pair or previous.get('comparison_rates_pct'):
            if pair:
                put('comparison_rates_pct',[number_value(pair[key]) for key in ('a','b')],pair[0],'비교할 두 접속률')
                if cost:=re.search(r'비용|요금',text):
                    put('comparison_cost_requested',True,cost[0],'비교할 전력 비용')
                if emissions:=re.search(r'배출|NOx|질소산화물',text,re.I):
                    put('emissions_requested',True,emissions[0],'비교할 배출량')
            rate_roles = [(role,match) for role,pattern in (('time',RATE_TIME_ANSWER),('calls',RATE_CALL_ANSWER))
                          if (match:=pattern.search(text)) and not re.match(NEG,text[match.end():])]
            if len(rate_roles)==1:
                role,match=rate_roles[0]
                put('comparison_rate_basis',role,match[0],'접속률의 분모')
            if unconnected:=UNCONNECTED_ENGINE.search(text):
                if not re.match(NEG,text[unconnected.end():]):
                    put('unconnected_engine',True,unconnected[0],'미접속 선박의 보조엔진 가동')
        if scope := EXCLUDE_EQUIPMENT.search(text) or BERTH_ONLY.search(text):
            put('berth_only',True,scope[0],'정박 선박의 육상전력만 평가')
        if same := SAME_RATE.search(text):
            put('same_connection_rate',True,same[0],'접속률을 같은 기준으로 유지')
        for price in TARIFF.finditer(text):
            replacement = TARIFF_REPLACEMENT.match(text,price.end())
            if not replacement and re.match(NEG,text[price.end():]):
                continue
            applied = replacement or price
            if re.match(r'\s*(?:부터|까지|[~–]|이상|이하|초과|미만)',text[applied.end():]):
                raise ValueError('평가에 적용할 전력량 단가 하나를 원/kWh로 알려주세요.')
            put('tariff_krw_kwh',number_value(applied[1]),text[price.start():applied.end()])
        for rate in CONNECTION_RATE.finditer(text):
            if re.match(NEG,text[rate.end():]):
                continue
            if pair and pair.start()<=rate.start(1) and rate.end()<=pair.end():
                continue
            if previous.get('comparison_rates_pct'):
                raise ValueError('두 대안을 비교 중입니다. 바꿀 비율을 포함한 두 접속률을 다시 알려주세요.')
            if CALL_RATE.search(text) or not (TIME_RATE.search(text) or previous.get('same_connection_rate')):
                raise ValueError('이 접속률이 전체 접안시간 중 접속한 시간 비율인지 확인해 주세요. 예를 들어 접안시간 대비 접속률 60%입니다.')
            if re.match(r'\s*(?:부터|까지|[~–]|이상|이하|초과|미만)',text[rate.end():]):
                raise ValueError('평가에 적용할 접안시간 대비 접속률 하나를 %로 알려주세요.')
            put('connection_rate_pct',number_value(rate[1]),rate[0])
            put('connection_basis','time_share',rate[0],'접안시간 비율로 접속시간 가정')
        if not fleet:
            for period in re.finditer(rf'(?:접안(?:\s*중)?|정박(?:\s*중)?)\s*(?:전력\s*사용\s*)?시간\s*(?:은|는|이|가|:)?\s*{NUMBER}\s*시간',text):
                if not re.match(NEG,text[period.end():]):
                    put('hours',number_value(period[1]),period[0],'접안 중 전력 사용시간')
                    put('hours_basis','declared',period[0],'전력 사용시간 근거')
        if 'aggregate_hours_pending' in previous and not FLEET_TOTAL.search(text):
            connected, berthed = (next((match for match in pattern.finditer(text) if not re.match(NEG,text[match.end():])),None)
                                  for pattern in (CONNECTED_TIME_ROLE,BERTH_TIME_ROLE))
            if connected and berthed:
                raise ValueError('앞서 입력한 시간이 전체 접안시간인지 실제 접속시간인지 한 가지를 알려주세요.')
            if connected or berthed:
                evidence = connected or berthed
                role = 'connected_actual' if connected and re.search(ACTUAL,text) else 'connected' if connected else 'berth'
                put('aggregate_time_role',role,evidence[0],'앞서 입력한 합산 시간의 용도 확인')

    for match in () if fleet else re.finditer(rf'({POWER})\s*(?:은|는|이|가|:)?\s*{NUMBER}\s*kW(?![A-Za-z])', text, re.I):
        put('load', number_value(match[2]), match[0])
        label = match[1]
        if '전기' in label or '축' in label:
            put('load_basis', 'electric' if '전기' in label else 'shaft', match[0], '평균 부하 기준')
    if 'load' in previous or 'load' in items:
        for clause in connection.clauses(text):
            if basis := LOAD_BASIS_REPLY.fullmatch(clause):
                put('load_basis', 'electric' if '전기' in basis['role'] else 'shaft', basis[0], '평균 부하 기준')

    if fleet:
        for match in FLEET_COUNT.finditer(text):
            if (not re.match(NEG,text[match.end():]) and not re.match(r'\s*(?:기준|마다)',text[match.end():])
                    and not re.search(r'당\s*$',text[:match.start()])):
                put('fleet_count',number_value(match[1]),match[0])
        for segment in re.split(r'[!?。;\n]|\.(?!\d)|,(?!\d)',text):
            connected = bool(CONNECTED_TIME_ROLE.search(segment))
            for basis, pattern in (('total',FLEET_TOTAL),('per_vessel',FLEET_EACH)):
                for match in pattern.finditer(segment):
                    if re.match(NEG,segment[match.end():]):
                        continue
                    if (scope_review and basis=='total' and not connected and not BERTH_TIME_ROLE.search(segment)
                            and (AGGREGATE_CORRECTION.search(segment) or AGGREGATE_TOTAL.search(segment))
                            and ('hours' not in previous or 'shore_hours' in previous)):
                        put('aggregate_hours_pending',number_value(match[1]),match[0])
                        continue
                    key = 'shore_hours' if connected else 'hours'
                    put(key,number_value(match[1]),match[0], '육상전력 접속시간' if connected else '접안 중 전력 사용시간')
                    put(key+'_fleet_scope',basis,match[0],'접속시간 집계 기준' if connected else '접안시간 집계 기준')
                    if connected:
                        put('connection_basis','actual' if re.search(ACTUAL,segment) else 'declared',segment.strip(),'접속시간 근거')
                    else:
                        put('hours_basis','declared',match[0],'사용시간 근거')
        for match in FLEET_LOAD.finditer(text):
            if not re.match(NEG,text[match.end():]) and not re.search(r'접속\s*$',text[:match.start()]):
                put('load',number_value(match['load']),match[0])
                put('load_basis','electric',match[0],'평균 부하 기준')
                put('fleet_load_scope','weighted' if '가중' in match['basis'] else 'uniform',match[0],'선박군 전기부하의 산정 기준')
        if (match:=CONNECTED_LOAD.search(text)) and not re.match(NEG,text[match.end():]):
            put('shore_load_kw',number_value(match[1]),match[0])

    if demand_mode:
        for match in BERTH_USE.finditer(text):
            if fleet or re.match(NEG,text[match.end():]):
                continue
            put('load',number_value(match['load'] or match['power']),match[0])
            put('load_basis','electric',match[0],'선내 전기부하 기준')
            put('hours',number_value(match['hours'] or match['duration']),match[0],'전력 사용시간')
            put('hours_basis','declared',match[0],'전력 사용시간 근거')
        for match in () if fleet else re.finditer(rf'전력\s*사용\s*시간\s*(?:은|는|을|이|:)?\s*{NUMBER}\s*시간',text):
            put('hours',number_value(match[1]),match[0],'전력 사용시간')
            put('hours_basis','declared',match[0],'전력 사용시간 근거')
        if (annual:=re.search(ANNUAL_TOTAL,text)) and ('hours' in previous or 'hours' in items):
            put('hours_scope','annual_total',annual[0],'전력 사용시간의 집계 범위')
        for match in re.finditer(rf'(?:보조\s*엔진을?\s*)?(?:평균\s*)?{NUMBER}\s*%\s*부하(?:로|에서)',text):
            if re.search(r'보조\s*엔진',text):
                put('engine_load_pct',number_value(match[1]),match[0])
        if text==USE_ALL_HOURS and 'hours' in previous:
            put('connection_basis','all_scenario',text,'육상전력 접속시간 근거')

    hours_pattern = rf'(?:연간?\s*{NUMBER}\s*시간\s*(?:전기|접속|동안)|(?:실제\s*)?접속\s*시간\s*(?:은|는|이|가|:)?\s*{NUMBER}\s*(?:시간|h))'
    for match in () if fleet or availability else re.finditer(hours_pattern, text, re.I):
        hours = number_value(match[1] or match[2])
        actual = re.search(ACTUAL, text)
        if demand_mode:
            if match[2] and ('hours' in previous or 'hours' in items):
                put('shore_hours',hours,match[0])
                put('connection_basis','actual' if actual else 'declared',match[0],'육상전력 접속시간 근거')
            elif 'hours' not in items:
                put('hours',hours,match[0],'전력 사용시간')
                put('hours_basis','actual' if actual else 'declared',match[0],'전력 사용시간 근거')
            continue
        put('hours', hours, match[0])
        if actual:
            put('hours_basis', 'actual', actual[0], '접속시간 기준')
        elif re.search(AVAILABLE, text) or hours != previous.get('hours'):
            put('hours_basis', 'available', match[0], '접속시간 기준')
    if not (demand_mode or availability) and 'hours' in previous and (actual := re.search(ACTUAL, text)):
        put('hours_basis', 'actual', actual[0], '접속시간 기준')
    if not availability and text == USE_AVAILABLE and 'hours' in previous:
        put('hours_basis', 'scenario', text, '접속시간 기준')

    if match := re.search(r'보조\s*엔진.{0,10}(?:모두|전부|완전히)\s*(?:끕니다|끄(?:고|면|겠습니다|기로|세요|는 경우|는 것으로)|정지(?:합니다|하고|하면|시키|하는 경우))', text):
        put('retained', 0, match[0])
    patterns = {
        'efficiency': rf'(?:축.?전기\s*|발전기\s*)?발전\s*효율\s*(?:은|는|:)?\s*{NUMBER}\s*%',
        'retained': rf'전체\s*(?:선내\s*)?전기\s*수요(?:의|\s*중)?\s*{NUMBER}\s*%.{{0,15}}보조엔진',
        'ship_nox': rf'(?:보조\s*엔진|선박)\s*(?:전기\s*생산(?:량)?\s*기준)\s*(?:{ALIASES["NOx"]})\s*(?:배출)?\s*계수\s*(?:은|는|:)?\s*{NUMBER}\s*(g|kg)\s*/\s*(kWh|MWh)(?![A-Za-z])',
        'grid_nox': rf'(?:육상전력\s*)?소비단\s*(?:전력\s*)?(?:{ALIASES["NOx"]})\s*(?:배출)?\s*계수\s*(?:은|는|:)?\s*{NUMBER}\s*(g|kg)\s*/\s*(kWh|MWh)(?![A-Za-z])',
    }
    for key, pattern in patterns.items():
        for match in re.finditer(pattern, text, re.I):
            if re.match(NEG, text[match.end():]):
                continue
            value = number_value(match[1])
            if key in ('ship_nox','grid_nox'):
                mass_conversion=1000 if match[2].lower()=='kg' else 1
                energy_conversion=1000 if match[3].lower()=='mwh' else 1
                if (demand_mode or availability) and (mass_conversion!=1 or energy_conversion!=1):
                    source_unit=('kg' if mass_conversion==1000 else 'g')+'/'+('MWh' if energy_conversion==1000 else 'kWh')
                    put(key+'_source_unit',source_unit,match[0],SPECS[key][0]+' 원문 단위')
                    put(key+'_source_value',value,match[0],SPECS[key][0]+' 원문 수치')
                value=value*mass_conversion/energy_conversion
            put(key, value, match[0])
    if SULFUR_RANGE.search(text):
        raise ValueError('연료 황함유량에 적용할 대표값 하나를 질량% 또는 ppm으로 알려주세요.')
    for match in SULFUR_PATTERN.finditer(text):
        tail = text[match.end():]
        if re.match(NEG, tail):
            continue
        if re.match(r'\s*(?:이하|이상|미만|초과|~|부터)', tail):
            raise ValueError('연료의 황함유량은 상한이나 범위와 구분해, 이번 계산에 사용할 수치 하나를 질량% 또는 ppm으로 알려주세요.')
        value = number_value(match[1])
        put('ship_sulfur_pct', value / 10_000 if match[2].lower() == 'ppm' else value, match[0])
    if availability and {'retained','retained_pending_pct'}<=items.keys():
        raise ValueError('보조엔진을 모두 끄는 경우와 계속 가동하는 경우가 함께 있습니다. 기준으로 쓸 선내 전기수요 비중을 알려주세요.')
    return list(items.values())


def _validate(fields):
    availability = fields.get('availability_review')
    for key, (_, _, maximum) in SPECS.items():
        if key not in fields:
            continue
        value = fields[key]
        if (type(value) not in (float, int) or not isfinite(value) or not 0 <= value <= maximum
                or (key in ('load', 'efficiency', 'fleet_count', 'shore_load_kw') or key=='hours' and not availability) and not value):
            raise ValueError(f'{SPECS[key][0]}의 단위와 범위를 확인해 주세요.')
    if fields.get('grid_loss_pct') == 100:
        raise ValueError('송배전 손실률은 0% 이상 100% 미만이어야 합니다.')
    if 'comparison_rates_pct' in fields:
        rates=fields['comparison_rates_pct']
        if (not isinstance(rates,list) or len(rates)!=2
                or any(type(rate) not in (int,float) or not isfinite(rate) or not 0<=rate<=100 for rate in rates)
                or rates[0]==rates[1] or fields.get('comparison_rate_basis') not in (None,'time','calls')
                or {'connection_basis','connection_rate_pct','shore_hours'} & fields.keys()):
            raise ValueError('비교할 서로 다른 접속률 두 개를 0~100% 안에서 알려주세요.')
    if 'ship_reference_tier' in fields and (fields.get('grid_no_proxy')
            or fields['ship_reference_tier'] not in VESSEL_CHOICES):
        raise ValueError('선택한 보조엔진 대용 계수의 적용 조건과 Tier를 확인해 주세요.')
    if 'ship_sulfur_reference' in fields and (
            'ship_reference_tier' not in fields or 'ship_sulfur_pct' in fields
            or fields['ship_sulfur_reference'] != shore_vessel_reference.SULFUR_CAP['id']):
        raise ValueError('선박 연료에 입력한 황함유량과 규제해역 상한 시나리오 중 한 가지를 사용해 주세요.')
    if 'grid_reference' in fields:
        reference = fields['grid_reference']
        if fields.get('grid_no_proxy') or not isinstance(reference, dict):
            raise ValueError('적용할 발전소 참고값 또는 직접 입력한 소비단 계수를 확인해 주세요.')
        includes_sox = 'generation_sox_g_kwh' in reference
        public = references(include_sox=includes_sox)
        if public.get(reference.get('plant')) != reference or ('grid_nox' in fields and not includes_sox):
            raise ValueError('적용할 발전소 참고값 또는 직접 입력한 소비단 계수를 확인해 주세요.')
    if fields.get('load_basis') not in (None, 'electric', 'shaft') or fields.get('hours_basis') not in (None, 'actual', 'available', 'scenario', 'declared'):
        raise ValueError('부하와 접속시간의 기준을 확인해 주세요.')
    if availability:
        hours,basis,possible = (fields.get(key) for key in ('hours','hours_basis','possible_hours'))
        if bool(basis) != (hours is not None) or basis not in (None,'actual','scenario'):
            raise ValueError('육상전력 사용량을 계산할 실제 접속 또는 시나리오 시간을 확인해 주세요.')
        if fields.get('use_all_possible') and (basis!='scenario' or hours!=possible):
            raise ValueError('시나리오 접속시간과 입력한 접속 가능시간을 확인해 주세요.')
        if hours is not None and possible is not None and hours>possible:
            raise ValueError('같은 선박과 집계 기간의 실제 접속시간은 접속 가능시간 이하여야 합니다.')
        if fields.get('possible_hours_annual') and possible is None or fields.get('hours_annual') and hours is None:
            raise ValueError('연간 합계로 표시할 시간과 그 집계를 확인해 주세요.')
    if fields.get('demand_mode'):
        allowed_bases = ('actual','declared') if 'shore_hours' in fields else (None,'all_scenario','time_share')
        if fields.get('connection_basis') not in allowed_bases or fields.get('hours_scope') not in (None,'annual_total'):
            raise ValueError('전력 사용시간과 육상전력 접속시간의 범위를 확인해 주세요.')
        if (fields.get('connection_basis')=='time_share') != ('connection_rate_pct' in fields):
            raise ValueError('접안시간 비율과 직접 입력한 접속시간 중 하나를 적용해 주세요.')
        if 'fleet_count' in fields or fields.get('fleet_aggregate'):
            fleet = fields.get('fleet_count')
            if (fleet is not None and fleet != int(fleet)) or fields.get('fleet_load_scope') not in (None,'uniform','weighted'):
                raise ValueError('선박 수의 정수 값과 선박군 평균 부하 기준을 확인해 주세요.')
            for key in ('hours','shore_hours'):
                if key in fields and (fields.get(key+'_fleet_scope') not in ('total','per_vessel')
                                      or fleet is None and fields[key+'_fleet_scope']=='per_vessel' or _fleet_hours(fields,key)>SPECS[key][2]):
                    raise ValueError('선박 전체 시간의 합계와 한 척당 시간을 구분해 주세요.')
        if 'hours' in fields and 'shore_hours' in fields and _connection_hours(fields)>_fleet_hours(fields,'hours'):
            raise ValueError('같은 선박·집계기간에서 육상전력 접속시간은 선내 전력 사용시간 이하여야 합니다. 두 시간을 구분해 알려주세요.')
        if {'hours','load','shore_load_kw'}<=fields.keys() and _connection_hours(fields) is not None and fields.get('fleet_load_scope')=='weighted':
            if fields['shore_load_kw']*_connection_hours(fields)>fields['load']*_fleet_hours(fields,'hours'):
                raise ValueError('접속 구간 전력량이 전체 접안 전력수요를 초과합니다. 접속시간과 접속 중 평균 부하를 확인해 주세요.')
    if fields.get('demand_mode') or availability:
        for key in ('ship_nox','grid_nox'):
            if key+'_source_unit' in fields:
                unit,value = fields[key+'_source_unit'],fields.get(key+'_source_value')
                if (unit not in FACTOR_TO_G_KWH or type(value) not in (int,float)
                        or key not in fields or not isclose(value*FACTOR_TO_G_KWH[unit],fields[key])):
                    raise ValueError('입력한 배출계수의 숫자와 단위를 확인해 주세요.')


def _questions(fields):
    if fields.get('availability_review') and 'retained_pending_pct' in fields:
        rate = fields['retained_pending_pct']
        return (f'{rate:g}%는 전체 선내 전기수요 중 보조엔진이 공급하는 몫인가요? '
                '선박 수, 가동시간, 정격 부하의 비율이라면 전력량 비중을 따로 알려주세요.'), ()
    if 'load' not in fields:
        return '보조엔진이 공급하던 평균 전기 부하를 kW로 알려주세요.', ()
    if 'hours' not in fields:
        if 'possible_hours' in fields:
            return ('같은 집계 기간의 실제 접속 합계를 알려주세요. '
                    '가능시간 전체를 쓰는 경우도 시나리오로 계산할 수 있습니다.'), (USE_AVAILABLE,)
        return '실제 접속시간을 알려주세요. 가능시간으로 검토하려면 그 범위를 명시해 주세요.', ()
    if fields.get('hours_basis') not in ('actual', 'scenario'):
        return f"{fields['hours']:,.10g}시간은 실제 접속시간인가요? 가능시간이면 시나리오로 사용할 수 있습니다.", (USE_AVAILABLE,)
    if not fields.get('load_basis'):
        return f"평균 {fields['load']:,.10g}kW는 선내 전기 부하인가요, 보조엔진 축출력인가요?", (ELECTRIC, SHAFT)
    if fields['load_basis'] == 'shaft' and 'efficiency' not in fields:
        return '축출력을 전기 부하로 환산할 발전효율(%)을 알려주세요.', ()
    if 'retained' not in fields:
        return '접속 중 보조엔진을 모두 끄나요? 계속 운전한다면 전체 선내 전기수요 중 보조엔진이 공급하는 비중을 알려주세요.', ()
    return None, ()


def _demand_question(fields):
    if 'aggregate_hours_pending' in fields:
        return '이 선박군 합계가 전체 접안시간인가요, 실제 육상전력 접속시간인가요?',()
    if fields.get('fleet_count'):
        fleet = f"{fields['fleet_count']:,.0f}척"
        if 'hours' not in fields:
            return f'접안 중 전력 사용시간은 {fleet}의 합계인가요, 한 척당 시간인가요? 해당 시간을 알려주세요.',()
        if not fields.get('fleet_load_scope'):
            hours = _fleet_hours(fields,'hours')
            return (f'{fleet}의 선박별 시간을 합하면 {hours:,.10g}시간입니다. 모든 선박에 적용할 척당 동일 전기부하나 '
                    '선박별 접안시간으로 가중한 평균 전기부하를 kW로 알려주세요.'),()
    if fields.get('fleet_aggregate') and 'hours' in fields and not fields.get('fleet_load_scope'):
        return (f"전체 {_fleet_hours(fields,'hours'):,.10g} 선박·시간을 받았습니다. 접안시간으로 가중한 평균 전기부하(kW)나 "
                '모든 선박에 같은 값으로 적용할 전기부하(kW)를 알려주세요.'),()
    if 'load' not in fields:
        return '접안 중의 평균 선내 전기부하를 kW로 알려주세요.',()
    if not fields.get('load_basis'):
        return '입력한 평균 부하는 선내 전기부하인가요, 보조엔진의 축출력인가요?',(ELECTRIC,SHAFT)
    if fields['load_basis']=='shaft' and 'efficiency' not in fields:
        return '축출력을 전기부하로 환산할 발전효율을 알려주세요.',()
    if 'hours' not in fields:
        return '같은 선박의 접안 중 전력 사용시간을 알려주세요.',()
    return None,()


def _fleet_hours(fields, key):
    hours = fields.get(key)
    if hours is not None and fields.get(key+'_fleet_scope')=='per_vessel':
        return hours*fields['fleet_count']
    return hours


def _connection_hours(fields):
    if fields.get('connection_basis')=='time_share':
        hours = _fleet_hours(fields,'hours')
        return hours*fields['connection_rate_pct']/100 if hours is not None else None
    key = 'hours' if fields.get('connection_basis')=='all_scenario' else 'shore_hours'
    return _fleet_hours(fields,key)


def _connection_power(fields, power, connected):
    if connected == 0:
        return power
    if fields.get('fleet_load_scope')=='weighted' and connected!=_fleet_hours(fields,'hours'):
        return fields.get('shore_load_kw')
    return power


def _supply_question(fields):
    connected = _connection_hours(fields)
    if connected is None and fields.get('same_connection_rate'):
        return '유지할 이전 접속률을 확인할 수 없습니다. 전체 접안시간 중 육상전력에 접속하는 비율(%) 또는 같은 집계의 접속시간을 알려주세요.',()
    if connected is None:
        if fields.get('fleet_count'):
            return '육상전력에 접속할 시간은 선박 전체 합계인가요, 한 척당 시간인가요?',(USE_ALL_HOURS,)
        return '입력한 전체 전력 사용시간 중 육상전력을 접속하는 시간은 얼마인가요?',(USE_ALL_HOURS,)
    if _connection_power(fields,fields['load'],connected) is None:
        return '육상전력에 접속하는 시간만 가중한 평균 전기부하를 kW로 알려주세요.',()
    if fields.get('hold_scope') or 'retained' not in fields:
        return '접속 중 보조엔진을 모두 끄나요? 계속 운전한다면 전체 선내 전기수요 중 보조엔진이 공급할 비중을 알려주세요.',()
    return _factor_question(fields) if not fields.get('scope_review') or fields.get('emissions_requested') else (None, ())


def _missing_factors(fields):
    return [SPECS[key][0] for key, value in (('ship_nox', _ship_factor(fields)), ('grid_nox', _grid_factor(fields)))
            if value is None]


def _grid_choices(fields):
    return (GRID_MENU,) if not {'grid_reference','grid_nox','grid_no_proxy'}.intersection(fields) else ()


def _factor_question(fields):
    choices = _grid_choices(fields)
    if not {'ship_reference_tier', 'ship_nox', 'grid_no_proxy', 'excluded_ship_profile'}.intersection(fields):
        choices += (VESSEL_MENU,)
    if 'ship_reference_tier' in fields:
        if 'efficiency' not in fields:
            return '공개 축출력 기준 계수를 적용할 축→전기 발전효율(%)을 알려주세요.', choices
        if not {'ship_sulfur_pct', 'ship_sulfur_reference'}.intersection(fields):
            return ('선내 직접 PM10·PM2.5와 SO₂도 보려면 보급 연료의 황함유량을 알려주세요. '
                    '자료가 없으면 2022년 이후 국내 지정 해역의 기준 적합 연료를 가정해 상한값으로 계산할 수 있습니다.'), (
                        *choices, SULFUR_CAP_CHOICE)
        if choices and fields.get('ship_sulfur_reference'):
            choices += (GRID_SOX_MENU,)
    missing = _missing_factors(fields)
    return (' · '.join(missing)+'를 g/kWh 또는 kg/MWh로 알려주세요.', choices) if missing else (None, ())


def _grid_evidence(fields, inputs, document):
    reference = fields.get('grid_reference')
    if not reference:
        return ''
    from .conversation_models import _input

    loss = fields.get('grid_loss_pct', LOSS_2025['percent'])
    loss_is_public = 'grid_loss_pct' not in fields
    sources = [{key:reference[key] for key in ('title','url','source_id','locator')}]
    if loss_is_public:
        sources.append({key:LOSS_2025[key] for key in ('title','url')})
    document['source_snapshot']['sources'].extend(sources)
    document['grid_reference'] = dict(**reference, loss_pct=loss, loss_is_public=loss_is_public)
    inputs.append(_input('송배전 손실률', loss, '%', '2025년 한전 전국평균 대용값' if loss_is_public else '사용자 입력',
                         LOSS_2025['url'] if loss_is_public else ''))
    if 'grid_nox' in fields:
        return ' 공급 NOx는 입력한 소비단 계수를 유지하고, 공급 SOx에만 발전소 참고값과 송배전 손실률을 적용했습니다.'
    document['grid_reference']['consumer_g_kwh'] = _grid_factor(fields)
    document['method'] += ' 소비단 NOx 계수 = 발전단 NOx 원단위 ÷ (1 − 송배전 손실률).'
    inputs.insert(-1,
        _input('발전단 NOx · '+reference['plant'], reference['generation_g_kwh'], 'g/kWh',
               '2025년 공개 발전 실적 · 공급망에 전용한 대용값', reference['url']))
    inputs.append(_input(SPECS['grid_nox'][0], _grid_factor(fields), 'g/kWh', '발전 원단위 ÷ (1 − 손실률)'))
    return (f" 전력 공급 NOx에는 {reference['plant']}의 2025년 발전 원단위와 "
            f"{'한전 전국평균' if loss_is_public else '입력한'} 손실률 {loss:g}%를 대용했습니다.")


GRID_LIMITATION = ('발전단 원단위의 분모를 송전 투입 전력에 대응시킨 예비 시나리오입니다. 소내전력 범위, '
                   '실제 전력 공급원·항만별 손실·시간별 한계배출은 검증되지 않았습니다.')


def _grid_factor(fields):
    if 'grid_nox' in fields or 'grid_reference' not in fields:
        return fields.get('grid_nox')
    loss = fields.get('grid_loss_pct', LOSS_2025['percent'])
    return fields['grid_reference']['generation_g_kwh'] / (1 - loss/100)


def _grid_sox_evidence(inputs, metrics, document, tables):
    reference = document.get('grid_reference', {})
    energy = document['results'].get('energy')
    if 'generation_sox_g_kwh' not in reference or energy is None:
        return ''
    from .conversation_models import _input, _metric

    generation = reference['generation_sox_g_kwh']
    consumer = generation / (1 - reference['loss_pct']/100)
    supplied = energy * consumer / 1000
    vessel = next((row for row in document.get('ship_reference', {}).get('rows', ())
                   if row['pollutant'] == 'SO₂'), None)
    onsite = None if vessel is None else vessel['onsite_kg']
    net = None if onsite is None else onsite - supplied
    document['grid_sox'] = dict(consumer_g_kwh=consumer, supplied_kg=supplied, onsite_kg=onsite, net_kg=net)
    document['source_snapshot']['sources'].append(dict(SOX_BASIS))
    document['method'] += (' 공급 SOx = 육상전력 × 발전단 SOx 원단위 ÷ (1 − 송배전 손실률) ÷ 1,000. '
                           'SO₂ 질량 기준을 맞춘 시나리오에서 선내 SO₂ 대체량 − 공급 SOx를 계산합니다.')
    basis = '발전사 2025년 공표값의 공급망 대용 · SO₂ 질량 기준으로 비교하는 가정'
    inputs.append(_input('발전단 SOx · '+reference['plant'], generation, 'g/kWh', basis, reference['url']))
    metrics.append(_metric('전력 공급 SOx', supplied, 'kg', basis))
    if net is not None:
        metrics.append(_metric('SO₂ 기준 순감축', net, 'kg', basis))
    tables['육상전력 황산화물 수지'] = [dict(
        공급원_참고=reference['plant'], 발전단_SOx_g_kWh=generation, 송배전_손실률_pct=reference['loss_pct'],
        소비단_SOx_g_kWh=consumer, 선내_SO2_대체_kg=onsite, 전력_공급_SOx_kg=supplied,
        SO2_기준_순감축_kg=net, 범위=basis)]
    note = f' 전력 공급 SOx는 {supplied:,.5g}kg으로 추정합니다.'
    if net is None:
        return note + ' 순감축을 계산하려면 비교할 선박의 선내 SO₂ 대체량을 확인해야 합니다.'
    return note + (f' SO₂ 질량 기준을 맞춘 시나리오에서는 순배출이 {abs(net):,.5g}kg '
                   f'{"감소" if net >= 0 else "증가"}합니다.')


def _ship_factor(fields):
    if 'ship_nox' in fields:
        return fields['ship_nox']
    if 'ship_reference_tier' in fields and 'efficiency' in fields:
        return shore_vessel_reference.NOX_BY_TIER[fields['ship_reference_tier']] / (fields['efficiency']/100)
    return None


def _vessel_evidence(fields, inputs, document):
    tier = fields.get('ship_reference_tier')
    electric_kwh = document['results'].get('energy')
    if tier is None or 'efficiency' not in fields or electric_kwh is None:
        return '', {}
    from .conversation_models import _input

    sulfur_cap = shore_vessel_reference.SULFUR_CAP if 'ship_sulfur_reference' in fields else None
    sulfur_pct = sulfur_cap['percent'] if sulfur_cap else fields.get('ship_sulfur_pct')
    review = shore_vessel_reference.assess(tier, fields['efficiency'], sulfur_pct,
                                         electric_kwh, user_nox=fields.get('ship_nox'),
                                         include_co_voc=fields.get('ship_aux_co_voc', False))
    document['ship_reference'] = review
    document['source_snapshot']['sources'].append(review['source'])
    if sulfur_cap:
        review['sulfur_reference'] = deepcopy(sulfur_cap)
        document['source_snapshot']['sources'].extend(deepcopy(sulfur_cap['sources']))
    document['method'] += ' 선내 대체 배출 = 육상전력 kWh ÷ 발전효율 × 축출력 배출계수 ÷ 1,000.'
    inputs.append(_input('보조엔진 기술 범위', f"{review['engine']} · Tier {tier}", '',
                         '선택한 공개 배출목록 대용값', review['source']['url']))
    if fields['load_basis'] != 'shaft' and not any(item['label']==SPECS['efficiency'][0] for item in inputs):
        inputs.append(_input(SPECS['efficiency'][0], fields['efficiency'], '%'))
    if 'ship_nox' not in fields:
        inputs.append(_input('보조엔진 NOx · 축출력 기준', review['nox_g_shaft_kwh'], 'g/kWh축',
                             'EPA 표 3.5 · 대용값', review['source']['url']))
    if fields.get('ship_aux_co_voc'):
        inputs.extend([
            _input('보조엔진 CO · 축출력 기준', shore_vessel_reference.CO_G_PER_SHAFT_KWH, 'g/kWh축',
                   'EPA 표 3.8 중속 보조엔진 · 대용값', review['source']['url']),
            _input('보조엔진 HC · VOC 환산 전', shore_vessel_reference.HC_G_PER_SHAFT_KWH, 'g/kWh축',
                   'EPA 표 3.8 중속 보조엔진 · 대용값', review['source']['url']),
            _input('HC → VOC 계수', shore_vessel_reference.VOC_HC_RATIO, '',
                   'EPA §3.5.4 대용값', review['source']['url']),
        ])
        document['method'] += ' VOC 축출력 계수 = HC 축출력 계수 × 1.053.'
    if review['sulfur_pct'] is not None:
        if not any(item['label']==SPECS['ship_sulfur_pct'][0] for item in inputs):
            inputs.append(_input(SPECS['ship_sulfur_pct'][0], review['sulfur_pct'], '질량%',
                                 '공개 법정 상한을 가정 · '+sulfur_cap['scope'] if sulfur_cap else
                                 '사용자 입력 · 연료 성적서 확인 전',
                                 sulfur_cap['sources'][0]['url'] if sulfur_cap else ''))
        inputs.append(_input('연료소비율 · 축출력 기준', shore_vessel_reference.FUEL_G_PER_SHAFT_KWH, 'g/kWh축',
                             'EPA 표 3.6 · 대용값', review['source']['url']))
    rows = [dict(물질=row['pollutant'], 축출력계수_g_kWh=row['factor_g_shaft_kwh'],
                 선내_직접_대체량_kg=row['onsite_kg']) for row in review['rows']]
    amounts = ' · '.join(f"{row['pollutant']} {row['onsite_kg']:,.5g}kg"
                         for row in review['rows'] if row['pollutant'] != 'NOx')
    note = f' 선내 직접 대체 추정은 {amounts}입니다.' if amounts else ''
    if sulfur_cap:
        note += (' PM과 SO₂에는 연료 황함유량 0.1질량%의 법정 상한을 적용했습니다. '
                 '지정 해역의 기준 적합 연료 가정이며 실제 연료 성적서와 정화장치 운전 실적은 별도입니다.')
    if fields.get('ship_aux_co_voc'):
        note += ' CO·VOC의 순감축을 계산하려면 같은 공급 전력에서 물질별 배출량을 확인해야 합니다.'
    priority = ' NOx에는 직접 입력한 계수를 우선 적용했습니다.' if 'ship_nox' in fields else ''
    title = '선내 직접 배출 대체량 · EPA 참고계수'
    if sulfur_cap:
        title += ' · PM·SO₂는 황함유량 상한 가정'
    return note + f' 공개 배출계수는 C3 중속 보조디젤 Tier {tier}의 예비 검토용입니다.' + priority, (
        {title: rows} if rows else {})


VESSEL_LIMITATION = ('EPA 대용값은 C3 추진기관을 가진 선박의 MGO/MDO 중속 보조디젤 범위입니다. '
                     '선박 검사성적서, 방지장치·가동부하별 실측과 구분합니다. PM10·PM2.5·SO₂는 선박에서 대체된 직접 배출이며, '
                     '같은 전력의 물질별 발전 배출과 지역농도·건강 영향은 별도 근거가 필요합니다.')


def _energy_balance(fields, power, connected):
    fraction=1-fields['retained']/100
    energy=power*connected*fraction
    values={'energy':energy}
    for key,factor in (('onsite',_ship_factor(fields)),('grid',_grid_factor(fields))):
        if factor is not None:
            values[key]=energy*factor/1000
    if {'onsite','grid'}<=values.keys():
        values['net']=values['onsite']-values['grid']
    return fraction,values


def _demand_report(fields, question, power):
    from .conversation_models import _envelope, _input, _metric

    hours=_fleet_hours(fields,'hours')
    demand=power*hours
    connected=_connection_hours(fields)
    connection_power = _connection_power(fields,power,connected) if connected is not None else None
    fraction=None
    values={'demand':demand}
    if connection_power is not None and 'retained' in fields and not fields.get('hold_scope'):
        fraction,supply=_energy_balance(fields,connection_power,connected)
        values.update(supply)
    labels={'demand':('접안 중 선내 전력수요','kWh'),'energy':('육상전력 사용량','kWh'),
            'onsite':('항만 현장 NOx 대체량','kg'),'grid':('전력 공급 NOx','kg'),'net':('NOx 순감축','kg')}
    if 'energy' in values and 'tariff_krw_kwh' in fields:
        values['electricity_charge'] = _energy_charge(values['energy'],fields['tariff_krw_kwh'])
        labels['electricity_charge'] = ('육상전력 전력량 요금 추정','원')
    metrics=[_metric(labels[key][0],value,labels[key][1]) for key,value in values.items()]
    duration='연간 합계 · ' if fields.get('hours_scope')=='annual_total' else ''
    duration+='실제라고 입력한 값' if fields.get('hours_basis')=='actual' else '질문에 입력한 사용시간'
    power_basis='전기부하' if fields['load_basis']=='electric' else '축출력 · 발전효율로 전기부하 환산'
    inputs=[_input('평균 부하',fields['load'],'kW',power_basis),_input('접안 중 전력 사용시간',hours,'시간',duration)]
    fleet = fields.get('fleet_count')
    aggregate = fleet or fields.get('fleet_aggregate')
    if aggregate:
        load_scope = '선박별 동일 부하 가정' if fields['fleet_load_scope']=='uniform' else '접안시간 가중 평균이라고 입력'
        time_scope = '한 척당 입력 × 선박 수' if fields['hours_fleet_scope']=='per_vessel' else '선박 전체 합계로 입력'
        inputs = [_input('평균 전기부하',power,'kW',load_scope),
                  _input('선박별 사용시간 합계',hours,'선박·시간',time_scope)]
        if fleet:
            inputs.insert(0,_input('대상 선박',fleet,'척'))
        if fields.get('port_name'):
            inputs.insert(0,_input('대상 항만',fields['port_name']))
        if connection_power is not None and 'shore_load_kw' in fields and connected!=hours and fields['fleet_load_scope']=='weighted':
            inputs.append(_input('접속 중 평균 전기부하',connection_power,'kW','접속시간 가중 평균이라고 입력'))
    if 'efficiency' in fields and fields['load_basis']=='shaft':
        inputs.append(_input(SPECS['efficiency'][0],fields['efficiency'],'%'))
    if fields.get('region_name'):
        inputs.insert(0,_input('대상 지역',fields['region_name']))
    if connected is not None:
        basis={'all_scenario':'전체 사용시간에 접속하는 가정','actual':'실제 접속기록이라고 입력',
               'declared':'별도 입력한 접속시간','time_share':'전체 접안시간 × 입력한 접속률 가정'}
        connection_scope = basis[fields['connection_basis']]
        if aggregate and 'shore_hours' in fields:
            connection_scope += ' · '+('한 척당 입력 × 선박 수' if fields['shore_hours_fleet_scope']=='per_vessel' else '선박 전체 합계로 입력')
        inputs.append(_input('육상전력 접속시간',connected,'선박·시간' if aggregate else '시간',connection_scope))
    inputs.extend(_scope_inputs(fields))
    for key in ('engine_load_pct','retained','ship_nox','grid_nox'):
        if key in fields:
            label,unit,_=SPECS[key]
            inputs.append(_input(label,fields[key],unit))
            if key+'_source_unit' in fields:
                inputs.append(_input(label+' · 원문에서 쓴 단위',fields[key+'_source_value'],fields[key+'_source_unit']))
    summary=f'평균 전기부하 {power:,.10g}kW를 {hours:,.10g}시간 사용하면 선내 전력수요는 {demand:,.10g}kWh입니다.'
    if fleet:
        calculation = (f"{fields['hours']:,.10g}시간 × {fleet:,.0f}척 = {hours:,.10g} 선박·시간"
                       if fields['hours_fleet_scope']=='per_vessel' else f'{fleet:,.0f}척의 입력 합계 {hours:,.10g} 선박·시간')
        summary=f'{calculation}을 적용했습니다. 평균 전기부하 {power:,.10g}kW에서 총 전력수요는 {demand:,.10g}kWh입니다.'
    elif aggregate:
        summary=f'선박군 합계 {hours:,.10g} 선박·시간 × 평균 전기부하 {power:,.10g}kW = 총 전력수요 {demand:,.10g}kWh입니다.'
    if fields.get('berth_only'):
        summary = '정박 선박의 육상전력만 평가했습니다. '+summary
    if fields.get('hours_scope')=='annual_total':
        summary+=' 사용시간을 한 해의 합계로 적용했습니다.'
    if 'energy' in values:
        summary+=f" 육상전력 사용량은 {values['energy']:,.10g}kWh입니다."
    if 'electricity_charge' in values:
        summary+=f" 사용자 입력 단가 {fields['tariff_krw_kwh']:,.10g}원/kWh를 적용한 전력량 요금은 {values['electricity_charge']:,.10g}원입니다."
    if 'net' in values:
        summary+=(f" 현장 NOx 대체량은 {values['onsite']:,.10g}kg, 전력 공급 NOx는 {values['grid']:,.10g}kg으로, "
                  f"순배출은 {abs(values['net']):,.10g}kg {'감소' if values['net']>=0 else '증가'}합니다.")
    elif 'onsite' in values:
        summary+=f" 항만 현장 NOx 대체량은 {values['onsite']:,.10g}kg입니다."
    elif 'grid' in values:
        summary+=f" 전력 공급 NOx는 {values['grid']:,.10g}kg입니다."
    document = {'method':DEMAND_METHOD,'source_snapshot':{'sources':[]},'power_kw':power,
                'connected_hours':connected,'shore_fraction':fraction,'results':values}
    summary += _grid_evidence(fields,inputs,document)
    note, tables = _vessel_evidence(fields,inputs,document)
    summary += note + _grid_sox_evidence(inputs,metrics,document,tables)
    if aggregate:
        document.update(aggregate_hours=hours,connected_power_kw=connection_power)
    limitations = ['전력수요는 질문에 입력한 평균부하와 시간을 사용한 산술입니다. 접속시간과 배출계수는 해당 선박과 평가 범위에서 확인해야 합니다.']
    if 'grid_reference' in document:
        limitations.append(GRID_LIMITATION)
    if 'ship_reference' in document:
        limitations.append(VESSEL_LIMITATION)
    if 'tariff_krw_kwh' in fields:
        limitations.append('사용자 입력 단가의 전력량 요금만 계산합니다. 실제 고지서의 기본·수요·접속 요금과 세금은 별도로 확인합니다.')
    return _envelope(KIND,'접안 전력수요와 육상전력 비교',summary,metrics,[],inputs,document,limitations,
                     adapter_request={'fields':fields,'question':question},tables=tables)


def _scope_inputs(fields):
    from .conversation_models import _input

    rows = []
    if rates:=fields.get('comparison_rates_pct'):
        basis=fields.get('comparison_rate_basis')
        status={'time':'전체 접안시간 대비 사용자 가정','calls':'전체 접안 횟수 대비 사용자 가정'}.get(basis,'분모 확인 중')
        rows.append(_input('비교할 접속률',' / '.join(f'{rate:g}%' for rate in rates),'',status))
    if fields.get('unconnected_engine'):
        rows.append(_input('미접속 선박','보조엔진 가동 유지','','사용자 제공 · 접속 중 가동 조건 별도'))
    if fields.get('berth_only'):
        rows.append(_input('이번 대상','정박 선박의 육상전력','', '평가 대상 지정'))
    if 'connection_rate_pct' in fields:
        rows.append(_input('접안시간 대비 접속률',fields['connection_rate_pct'],'%','사용자 입력 · 접안시간에 적용하는 가정'))
    if 'tariff_krw_kwh' in fields:
        rows.append(_input('육상전력 전력량 단가',fields['tariff_krw_kwh'],'원/kWh','사용자 입력 · 고지서 미검증'))
    return rows


def _energy_charge(energy, tariff):
    return float(Decimal(str(energy))*Decimal(str(tariff)))


def _scope_outline(fields, question, required):
    from .conversation_models import _envelope, _input, _metric

    inputs, metrics, notes = _scope_inputs(fields), [], []
    if fields.get('region_name'):
        inputs.insert(0,_input('대상 지역',fields['region_name']))
    if fields.get('berth_only'):
        notes.append('정박 선박의 육상전력만 이번 평가에 포함합니다.')
    if rates:=fields.get('comparison_rates_pct'):
        notes.append(f'접속률 {rates[0]:g}%와 {rates[1]:g}%를 비교할 조건으로 기록했습니다.')
    if fields.get('unconnected_engine'):
        notes.append('미접속 선박의 보조엔진 가동을 반영합니다. 접속 중 보조엔진 조건은 별도로 확인합니다.')
    if 'aggregate_hours_pending' in fields:
        hours = fields['aggregate_hours_pending']
        inputs.append(_input('선박군 합산 시간',hours,'선박·시간','사용자 입력 · 전체 접안/실제 접속 구분 확인 중'))
        metrics.append(_metric('입력한 선박군 합산 시간',hours,'선박·시간','전체 접안/실제 접속 구분 확인 중'))
        notes.append(f'선박군 합계 {hours:,.10g} 선박·시간을 확인했습니다.')
    if 'hours' in fields and 'aggregate_hours_pending' not in fields:
        aggregate = fields.get('fleet_aggregate') or fields.get('fleet_count')
        hours = _fleet_hours(fields,'hours')
        time_label = '접안시간 선박군 합계' if aggregate else '접안 중 사용시간'
        unit = '선박·시간' if aggregate else '시간'
        inputs.append(_input(time_label,hours,unit,'질문에 입력한 시간'))
        metrics.append(_metric(time_label,hours,unit,'사용자 입력을 집계 기준에 맞춰 표시'))
        notes.append(f'{time_label} {hours:,.10g} {unit}을 적용했습니다.')
    if 'shore_hours' in fields and 'hours' not in fields:
        hours = _connection_hours(fields)
        inputs.append(_input('육상전력 접속시간',hours,'선박·시간','사용자 입력'))
        notes.append(f'실제 접속이라고 입력한 합계는 {hours:,.10g} 선박·시간입니다.' if fields.get('connection_basis')=='actual'
                     else f'육상전력 접속시간 합계는 {hours:,.10g} 선박·시간입니다.')
    if 'tariff_krw_kwh' in fields:
        rate = fields['tariff_krw_kwh']
        metrics.append(_metric('전력량 단가 · 사용자 입력',rate,'원/kWh','사용자 입력 · 고지서 미검증'))
        notes.append(f'{rate:,.10g}원/kWh를 사용자 입력으로 기록했습니다. 해당 단가의 원문은 이번 질문입니다.')
    if 'connection_rate_pct' in fields:
        notes.append(f"접안시간에 적용할 접속률은 {fields['connection_rate_pct']:g}%입니다.")
    method = DEMAND_METHOD+' 전력량 요금 = 육상전력 사용량 × 입력한 요금 단가.'
    return _envelope(KIND,'정박 선박 전력 · 확인한 조건',' '.join(notes) or '정박 선박의 전력 조건을 확인합니다.',
                     metrics,[],inputs,dict(method=method,source_snapshot={'sources':[]},results={},scope_pending=required),
                     ['확인된 입력을 표시합니다. 전력량 또는 전력비에 필요한 현장값은 해당 선박·집계 기간 기준으로 받습니다.'],
                     adapter_request={'fields':fields,'question':question},tables={})


def _possible_time_input(fields):
    from .conversation_models import _input

    unit = '시간/년' if fields.get('possible_hours_annual') else '시간'
    return _input('접속 가능시간',fields['possible_hours'],unit,'사용자 입력 · 접속 가능 범위')


def _availability_outline(fields, question, required):
    from .conversation_models import _envelope, _input

    inputs, notes = [], []
    if 'possible_hours' in fields:
        inputs.append(_possible_time_input(fields))
        unit = '시간/년' if fields.get('possible_hours_annual') else '시간'
        notes.append(f"접속 가능 범위는 {fields['possible_hours']:,.10g}{unit}입니다.")
    if 'hours' in fields:
        label = '실제라고 입력한 접속시간' if fields['hours_basis']=='actual' else '시나리오 접속시간'
        unit = '시간/년' if fields.get('hours_annual') else '시간'
        inputs.append(_input(label,fields['hours'],unit))
        notes.append(f"{label}은 {fields['hours']:,.10g}{unit}입니다.")
    for key in ('load','retained_pending_pct','retained','ship_nox','grid_nox'):
        if key in fields:
            label,unit,_ = SPECS[key]
            inputs.append(_input(label,fields[key],unit,'분모 확인 중' if key=='retained_pending_pct' else '사용자 입력'))
    if fields.get('region_name'):
        inputs.append(_input('대상 지역',fields['region_name']))
    document = dict(method=METHOD,source_snapshot={'sources':[]},results={},scope_pending=required)
    if fields.get('grid_basis_review') or fields.get('separate_emissions'):
        notes.append(GRID_METHOD if fields.get('grid_basis_review') else SPLIT_METHOD)
        document['source_snapshot']['sources'].append(SUPPLY_SCOPE)
    if fields.get('grid_reference'):
        _grid_evidence(fields,inputs,document)
        notes.append(f"{fields['grid_reference']['plant']}의 2025년 발전 원단위를 참고값으로 선택했습니다.")
    return _envelope(KIND,'육상전력 · 접속 조건 확인',' '.join(notes) or '육상전력에 필요한 운영 조건을 확인합니다.',
                     [],[],inputs,document,
                     ['접속시간과 부하·전력 공급 비중을 확정하면 사용량과 적용 가능한 배출량을 계산합니다.'],
                     adapter_request={'fields':fields,'question':question},tables={})


def rate_cases(fields):
    shared={key:value for key,value in fields.items() if key not in ('comparison_rates_pct','comparison_rate_basis')}
    return [dict(shared,connection_rate_pct=rate,connection_basis='time_share') for rate in fields['comparison_rates_pct']]


def _rate_question(fields):
    if issue:=fields.get('comparison_region_issue'):
        return issue,()
    basis=fields.get('comparison_rate_basis')
    if basis is None:
        return '입력한 접속률은 전체 접안시간 중 접속시간 비율인가요, 전체 접안 횟수 중 접속 횟수 비율인가요?',(RATE_TIME_CHOICE,RATE_CALL_CHOICE)
    if basis=='calls':
        return ('접안 횟수와 접속시간은 선박마다 다를 수 있습니다. 대안별 접속시간을 전체 접안시간으로 나눈 두 비율을 '
                '알려주세요. 예를 들어 “접안시간 대비 접속률 25%와 55%”입니다.'),()
    prompt,choices=_demand_question(fields)
    if prompt:
        return prompt,choices
    variant=max(rate_cases(fields),key=lambda row: row['connection_rate_pct'])
    prompt,choices=_supply_question(variant)
    if prompt:
        return prompt,choices
    return ('전력량 요금을 비교할 육상전력 단가를 원/kWh로 알려주세요.',()) if (
        fields.get('comparison_cost_requested') and 'tariff_krw_kwh' not in fields) else (None,())


def _rate_report(fields, question):
    from .conversation_models import _envelope, _metric

    cases=rate_cases(fields)
    results=[build(case,question) for case in cases]
    first=results[0]
    rows,metrics,outcome_lines=[],[],[]
    tables={}
    columns={'energy':('육상전력 사용량','kWh'),'onsite':('현장 NOx 대체량','kg'),
             'grid':('공급전력 NOx','kg'),'net':('NOx 순감축','kg'),'electricity_charge':('전력량 요금','원')}
    for case,result in zip(cases,results,strict=True):
        doc=result['document']
        label=f"{case['connection_rate_pct']:g}%"
        row={'접속률':label,'접속시간 (h)':doc['connected_hours']}
        outcomes=[]
        for key,(name,unit) in columns.items():
            if key in doc['results']:
                value=doc['results'][key]
                row[f'{name} ({unit})']=value
                if key in ('net','electricity_charge') or key=='energy' and 'net' not in doc['results']:
                    metrics.append(_metric(f'{label} · {name}',value,unit))
                    if key=='net' and value<0:
                        name,value='NOx 순증가',abs(value)
                    amount=f'{value:,.2f}'.rstrip('0').rstrip('.')
                    outcomes.append(f'{name} {amount}{unit}')
        outcome_lines.append(f"- {label} · "+' · '.join(outcomes))
        rows.append(row)
        tables.update({f'{label} · {name}':value for name,value in result['tables'].items()})
    inputs=[item for item in first['inputs'] if item['label'] not in ('육상전력 접속시간','접안시간 대비 접속률')]
    inputs.append(_scope_inputs(fields)[0])
    summary='전체 접안시간 기준으로 두 대안을 비교했습니다.'
    if fields.get('unconnected_engine'):
        summary += ' 미접속 선박은 보조엔진을 계속 사용하며, 그 시간은 육상전력 대체량에서 빠집니다.'
    return _envelope(KIND,'육상전력 접속률 대안 비교',summary+'\n\n'+'\n'.join(outcome_lines),metrics,[],inputs,
                     {'method':DEMAND_METHOD,'source_snapshot':first['document']['source_snapshot'],
                      'results':{'demand':first['document']['results']['demand']},'rate_comparison':True},
                     first['limitations'],adapter_request={'fields':fields,'question':question},
                     tables={'접속률별 배출·전력량 요금':rows,**tables})


def build(fields, question):
    from .conversation_models import _envelope, _input, _metric

    _validate(fields)
    if fields.get('comparison_rates_pct'):
        if required := _rate_question(fields)[0]:
            return _scope_outline(fields,question,required)
        return _rate_report(fields,question)
    if fields.get('demand_mode'):
        if required := _demand_question(fields)[0]:
            if fields.get('scope_review'):
                return _scope_outline(fields,question,required)
            raise ValueError('전력수요에 대입할 평균 전기부하와 사용시간을 확인해 주세요.')
        power=fields['load']*(fields['efficiency']/100 if fields['load_basis']=='shaft' else 1)
        return _demand_report(fields,question,power)
    pending = _questions(fields)[0]
    if pending and fields.get('availability_review'):
        return _availability_outline(fields,question,pending)
    if pending or fields.get('hold_scope'):
        raise ValueError('육상전력에 대입할 접속시간과 부하 기준을 확인해 주세요.')
    power = fields['load'] * (fields['efficiency']/100 if fields['load_basis'] == 'shaft' else 1)
    fraction,x=_energy_balance(fields,power,fields['hours'])
    energy=x['energy']
    labels = {'energy': ('육상전력 사용량', 'kWh'), 'onsite': ('항만 현장 NOx 대체량', 'kg'),
              'grid': ('육상전력 공급 NOx', 'kg'), 'net': ('NOx 순감축', 'kg')}
    if 'tariff_krw_kwh' in fields:
        x['electricity_charge'] = _energy_charge(energy,fields['tariff_krw_kwh'])
        labels['electricity_charge'] = ('육상전력 전력량 요금 추정','원')
    metrics = [_metric(labels[key][0], value, labels[key][1]) for key, value in x.items()]
    inputs = [_input(label, fields[key], unit) for key, (label, unit, _) in SPECS.items()
              if key in fields and key not in ('grid_loss_pct','possible_hours')]
    if 'possible_hours' in fields:
        inputs.append(_possible_time_input(fields))
    time_basis = ('실제 접속 합계라고 사용자 확인' if fields['hours_basis']=='actual' else
                  '계획한 접속시간을 사용한 시나리오' if fields.get('availability_review') and not fields.get('use_all_possible')
                  else '가능시간을 사용한 시나리오')
    if fields.get('hours_annual'):
        time_basis += ' · 연간 합계'
    inputs += [_input('접속시간 기준',time_basis),
               _input('평균 부하 기준', '선내 전기 부하' if fields['load_basis'] == 'electric' else '보조엔진 축출력')]
    if fields.get('region_name'):
        inputs.insert(0, _input('대상 지역', fields['region_name']))
    if fields.get('scope_review'):
        # The scope list supplies provenance for the rate in both load modes.
        inputs = [item for item in inputs if item['label'] != SPECS['tariff_krw_kwh'][0]]
        inputs.extend(_scope_inputs(fields))
    summary = f'입력한 조건에서 육상전력 사용량은 {energy:,.10g}kWh입니다.'
    if 'net' in x:
        summary += (f" 현장 NOx 대체량은 {x['onsite']:,.10g}kg, 전력 공급에서 발생하는 NOx는 {x['grid']:,.10g}kg입니다. "
                    f"두 범위를 합한 순배출은 {abs(x['net']):,.10g}kg {'감소' if x['net'] >= 0 else '증가'}합니다.")
    else:
        summary += ' NOx는 확인된 배출계수에 해당하는 범위만 표시합니다.'
    if 'electricity_charge' in x:
        summary+=f" 사용자 입력 단가 {fields['tariff_krw_kwh']:,.10g}원/kWh를 적용한 전력량 요금은 {x['electricity_charge']:,.10g}원입니다."
    document = {'method': METHOD, 'source_snapshot': {'sources': []}, 'power_kw': power,
                'shore_fraction': fraction, 'results': x}
    if fields.get('availability_review'):
        if fields['hours_basis']=='scenario':
            summary += (' 접속 가능시간 전체를 사용한다고 가정한 시나리오입니다.' if fields.get('use_all_possible')
                        else ' 계획한 접속시간을 적용한 시나리오입니다.')
        if fields.get('grid_basis_review') or fields.get('separate_emissions'):
            document['source_snapshot']['sources'].append(SUPPLY_SCOPE)
        if fields['retained'] and 'net' in x:
            _,full = _energy_balance({**fields,'retained':0},power,fields['hours'])
            difference = full['net']-x['net']
            document['full_replacement'] = dict(energy=full['energy'],net=full['net'],difference=difference)
            metrics.append(_metric('전량 전환과의 순감축 차이',difference,'kg','전량 전환 − 일부 전환 · 같은 부하와 계수'))
            summary += (f" 같은 조건에서 보조엔진을 모두 끄면 순감축은 {full['net']:,.10g}kg으로, "
                        f"전량 전환에서 이번 안을 뺀 차이는 {difference:,.10g}kg입니다.")
    summary += _grid_evidence(fields,inputs,document)
    note, tables = _vessel_evidence(fields,inputs,document)
    summary += note + _grid_sox_evidence(inputs,metrics,document,tables)
    limitations = ['현장 입력을 이용한 조건부 산정입니다. 부하는 기준과 대안에 같은 수준으로 두고 대체 전력에 동일한 보조엔진 배출계수를 적용합니다.',
                   '부하별 배출계수가 있으면 시간·부하 구간별 산정이 필요합니다. 설치, 운전비, 농도 및 건강 영향에는 별도 입력이 필요합니다.']
    if 'grid_reference' in document:
        limitations.append(GRID_LIMITATION)
    if 'ship_reference' in document:
        limitations.append(VESSEL_LIMITATION)
    if 'tariff_krw_kwh' in fields:
        limitations.append('사용자 입력 단가의 전력량 요금만 계산합니다. 실제 고지서의 기본·수요·접속 요금과 세금은 별도로 확인합니다.')
    return _envelope(KIND, '육상전력 사용량과 NOx 수지', summary, metrics, [], inputs, document, limitations,
                     adapter_request={'fields': fields, 'question': question}, tables=tables)


def validate_result(result):
    request = result['adapter_request']
    if build(request['fields'], request['question']) != result:
        raise ValueError('육상전력 입력과 재계산 결과가 다릅니다.')


def try_respond(previous, text, regions, *, config=None):
    previous = previous or {}
    preference = evidence_preference(text).get('evidence_preference')
    grid_commands = [match for match in GRID_COMMAND.finditer(text) if not re.match(NEG,text[match.end():])]
    vessel_command = VESSEL_COMMAND.fullmatch(text.strip())
    sulfur_command = SULFUR_CAP_COMMAND.fullmatch(text.strip())
    show_sox_menu = text.rstrip(' .!?') == GRID_SOX_MENU or bool(re.fullmatch(
        rf'(?:전력\s*공급|발전소)(?:의)?\s*(?:NOx\s*[·,와과]\s*)?(?:{GRID_SOX_TERM})\s*'
        r'(?:도\s*|의?\s*공개\s*)?(?:참고값|원단위|계수)(?:을|이)?\s*'
        r'(?:있나요|보여\s*줘|알려\s*줘)[?.!\s]*', text, re.I))
    show_vessel_menu = text.rstrip(' .!?') == VESSEL_MENU or bool(re.fullmatch(
        r'보조\s*엔진(?:의)?\s*(?:배출(?:계수)?(?:의)?\s*)?(?:공개\s*)?(?:참고값|대용값)'
        r'(?:을|이)?\s*(?:있나요|볼\s*수\s*있나요|보여\s*줘|쓸\s*수\s*있나요|적용\s*가능해)[?.!\s]*', text))
    show_grid_menu = text.rstrip(' .!') == GRID_MENU or bool(re.fullmatch(
        r'(?:전력\s*공급\s*NOx의?\s*)?공개\s*(?:발전소\s*)?(?:참고값|대용값)(?:을|이)?\s*'
        r'(?:있나요|볼\s*수\s*있나요|보여\s*줘|쓸\s*수\s*있나요|적용\s*가능해)[?.!\s]*', text, re.I))
    loss_edits = [match for match in re.finditer(rf'송배전\s*손실률\s*(?:은|는|을|:)?\s*{NUMBER}\s*%',text)
                  if not re.match(NEG,text[match.end():])]
    opening = bool(re.search(LAND, text, re.I) and re.search(rf'{POWER}.{{0,22}}kW(?![A-Za-z])', text, re.I)
                   and re.search(r'선박|보조엔진', text))
    availability_opening = bool((connection.has_possible_time(text) or connection.has_actual_time(text))
                                and re.search(DEMAND_SCOPE,text)
                                and re.search(rf'{POWER}.{{0,22}}kW(?![A-Za-z])',text,re.I)
                                and re.search(r'부두|선석|접안|정박|육상\s*(?:전력|전원)',text))
    demand_opening = bool(re.search(DEMAND_SCOPE,text) and re.search(r'접안|정박|육상\s*전력',text)
                          and BERTH_USE.search(text) and re.search(ENERGY_REQUEST,text,re.I))
    fleet_opening = bool(FLEET_COUNT.search(text) and re.search(LAND,text,re.I) and re.search(r'정박|접안|선박|배\s*\d',text)
                         and re.search(ENERGY_REQUEST+r'|NOx|질소\s*산화물|전력\s*수요|전력량',text,re.I))
    active = previous.get('route') == KIND and not re.search(NEW, text)
    old_fields = previous.get('fields',{}) if active else {}
    rate_opening=bool(re.search(LAND,text,re.I) and RATE_PAIR.search(text) and RATE_COMPARE.search(text))
    rate_follow=old_fields.get('comparison_rates_pct') and (
        RATE_PAIR.search(text) or RATE_TIME_ANSWER.search(text) or CALL_RATE.search(text) or UNCONNECTED_ENGINE.search(text))
    scope_switch = EXCLUDE_EQUIPMENT.search(text) or BERTH_ONLY.search(text)
    fleet_correction = bool((AGGREGATE_CORRECTION.search(text) or AGGREGATE_TOTAL.search(text)) and FLEET_TOTAL.search(text))
    scope_opening = rate_opening or bool(re.search(LAND,text,re.I) and re.search(r'선박|정박|접안',text) and (
        scope_switch or fleet_correction or CONNECTION_RATE.search(text) and TIME_RATE.search(text)
        or re.search(EQUIPMENT,text) and (SAME_RATE.search(text) or TARIFF.search(text))))
    time_scope_reply = 'aggregate_hours_pending' in old_fields and bool(BERTH_TIME_ROLE.search(text) or CONNECTED_TIME_ROLE.search(text))
    scope_follow = active and bool(rate_follow or scope_switch or fleet_correction or time_scope_reply
                                   or TARIFF.search(text) or CONNECTION_RATE.search(text))
    scope_review = bool(scope_opening or scope_follow or old_fields.get('scope_review'))
    port = re.search(r'(?<![가-힣])([가-힣]{2,8}항)(?:에서|의|에|\s|$)',text) if fleet_opening or scope_opening else None
    requested_co_voc = active and VESSEL_CO_VOC.search(text) and re.search(
        r'선내|선박|보조\s*엔진|육상\s*전력|^\s*(?:그럼\s*)?(?:CO|VOC)(?:\s*(?:·|와|과|랑|하고|,|및)\s*(?:CO|VOC))?\s*(?:도|는|까지)\s*(?:얼마|보여|알려|계산|같이|함께|[?]|$)', text, re.I)
    changed_profile = active and 'ship_reference_tier' in previous.get('fields', {}) and OTHER_VESSEL_PROFILE.search(text)
    fleet = fleet_opening or fleet_correction and (active or scope_opening) or bool(old_fields.get('fleet_count') or old_fields.get('fleet_aggregate'))
    demand_mode = demand_opening or fleet or scope_opening or bool(old_fields.get('demand_mode')) or scope_follow and bool(CONNECTION_RATE.search(text))
    availability = not demand_mode and (availability_opening or old_fields.get('availability_review'))
    follow = re.search(r'접속|부하|축\s*출력|보조엔진|발전\s*효율|소비단|전력\s*계수|NOx|전기\s*수요|전력\s*(?:사용시간|수요|량)|kg\s*/\s*MWh', text, re.I)
    fleet_follow = fleet and re.search(r'척|합쳐|합산|합계|통틀어|정박|접안',text)
    grid_turn = show_grid_menu or show_sox_menu or grid_commands or loss_edits or preference == 'observed_only' or (
        preference == 'scenario_allowed' and 'grid_no_proxy' in previous.get('fields',{}))
    from .region_intake import is_region_reply, resolve

    region_pending=bool(old_fields.get('comparison_region_issue'))
    region, issue = resolve(text,regions) if active and (availability or region_pending) else (None,None)
    region_reply=bool(region and is_region_reply(text,region,regions))
    binding_follow = active and availability and (connection.has_followup(text) or
                                                   region_reply) or region_pending and region_reply
    if not (opening or availability_opening or demand_opening or fleet_opening or scope_opening or scope_follow or binding_follow
            or grid_commands and re.search(LAND,text,re.I)
            or active and (follow or fleet_follow or grid_turn or show_vessel_menu or vessel_command or sulfur_command or changed_profile or requested_co_voc
                           or re.search(SULFUR_LABEL,text) or text in (USE_AVAILABLE,USE_ALL_HOURS))) or re.search(r'나라호', text):
        return None

    from .conversation import new_state

    saved = deepcopy(previous or new_state())
    archive_result(saved)
    fields = deepcopy(saved['fields']) if active else {}
    state = new_state()
    state.update(route=KIND, fields=fields, revision=saved['revision']+1, history=saved['history'],
                 question=((saved['question']+'\n추가 조건: ') if active else '')+text,
                 messages=[*saved['messages'][-38:], dict(role='user', content=text)])
    state['question'] = state['question'][-4000:]

    def reply(prompt=None, choices=(), content=''):
        if prompt:
            state['clarification'] = dict(prompt=prompt, choices=list(choices), reason='접속시간과 전기·축출력 기준을 맞추고 선내·전력 공급 배출을 구분합니다.')
        state['messages'].append(dict(role='assistant', content='\n\n'.join(filter(None, (content, prompt)))))
        return state

    def keep_result():
        if active and previous.get('result') is not None:
            state['result'] = previous['result']
            state['result_revision'] = result_revision(previous)

    try:
        if show_vessel_menu:
            keep_result()
            if fields.get('grid_no_proxy'):
                return reply('실측만 사용한다는 조건이 남아 있습니다. 공개 대용값도 검토하려면 적용 범위를 바꿔 주세요.', (ALLOW_PROXY,))
            if changed := fields.get('excluded_ship_profile'):
                return reply(f'지금 검토 중인 {changed} 조건에 연결된 대용 계수는 없습니다. '
                             '해당 보조엔진의 전기 생산 기준으로 확인한 계수를 알려주세요.')
            return reply('C3 추진기관을 가진 선박에서 중속 보조디젤에 MGO/MDO를 사용하는 경우입니다. '
                         '보조엔진의 실제 인증 Tier와 맞는 값을 선택해 주세요. '
                         '연료 황함유량을 알면 선내 직접 PM10·PM2.5·SO₂도 계산할 수 있습니다.',
                         tuple(VESSEL_CHOICES.values()),
                         '축출력 기준 NOx · ' + ' · '.join(f'Tier {tier} {value:g}g/kWh축'
                             for tier, value in shore_vessel_reference.NOX_BY_TIER.items()))
        if show_grid_menu or show_sox_menu:
            keep_result()
            if show_sox_menu:
                if fields.get('grid_no_proxy'):
                    return reply('실측만 사용한다는 조건이 남아 있습니다. 공개 대용값을 검토하려면 적용 범위를 바꿔 주세요.', (ALLOW_PROXY,))
                public = references(include_sox=True)
                return reply('SOx 원단위를 공표한 발전소를 골라 주세요. NOx와 SOx는 선택한 발전소의 2025년 실적을 함께 사용합니다. 단위는 g/kWh입니다.',
                             [f'2025년 {name} 공개 NOx·SOx 원단위를 대용값으로 적용' for name in public],
                             ' · '.join(f"{name} {row['generation_sox_g_kwh']:g}" for name,row in public.items()))
            public = references()
            return reply(f"대용할 발전소를 선택해 주세요. 각 값은 2025년 발전단 NOx 원단위(g/kWh)입니다. 별도 손실률을 입력하지 않으면 한전 전국평균 {LOSS_2025['percent']:g}%를 씁니다. 항만의 실제 공급원과 시간별 한계배출은 확인이 필요합니다.",
                         [f'2025년 {name} 공개 NOx 원단위를 대용값으로 적용' for name in public],
                         ' · '.join(f"{name} {value['generation_g_kwh']:g}" for name,value in public.items()))
        if not (active and availability):
            region, issue = resolve(text,regions)
        if issue and not (rate_opening or region_pending) and (opening or availability or demand_opening or fleet_opening or scope_opening):
            keep_result()
            return reply(str(issue))
        name = next((row['name'] for row in regions if row['code'] == region), None)
        if (name and fields.get('region_name') not in (None, name)
                or port and fields.get('port_name') not in (None,port[1])):
            fields = {}
            state.update(fields=fields, question=text)
        items = _updates(text,fields,demand_mode=demand_mode,fleet=fleet,scope_review=scope_review,availability=availability)
        if loss_edits:
            values = {number_value(match[1]) for match in loss_edits}
            if len(values)!=1 or any(re.match(r'\s*(?:~|–|에서|부터)\s*\d',text[match.end():]) for match in loss_edits):
                return reply('이번 계산에 쓸 송배전 손실률을 하나의 백분율로 알려주세요.')
            items.append(dict(key='grid_loss_pct',value=values.pop(),quote=loss_edits[0][0],label=SPECS['grid_loss_pct'][0]))
        updates = {row['key']: row['value'] for row in items}
        proposed = {**fields, **updates}
        if availability:
            connection.merge(fields,updates,proposed)
            if (connection.PARTIAL_OPERATION.search(text) and
                    not {'retained','retained_basis','retained_pending_pct'}&updates.keys()):
                proposed.pop('retained',None)
            for key in ('ship_nox','grid_nox'):
                if key in updates and key+'_source_unit' not in updates:
                    proposed.pop(key+'_source_unit',None)
                    proposed.pop(key+'_source_value',None)
        if role := proposed.pop('aggregate_time_role',None):
            key = 'hours' if role=='berth' else 'shore_hours'
            proposed[key] = proposed.pop('aggregate_hours_pending')
            proposed[key+'_fleet_scope'] = 'total'
            if role=='berth':
                proposed['hours_basis'] = 'declared'
            else:
                proposed['connection_basis'] = 'actual' if role=='connected_actual' else 'declared'
                proposed.pop('connection_rate_pct',None)
        if scope_review:
            proposed['scope_review'] = True
        if demand_mode and fields and not fields.get('demand_mode') and scope_review:
            connection.clear_availability(proposed)
            for key in ('hours','hours_basis','retained'):
                if key not in updates:
                    proposed.pop(key,None)
            if 'connection_basis' not in updates:
                proposed.pop('connection_basis',None)
        if fleet_correction and ('hours_fleet_scope' in updates or 'aggregate_hours_pending' in updates or 'shore_hours_fleet_scope' in updates):
            proposed['fleet_aggregate'] = True
            changes_basis = fields.get('hours_fleet_scope') not in ('total','per_vessel')
            changes_weight = (fields.get('fleet_load_scope')=='weighted' and 'hours' in updates
                              and _fleet_hours(fields,'hours')!=_fleet_hours(proposed,'hours'))
            if changes_basis or changes_weight:
                for key in ('load','load_basis','fleet_load_scope','shore_load_kw','ship_nox','ship_nox_source_unit','ship_nox_source_value'):
                    if key not in updates:
                        proposed.pop(key,None)
            if changes_basis and 'shore_hours' not in updates:
                for key in ('shore_hours','shore_hours_fleet_scope','connection_basis'):
                    if key not in updates:
                        proposed.pop(key,None)
                if 'connection_basis' not in updates:
                    proposed.pop('connection_rate_pct',None)
        if 'aggregate_hours_pending' in fields and 'aggregate_hours_pending' not in updates and {'hours','shore_hours'}&updates.keys():
            proposed.pop('aggregate_hours_pending',None)
        if 'connection_basis' in updates:
            if updates['connection_basis'] in ('all_scenario','time_share'):
                proposed.pop('shore_hours',None)
                proposed.pop('shore_hours_fleet_scope',None)
            if updates['connection_basis']!='time_share':
                proposed.pop('connection_rate_pct',None)
        if 'comparison_rates_pct' in updates:
            if 'shore_hours' in updates:
                raise ValueError('두 접속률을 비교할 때에는 대안별 실제 접속시간과 공통 접안시간을 구분해 주세요.')
            for key in ('connection_basis','connection_rate_pct','shore_hours','shore_hours_fleet_scope'):
                proposed.pop(key,None)
            proposed.pop('same_connection_rate',None)
        if changed_profile:
            proposed['excluded_ship_profile'] = changed_profile[1]
            for key in ('ship_reference_tier', 'ship_sulfur_pct', 'ship_sulfur_reference',
                        'ship_nox', 'ship_nox_source_unit', 'ship_nox_source_value'):
                if key not in updates:
                    proposed.pop(key, None)
        if preference == 'observed_only':
            proposed['grid_no_proxy'] = True
            proposed.pop('grid_reference',None)
            proposed.pop('grid_loss_pct',None)
            proposed.pop('ship_reference_tier',None)
            proposed.pop('ship_sulfur_reference',None)
        elif preference == 'scenario_allowed':
            proposed.pop('grid_no_proxy',None)
        if vessel_command:
            if proposed.get('grid_no_proxy'):
                return reply('실측만 사용한다는 조건이 남아 있습니다. 공개 대용값도 검토하려면 적용 범위를 바꿔 주세요.', (ALLOW_PROXY,))
            proposed['ship_reference_tier'] = vessel_command[1].upper()
            proposed.pop('excluded_ship_profile', None)
        if 'ship_reference_tier' in proposed and (vessel_command or requested_co_voc):
            proposed['ship_aux_co_voc'] = True
        elif 'ship_reference_tier' not in proposed:
            proposed.pop('ship_aux_co_voc', None)
        if sulfur_command:
            if 'ship_reference_tier' not in proposed:
                keep_result()
                return reply('법정 상한 시나리오에 사용할 C3 중속 MGO/MDO 보조엔진의 Tier를 먼저 선택해 주세요.',
                             (VESSEL_MENU,) if not fields.get('grid_no_proxy') else (ALLOW_PROXY,))
            if 'ship_sulfur_pct' in proposed:
                keep_result()
                return reply('이미 입력한 연료 황함유량을 적용 중입니다. 먼저 해당 값이 맞는지 확인해 주세요.')
            proposed['ship_sulfur_reference'] = shore_vessel_reference.SULFUR_CAP['id']
        elif 'ship_sulfur_pct' in updates:
            proposed.pop('ship_sulfur_reference',None)
        if grid_commands and preference != 'observed_only':
            if proposed.get('grid_no_proxy'):
                return reply('실측만 사용한다는 조건이 남아 있습니다. 대용값 검토로 바꾸려면 먼저 범위 변경을 확인해 주세요.', (ALLOW_PROXY,))
            choices = {(match['year'],match['plant'],bool(match['sox'])) for match in grid_commands}
            if len(choices) != 1 or 'grid_nox' in updates:
                return reply('직접 입력한 소비단 계수 또는 발전소 참고값 하나를 골라 주세요.', (GRID_MENU,))
            year,plant,include_sox = next(iter(choices))
            reference = references(include_sox=include_sox).get(plant) if year == '2025' else None
            if reference is None:
                if include_sox:
                    keep_result()
                    return reply('요청한 발전소·연도의 SOx 원단위를 확인하지 못했습니다. 공표값이 있는 발전소를 선택해 주세요.',
                                 (GRID_SOX_MENU,))
                return reply('요청한 발전소·연도의 공개 NOx 원단위를 적용할 수 없습니다. 다른 공개 발전소를 선택하거나 소비단 계수를 입력해 주세요.',
                             (GRID_MENU,))
            proposed['grid_reference'] = reference
            if not include_sox:
                for key in ('grid_nox','grid_nox_source_unit','grid_nox_source_value'):
                    proposed.pop(key,None)
        if 'grid_nox' in updates and 'generation_sox_g_kwh' not in proposed.get('grid_reference', {}):
            proposed.pop('grid_reference',None)
            proposed.pop('grid_loss_pct',None)
        elif loss_edits and 'grid_reference' not in proposed and preference != 'observed_only':
            return reply('손실률은 발전단 원단위를 소비단으로 바꿀 때만 반영합니다. 발전소를 선택하거나 소비단 계수를 직접 알려주세요.',
                         _grid_choices(proposed))
        if demand_mode:
            proposed['demand_mode']=True
            if port:
                proposed['port_name']=port[1]
            if fleet and 'fleet_count' in updates and updates['fleet_count']!=fields.get('fleet_count'):
                proposed.pop('ship_reference_tier', None)
                proposed.pop('ship_sulfur_reference', None)
                proposed.pop('ship_aux_co_voc', None)
                if 'ship_sulfur_pct' not in updates:
                    proposed.pop('ship_sulfur_pct', None)
                for key in ('hours','shore_hours'):
                    if key not in updates and fields.get(key+'_fleet_scope')=='total':
                        proposed.pop(key,None)
                        proposed.pop(key+'_fleet_scope',None)
                        if key=='shore_hours':
                            proposed.pop('connection_basis',None)
                if fields.get('fleet_load_scope')=='weighted' and 'load' not in updates:
                    for key in ('load','load_basis','fleet_load_scope','shore_load_kw'):
                        proposed.pop(key,None)
            if any(key in updates and updates[key]!=fields.get(key) for key in ('engine_load_pct','load','fleet_count')) and 'ship_nox' not in updates:
                for key in ('ship_nox','ship_nox_source_unit','ship_nox_source_value'):
                    proposed.pop(key,None)
            for key in ('ship_nox','grid_nox'):
                if key in updates and key+'_source_unit' not in updates:
                    proposed.pop(key+'_source_unit',None)
                    proposed.pop(key+'_source_value',None)
            if updates.get('connection_basis')=='all_scenario':
                proposed.pop('shore_hours',None)
                proposed.pop('shore_hours_fleet_scope',None)
                proposed.pop('shore_load_kw',None)
            if ('engine_load_pct' in updates or grid_commands or vessel_command or sulfur_command
                    or {'retained','ship_nox','grid_nox','shore_hours','connection_basis','ship_sulfur_pct'}&updates.keys()
                    or scope_review and (proposed.get('same_connection_rate') or {'tariff_krw_kwh','berth_only'}&updates.keys())
                    or re.search(r'(?:선박|전력망|계통).{0,18}배출|NOx|질소산화물|육상전력\s*사용량',text,re.I)):
                proposed['supply_review']=True
            if scope_review and (vessel_command or grid_commands or sulfur_command or {'ship_nox','grid_nox'}&updates.keys()
                                 or re.search(r'(?:선박|전력망|계통).{0,18}배출|NOx|질소산화물',text,re.I)):
                proposed['emissions_requested']=True
        if proposed.get('comparison_rates_pct'):
            proposed['supply_review']=True
            if issue:
                proposed['comparison_region_issue']=str(issue)
            elif name:
                proposed.pop('comparison_region_issue',None)
        _validate(proposed)
        if proposed.get('comparison_rate_basis')=='time':
            for variant in rate_cases(proposed):
                _validate(variant)
        if name:
            proposed['region_name'] = name
            if scope_review or availability:
                items.append(dict(key='region_name',value=name,quote=text,label='검토 지역'))
        instructions = ('선내 전력 사용시간과 육상전력 접속시간, 전기부하와 보조엔진 부하율, 각 계수의 단위를 구분하세요. '
                        '전체 선박의 합계와 한 척당 값을 구분하고, 정정 문장에서 부정한 값은 선택하지 마세요.')
        if 'ship_sulfur_pct' in updates:
            instructions += ' 연료 황함유량은 질량%입니다. ppm 원문을 10,000으로 나눈 값을 대조하세요.'
        selected = select(text, items, instructions, config) if items and config is not None and text not in (ELECTRIC, SHAFT, USE_AVAILABLE, USE_ALL_HOURS) else []
    except ProviderError as error:
        if scope_review or availability:
            keep_result()
            state['view_request']='대화'
        state['interpreter'] = 'llm_rejected'
        state['extraction'] = dict(message=text, interpreter='llm_rejected', failure_code=error.code, ai_updates={}, applied_fields={})
        return reply('이번 변경을 적용할 수 있게 부하·접속시간 또는 NOx 계수를 단위와 함께 다시 알려주세요.', content=str(error))
    except OSError:
        return reply('발전소 공개 자료를 읽지 못했습니다. 소비단 NOx 계수가 있으면 직접 입력할 수 있습니다.')
    except ValueError as error:
        if scope_review or availability:
            keep_result()
            state['view_request']='대화'
        return reply(str(error))
    if selected:
        applied = {row['key']: row['value'] for row in selected}
        state['interpreter'] = 'compatible_llm'
        state['extraction'] = dict(message=text, interpreter='compatible_llm', ai_updates=applied, applied_fields=applied,
                                   proposals=[dict(key=row['label'], value=row['value'], quote=row['quote'], status='accepted',
                                                   reason='현장 조건과 단위를 원문에서 확인') for row in selected])
    if not (availability or 'unconnected_engine' in updates) and re.search(
            r'일부\s*선박|냉동\s*화물|보조\s*엔진.{0,22}(?:끄지|정지하지)', text) and 'retained' not in updates:
        proposed.pop('retained', None)
        proposed['hold_scope'] = True
        if demand_mode:
            proposed['supply_review'] = True
        else:
            state['fields'] = proposed
            return reply('전체 선내 전기수요 중 보조엔진이 계속 공급하는 비중을 알려주세요.')
    if 'retained' in updates:
        proposed.pop('hold_scope', None)
    state['fields'] = proposed
    if proposed.get('comparison_rates_pct'):
        result=build(proposed,state['question'])
        state['result']=result
        prompt,choices=_rate_question(proposed)
        return reply(prompt,choices,result['summary'])
    if demand_mode:
        prompt,choices=_demand_question(proposed)
        if prompt:
            if scope_review:
                state['result']=result=build(proposed,state['question'])
                summary = result['summary']
                if (proposed.get('same_connection_rate') and _connection_hours(proposed) is None
                        and not {'connection_rate_pct','aggregate_hours_pending'}&proposed.keys()):
                    summary += ' 유지할 접안시간 기준 접속률은 확인이 필요합니다.'
                    return reply('같은 범위의 접안시간 대비 접속률(%)을 알려주세요. '+prompt,choices,summary)
                return reply(prompt,choices,summary)
            return reply(prompt,choices)
        state['result']=result=build(proposed,state['question'])
        prompt,choices=_supply_question(proposed) if proposed.get('supply_review') else (None,())
        content=result['summary']
        if changed_profile:
            content+=f' {changed_profile[1]} 조건에는 기존 선내 대용값을 해제했습니다.'
        if 'engine_load_pct' in updates:
            load=proposed['engine_load_pct']
            content+=f' 보조엔진 정격 대비 부하율 {load:g}%는 해당 운전점의 배출계수를 고르는 조건입니다. 입력한 평균 전기부하는 그대로 적용했습니다.'
        if re.search(UNIT_QUESTION,text,re.I):
            content+=' 1kg/MWh는 1g/kWh와 같습니다. 전력량을 kWh로 쓰면 계수를 곱한 뒤 1,000으로 나눠 kg으로 표시합니다.'
        if re.search(r'kW\s*(?:와|과|,|·)\s*kWh',text,re.I):
            content+=' kW는 한 시점의 전력, kWh는 일정 시간 동안 사용한 전력량의 단위입니다.'
        return reply(prompt,choices,content)
    prompt, choices = _questions(proposed)
    if proposed.get('hold_scope'):
        return reply('전체 선내 전기수요 중 보조엔진이 계속 공급하는 비중을 알려주세요.')
    if availability and prompt:
        state['result'] = result = build(proposed,state['question'])
        if updates.get('grid_basis_review') or updates.get('separate_emissions'):
            choices += _grid_choices(proposed)
        return reply(prompt,choices,result['summary'])
    if prompt:
        note = f"{proposed['hours']:,.10g}시간을 실제 접속시간으로 반영했습니다." if updates.get('hours_basis') == 'actual' and 'hours' in proposed else ''
        if re.search(r'발전계수|어느\s*지역', text):
            note = '접속한 항만의 행정구역과 전력 공급의 배출 범위는 별도로 봅니다. 접속 전력이 속한 공급망의 같은 기간 소비단 NOx 계수와 송배전 손실 처리 방식을 확인해 주세요.'
        return reply(prompt, choices, note)

    state['result'] = result = build(proposed, state['question'])
    prompt, choices = _factor_question(proposed)
    if not availability and 'ship_reference_tier' not in proposed and (missing := _missing_factors(proposed)):
        prompt = ' · '.join(missing)+'를 g/kWh로 알려주시면 현장 대체량과 순감축을 이어서 산정합니다.'
    content = result['summary']
    if availability:
        if updates.get('grid_basis_review'):
            content += ' '+GRID_METHOD
        if updates.get('separate_emissions'):
            content += ' '+SPLIT_METHOD
    if changed_profile:
        content += f' {changed_profile[1]} 조건에는 기존 선내 대용값을 해제했습니다.'
    return reply(prompt, choices, content=content)
