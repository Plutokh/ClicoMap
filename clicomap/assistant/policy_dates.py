"""Separate dates attached to evidence from dates used in a policy schedule."""

from datetime import date
from dataclasses import dataclass
import re


START_LABEL = r'(?:정책\s*|규제\s*|시행\s*)?시작\s*(?:일자|일|날짜|월)'
SOURCE_LABEL = (r'(?:관측|측정|조사|발표|공표|공고)\s*(?:일자|일|날짜)'
                r'|(?:자료|실적)\s*기준\s*(?:일자|일|날짜)')
DATE_ATTACH = r'\s*(?:(?:은|는|이|가|을|를|:|：|=)\s*)?'
DATE_ROLE = re.compile(rf'(?P<start>{START_LABEL})|(?P<source>{SOURCE_LABEL})')
FULL_DATE = re.compile(r'(?<!\d)(\d{4})(?:[-./](\d{1,2})[-./](\d{1,2})'
                       r'|\s*년\s*(\d{1,2})\s*월\s*(\d{1,2})\s*일)(?!\d)')
_YEAR_MONTH = r'(20\d{2})(?:[./-](0?[1-9]|1[0-2])(?![\d./-])|\s*년\s*(0?[1-9]|1[0-2])\s*월)(?!\s*\d{1,2}\s*일)'
MONTH_RANGE = re.compile(r'(?<!\d)'+_YEAR_MONTH+r'\s*(?:~|∼|–|—|부터)\s*'+_YEAR_MONTH)
_ACCOUNTING_ROLE = re.compile(
    r'(?:실제\s*|확정\s*|당초\s*|변경\s*)?(?:집행|지급|청구|납부|환급|계약)'
    r'\s*(?:확정\s*|완료\s*|변경\s*)?(?:일자|날짜|일(?!정|수)|월(?!별|수))')
_ACCOUNTING_TIME = rf'(?:{FULL_DATE.pattern}|(?<!\d){_YEAR_MONTH}|(?<!\d)20\d{{2}}\s*년|오늘|내일|어제)'
_ACCOUNTING_SPAN = re.compile(
    rf'{_ACCOUNTING_TIME}(?:\s*(?:[~∼–—]|부터)\s*{_ACCOUNTING_TIME}(?:\s*까지)?|\s*(?:이후|이전|부터|까지))?')
OBSERVATION_QUERY = re.compile(r'(?:관측|측정)\s*(?:일자|일|날짜)(?:의|에|에는)\s*'
                               r'(?:(?:실제|당시)\s*)?(?:농도|관측값|측정값|교통량)')
NEXT_YEAR = r'이듬해|다음\s*해|내년'
YEAR_HINT = rf'{NEXT_YEAR}|같은\s*해'
BOUND_PRECISION = r'일자|날짜|월|일'
BOUND_ROLES = {'start':'시작','end':r'종료|마지막|끝(?:나는)?'}
_BOUND_ROLE = '|'.join(f'(?P<{role}>{words})' for role,words in BOUND_ROLES.items())
_BOUND_NEGATED = re.compile(r'\s*(?:(?:은|는|이|가|을|를|으로|로)?\s*(?:아니라|아니고|말고|대신|제외))')
_BOUND_REPLACEMENT = r'\s*(?:이|가|은|는|을|를|으로|로)?\s*(?:아니라|아니고|말고|대신(?:에)?)\s*[,，]?\s*'
_BOUND_ALTERNATIVE = re.compile(rf'\s*(?:이나|거나|또는|혹은|내지)\s*(?=(?:{YEAR_HINT}\s*)?\d)')
_AFTER_TRAILING_ROLE = (r'(?=\s*(?:$|[,，;·.!?。！？\n]|(?:으?로(?:요)?|이에요|예요|입니다|일까요|(?:이고|이며|하고)(?:요)?|합니다'
                        r'|해\s*(?:주세요|줘요?|요))(?=\W|$)))')
_BOUND_CONTINUATION = re.compile(r'(?:^|[,，;·\n]|[.!?]\s+|\s+(?:그리고|이고|바꾸고)\s*)\s*'
                                 r'(?:(?:그럼|그러면|이어서)\s+)?$')
