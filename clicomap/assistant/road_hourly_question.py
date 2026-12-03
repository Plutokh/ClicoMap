"""Read the Gwanak field observations and revise their comparison in chat."""
import re

from clicomap.data_access import road_hourly_case as data
from clicomap.reporting.road_hourly_case import DATE, KIND, build

from .conversation_state import archive_result
from .region_intake import resolve
from .road_cleaning_study_question import STUDY
from .road_observation_question import NON_ROAD, ROAD_WORD, date_window


PLACE = re.compile(r'남부\s*순환로')
HISTORY = re.compile(r'2018|관측|실측|전\s*[·/]?\s*후|측정')
SUBJECT = re.compile(r'청소|분진\s*흡입|살수')
PM25 = re.compile(r'PM\s*2[.]5|초미세먼지', re.I)
PM10 = re.compile(r'PM\s*10', re.I)
EARLY = re.compile(r'(?<!\d)0?6\s*시(?!간)')
ALIGN = re.compile(r'(?P<amount>[+＋−-]?\s*\d+)\s*시간|같은\s*시각|원래\s*시각')
REFERENCE = re.compile(r'비교|대조|측정소|관측소')
OTHER_SCOPE = re.compile(r'예보|전망|하면|한다면|하려는데|약제|내일|내년|모레')
DATE_CHOICE = '2018년 9월 8일로 볼게요'
STATION_CHOICE = '관악구 측정소와 비교'
CLOCK_CHOICE = '같은 시각으로 비교'


def matches_named_case(text):
    return bool(PLACE.search(text) and SUBJECT.search(text) and HISTORY.search(text)
                and not (STUDY.search(text) or OTHER_SCOPE.search(text)))


def _station_name(name):
    escaped = re.escape(name)
    return r'(?<![가-힣])'+escaped+r'\s*(?:측정소|관측소|와|과|를|을|로)|(?:측정소|관측소)\s*'+escaped


def _changes(text, fields, stations):
    if PM25.search(text) and PM10.search(text) or re.search(r'두\s*물질|둘\s*다|입경\s*모두', text):
        fields.pop('pollutant', None)
    elif PM25.search(text):
        fields['pollutant'] = 'pm25'
    elif PM10.search(text):
        fields['pollutant'] = 'pm10'
    elif re.search(r'NOx|NO[₂2]|SOx|SO[₂2]|암모니아|오존|CO[₂2]|VOC', text, re.I):
        return '이 도로변 원표에서 볼 수 있는 농도는 PM10과 PM2.5입니다. 어느 물질을 볼까요?', ['PM10을 보여주세요', 'PM2.5를 보여주세요']
    if EARLY.search(text):
        if re.search(r'제외|빼|빼고|빼줘|포함하지', text):
            fields['include_early'] = False
        elif re.search(r'포함|넣|추가|부터', text):
            fields['include_early'] = True
    if REFERENCE.search(text):
        reference_names = []
        for code, station in sorted(stations.items(), key=lambda item:-len(item[1]['name'])):
            name = station['name']
            if not re.search(_station_name(name), text):
                continue
            if not any(name in matched for matched in reference_names):
                reference_names.append(name)
                fields['station'] = code
        if len(reference_names) > 1:
            return '그래프에서 나란히 볼 측정소를 하나 골라 주세요. 전체 비교는 전후 비교 화면에서 볼 수 있습니다.', [STATION_CHOICE]
        if not reference_names and re.search(r'다른\s*(?:측정소|관측소)|측정소\s*(?:바꿔|변경)', text):
            names = ' · '.join(station['name'] for station in stations.values())
            return f'비교할 측정소를 알려주세요. {names} 중에서 고를 수 있습니다.', [STATION_CHOICE]
    clock = ALIGN.search(text)
    if clock and (REFERENCE.search(text) or '시각' in text or fields.get('pending_clock')):
        if clock['amount'] is None:
            fields['offset'] = 0
        else:
            amount = re.sub(r'\s+', '', clock['amount']).translate(str.maketrans('＋−', '+-'))
            shift = int(amount)
            if not amount.startswith(('+','-')):
                if re.search(r'앞당|이른|이전', text):
                    shift = -shift
                elif not re.search(r'늦춰|늦은|이후|뒤로', text):
                    return '측정소 표기 시각을 현장보다 1시간 앞당길까요, 늦출까요?', [CLOCK_CHOICE]
            if shift not in (-1, 0, 1):
                return '측정소 시각 대응은 같은 시각 또는 ±1시간으로 확인할 수 있습니다.', [CLOCK_CHOICE]
            fields['offset'] = shift
        fields.pop('pending_clock', None)
    return None


