"""Route a reproducibility review to the local work and observation records."""

from copy import deepcopy
from datetime import date, timedelta
import re

from clicomap.reporting.sasang_road_review import (
    ASSUMPTIONS, END_DATE, HISTORY, KIND, OBSERVATIONS, OPERATIONS, WORK_DATE, build, validate_result,
)

from .conversation_state import archive_result
from .provider import ProviderError
from .region_intake import resolve
from .source_selection import select


AREA = re.compile(r'(?:부산(?:광역시)?\s*)?사상구')
SUBJECT = re.compile(r'도로\s*청소|노면\s*청소|분진\s*흡입|살수차')
REVIEW = re.compile(r'재검산|설명회|보고서|작업\s*(?:표본|기록|실적|원장|일지)|(?:실제\s*)?(?:대기\s*)?관측|청소\s*(?:전후|효과)')
NEW = re.compile(r'새\s*질문|처음부터')
UNRELATED = re.compile(r'다른\s*정책|건강\s*편익|편익\s*비용|교통\s*제한|임차\s*비|최적\s*조합|목표\s*달성')
VIEWS = (
    (HISTORY, r'(?:저장|불러|과거).{0,24}(?:결과|분석|기록)|자료\s*(?:지문|버전)|같은\s*모형'),
    (OBSERVATIONS, r'실제\s*관측|예측|일평균|시계열|농도|관측값|관측과'),
    (OPERATIONS, r'작업\s*(?:표본|기록|실적|원장|일지)|CSV|차량\s*운행'),
    (ASSUMPTIONS, r'재검산|보고서|공개\s*통계|계산식|근거|전제|기준량|다운로드|내려받'),
)
DURATION = re.compile(r'일\s*주일(?:간)?|한\s*주(?:간)?|(?<!\d)7\s*일(?:간)?|하루|(?<!\d)[1-6]\s*일간')
FULL_DATE = re.compile(r'(20\d{2})\s*(?:[./-]|년)\s*(\d{1,2})\s*(?:[./-]|월)\s*(\d{1,2})(?:\s*일)?')
LOCAL_DATE = re.compile(r'(?<!\d)(\d{1,2})\s*월\s*(\d{1,2})\s*일')
END_DAY = re.compile(r'부터\s*(\d{1,2})\s*일\s*까지')
POLLUTANT = re.compile(r'PM\s*(?:2\.5|10)|초미세먼지', re.I)


def _changes(text, baseline, area):
    candidates = []

    def add(key, value, label, quote):
        candidates.append(dict(key=key, value=value, quote=quote, label=label))

    if area:
        add('region', '26530', '부산 사상구', area[0])
    explicit = [(match, date(*map(int, match.groups()))) for match in FULL_DATE.finditer(text)]
    for match in LOCAL_DATE.finditer(text):
        if not any(full.start() <= match.start() < full.end() for full, _ in explicit):
            explicit.append((match, date(WORK_DATE.year, *map(int, match.groups()))))
    explicit.sort(key=lambda item: item[0].start())
    date_matches = [match for match, _ in explicit]
    positions = [point for _, point in explicit]
    end_day = END_DAY.search(text) if len(positions) == 1 else None
    if end_day:
        positions.append(positions[0].replace(day=int(end_day[1])))
        date_matches.append(end_day)
    if positions and (len(positions) > 2 or positions != sorted(positions)):
        raise ValueError('조회할 시작일과 종료일을 오름차순으로 알려주세요.')
    # The last duration in “one day to one week” is the requested one.
    duration = list(DURATION.finditer(text))
    duration = duration[-1] if duration else None
    if duration and any(match.start() <= duration.start() < match.end() for match in date_matches):
        duration = None
    if not positions and not duration and re.search(r'20\d{2}\s*(?:년|[-./]\d)|\d+\s*(?:개월|일간)|\d+\s*월', text):
        raise ValueError('이 기록에서는 2021년 1월 4일부터 10일까지의 날짜를 선택할 수 있습니다. 시작일과 종료일을 알려주세요.')
    if positions or duration:
        start = positions[0] if positions else date.fromisoformat(baseline.get('start', WORK_DATE.isoformat()))
        end = positions[-1] if positions else start
        if duration:
            word = duration[0]
            count = int(re.match(r'\d+', word)[0]) if word[0].isdigit() else 1 if word == '하루' else 7
            end = start + timedelta(days=count-1)
        if not WORK_DATE <= start <= end <= END_DATE:
            raise ValueError('현재 관측은 2021년 1월 4~10일입니다. 해당 범위 안의 날짜로 검토할까요?')
        ranges = sorted([*date_matches, *([duration] if duration else [])], key=lambda item: item.start())
        add('period', [start.isoformat(), end.isoformat()], '관측 기간',
            text[ranges[0].start():ranges[-1].end()])
    seen = {'pm25' if '2.5' in match[0] or match[0] == '초미세먼지' else 'pm10': match[0]
            for match in POLLUTANT.finditer(text)}
    if len(seen) == 1:
        species, quote = next(iter(seen.items()))
        add('species', species, '관측 표 선택', quote)
    for view, pattern in VIEWS:
        if match := re.search(pattern, text, re.I):
            if view != ASSUMPTIONS or not (positions or duration or seen):
                add('view', view, '먼저 확인할 화면', match[0])
            break
    return candidates


