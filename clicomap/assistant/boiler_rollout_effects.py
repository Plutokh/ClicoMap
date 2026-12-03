"""Read explicit installation and effect windows within a boiler support conversation."""

from copy import deepcopy
from datetime import date
import re

from clicomap.planning.boiler_rollout_effects import FIELDS, REFERENCE_CHOICE
from .calendar_intake import NamedWindowYearRequired, extract as calendar_inputs
from .extraction_grounding import number_value


NUMBER = r'-?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?'
COUNT = r'(?<![\d.,-])(-?(?:\d{1,3}(?:,\d{3})+|\d+))\s*(?:대|가구)'
ASSUMED = (
    rf'(?:설치|교체)(?:\s*(?:대수|가구\s*수))?\s*(?:는|은|를|이|:)?\s*{COUNT}\s*(?:로|으로|을|를)?\s*(?:가정|설정|잡)',
    rf'{COUNT}\s*(?:가|를|을)?\s*(?:교체|설치)\s*(?:된\s*것으로|한다고|했을\s*때|를)?\s*가정',
    rf'가정\s*설치\s*대수\s*(?:는|은|:)?\s*{COUNT}',
)
REPORTED = re.compile(r'(?:실제\s*)?설치\s*완료\s*(?:실적|대수|가구\s*수)(?:을|를|로|으로)?\s*(?:적용|계산|써|사용)')
REFERENCE = re.compile(r'(?:공개|시험)\s*(?:배출\s*)?(?:계수|가정)(?:를|로|으로)?\s*(?:적용|사용|써|쓰|계산)')
ELAPSED = re.compile(r'(?<![\d.])([1-9]\d?)\s*년\s*(?:동안|간|치|(?:으로|로)(?:\s*(?:바[꿔꾸]|설정|변경))?|(?:입니다|이에요)|(?=[.!?]|$))')
DATE_TOKEN = r'20\d{2}(?:-\d{2}-\d{2}|\s*년\s*\d{1,2}\s*월\s*\d{1,2}\s*일)'
REPORT_DATE = re.compile(rf'(?:집계\s*)?기준일\s*(?:은|이|는|:)?\s*({DATE_TOKEN})|'
                         rf'({DATE_TOKEN})\s*(?:을|를)?\s*기준(?!\s*으로\s*평가)')
BASE_INPUTS = {
    'effect_annual_gas': rf'(?:교체\s*전\s*)?(?:(?:대|가구)\s*당\s*)?(?:연간|연)\s*(?:기준\s*)?(?:가스\s*(?:사용량|소비량)|연료량)?\s*(?:은|이|는|:)?\s*({NUMBER})\s*(?:m³|m3|㎥)(?!\s*/\s*(?:월|일))',
    'effect_efficiency': rf'(?:교체\s*전|기존|기준)\s*(?:보일러\s*)?(?:열\s*)?효율\s*(?:은|이|는|:)?\s*({NUMBER})\s*(?:%|퍼센트)',
    'effect_price': rf'(?:가스|도시가스)\s*(?:변동\s*)?(?:단가|요금)\s*(?:은|이|는|:)?\s*({NUMBER})\s*원\s*/\s*(?:m³|m3|㎥)',
}
def report_date(match):
    token = match[1] or match[2]
    return date(*map(int,re.findall(r'\d+',token))).isoformat()