def try_respond(previous, text, regions):
    old = previous or {}
    active = old.get('route') == KIND and not re.search(r'새\s*질문|처음부터', text)
    named = matches_named_case(text)
    if STUDY.search(text) or OTHER_SCOPE.search(text):
        return None
    if not named and (not active or not (PM10.search(text) or PM25.search(text) or EARLY.search(text)
            or ALIGN.search(text) or REFERENCE.search(text) or HISTORY.search(text)
            or re.search(r'\d+\s*월|20\d{2}|전체\s*기간|도로|통행속도|교통량|인과|건강|효과|출처|NOx|NO[₂2]|SOx|SO[₂2]|오존', text, re.I))):
        return None
    if not named and re.search(r'버스|보일러|선박|건설|발전소|사업비|예산', text):
        return None

    from .conversation import new_state

    saved = dict(old or new_state())
    archive_result(saved)
    fields = dict(old.get('fields', {})) if active else {}
    state = new_state()
    state.update(route=KIND, revision=saved['revision']+1, history=saved['history'], question=text, fields=fields,
                 messages=[*saved['messages'][-38:], dict(role='user', content=text)])

    def answer(message, choices=None):
        if choices:
            state['clarification'] = dict(prompt=message, choices=choices, reason='공개 관측의 장소·날짜와 비교 기준을 확인합니다.')
        state['messages'].append(dict(role='assistant', content=message))
        return state

    try:
        stations = data.read(data.PATH)['stations']
    except (OSError, ValueError, KeyError):
        return answer('이 사례의 보존 자료를 불러오지 못했습니다. [서울연구원 공개 조사표](https://www.codil.or.kr/filebank/original/RK/OTKCRK190797/OTKCRK190797.pdf?stream=T#page=111)')

    location = text
    if REFERENCE.search(text):
        for name in sorted((station['name'] for station in stations.values()), key=len, reverse=True):
            location = re.sub(_station_name(name), '', location)
    words = set(ROAD_WORD.findall(location))-NON_ROAD-{'남부순환로', '남부 순환로'}
    if any(word.endswith(('대로', '길')) for word in words):
        return answer('이 현장 기록은 관악구 남부순환로의 서울대입구역~사당역 조사 구간입니다. 다른 도로의 관측은 도로명과 날짜를 새 질문으로 알려주세요.')
    region, issue = resolve(location, regions) if regions else (None, None)
    if issue or region not in (None, '11620') or re.search(r'다른\s*(?:도로|구간)|(?<![가-힣])[가-힣]{1,5}(?<!관악)구(?:에서|의)', location):
        return answer('이 현장 기록의 장소는 서울 관악구입니다. 다른 지역의 관측은 지역과 날짜를 새 질문으로 알려주세요.')
    window, date_issue = date_window(text, (DATE, DATE))
    bare_years = set(re.findall(r'(?<!\d)20\d{2}(?!\d)', text))
    if date_issue or (window and not window[0] <= DATE <= window[1]) or (not window and bare_years-{'2018'}):
        fields['pending_date'] = True
        return answer((date_issue+' ' if date_issue else '')+'이 현장 조사의 시간별 자료는 2018년 9월 8일입니다. 해당 날짜의 관측을 볼까요?', [DATE_CHOICE])
    if window or re.search(r'전체\s*기간', text):
        fields.pop('pending_date', None)
    if fields.get('pending_date'):
        return answer('앞서 요청한 기간에는 이 현장 자료가 없습니다. 2018년 9월 8일의 관측을 볼까요?', [DATE_CHOICE])

    prior_fields = fields.copy()
    issue = _changes(text, fields, stations)
    if issue:
        fields.clear()
        fields.update(prior_fields)
        if issue[1] == [CLOCK_CHOICE]:
            fields['pending_clock'] = True
        return answer(*issue)
    if fields.get('pending_clock'):
        return answer('측정소 표기 시각을 현장과 어떻게 맞출까요? 같은 시각 또는 ±1시간으로 볼 수 있습니다.', [CLOCK_CHOICE])
    result = build(fields, text)
    state['result'] = result
    message = result['summary']
    if re.search(r'건강|예산|사업비|비용|지속|인과', text):
        message += '\n\n이 자료에는 비용·건강 결과와 청소 효과의 지속시간을 산정할 자료가 없습니다.'
    return answer(message)
