"""Interpret dated Cheongju observation questions and follow-up selections."""
from calendar import monthrange
from datetime import date
import re

from clicomap.data_access import cheongju_incinerator as data
from clicomap.data_access import cheongju_incinerator_annual as annual_data
from clicomap.reporting.cheongju_incinerator_evidence import KEEP_DUST_UNIT


SEPARATOR = r'(?:부터|에서|[~∼–—-])'
ISO = re.compile(r'(?<!\d)\d{4}-\d{2}-\d{2}(?!\d)')
MONTH = re.compile(rf'(?:(?P<year>\d{{4}})\s*년\s*)?(?<!\d)(?P<month>\d{{1,2}})\s*월'
                   rf'(?:\s*(?:(?P<start_day>\d{{1,2}})\s*일?\s*{SEPARATOR}\s*)?(?P<day>\d{{1,2}})\s*일)?')
MONTH_RANGE = re.compile(rf'(?<!\d)(\d{{1,2}})\s*({SEPARATOR})\s*(\d{{1,2}})\s*월')
DAY_FOLLOW_UP = re.compile(rf'(?<!\d)(?:(\d{{1,2}})\s*일?\s*{SEPARATOR}\s*)?(\d{{1,2}})\s*일')
FURNACE = re.compile(r'(?<!\d)(\d+)\s*호기')
FURNACE_PAIR = re.compile(r'(?:호기\s*(\d+)\s*(?:와|과|및|[·,ㆍ/])\s*(\d+)|'
                          r'(?<!\d)(\d+)\s*(?:와|과|및|[·,ㆍ/])\s*(\d+)\s*호기)')
ALL_FURNACES = re.compile(r'(?:두|양쪽|모든)\s*(?:소각로|호기)')
ONLY_FURNACE = re.compile(r'(?<!\d)(\d+)\s*호기\s*만(?!\s*(?:빼|제외))')
MEASURE_PATTERN = re.compile(r'질소\s*산화물|NOx|황\s*산화물|SOx|염화수소|HCl|일산화탄소|(?<![a-z])CO(?![a-z0-9])|먼지|TSP', re.I)
MEASURE_NAMES = {'질소산화물': 'nox_ppm', 'nox': 'nox_ppm', '황산화물': 'sox_ppm', 'sox': 'sox_ppm',
                 '염화수소': 'hcl_ppm', 'hcl': 'hcl_ppm', '일산화탄소': 'co_ppm', 'co': 'co_ppm',
                 '먼지': 'dust_mg_m3', 'tsp': 'dust_mg_m3'}
FOLLOW_UP = re.compile(rf'^\s*(?:그럼\s*|그러면\s*|그렇다면\s*)?(?:\d{{1,2}}\s*(?:월|일|호기|{SEPARATOR})|두\s*(?:호기|소각로)|'
                       r'양쪽|모든\s*(?:호기|소각로)|연간|연도별|운영비|유지관리비|질소산화물|황산화물|염화수소|일산화탄소|NOx|SOx|HCl|CO|먼지|TSP)', re.I)
ANNUAL = re.compile(r'연간|연도별|연도\s*단위|유지\s*(?:관리비|비)|운영비|결산|연평균')
DAILY = re.compile(r'일별|같은\s*날|농도|굴뚝|\d\s*호기')
WHOLE_FACILITY_COST = re.compile(r'시설\s*전체|호기별\s*(?:비용|유지\s*관리비)')
ZERO_SENSITIVITY = re.compile(r'처리량.{0,10}(?:0(?:\s*톤)?|제로).{0,18}(?:빼|제외|포함)')
SCOPE_CHANGE = re.compile(r'기간.{0,12}호기.{0,12}(?:변경|바뀐|달라진)|호기.{0,12}기간.{0,12}(?:변경|바뀐|달라진)')
DAILY_VALUES = re.compile(r'일별\s*(?:값|표|수치|원자료)|(?:날짜별|날마다)\s*(?:값|수치)')
_AND = re.compile(r'\s*(?:와|과|및|[·ㆍ,])\s*')
_EDIT_WORD = re.compile(r'(?:월|일)\s*만(?!\s*(?:빼|제외))|다시|바[꿔꾸]|남겨|별도로')