def _prior(history):
    result = next((row['result'] for row in reversed(history) if row['result']['kind'] == KIND
                   and row['result']['document']['primary'] != HISTORY), None)
    if not result:
        return None
    try:
        validate_result(result)
    except (KeyError, ValueError, OSError):
        return None
    doc = result['document']
    return dict(seal=result['seal'], versions=doc['data_versions'], conditions=
                (' ~ '.join(dict.fromkeys(doc['period'])) + ' · ' + ('PM10' if doc['species']=='pm10' else 'PM2.5')))


def try_respond(previous, text, regions, *, config=None):
    previous = previous or {}
    active = previous.get('route') == KIND and not NEW.search(text)
    area = AREA.search(text)
    opening = area and REVIEW.search(text) and (SUBJECT.search(text) or re.search(r'정책\s*보고서.+재검산', text))
    words = any(re.search(pattern, text) for _, pattern in VIEWS)
    follows = words or DURATION.search(text) or FULL_DATE.search(text) or LOCAL_DATE.search(text) or POLLUTANT.search(text)
    if not (opening or active and follows) or UNRELATED.search(text):
        return None
    other, issue = resolve(text, regions)
    if other and other != '26530' or (active and issue and not area):
        return None

    from .conversation import new_state

    old = deepcopy(previous or new_state())
    archive_result(old)
    fields = deepcopy(old['fields']) if active else {}
    state = new_state()
    state.update(route=KIND, revision=old['revision']+1, fields=deepcopy(fields), history=old['history'],
                 messages=[*old['messages'][-38:], dict(role='user', content=text)],
                 question=((old['question']+'\n' if active else '')+text)[-4000:])

    def reply(body, confirm=False):
        if confirm:
            state['clarification'] = dict(prompt=body, choices=[], reason='공개 관측 기간과 자료 종류를 확인합니다.')
        state['messages'].append(dict(role='assistant', content=body))
        return state

    try:
        candidates = _changes(text, fields, area)
        approved = select(text, candidates, '도로청소 검산 질문에 명시된 지역·기간·관측 유형·자료 검산 의도만 승인합니다.',
                          config) if config is not None and candidates else []
        fields.pop('prior', None)
        for item in candidates:
            key, value = item['key'], item['value']
            if key == 'period':
                fields['start'], fields['end'] = value
                fields['view'] = OBSERVATIONS
            elif key == 'species':
                fields.update(species=value, view=OBSERVATIONS)
            else:
                fields[key] = value
        if fields.get('view') == HISTORY and (prior := _prior(state['history'])):
            fields['prior'] = prior
        result = build(fields, state['question'])
    except ProviderError as error:
        state['extraction'] = dict(message=text, interpreter='llm_rejected', failure_code=error.code, ai_updates={}, applied_fields={})
        return reply('이번에 바꿀 조건을 확인하지 못했습니다. 조회 기간이나 자료 유형을 다시 알려주세요.', True)
    except (OSError, KeyError):
        return reply('보관한 사상구의 공개 작업·관측 자료를 열지 못했습니다.')
    except ValueError as error:
        return reply(str(error), True)
    state.update(fields=fields, result=result)
    if approved:
        values = {row['key']: row['value'] for row in approved}
        state['interpreter'] = 'compatible_llm'
        state['extraction'] = dict(message=text, interpreter='compatible_llm', ai_updates=values, applied_fields=values,
            proposals=[dict(key=row['key'], value=row['value'], quote=row['quote'], status='accepted',
                            reason='원문과 단위를 대조') for row in approved])
    return reply(result['summary'])
