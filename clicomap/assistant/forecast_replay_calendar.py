"""Separate action calendars from the comparison window and release dates."""
import re

from clicomap.planning.forecast_operating_days import DAY_NAMES, revise_pauses, validate_operating_days
from . import forecast_replay_pause as pause_input
from .forecast_replay_actions import ACTION_PATTERN


CLEAR = '모든 조치의 운영일 제한 해제'
GUIDE = ('조치마다 운영 요일이나 날짜를 알려주세요. 예를 들어 “차량 운행제한은 평일에만” 또는 '
         '“도로 살수 운영일: 2026-01-05~2026-01-16, 2026-03-07”처럼 적을 수 있습니다.')
COMMON = r'(?:모든|전체|각)\s*조치(?:의|를|는|에)?|공통\s*(?=운영|시행)'
SCOPE = re.compile(r'(?P<all>'+COMMON+r')|'+ACTION_PATTERN.pattern)
SENTENCE = re.compile(r'[.!?](?=\s|$)|[;\n]')
DAY = r'[월화수목금토일]'
DAY_SEPARATOR = r'\s*(?:[,·/]|과|와|및)\s*'
LIST = r'(?:'+DAY+r'(?:요일)?'+DAY_SEPARATOR+r')+'+DAY+r'(?:요일)?|'+DAY+r'요일'
WEEK = re.compile(r'(?<![가-힣\d])(?:(?:운영|시행)\s*요일\s*[:：]\s*)?(?:매주\s*)?'
    r'(?P<days>평일|주말|'+LIST+r')\s*(?:에\s*)?(?:만|(?=\s*(?:시행|운영|적용|$)))')
DAILY = re.compile(r'(?:운영|시행)\s*요일\s*(?:[:：]|은|는)?\s*(?:매일|모든\s*요일)')
CLEAR_SPAN = re.compile(r'(?:운영|시행)\s*(?:날짜|요일|일|기간)\s*(?:의\s*)?제한\s*(?:해제|취소)')
MARKER = re.compile(r'(?:운영|시행)\s*(?:날짜|일|기간)\s*(?:[:：]|은|는)\s*(?=20\d{2})')
DATE = r'20\d{2}-\d{2}-\d{2}'
WINDOW = re.compile(r'(?P<start>'+DATE+r')(?:\s*(?:~|∼|부터)\s*(?P<end>'+DATE+r')\s*(?:까지)?)?')
SEPARATOR = re.compile(r'\s*(?:[,，·]|그리고|및)\s*')
CLOSE = re.compile(r'\s*(?:(?:만\s*)?(?:시행|운영|적용)(?:해줘)?|으로|로)?\s*$')
NEXT_FIELD = re.compile(r'[,，]\s*(?=(?:총\s*)?예산|일당|하루\s*비용|발동\s*기준|평일|주말|운영\s*요일)')
HINT = r'운영\s*(?:요일|일|기간|날짜)|시행\s*요일|평일|주말|[월화수목금토일]요일|매일\s*(?:시행|운영|적용)'
NEGATIVE = r'\s*(?:시행|운영|적용)?\s*(?:하지|말고|아니라|제외)'


def _windows(text):
    offset = 0
    rows = []
    while True:
        match = WINDOW.match(text,offset)
        if not match:
            raise ValueError(GUIDE)
        rows.append([match['start'],match['end'] or match['start']])
        if CLOSE.fullmatch(text[match.end():]):
            return rows
        separator = SEPARATOR.match(text,match.end())
        if not separator:
            raise ValueError(GUIDE)
        offset = separator.end()


def _weekdays(text):
    if text=='평일':
        return list(range(5))
    if text=='주말':
        return [5,6]
    return [DAY_NAMES.index(value) for value in re.findall(r'('+DAY+r')(?:요일)?',text)]


def _segments(text):
    offset = 0
    for boundary in [*SENTENCE.finditer(text),None]:
        end = boundary.start() if boundary else len(text)
        key, start = None, offset
        for scope in SCOPE.finditer(text,offset,end):
            yield key,start,text[start:scope.start()]
            key, start = scope.lastgroup, scope.end()
        yield key,start,text[start:end]
        offset = boundary.end() if boundary else end


def weekday_sources(text):
    scopes = {match.end():match.start() for match in SCOPE.finditer(text)}
    for key,offset,tail in _segments(text):
        for match in WEEK.finditer(tail):
            if not re.match(NEGATIVE,tail[match.end():]):
                first = scopes.get(offset,offset+match.start())
                yield key,_weekdays(match['days']),text[first:offset+match.end()]