_WINDOW_WITHDRAWAL = re.compile(
    r'^\s*(?:(?:그럼|그러면|이어서)\s+)?(?:(?:평가|비교|시행|운영)\s*)?'
    r'(?P<scope>기간|일정|날짜|시작일과\s*종료일)\s*'
    r'(?:(?:변경|수정)\s*(?:은|는|을|를|만)?\s*취소(?:\s*(?:하고|해\s*(?:줘요?|주세요)|할게요|합니다|요))?'
    r'|(?:은|는|을|를|만)?\s*(?:기존대로|그대로|원래대로)\s*(?:두고|유지하고|유지해\s*(?:줘요?|주세요)|둘게요))'
    r'(?=$|[\s,，;.!?])\s*[,，;.!?]?\s*'
)
_ONE_CHANGE = re.compile(r'^[가-힣][가-힣\s·]{0,30}?만(?=[\s:=\d]|$)')
_ANSWER_BOUNDARY = re.compile(r'\s*(?:[,，;\n]|[.!?。！？](?=\s|$)|(?:이고|이며)(?=\s|[,，]))\s*[,，]?\s*')


class BoundCorrectionError(ValueError):
    pass


def month_ranges(text):
    """Read inclusive spans stated at month precision, preserving the source position."""
    for match in MONTH_RANGE.finditer(text):
        start_year,start_month=int(match[1]),int(match[2] or match[3])
        end_year,end_month=int(match[4]),int(match[5] or match[6])
        months=(end_year-start_year)*12+end_month-start_month+1
        yield (f'{start_year}-{start_month:02d}',months,match.span())


@dataclass(frozen=True)
class NamedBound:
    role: str
    year: int | None
    month: int
    day: int | None
    year_offset: int | None
    quote: str
    span: tuple[int, int]

    @property
    def corrected(self):
        return bool(re.search(_BOUND_REPLACEMENT,self.quote))


def _bound_value(group_prefix=''):
    p = group_prefix
    return (rf'(?:(?P<{p}hint>{YEAR_HINT})\s*)?'
            rf'(?:(?:(?P<{p}absolute>\d{{4}})[-./])?(?P<{p}num_month>\d{{1,2}})[-./]'
            rf'(?P<{p}num_day>\d{{1,2}})(?!\d|[-./]\d)'
            rf'|(?:(?P<{p}year>\d{{4}})\s*년\s*)?(?P<{p}month>\d{{1,2}})\s*월'
            rf'(?:\s*(?P<{p}day>\d{{1,2}})\s*일)?(?!\s*\d{{1,2}}\s*일))')


def _bound_from_match(match,role):
    year = match['absolute'] or match['year']
    day = match['num_day'] or match['day']
    hint = match['hint']
    return NamedBound(role,int(year) if year else None,int(match['num_month'] or match['month']),
                      int(day) if day else None,(1 if re.fullmatch(NEXT_YEAR,hint) else 0) if hint else None,
                      match[0],match.span())


def _corrections(text,scope):
    def label(name,*,after=False):
        prefix = rf'(?:(?P<{name}_scope>{scope})(?:의)?\s*)?' if scope else ''
        range_label = '|부터|까지' if after else ''
        roles = '|'.join(BOUND_ROLES.values()) + range_label
        return rf'{prefix}(?P<{name}>{roles})(?:\s*(?:{BOUND_PRECISION}))?'

    labels = ('old_before','old_after','new_before','new_after')
    pattern = re.compile(rf'(?<![가-힣\d./-])(?:{label("old_before")}{DATE_ATTACH})?'
                         rf'{_bound_value("old_")}\s*(?:초순|중순|하순|초|말(?!고))?'
                         rf'(?:\s*(?:을|를|에)?\s*{label("old_after",after=True)})?'
                         rf'{_BOUND_REPLACEMENT}(?:{label("new_before")}{DATE_ATTACH})?{_bound_value()}'
                         rf'(?:\s*(?:을|를|에)?\s*{label("new_after",after=True)}{_AFTER_TRAILING_ROLE})?')
    for match in pattern.finditer(text):
        roles = {'start' if match[name] in ('시작','부터') else 'end' for name in labels if match[name]}
        if not roles:
            continue
        if len(roles)>1:
            raise BoundCorrectionError('정정한 날짜가 시작일인지 종료일인지 하나로 알려주세요.')
        role = roles.pop()
        if _BOUND_ALTERNATIVE.match(text,match.end()):
            name = '시작일' if role=='start' else '종료일'
            raise BoundCorrectionError(f'{name} 후보가 여러 개예요. 적용할 날짜를 하나만 알려주세요.')
        has_scope = bool(scope and any(match[name+'_scope'] for name in labels))
        yield _bound_from_match(match,role),has_scope,bool(match['new_after'] or match['old_after'])


def withdraw_window_edit(text):
    """Return the withdrawn draft scope and the start of any replacement clause."""
    if match:=_WINDOW_WITHDRAWAL.match(text):
        return match['scope'],match.end(),bool(_ONE_CHANGE.match(text[match.end():]))
    return None


