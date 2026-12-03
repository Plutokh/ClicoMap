"""Use dated and quoted conditions for the Gangneung retrospective."""

from copy import deepcopy
from datetime import date
import re

from clicomap.reporting.gangneung_fire_review import AFTER, ALIGNMENT, EVIDENCE, EVENING, FIRST, KIND, LAST, OVERVIEW, build

from .conversation_state import archive_result
from .provider import ProviderError
from .region_intake import resolve
from .source_selection import select


AREA = re.compile(r'(?:강원(?:특별자치도)?\s*)?강릉(?:시)?|난곡동')
FIRE = re.compile(r'산불|난곡동\s*화재')
NEW = re.compile(r'새\s*질문|처음부터')
OTHER_SCOPE = re.compile(r'실시간|오늘\s*발생|요양원|비용\s*편익|경보\s*발령\s*기준|억제제|저감제|하천|물\s*사용료')
YEAR = re.compile(r'(?<!\d)20\d{2}(?:년|(?=[./-]\d))')
DAY = re.compile(r'(?<!\d)(\d{1,2})\s*월\s*(\d{1,2})\s*일|20\d{2}[./-](\d{1,2})[./-](\d{1,2})(?!\d)')
TIME = r'(?:(오전|오후|저녁|밤|새벽)\s*)?(\d{1,2})\s*시(?:간(?!\s*대))?'
CLOCK_WINDOW = re.compile(r'(?<!\d)'+TIME+r'\s*(?:~|∼|–|-|부터|에서)\s*'+TIME)
AFTER_FIXED = re.compile(r'48\s*시간|연속\s*이틀')
AFTER_CALENDAR = re.compile(r'다음\s*(?:두\s*날|이틀|2일)|달력\s*(?:기준\s*)?(?:이틀|2일)|날짜\s*기준')
ANCHORS = (('after_main', r'주불\s*(?:진화|종료)'), ('after_archive', r'(?:산림청\s*(?:통계\s*)?종료|최종\s*(?:진화|종료)|완전\s*진화)'))
VIEWS = (
    (ALIGNMENT, r'위성|화점|시각으로\s*맞추|UTC|풍향'),
    (EVENING, r'저녁|시간대.{0,10}제외|시간만\s*(?:제외|빼)'),
    (AFTER, r'(?:진압|진화|종료).{0,16}(?:이틀|2일|48\s*시간|별도|기준)|진화\s*후|불길'),
    (EVIDENCE, r'장비\s*전환|근거|자료\s*출처|영향\s*판단'),
    (OVERVIEW, r'연기|관측|(?:어떻게\s*)?처리|영향\s*준\s*날'),
)


def _hour(marker, number):
    value = int(number)
    if marker and not 1 <= value <= 12:
        raise ValueError('오전·오후를 쓸 때는 1~12시로 알려주세요.')
    if marker == '밤' and value == 12:
        return 24
    if marker in ('오후', '저녁', '밤'):
        return value % 12 + 12
    return 0 if marker and value == 12 else value