def requested_period(text):
    """Keep a comparison's stated span distinct from a subsequent narrowing."""
    statements = re.split(r'(?<=[.!?])\s+|\n+', text)
    first_dated = next((index for index, part in enumerate(statements) if MONTH.search(part) or ISO.search(part)), None)
    if first_dated is not None:
        edits = [part for part in statements[first_dated+1:] if (MONTH.search(part) or ISO.search(part)) and _EDIT_WORD.search(part)]
        if len(edits) == 1 and re.search(r'비교|검토|기록', statements[first_dated]):
            return edits[0]
    replacements = re.split(r'\s+(?:말고|대신|아니라)\s+', text)
    if len(replacements) == 2 and MONTH.search(replacements[0]) and MONTH.search(replacements[1]):
        return replacements[1]
    return text


def _require_range(matches, text):
    if len(matches) > 2 or len(matches) == 2 and not re.search(SEPARATOR, text[matches[0].end():matches[1].start()]):
        raise ValueError('시작일과 종료일로 이어지는 조회 기간을 알려주세요. 예를 들어 2025년 1~3월입니다.')


def _period(text, years, previous):
    iso = list(ISO.finditer(text))
    if iso:
        _require_range(iso, text)
        return date.fromisoformat(iso[0][0]), date.fromisoformat(iso[-1][0])

    text = MONTH_RANGE.sub(r'\1월\2\3월', text)
    months = list(MONTH.finditer(text))
    if months:
        adjacent = adjacent_months(months, text)
        if not adjacent:
            _require_range(months, text)
        earlier = date.fromisoformat(previous['start']) if previous else None
        points = []
        for token in months:
            month = int(token['month'])
            default_year = earlier.year if earlier and earlier.year == date.fromisoformat(previous['end']).year else 2024 if month == 12 else 2025
            year = int(token['year']) if token['year'] else points[-1][0] if points else years[0] if len(years) == 1 else default_year
            if points and not token['year'] and month < points[-1][1]:
                year += 1
            first_day = int(token['start_day'] or token['day'] or 1)
            last_day = int(token['day'] or monthrange(year, month)[1])
            points.append((year, month, first_day, last_day))
        if adjacent and points[0][0]*12 + points[0][1] + 1 != points[1][0]*12 + points[1][1]:
            raise ValueError('시작일과 종료일로 이어지는 조회 기간을 알려주세요. 예를 들어 2025년 1~3월입니다.')
        first, last = points[0], points[-1]
        return date(*first[:3]), date(last[0], last[1], last[3])

    day = DAY_FOLLOW_UP.search(text)
    if day and not years:
        if not previous:
            raise ValueError('어느 달의 날짜인지 알려주세요. 예를 들어 2025년 2월 11~12일입니다.')
        start, end = (date.fromisoformat(previous[key]) for key in ('start', 'end'))
        if (start.year, start.month) != (end.year, end.month):
            raise ValueError('어느 달의 날짜인지 알려주세요. 예를 들어 2025년 2월 11~12일입니다.')
        return start.replace(day=int(day[1] or day[2])), start.replace(day=int(day[2]))
    if years:
        if years != list(range(years[0], years[-1]+1)):
            raise ValueError('시작 연도와 종료 연도를 알려주세요.')
        return date(years[0], 1, 1), date(years[-1], 12, 31)
    if previous:
        return date.fromisoformat(previous['start']), date.fromisoformat(previous['end'])
    return data.START, data.END


def adjacent_months(matches, text):
    if len(matches) != 2:
        return False
    first, second = matches
    return (not (first['day'] or second['day']) and (int(second['month'])-int(first['month'])) % 12 == 1
            and bool(_AND.fullmatch(text[first.end():second.start()])))