def leading_answer(text, accepts):
    """Find the literal short answer before a separate clause in the same turn."""
    for boundary in _ANSWER_BOUNDARY.finditer(text):
        prefix = text[:boundary.start()].strip()
        if prefix and boundary.end()<len(text) and accepts(prefix):
            return prefix,boundary.end()
    return '',0


def named_bounds(text, *, scope='', contextual=False, allow_unscoped=False):
    """Read literal endpoints, retaining precision and leaving date rules to the calculator."""
    prefix = rf'(?:(?P<scope>{scope})(?:의)?\s*)?' if scope else ''
    value = _bound_value()
    pattern = re.compile(rf'(?<![가-힣\d]){prefix}(?:{_BOUND_ROLE})\s*'
                         rf'(?:{BOUND_PRECISION})?\s*(?:만)?{DATE_ATTACH}'
                         rf'{value}')
    trailing = re.compile(rf'(?<![가-힣\d./-]){value}\s*(?:을|를|이|가|에)?\s*{prefix}(?:{_BOUND_ROLE})'
                          rf'(?:\s*(?:{BOUND_PRECISION}))?{_AFTER_TRAILING_ROLE}')
    matches = list(_corrections(text,scope))
    for grammar,after in ((pattern,False),(trailing,True)):
        matches.extend((_bound_from_match(match,'start' if match['start'] else 'end'),
                        bool(scope and match['scope']),after) for match in grammar.finditer(text))
    last_end = None
    for bound,has_scope,role_after_value in sorted(matches,key=lambda item:item[0].span[0]):
        first,last = bound.span
        if (last_end is not None and first<last_end) or _BOUND_NEGATED.match(text,last):
            continue
        if scope and not (has_scope or allow_unscoped):
            bridge = text[last_end:first] if last_end is not None else ''
            attached = last_end is not None and re.fullmatch(r'\s*(?:(?:이고|이며|이라서|로\s*바꾸고)|[,，;·.])?\s*(?:그리고\s+)?',bridge)
            if not attached and not (contextual and (role_after_value or _BOUND_CONTINUATION.search(text[:first]))):
                continue
        yield bound
        last_end = last


def date_roles(text, pattern=FULL_DATE, *, roles=DATE_ROLE):
    """Yield the date match and the labels that immediately govern it."""
    labels = list(roles.finditer(text))
    for match in pattern.finditer(text):
        before = next((label for label in reversed(labels) if label.end()<=match.start()
                       and re.fullmatch(DATE_ATTACH,text[label.end():match.start()])),None)
        after = roles.match(text,re.match(DATE_ATTACH,text[match.end():]).end()+match.end())
        yield match,before,after


def without_source_dates(text):
    """Mask evidence dates and their labels without shifting the original spans."""
    cleaned = list(text)
    conflicting = False
    for match,before,after in date_roles(text):
        sources = [label for label in (before,after) if label and label.lastgroup=='source']
        if sources:
            conflicting |= any(label and label.lastgroup=='start' for label in (before,after))
            for item in (match,*sources):
                cleaned[item.start():item.end()] = ' ' * (item.end()-item.start())
    return ''.join(cleaned),conflicting


def schedule_text(text, *, scenario):
    """Keep observation dates available in questions that retrieve actual records."""
    text = without_accounting_dates(text)
    if not scenario or OBSERVATION_QUERY.search(text):
        return text,False
    return without_source_dates(text)


def without_accounting_dates(text):
    """Hide accounting timestamps from schedule parsing while preserving quote offsets."""
    if not _ACCOUNTING_ROLE.search(text):
        return text
    cleaned = list(text)
    for match,before,after in date_roles(text,_ACCOUNTING_SPAN,roles=_ACCOUNTING_ROLE):
        if before or after:
            # Hide adjacent labels as well so they cannot attach to another date.
            start,end = (before or match).start(),(after or match).end()
            cleaned[start:end] = ' ' * (end-start)
    return ''.join(cleaned)


def quoted_schedule_date(value, quote, text, calendar_text):
    """Check the quoted occurrence in the whole turn so its role is retained."""
    for occurrence in re.finditer(re.escape(quote),text):
        literal = calendar_text[occurrence.start():occurrence.end()]
        for match in FULL_DATE.finditer(literal):
            try:
                candidate = date(int(match[1]),int(match[2] or match[4]),int(match[3] or match[5]))
            except ValueError:
                continue
            if candidate.isoformat()==value:
                return True
        for start,months,_ in month_ranges(literal):
            if months>0 and value==start+'-01':
                return True
    return False
