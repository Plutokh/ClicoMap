"""Choose a dated spending record in the current same-plan comparison."""
import re

from clicomap.reporting.forecast_operation_cash import build
from clicomap.reporting.forecast_operation_comparison import STATUS

from .forecast_missed_day_question import DAY, REPLY, _choose_day


OPEN = '시행 전 예산 사용 내역 보기'
_DAY = rf'(?P<day>{DAY}|그\s*날|이\s*날|해당\s*일)'
_TRAIL = r'[?!.。？！]?'
_CASH = (
    re.compile(rf'{_DAY}\s*(?:이전|전까지|전날까지)?\s*(?:예산|가용액|잔액)\s*(?:사용|집행)\s*내역(?:\s*보기)?{_TRAIL}'),
    re.compile(rf'(?:왜\s*)?{_DAY}(?:에|은|는|의)?\s*(?:왜\s*)?(?:예산|가용액|잔액)(?:이|가|은|는)?\s*'
               rf'(?:부족했|모자랐|없었|소진됐)(?:어(?:요)?|나요){_TRAIL}'),
    re.compile(rf'{_DAY}\s*(?:전에|전까지|이전에)?\s*(?:평상시(?:에|는)?\s*)?(?:예산(?:을|은)?\s*)?'
               rf'(?:얼마|어디에)\s*썼(?:어(?:요)?|나요){_TRAIL}'),
)


def requested(text, previous):
    if text == OPEN:
        return dict(parts=[])
    if match := next((item for regex in _CASH if (item := regex.fullmatch(text))), None):
        value = match['day']
        if re.fullmatch(DAY, value):
            return dict(parts=list(map(int, re.findall(r'\d+', value))))
        return previous or dict(parts=[])
    if previous is not None and (match := REPLY.fullmatch(text)):
        return dict(parts=list(map(int, re.findall(r'\d+', match['day']))))
    return None


def review(days, group, budget, focus):
    dates = [row['day'] for row in days]
    if not focus['parts']:
        blocked = [row['day'] for row in days if row['high'] and any(item['reason'] in ('budget', 'release') for item in row['alternatives'])]
        return dict(prompt='어느 날짜까지의 예산 사용을 볼까요?', choices=blocked or dates)
    day, issue, choices = _choose_day(dates, focus, ())
    if issue:
        return dict(prompt=issue, choices=choices or dates)
    selected = days[dates.index(day)]
    return dict(group=group['title'], day=day, observed=selected['observed'], high=selected['high'], budget=budget,
                cash=build(days, group['alternatives'], budget, day), choices=dates)


def summarize(report):
    if 'prompt' in report:
        return report['prompt']
    facts = []
    for row in report['cash']:
        remaining = f'{row["available"]:,}원' + ('(전체 계정)' if row['earmarked'] else '')
        text = (f'{row["name"]} 기준으로는 이전에 평상시 {row["ordinary_spent"]:,}원, 고농도일 {row["high_spent"]:,}원을 집행했고, '
                f'당일 집행 전 가용액은 {remaining}이었습니다.')
        if row['unreleased']:
            text += f' 아직 지급되지 않은 금액은 {row["unreleased"]:,}원입니다.'
        if row['reason'] != 'responded':
            text += f' 모의 미시행 사유는 {STATUS[row["reason"]]}입니다.'
        facts.append(text)
    return f'{report["day"]} 집행 전 · 관측 {report["observed"]:.1f}µg/m³\n\n' + '\n\n'.join(facts)
