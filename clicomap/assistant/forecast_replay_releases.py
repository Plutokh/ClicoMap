"""Ground each fiscal release in the user's date, account and amount."""
from datetime import date
import re

from clicomap.planning.forecast_funding_schedule import SHARED_ACCOUNT, planned_accounts, validate_releases
from .extraction_grounding import MONEY_NUM
from .forecast_replay_actions import ACTION_PATTERN, read_cost


UPFRONT = '비교 시작일에 전액 지급'
MONTH_START = '각 월 첫날에 지급'
GUIDE = ('지급일과 금액을 함께 알려주세요. 예를 들어 “지급 일정: 2026-01-01 2억원, '
         '2026-02-01 3억원”처럼 적을 수 있습니다.')
HINT = r'분할\s*(?:지급|교부)|지급\s*(?:일정|계획|시점|액|후)|차수별|월별\s*(?:예산|교부|지급)|예산.{0,12}(?:나눠\s*지급|풀리|들어오)'
HEADER = re.compile(r'(?:분할\s*(?:지급|교부)(?:\s*일정)?|지급\s*(?:일정|계획))\s*(?P<edit>수정|변경)?\s*(?:[:：]|은|는|(?=\d))\s*')
MONTH_BASIS = r'(?:각\s*)?월\s*(?:의\s*)?첫날에?\s*(?:지급|교부)(?!하?지|\s*(?:말고|대신|아니))'
UPFRONT_PATTERN = r'전액을?\s*(?:비교\s*)?시작일에\s*지급|'+UPFRONT
END = re.compile(r'[.!?](?=\s|$)|[;\n]')
END_RELEASE = re.compile(END.pattern+r'|(?:[,，]|이고|이며)\s*(?=(?:최종\s*)?총\s*예산|총\s*지출\s*한도)')
WHEN = (r'(?:(?P<iso>20\d{2}-\d{1,2}-\d{1,2})|(?:(?P<year>20\d{2})\s*년\s*)?'
        r'(?P<month>\d{1,2})\s*월(?:\s*(?P<day>\d{1,2})\s*일)?)')
AMOUNT = r'(?P<money>'+MONEY_NUM+r')\s*(?P<unit>원|억)'
ROW = re.compile(WHEN+r'\s*(?:에는|에|은|는)?\s*'
    r'(?:(?P<action>'+ACTION_PATTERN.pattern+r')\s*전용\s*(?:재원|예산)?\s*|공통\s*(?:재원|예산)?\s*)?'
    r'(?:지급액\s*(?:은|는|을|를|:)?\s*)?'+AMOUNT)
DIRECT_EDIT = re.compile(WHEN+r'\s*(?:에는|에|은|는)?\s*지급액')
SEPARATOR = re.compile(r'\s*(?:[,，·]|그리고|및|지급하고|교부하고)\s*')
END_EDIT = re.compile(r'\s*(?:(?:으로|로)\s*(?:바꿔|수정|변경)(?:줘|해줘|할게요?)?|(?:으로|로)|지급(?:해줘)?|입니다)?\s*$')


def _read_rows(content):
    rows = []
    offset = 0
    while True:
        match = ROW.match(content, offset)
        if not match:
            raise ValueError(GUIDE)
        key = ACTION_PATTERN.search(match['action']).lastgroup if match['action'] else SHARED_ACCOUNT
        value, issue = read_cost('금액 '+match['money']+match['unit'], '금액')
        if value is None or issue or value <= 0:
            raise ValueError('지급액마다 0원보다 큰 금액을 하나씩 알려주세요.')
        if match['iso']:
            year, month, day = map(int, match['iso'].split('-'))
        else:
            year, month, day = (int(match[key]) if match[key] else None for key in ('year', 'month', 'day'))
        rows.append(dict(year=year, month=month, day=day, account=key, amount_krw=value))
        offset = match.end()
        separator = SEPARATOR.match(content, offset)
        if not separator:
            if END_EDIT.fullmatch(content[offset:]):
                return rows
            raise ValueError(GUIDE)
        offset = separator.end()