def select(text, years, previous):
    period_text = requested_period(text)
    if period_text != text and len(years) > 1 and MONTH.search(period_text) and not MONTH.search(period_text)['year']:
        raise ValueError('어느 연도의 월만 볼지 알려주세요.')
    try:
        start, end = _period(period_text, years, previous)
    except ValueError as error:
        message = str(error) if str(error).endswith('입니다.') or '알려주세요.' in str(error) else '조회 날짜를 확인해 주세요. 예를 들어 2025년 2월 11~12일입니다.'
        raise ValueError(message) from error
    if start > end:
        raise ValueError('시작 날짜와 종료 날짜의 순서를 확인해 주세요.')
    if re.search(r'(?:월|일)\s*(?:만\s*)?(?:빼고|제외)', period_text):
        raise ValueError('제외할 날짜 대신 보고 싶은 날짜 범위를 알려주세요.')
    numbers = set(FURNACE.findall(text))
    numbers.update(number for match in FURNACE_PAIR.finditer(text) for number in match.groups() if number)
    if numbers - {'1', '2'}:
        raise ValueError('청주 공개 자료의 소각로는 1호기와 2호기입니다. 어느 호기를 볼까요?')
    only = set(ONLY_FURNACE.findall(text))
    if len(only) > 1 or re.search(r'\d\s*호기\s*(?:만\s*)?(?:빼|제외)', text):
        raise ValueError('비교에 남길 소각로를 알려주세요. 예를 들어 2호기만입니다.')
    if only:
        furnaces = [furnace for furnace in data.FURNACES if furnace[0] in only]
    elif ALL_FURNACES.search(text):
        furnaces = list(data.FURNACES)
    elif numbers:
        furnaces = [furnace for furnace in data.FURNACES if furnace[0] in numbers]
    else:
        furnaces = list(previous['furnaces']) if previous else list(data.FURNACES)
    measures = list(dict.fromkeys(MEASURE_NAMES[re.sub(r'\s+', '', name.lower())] for name in MEASURE_PATTERN.findall(text)))
    keep_dust_unit = bool(KEEP_DUST_UNIT.search(text))
    if previous and keep_dust_unit and measures == ['dust_mg_m3'] and 'dust_mg_m3' in previous.get('measures',[previous['measure']]):
        measures = previous.get('measures',[previous['measure']])
    if not measures:
        measures = previous.get('measures', [previous['measure']]) if previous else ['nox_ppm']
    selection = dict(start=start.isoformat(), end=end.isoformat(), furnaces=furnaces, measure=measures[0])
    if keep_dust_unit:
        selection['keep_dust_unit'] = True
    if ZERO_SENSITIVITY.search(text) or (previous or {}).get('zero_sensitivity'):
        selection['zero_sensitivity'] = True
    if len(measures) > 1:
        selection['measures'] = measures
    if DAILY_VALUES.search(text) or (previous or {}).get('show_daily_values'):
        selection['show_daily_values'] = True
    period_months = list(MONTH.finditer(period_text))
    if adjacent_months(period_months, period_text) or (previous or {}).get('compare_months') and not (period_months or ISO.search(period_text) or DAY_FOLLOW_UP.search(period_text) or years):
        selection['compare_months'] = True
    return selection


def annual_selection(text, years, previous):
    dated = ISO.search(text) or MONTH.search(text) or DAY_FOLLOW_UP.search(text)
    explicit = ANNUAL.search(text)
    inherited = previous and previous['priority']
    priority = bool(not dated and (explicit or inherited and WHOLE_FACILITY_COST.search(text)
                                   or years and not DAILY.search(text) and not MEASURE_PATTERN.search(text)
                                   and (not previous or inherited)))
    selected = years or (previous['years'] if inherited else list(annual_data.YEARS))
    return dict(years=list(selected) if priority else list(annual_data.YEARS), priority=priority)