def extract_calendar(text):
    masked = list(text)
    edits = []
    error = None

    def remove(start,end):
        masked[start:end] = ' '*(end-start)

    segments = list(_segments(text))
    for index, (key, offset, tail) in enumerate(segments):
        previous = segments[index-1] if index else None
        prefix = previous[2] if key is not None and previous and previous[0] is None else ''
        if pause := pause_input.requested(tail, prefix):
            edit, issue, from_prefix = pause
            if edit:
                edits.append((key, *edit))
            if issue:
                error = issue
            if from_prefix:
                remove(previous[1], previous[1] + len(prefix))
            remove(offset, offset + len(tail))
            continue
        for pattern,field in ((WEEK,'weekdays'),(DAILY,'weekdays'),(CLEAR_SPAN,'clear')):
            for match in pattern.finditer(tail):
                if re.match(NEGATIVE,tail[match.end():]):
                    error = '제외할 운영일과 실제로 시행할 운영일을 구분해 알려주세요.'
                else:
                    value = _weekdays(match['days']) if pattern is WEEK else None
                    edits.append((key,field,value))
                remove(offset+match.start(),offset+match.end())
        marker = MARKER.search(tail)
        if marker:
            stop = NEXT_FIELD.search(tail,marker.end())
            end = stop.start() if stop else len(tail)
            try:
                edits.append((key,'windows',_windows(tail[marker.end():end].strip())))
            except ValueError as exc:
                error = str(exc)
            remove(offset+marker.start(),offset+end)
    remaining = ''.join(masked)
    for _,offset,tail in _segments(remaining):
        if re.search(HINT,tail):
            every_day = re.search(r'매일\s*(?:시행|운영|적용)',tail)
            error = error or ('예보 기준을 유지하면서 운영일만 풀려는 경우에는 “모든 조치의 운영일 제한 해제”라고 알려주세요.'
                              if every_day else GUIDE)
            # Hold ambiguous dates without replacing the evaluation period.
            if re.search(r'운영\s*(?:일|기간|날짜)',tail):
                remove(offset,offset+len(tail))
    return ''.join(masked),edits,error


def update_calendar(fields,issues,edits,error):
    selected = fields['action_ids']
    saved = {key:condition for key,condition in fields.get('availability',{}).items() if key in selected}
    if error:
        issues['calendar_exception' if error == pause_input.GUIDE else 'availability'] = error
        return False
    if not edits:
        if saved:
            fields['availability'] = saved
        else:
            fields.pop('availability',None)
        return False
    common, named = {}, {}
    for key,field,value in edits:
        exception = field in ('pause', 'resume')
        issue_key = 'calendar_exception' if exception else 'availability'
        if key is None:
            if len(selected)!=1:
                issues[issue_key] = ('어느 조치의 운영을 중단하거나 재개할까요? 조치 이름을 날짜와 함께 알려주세요.' if exception else
                                     '어느 조치의 운영일인가요? 조치 이름을 붙이거나 “모든 조치 평일에만”으로 알려주세요.')
                return False
            key = selected[0]
        if key!='all' and key not in selected:
            issues[issue_key] = '선택한 시행안에 포함된 조치의 운영일을 알려주세요.'
            return False
        entry = common if key=='all' else named.setdefault(key,{})
        if (field in entry and not exception and entry[field]!=value) or (entry and (field=='clear')!=('clear' in entry)):
            issues[issue_key] = '같은 조치에 서로 다른 운영일이 있습니다. 최종 운영일을 한 가지로 알려주세요.'
            return False
        if exception:
            try:
                entry.setdefault(field, []).append(pause_input.dates(value, fields.get('window')))
            except ValueError as exc:
                issues[issue_key] = str(exc)
                return False
        else:
            entry[field] = value
    updated = {}
    for key in selected:
        condition = dict(saved.get(key,{}))
        local = named.get(key, {})
        for changes in (common, local):
            if 'clear' in changes:
                condition.clear()
            for field in ('weekdays','windows'):
                if field in changes:
                    if changes[field] is None:
                        condition.pop(field,None)
                    else:
                        condition[field] = changes[field]
        pauses = [*common.get('pause', ()), *local.get('pause', ())]
        resumes = [*common.get('resume', ()), *local.get('resume', ())]
        if pauses or resumes:
            if 'clear' in common or 'clear' in local:
                issues['calendar_exception'] = '운영일 제한 해제와 기간별 중단 변경 중 어느 쪽을 적용할지 알려주세요.'
                return False
            try:
                closed = revise_pauses(condition.get('closed_windows', ()), pauses, resumes)
                if len(closed) > 24:
                    raise ValueError('운영 중단 기간을 24개 이하로 정리해 주세요.')
            except ValueError as exc:
                issues['calendar_exception'] = str(exc)
                return False
            if closed:
                condition['closed_windows'] = closed
            else:
                condition.pop('closed_windows', None)
        if condition:
            updated[key] = condition
    if updated:
        fields['availability'] = updated
    else:
        fields.pop('availability',None)
    issues.pop('availability',None)
    issues.pop('calendar_exception',None)
    return True


def calendar_prompt(fields,issues):
    if issues.get('calendar_exception'):
        return issues['calendar_exception'], []
    if issues.get('availability'):
        return issues['availability'],[CLEAR]
    conditions = fields.get('availability')
    if conditions:
        start,end = fields['window']
        try:
            fields['availability'] = validate_operating_days(conditions,fields['action_ids'],start=start,end=end)
        except ValueError as exc:
            return str(exc),[CLEAR]
    return None,[]
