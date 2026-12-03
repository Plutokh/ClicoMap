"""Read cash at the exact approval or settlement checkpoint."""
import csv
from io import StringIO

from clicomap.planning.forecast_decision import RESPONSE_ACTIONS
from clicomap.planning.forecast_funding_schedule import SHARED_ACCOUNT

from .forecast_advance_commitment import STATUS


STAGES = {'decision': '사전 확정 직전', 'service': '시행 직전'}
AMOUNTS = {
    'required_krw': '추가 필요액',
    'available_krw': '가용액',
    'paid_krw': '누적 지급액',
    'unreleased_krw': '미지급액',
    'held_other_krw': '다른 조치·날짜 예약금',
    'held_self_krw': '이 시행 건 예약금',
    'pending_refund_krw': '환급 대기액',
    'spent_krw': '정산된 순집행액',
}


def _blocked(row):
    return row['status'].startswith(('decision_', 'service_'))


def stage_options(models):
    stages = tuple(stage for stage in STAGES if any(stage in item['ledger'].get('cash_evidence', {}) for item in models))
    default = next((item['ledger']['status'].split('_', 1)[0] for item in models
                    if item['ledger']['status'].split('_', 1)[0] in stages), stages[-1] if stages else None)
    return stages, default


def preferred(groups, action=None):
    if action:
        return next(key for key in groups if key[1] == action)
    with_checks = [key for key, group in groups.items() if any(item['ledger'].get('cash_evidence') for item in group['models'])]
    return next((key for key in with_checks if any(_blocked(item['ledger']) for item in groups[key]['models'])),
                with_checks[0] if with_checks else next(iter(groups)))


def summary(groups, action=None):
    (_, action) = key = preferred(groups, action)
    group = groups[key]
    parts = []
    for item in group['models']:
        row = item['ledger']
        checks = row.get('cash_evidence', {})
        stage = row['status'].split('_', 1)[0] if _blocked(row) else next(reversed(checks), None)
        status = STATUS[row['status']]
        model = item['model_label']
        if stage is None:
            parts.append(f'{model} 기준 모의 판정은 ‘{status}’입니다. 잔액 확인 전에 결정됐습니다.')
            continue
        record = checks[stage]
        available = record['available_krw']
        needed = record['required_krw']
        details = [f'{AMOUNTS[field]} {record[field]:,}원'
                   for field in ('unreleased_krw', 'held_other_krw', 'pending_refund_krw') if record[field]]
        breakdown = f' 당시 {" · ".join(details)}.' if details else ''
        parts.append(f'{model} 기준 {record["date"]} {STAGES[stage]}에 {needed:,}원이 필요했고 '
                     f'{available:,}원을 쓸 수 있었습니다. 모의 판정은 ‘{status}’입니다.{breakdown}')
    return f'{RESPONSE_ACTIONS[action]}에 사용 가능한 계정 기준입니다.\n\n' + '\n\n'.join(parts)


def account_labels(accounts):
    return ' · '.join('공통' if key == SHARED_ACCOUNT else RESPONSE_ACTIONS[key] for key in accounts)


def export(value, group, action, budget):
    stream = StringIO(newline='')
    writer = csv.writer(stream)
    writer.writerow(['후보', '총예산(원)', '시행일', '조치', '관측 농도(µg/m³)', '예보', '최종 판정', '확인 단계', '확인일',
                     '사용 가능 계정', *(f'{label}(원)' for label in AMOUNTS.values())])
    for item in group['models']:
        row = item['ledger']
        head = [value['case']['index'], budget, value['day'], RESPONSE_ACTIONS[action], value['observed'],
                item['model_label'], STATUS[row['status']]]
        checks = row.get('cash_evidence') or {}
        if not checks:
            writer.writerow([*head, '잔액 확인 없음', '', '', *([''] * len(AMOUNTS))])
        for stage, record in checks.items():
            writer.writerow([*head, STAGES[stage], record['date'], account_labels(record['accounts']),
                             *(record[field] for field in AMOUNTS)])
    return stream.getvalue().encode('utf-8-sig')
