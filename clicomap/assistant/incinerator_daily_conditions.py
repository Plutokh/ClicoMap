"""Interpret dated Cheongju observation questions and follow-up selections."""
from calendar import monthrange
from datetime import date
import re

from clicomap.data_access import cheongju_incinerator as data
from clicomap.data_access import cheongju_incinerator_annual as annual_data


SEPARATOR = r'(?:부터|에서|[~∼–—-])'
ISO = re.compile(r'(?<!\d)\d{4}-\d{2}-\d{2}(?!\d)')
MONTH = re.compile(rf'(?:(?P<year>\d{{4}})\s*년\s*)?(?<!\d)(?P<month>\d{{1,2}})\s*월'
                   rf'(?:\s*(?:(?P<start_day>\d{{1,2}})\s*일?\s*{SEPARATOR}\s*)?(?P<day>\d{{1,2}})\s*일)?')
MONTH_RANGE = re.compile(rf'(?<!\d)(\d{{1,2}})\s*({SEPARATOR})\s*(\d{{1,2}})\s*월')
DAY_FOLLOW_UP = re.compile(rf'(?<!\d)(?:(\d{{1,2}})\s*일?\s*{SEPARATOR}\s*)?(\d{{1,2}})\s*일')
FURNACE = re.compile(r'(?<!\d)(\d+)\s*호기')
ALL_FURNACES = re.compile(r'(?:두|양쪽|모든)\s*(?:소각로|호기)|1\s*[·,ㆍ/]\s*2\s*호기|2\s*[·,ㆍ/]\s*1\s*호기')
MEASURE_PATTERN = re.compile(r'질소\s*산화물|NOx|황\s*산화물|SOx|염화수소|HCl|일산화탄소|(?<![a-z])CO(?![a-z0-9])|먼지|TSP', re.I)
MEASURE_NAMES = {'질소산화물': 'nox_ppm', 'nox': 'nox_ppm', '황산화물': 'sox_ppm', 'sox': 'sox_ppm',
                 '염화수소': 'hcl_ppm', 'hcl': 'hcl_ppm', '일산화탄소': 'co_ppm', 'co': 'co_ppm',
                 '먼지': 'dust_mg_m3', 'tsp': 'dust_mg_m3'}
FOLLOW_UP = re.compile(rf'^\s*(?:그럼\s*|그러면\s*|그렇다면\s*)?(?:\d{{1,2}}\s*(?:월|일|호기|{SEPARATOR})|두\s*(?:호기|소각로)|'
                       r'양쪽|모든\s*(?:호기|소각로)|연간|연도별|운영비|유지관리비|질소산화물|황산화물|염화수소|일산화탄소|NOx|SOx|HCl|CO|먼지|TSP)', re.I)
ANNUAL = re.compile(r'연간|연도별|연도\s*단위|유지\s*관리비|운영비|결산|연평균')
DAILY = re.compile(r'일별|같은\s*날|농도|굴뚝|\d\s*호기')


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


def select(text, years, previous):
    try:
        start, end = _period(text, years, previous)
    except ValueError as error:
        message = str(error) if str(error).endswith('입니다.') or '알려주세요.' in str(error) else '조회 날짜를 확인해 주세요. 예를 들어 2025년 2월 11~12일입니다.'
        raise ValueError(message) from error
    if start > end:
        raise ValueError('시작 날짜와 종료 날짜의 순서를 확인해 주세요.')
    numbers = set(FURNACE.findall(text))
    if numbers - {'1', '2'}:
        raise ValueError('청주 공개 자료의 소각로는 1호기와 2호기입니다. 어느 호기를 볼까요?')
    if ALL_FURNACES.search(text):
        furnaces = list(data.FURNACES)
    elif numbers:
        furnaces = [furnace for furnace in data.FURNACES if furnace[0] in numbers]
    else:
        furnaces = list(previous['furnaces']) if previous else list(data.FURNACES)
    measures = list(dict.fromkeys(MEASURE_NAMES[re.sub(r'\s+', '', name.lower())] for name in MEASURE_PATTERN.findall(text)))
    if not measures:
        measures = previous.get('measures', [previous['measure']]) if previous else ['nox_ppm']
    selection = dict(start=start.isoformat(), end=end.isoformat(), furnaces=furnaces, measure=measures[0])
    if len(measures) > 1:
        selection['measures'] = measures
    return selection


def annual_selection(text, years, previous):
    dated = ISO.search(text) or MONTH.search(text) or DAY_FOLLOW_UP.search(text)
    explicit = ANNUAL.search(text)
    inherited = previous and previous['priority']
    priority = bool(not dated and (explicit or years and not DAILY.search(text) and not MEASURE_PATTERN.search(text)
                                   and (not previous or inherited)))
    selected = years or (previous['years'] if inherited else list(annual_data.YEARS))
    return dict(years=list(selected) if priority else list(annual_data.YEARS), priority=priority)
