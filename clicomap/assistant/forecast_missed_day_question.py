"""Ground a missed-day follow-up in the active comparison and saved ledger."""
from datetime import date
import re

from clicomap.planning.forecast_decision import RESPONSE_ACTIONS, label as event_label
from clicomap.planning.forecast_replay_changes import scenario_key
from .forecast_response_weight_question import label, peak_pair, plan_label


BACK = '최고 농도 비교로 돌아가기'
DAY = r'(?:20\d{2}\s*년\s*)?\d{1,2}\s*월\s*\d{1,2}\s*일|20\d{2}-\d{1,2}-\d{1,2}'
POINT = rf'(?P<day>{DAY}|그\s*날|해당\s*일|이\s*날)'
WHY = r'(?:놓쳤(?:어(?:요)?|나요|습니까)|대응(?:을)?\s*(?:못\s*했|안\s*했|하지\s*않았)(?:어(?:요)?|나요|습니까))'
END = r'[?!.。？！]?'
QUERIES = (
    re.compile(rf'(?:그럼\s*)?왜\s*{POINT}(?:에|을|를|은|는)?\s*{WHY}{END}'),
    re.compile(rf'{POINT}(?:에|은|는|을|를)?\s*(?:왜\s*{WHY}|(?:의\s*)?(?:(?:미대응|놓친)\s*이유|판단\s*근거)(?:가\s*뭐야|(?:를|을)?\s*(?:알려|보여)\s*줘(?:요)?|\s*보기)?){END}'),
)
REPLY = re.compile(rf'(?P<day>{DAY})(?:이요|이어요|입니다|이에요|이야|요)?{END}')
REASONS = {
    'rule': '발동 기준 미충족', 'calendar': '운영일 제외', 'release': '지급 전 가용액 부족',
    'budget': '가용 예산 부족', 'daily_limit': '발령일별 예산 한도 초과', 'priority': '같은 날 다른 조치 우선', 'responded': '시행',
}


def requested(text, previous):
    if not previous or not previous.get('missed_peak') or previous.get('notice_weight'):
        return None
    if text == BACK and 'missed_day' in previous:
        return {key: value for key, value in previous.items() if key != 'missed_day'}
    focus = day_focus(text, previous.get('missed_day'))
    return dict(previous, missed_day=focus) if focus is not None else None


def day_focus(text, previous=None):
    match = next((found for query in QUERIES if (found := query.fullmatch(text))), None)
    if not match and previous is not None:
        match = REPLY.fullmatch(text)
    if not match:
        return None
    token = match['day']
    if re.fullmatch(DAY, token):
        parts = tuple(map(int, re.findall(r'\d+', token)))
        return {'parts': list(parts)}
    return {'parts': [], 'repeat': (previous or {}).get('resolved')}


def _choose_day(dates, focus, peaks, *, many='두 안에서 놓친 최고 농도 날짜가 다릅니다.'):
    if not focus['parts']:
        if focus.get('repeat') in dates:
            return focus['repeat'], None, ()
        if len(peaks) == 1:
            return peaks[0], None, ()
        if not peaks:
            return None, '이 비교에서 미대응 최고 농도를 확인할 날짜를 알려주세요.', ()
        return None, f'{many} 어느 날의 대응을 확인할까요?', peaks
    parts = tuple(focus['parts'])
    try:
        target = date(*(parts if len(parts) == 3 else (2000, *parts))).isoformat()
    except ValueError:
        return None, '달력에 있는 날짜를 다시 알려주세요.', ()
    options = tuple(day for day in dates if day == target or len(parts) == 2 and day[5:] == target[5:])
    if len(options) == 1:
        return options[0], None, ()
    if not options:
        return None, '저장된 비교에 그 날짜의 관측·예보가 없습니다. 비교 기간에 있는 날짜를 알려주세요.', ()
    return None, '여러 해에 같은 월일이 있습니다. 어느 연도의 기록을 볼까요?', options


def review(doc, group, focus):
    replay = doc['policy_replay']
    pair = peak_pair(group['rows'])
    keys = [(row['model'], row['rule'], group['plan_id']) for row in pair]
    ledgers = {key: {} for key in keys}
    for row in replay['daily']:
        if (key := scenario_key(row)) in ledgers:
            ledgers[key][row['date']] = row
    dates = sorted(ledgers[keys[0]])
    peaks = tuple(sorted({row['peak']['date'] for row in pair if row['peak']}))
    day, prompt, choices = _choose_day(dates, focus, peaks)
    if prompt:
        return dict(prompt=prompt, choices=choices)
    request = replay['request']
    actions = {row['action']: row for row in request.get('actions', ())}
    first = ledgers[keys[0]][day]
    records = []
    for row, key in zip(pair, keys, strict=True):
        record = ledgers[key][day]
        before = record['remaining_krw'] + record['spent_krw']
        cash = record['available_krw'] + record['spent_krw'] if 'available_krw' in record else before
        outcomes = []
        for action, status in record.get('actions', {}).items():
            overrides = actions[action]['trigger'] or {}
            outcomes.append(dict(action=RESPONSE_ACTIONS[action], status=REASONS[status],
                                 threshold=event_label(dict(doc['decision'], **overrides))))
        records.append(dict(label=label(row), forecast=record['forecast'], responded=record['responded'],
                            reason=REASONS[record['reason']], actions=outcomes, available=cash))
    return dict(day=day, observed=first['observed'], high=first['observed_event'],
                clock=first['latest_observation_date'], budget=request['budget_krw'], plan=plan_label(group),
                earmarked='funding' in request, records=records)


def summarize(value):
    if 'prompt' in value:
        return value['prompt']
    observed = f'{value["day"]} 관측은 {value["observed"]:.1f}µg/m³'
    status = '고농도 기준에 해당합니다' if value['high'] else '고농도 기준 밖입니다'
    answers = ' / '.join(f'{row["label"]} ({row["reason"]})' for row in value['records'])
    return (f'{observed}로 {status}. {value["plan"]}의 판단은 {answers}입니다. '
            '결과에서 예보값과 집행 전 잔액을 확인할 수 있습니다.')
