"""Read boiler plan quantities in the units and years stated in the report."""

from decimal import Decimal
import re
from unicodedata import normalize


_PROGRAM = re.compile(r'(?:가정용\s*)?(?:친환경|저\s*녹스)\s*보일러\s*(?:설치\s*)?(?:보급|지원)')
_YEAR = re.compile(r'(20\d{2})(?:\s*[~∼–]\s*(20\d{2}))?')
_COUNT = re.compile(r'(?<![\d.,])([\d,]+)\s*대(?![가-힣])')
SUPPORT_PLAN_FIELD = r'(?:지원|보급)\s*(?:계획|예정|목표)'
_PLANNED = re.compile(
    rf'(?:예산상\s*사업량|사업\s*량|(?:총\s*)?(?:{SUPPORT_PLAN_FIELD}|계획|목표)(?:\s*(?:대수|물량))?'
    r'|예정\s*(?:대수|물량))'
    r'\s*[:：은는이가을를]?\s*([\d,]+)\s*(대|가구)(?![가-힣])'
)
_ANNUAL = re.compile(r'·\s*(20\d{2})(?:~(20\d{2}))?년\s+연간\s+(지원 계획|사업비)\s+(\d[\d,]*(?:\.\d+)?)(대|백만원|천원|만원|원)$')
_FINANCE_UNIT = re.compile(r'단위\s*:\s*(백만원|천원|만원|원)')
_AMOUNT = re.compile(r'\d[\d,]*(?:\.\d+)?')
WON_PER_UNIT = {'원': 1, '천원': 1_000, '만원': 10_000, '백만원': 1_000_000}


def annual_rows(text):
    """Keep vertical project labels, annual columns, and each table's unit together."""
    lines = normalize('NFKC', text).splitlines()
    for index, heading in enumerate(lines):
        if re.search(r'<표\s*\d+>.*연차별\s*이행\s*계획', heading):
            yield from _table(lines[index + 1:], finance=False)
        elif re.search(r'<표\s*\d+>.*재정\s*투자\s*계획', heading):
            yield from _table(lines[index + 1:], finance=True)


def _table(lines, *, finance):
    header = next((i for i, line in enumerate(lines[:7]) if len(_YEAR.findall(line)) >= 2), None)
    if header is None:
        return
    spans = list(_YEAR.finditer(lines[header]))
    if any(a.end() > b.start() or int(a[2] or a[1]) + 1 != int(b[1]) for a, b in zip(spans, spans[1:])):
        return
    boundary = spans[0].start()
    unit = next((match[1] for line in lines[:header] if (match := _FINANCE_UNIT.search(line))), None)
    if finance and (unit is None or not any('계' in line and '예산' in line for line in lines[:header])):
        return
    for index in range(header + 1, len(lines)):
        line = lines[index]
        if re.match(r'\s*<표\s*\d+>', line):
            break
        tail = line[boundary:]
        if finance:
            amounts = tail.split()
            if len(amounts) != len(spans) + 1 or not all(_AMOUNT.fullmatch(cell) for cell in amounts):
                continue
            if sum(Decimal(cell.replace(',', '')) for cell in amounts[:-1]) != Decimal(amounts[-1].replace(',', '')):
                continue
            if any(span[2] for span in spans):
                continue
            values = amounts[:-1]
        else:
            values = _COUNT.findall(tail)
            repeated = next((span for span in spans if span[2]), None)
            if repeated:
                if repeated != spans[-1] or len(values) != len(spans) - 1 or '매년' not in tail:
                    continue
                continuation = lines[index + 1][repeated.start():] if index + 1 < len(lines) else ''
                final = _COUNT.findall(continuation)
                if len(final) != 1:
                    continue
                values.extend(final)
            if len(values) != len(spans):
                continue
        if finance:
            label_rows = [line]
            if index + 1 < len(lines) and not lines[index + 1][boundary:].strip():
                label_rows.append(lines[index + 1])
        else:
            label_rows = lines[max(header + 1, index - 1):index + 4]
        scope = ' '.join(row[:boundary].strip() for row in label_rows)
        if not (program := _PROGRAM.search(scope)):
            continue
        label = ' '.join(program[0].split())
        role = '사업비' if finance else '지원 계획'
        yield from _annual_groups(label, spans, values, role, unit if finance else '대')
        return


def _annual_groups(label, spans, values, role, unit):
    grouped = []
    for span, value in zip(spans, values, strict=True):
        start, end = span[1], span[2] or span[1]
        if grouped and value == grouped[-1][2]:
            previous, _, _ = grouped[-1]
            grouped[-1] = (previous, end, value)
        else:
            grouped.append((start, end, value))
    for start, end, value in grouped:
        period = f'{start}~{end}' if start != end else start
        yield f'{label} · {period}년 연간 {role} {value}{unit}'


def annual_value(text):
    """Return the stated annual role and period, without spreading a period total."""
    match = _ANNUAL.search(text)
    if not match or not _PROGRAM.search(text[:match.start()]):
        return None
    start, end, role, value, unit = match.groups()
    value = Decimal(value.replace(',', ''))
    if (role == '지원 계획' and (unit != '대' or value != value.to_integral_value())
            or role == '사업비' and unit not in WON_PER_UNIT
            or end is not None and int(end) < int(start)):
        return None
    value *= WON_PER_UNIT.get(unit, 1)
    return (role, int(start), int(end or start), int(value)) if value == value.to_integral_value() else None


def plan_quantity(text):
    """A reporting or design plan is distinct from an application or installation."""
    if annual_value(text):
        return None
    from .capacity_intake import planned_support_mentions

    values = {int(match[1].replace(',', '')) for match in _PLANNED.finditer(text)}
    values.update(int(digits) for match in planned_support_mentions(text)
                  if (digits := match[1].replace(',', '')).isdecimal())
    return values.pop() if len(values) == 1 else None