def update_releases(text, fields, issues):
    """Remove release dates and amounts before parsing the window and cap."""
    header = HEADER.search(text)
    direct = DIRECT_EDIT.match(text)
    upfront_span = re.search(UPFRONT_PATTERN, text)
    rejects_upfront = upfront_span and re.match(r'\s*(?:하지|말고|대신|아니)',text[upfront_span.end():])
    upfront = upfront_span and not rejects_upfront
    basis = bool(re.search(MONTH_BASIS, text))
    if basis:
        fields['release_month_start'] = True
    if upfront and not (header or direct):
        for key in ('releases', 'release_edit', 'release_month_start'):
            fields.pop(key, None)
        issues.pop('releases', None)
        return text, True
    if header or direct:
        start = header.start() if header else direct.start()
        content_start = header.end() if header else start
        tail_end = END_RELEASE.search(text, content_start)
        end = tail_end.start() if tail_end else len(text)
        masked = text[:start]+' '*(end-start)+text[end:]
        try:
            if upfront or HEADER.search(text, content_start):
                raise ValueError('전액 지급 또는 분할 지급 일정 하나를 선택해 주세요.')
            rows = _read_rows(text[content_start:end].strip())
            patch = bool(direct or header['edit'])
            if patch and not fields.get('releases'):
                raise ValueError('수정할 지급 일정이 아직 없습니다. 전체 지급일과 금액을 알려주세요.')
        except ValueError as exc:
            fields.pop('release_edit', None)
            issues['releases'] = str(exc)
        else:
            fields['release_edit'] = dict(rows=rows, patch=patch)
            issues.pop('releases', None)
        return masked, True
    hint = re.search(HINT, text) or (upfront_span if rejects_upfront else None)
    if hint and not basis:
        issues['releases'] = GUIDE
        start = max((match.end() for match in END.finditer(text, 0, hint.start())), default=0)
        end = END.search(text, hint.end())
        stop = end.start() if end else len(text)
        return text[:start]+' '*(stop-start)+text[stop:], True
    return text, basis


def _resolve_date(row, start, end, month_basis, *, existing=None):
    year, month, day = (row[key] for key in ('year', 'month', 'day'))
    if day is None and existing is not None:
        dates = [item['date'] for item in existing if item['account']==row['account']
                 and int(item['date'][5:7])==month and (year is None or int(item['date'][:4])==year)]
        if len(dates)!=1:
            raise ValueError('해당 월에 수정할 지급일 하나를 찾을 수 없습니다. 날짜와 재원을 함께 알려주세요.')
        return dates[0]
    if day is None and not month_basis:
        raise ValueError('월만 적은 지급액은 매월 첫날부터 사용할 수 있다고 볼까요? 날짜를 직접 지정해도 됩니다.')
    if year:
        try:
            return date(year, month, day or 1).isoformat()
        except ValueError:
            raise ValueError('달력에 없는 지급일입니다. 지급 날짜를 다시 알려주세요.') from None
    options = []
    for year in range(int(start[:4]), int(end[:4])+1):
        try:
            when = date(year, month, day or 1).isoformat()
        except ValueError:
            continue
        if start <= when <= end:
            options.append(when)
    if len(options) != 1:
        raise ValueError('비교 기간 안에서 지급일 하나를 확정할 수 없습니다. 연·월·일을 함께 알려주세요.')
    return options[0]


def release_prompt(fields, issues, funding):
    if issues.get('releases'):
        return issues['releases'], [UPFRONT]
    pending = fields.get('release_edit')
    releases = fields.get('releases')
    if pending is None and releases is None:
        return None, []
    start, end = fields['window']
    if pending is not None:
        rows = pending['rows']
        month_basis = fields.get('release_month_start', False)
        if not pending['patch'] and not month_basis and any(row['day'] is None for row in rows):
            return '월만 적은 지급액은 매월 첫날부터 사용할 수 있다고 볼까요? 날짜를 직접 지정해도 됩니다.', [MONTH_START]
        try:
            existing = releases if pending['patch'] else None
            updated = [dict(date=_resolve_date(row,start,end,month_basis,existing=existing),
                            account=row['account'], amount_krw=row['amount_krw']) for row in rows]
        except ValueError as exc:
            return str(exc), []
        keys = {(row['date'],row['account']) for row in updated}
        if pending['patch']:
            saved_keys = {(row['date'],row['account']) for row in releases}
            if not keys <= saved_keys:
                return '수정하려는 날짜와 재원이 기존 일정에 없습니다. 지급일을 옮기려면 전체 지급 일정을 알려주세요.', []
            updated = [row for row in releases if (row['date'],row['account']) not in keys]+updated
        releases = updated
    try:
        fields['releases'] = validate_releases(releases, planned_accounts(dict(budget_krw=fields['budget_krw'],**funding)), start=start, end=end)
    except ValueError as exc:
        return str(exc), [UPFRONT]
    fields.pop('release_edit', None)
    return None, []
