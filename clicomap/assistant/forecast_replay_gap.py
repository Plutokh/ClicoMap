"""Offer only complete date ranges that preserve dated policy inputs."""
from datetime import date, timedelta

from clicomap.planning.forecast_advance_commitment import Terms
from clicomap.reporting.forecast_replay_coverage import label

from . import forecast_advance_notice_input as notice_input, forecast_advance_payout_input as payout_input
from . import forecast_advance_revision_input as revision_input


def _anchors(request, draft, start, end):
    groups = {
        '지급일': {row['date'] for row in request.get('releases', ())},
        '운영기간 경계': {day for rule in request.get('availability', {}).values()
                      for window in rule.get('windows', ()) for day in window},
        '운영 중단 경계': {day for rule in request.get('availability', {}).values()
                         for window in rule.get('closed_windows', ()) for day in window},
    }
    advance = (draft or {}).get('advance', {})
    if query := advance.get('notice_query'):
        try:
            notices = notice_input.resolve(query, start, end)
        except ValueError:
            return None
        groups['중단 공지·시행일'] = {day for row in notices for day in (row.announced, row.start, row.end)}
    if changes := advance.get('changes'):
        terms = {key: Terms(value['lead_days'], 0, 0) for key, value in advance['terms'].items()}
        try:
            dated = revision_input.normalized(changes, terms, start, end)
        except ValueError:
            return None
        # For a decision-date revision, the available span begins at the corresponding service date.
        groups['예약 조건 변경'] = {((date.fromisoformat(row.effective) + timedelta(days=terms[row.action].lead_days)).isoformat()
                                if row.basis == 'decision' else row.effective) for row in dated}
    if queries := advance.get('payout_query'):
        moves, issue = payout_input.resolve([queries] if isinstance(queries, dict) else queries,
                                            request.get('releases'), start, end)
        if issue:
            return None
        groups['비교안의 변경 지급일'] = {row['target'] for row in moves}
    return groups


def _summarize_dates(dates):
    ordered = sorted(dates)
    return ', '.join(ordered[:4]) + (f' 외 {len(ordered)-4}일' if len(ordered) > 4 else '')


def explain(gap, request, draft, window):
    """A suggested period requires an explicit answer and keeps the existing calendar terms."""
    if not gap.covered:
        return f'{gap} 요청 기간 안에는 계산할 연속 구간이 없습니다. 다른 기간을 알려주세요.', ()
    ranked = sorted(gap.covered, key=lambda span: (-(date.fromisoformat(span[1]) - date.fromisoformat(span[0])).days, span[0]))
    shown = ', '.join(map(label, ranked[:3]))
    other = f' 외 {len(ranked)-3}개 구간' if len(ranked) > 3 else ''
    prompt = f'{gap} 자료가 이어지는 구간은 {shown}{other}입니다.'
    anchors = _anchors(request, draft, *window)
    if anchors is None:
        return prompt + ' 공지, 예약 또는 지급일 조건을 확인할 수 있도록 새 기간과 변경할 날짜를 알려주세요.', ()
    dates = set().union(*anchors.values())
    safe = [(first, last) for first, last in ranked if all(first <= day <= last for day in dates)
            and ('schedule_comparison' not in request or any(row['date'] > first for row in request.get('releases', ())))]
    if not safe:
        details = ' · '.join(f'{key} {_summarize_dates(days)}' for key, days in anchors.items() if days)
        return (f'{prompt} 현재 일정({details})을 한 구간 안에 유지할 수 없습니다. '
                '새 비교 기간과 함께 그 기간에 적용할 지급·운영 조건을 알려주세요.'), ()
    note = ' 구간을 선택하면 해당 기간의 대응과 집행액을 새로 계산합니다.'
    if dates:
        note += ' 기존 날짜 조건을 유지합니다.'
    if not request.get('releases'):
        note += ' 전액 지급 기준은 새 시작일에 적용합니다.'
    return prompt + note, tuple(map(label, safe[:2]))