def _selection(text, area):
    updates = []

    def put(key, val, label, match):
        updates.append(dict(key=key, value=val, label=label, quote=match[0]))

    if area:
        put('region', '42150', '강릉시', area)
    if years := list(YEAR.finditer(text)):
        if any(match[0][:4] != '2023' for match in years):
            raise ValueError('이 검토는 2023년 4월 11일 강릉 난곡동 산불의 보관 관측입니다. 어느 사례를 보시나요?')
        put('year', 2023, '산불 사례 연도', years[0])
    days = list(DAY.finditer(text))
    if len(days) > 1:
        raise ValueError('시간 제외를 적용할 날짜를 한 날 지정해 주세요. 진화 이후 이틀은 두 종료 시각으로 각각 확인할 수 있습니다.')
    if days:
        month, day = (int(value) for value in days[0].groups() if value is not None)
        chosen = date(2023, month, day).isoformat()
        if not FIRST <= chosen <= LAST:
            raise ValueError('2023년 4월 9~17일의 날짜를 선택해 주세요.')
        put('day', chosen, '시간 제외를 비교할 날짜', days[0])
    elif any(int(month) != 4 for month in re.findall(r'(?<!\d)(\d{1,2})\s*월', text)):
        raise ValueError('연결한 강릉 난곡동 산불 관측은 2023년 4월 9~17일입니다. 그 기간을 볼까요?')
    if match := CLOCK_WINDOW.search(text):
        first, last = _hour(*match.groups()[:2]), _hour(*match.groups()[2:])
        if not 0 <= first < last <= 24:
            raise ValueError('시간 제외는 0~24시에서 시작과 끝을 순서대로 알려주세요.')
        put('evening', [first, last], '제외 시간대', match)
    elif re.search(r'\d+\s*시(?:\s*\d+\s*분)?\s*(?:부터|까지)|\d+\s*시\s*\d+\s*분.{0,10}제외', text):
        raise ValueError('제외할 시작과 끝을 정각으로 함께 알려주세요. 예를 들어 17시~22시입니다.')
    selections = [(key, m) for key, pattern in ANCHORS if (m := re.search(pattern, text))]
    if selections:
        put('after', selections[0][0] if len(selections) == 1 else None, '진화 기준', selections[0][1])
    if match := AFTER_FIXED.search(text):
        put('clock', 'elapsed', '진화 직후 시간 구간', match)
    elif match := AFTER_CALENDAR.search(text):
        put('clock', 'calendar', '진화 이후 달력일', match)
    if match := re.search(r'황사(?:\s*목측)?\s*(?:일|날짜|날)?(?:을|도|는|만)?\s*(?:제외|빼)', text):
        put('dust_excluded', True, '황사 목측일 제외', match)
    elif match := re.search(r'황사(?:\s*목측)?\s*(?:일|날짜|날)?(?:을|도|는|만)?\s*(?:포함|넣)', text):
        put('dust_excluded', False, '황사 목측일 포함', match)
    for view, pattern in VIEWS:
        if match := re.search(pattern, text):
            if view != OVERVIEW or not any(item['key'] in ('evening','day','after','clock','dust_excluded') for item in updates):
                put('view', view, '먼저 볼 계산·근거', match)
            break
    return updates


def try_respond(previous, text, regions, *, config=None):
    previous = previous or {}
    active = previous.get('route') == KIND and not NEW.search(text)
    area = AREA.search(text)
    opening = bool(area and FIRE.search(text))
    follows = any(re.search(pattern, text) for _, pattern in (*VIEWS,*ANCHORS)) or AFTER_FIXED.search(text) or DAY.search(text)
    follows = follows or CLOCK_WINDOW.search(text) or YEAR.search(text) or re.search(r'황사.{0,9}(?:빼|제외|포함)', text)
    if not (opening or active and follows) or OTHER_SCOPE.search(text):
        return None
    other, issue = resolve(text, regions)
    if other and other != '42150' or (active and issue and not area):
        return None

    from .conversation import new_state

    old = deepcopy(previous or new_state())
    archive_result(old)
    base = deepcopy(old['fields']) if active else {}
    state = new_state()
    state.update(route=KIND, revision=old['revision']+1, fields=deepcopy(base), history=old['history'],
                 messages=[*old['messages'][-38:], dict(role='user', content=text)],
                 question=((old['question']+'\n' if active else '')+text)[-4000:])

    def reply(message, confirm=False):
        if confirm:
            state['clarification'] = dict(prompt=message, choices=[], reason='사례 시각과 비교할 관측 구간을 확인합니다.')
        state['messages'].append(dict(role='assistant', content=message))
        return state

    try:
        if issue:
            return reply(str(issue), True)
        changes = _selection(text, area)
        approved = select(text, changes, '강릉 산불의 원문에서 지역, 요청한 시간대, 진화 기준과 보고 싶은 관측 구분만 확인합니다.',
                          config) if config is not None and changes else []
        fields = deepcopy(base)
        for item in changes:
            key, value = item['key'], item['value']
            fields[key] = value
            if key in ('evening', 'day'):
                fields['view'] = EVENING
            elif key in ('after','clock'):
                fields['view'] = AFTER
        result = build(fields, state['question'])
    except ProviderError as error:
        state['extraction'] = dict(message=text, interpreter='llm_rejected', failure_code=error.code, ai_updates={}, applied_fields={})
        return reply('이번 조건을 확인하지 못했습니다. 바꿀 진화 기준이나 날짜·시간대를 다시 알려주세요.', True)
    except (OSError, KeyError):
        return reply('강릉 산불의 보관 관측을 열지 못했습니다.')
    except ValueError as error:
        return reply(str(error), True)
    state.update(fields=fields, result=result)
    if approved:
        values = {row['key']: row['value'] for row in approved}
        state['interpreter'] = 'compatible_llm'
        state['extraction'] = dict(message=text, interpreter='compatible_llm', ai_updates=values, applied_fields=values,
            proposals=[dict(key=row['key'], value=row['value'], quote=row['quote'], status='accepted', reason='원문과 단위를 대조')
                       for row in approved])
    return reply(result['summary'])