def input_rows(text,previous,stage_items,*,confirmed_year=None):
    """Bind only current literal evidence, keeping application volume separate."""
    pieces = []
    scenario = [match for pattern in ASSUMED for match in re.finditer(pattern,text)]
    units = {int(match[1].replace(',','')) for match in scenario}
    reported = REPORTED.search(text)
    focus = bool(re.search(r'연료\s*(?:비|변동비|사용량|절감량)|가스\s*(?:비|사용량|절감량)|NOx|질소산화물|교체\s*효과|배출\s*효과',text,re.I))
    if not (previous.get('effect_requested') or focus or scenario or reported):
        return pieces
    if re.search(r'LPG|등유|석탄|목재|히트펌프|전기\s*보일러',text,re.I):
        raise ValueError('이 계산은 기존 일반 LNG와 대안 콘덴싱 LNG를 비교합니다. 다른 연료·열원은 해당 방식의 자료가 필요합니다.')
    if len(units)>1 or scenario and reported:
        raise ValueError('가정 설치안과 실제 설치 완료안 중 이번 효과 계산에 적용할 대수를 한 가지로 알려주세요.')
    if scenario:
        pieces.extend((('effect_units',units.pop(),scenario[0][0]),('effect_count_basis','assumed',scenario[0][0])))
    elif reported or 'installed' in stage_items and focus:
        quote = reported[0] if reported else stage_items['installed']['quote']
        pieces.append(('effect_count_basis','reported',quote))
    if match:=REFERENCE.search(text):
        pieces.append(('apply_effect_reference',True,match[0]))
    timing = REPORT_DATE.sub('',text)
    anchor = confirmed_year or previous.get('effect_start')
    calendar,issues,metadata = calendar_inputs(timing,prior_start=anchor)
    if issues:
        if metadata.get('start_year_needed'):
            raise NamedWindowYearRequired(issues[0])
        raise ValueError(issues[0])
    if 'lead_months' in calendar or re.search(r'(?:준비|설치)\s*기간\s*\d',timing):
        raise ValueError('교체가 끝난 뒤의 효과 평가 기간을 알려주세요. 평가 시작일은 설치가 모두 끝난 날 이후를 적용합니다.')
    if 'start' in calendar or 'start_month' in calendar:
        pieces.append(('effect_start',calendar.get('start') or calendar['start_month']+'-01',text))
    if 'calendar_end' in calendar:
        pieces.append(('effect_end',calendar['calendar_end'],text))
    elif (months:=calendar.get('period_months')) is not None or (elapsed:=ELAPSED.search(timing)):
        pieces.append(('effect_months',months if months is not None else int(elapsed[1])*12,text))
    for key,pattern in BASE_INPUTS.items():
        matches = list(re.finditer(pattern,text,re.I))
        if not matches:
            continue
        values = {number_value(match[1]) for match in matches}
        if len(values)!=1 or re.match(r'\s*(?:에서\s*\d|~|또는|(?:가|이)?\s*아니)',text[matches[0].end():]):
            raise ValueError(FIELDS[key][0]+'을 한 가지 값으로 알려주세요.')
        pieces.append((key,values.pop(),matches[0][0]))
    if (pieces or focus) and (not previous.get('effect_requested') or focus and previous.get('focus')!='effects'):
        pieces.append(('effect_requested',True,text))
    if not previous.get('effect_interest') and (match:=re.search(r'연료\s*비|가스\s*비',text)):
        pieces.append(('effect_interest','연료비',match[0]))
    return pieces


def packet(resources):
    portfolio,seasonal = (resources.get(key) for key in ('portfolio','seasonal'))
    if not portfolio or not seasonal:
        return None
    catalog = portfolio['catalog']
    boiler = deepcopy(catalog['boiler'])
    sources = [deepcopy(row) for row in catalog['sources'] if row['id']==boiler['source_id']]
    boiler.pop('support',None)
    return dict(boiler=boiler,profile=deepcopy(seasonal['profile']),sources=sources,
                catalog_sha256=portfolio['versions']['catalog_sha256'],profile_sha256=seasonal['versions']['profile_sha256'])


def carry_window(fields):
    carried = {}
    if start:=fields.get('start') or (fields['start_month']+'-01' if fields.get('start_month') else None):
        carried['effect_start'] = start
    if end:=fields.get('calendar_end'):
        carried['effect_end'] = end
    elif fields.get('period_months') is not None or fields.get('years') is not None:
        carried['effect_months'] = int(fields.get('period_months') or 12*fields['years'])
    return carried
