"""Expose the exact as-of record for a day in a changed timing scenario."""
import csv
from io import StringIO

from clicomap.planning.forecast_decision import RESPONSE_ACTIONS

from .forecast_advance_commitment import STATUS
from .forecast_notice_cash_evidence import AMOUNTS, STAGES, account_labels


def collect(proofs, day):
    first = next(iter(proofs.values()))
    return {action: {side: values[day, action] for side, values in proofs.items()}
            for when, action in first if when == day}


def labels(report):
    if report.get('joint'):
        from .forecast_notice_joint_clock import labels as joint_labels

        return joint_labels(report)
    return {'before': '기존', 'after': '시점 변경안'}


def checkpoint(item):
    row = item['ledger']
    checks = row.get('cash_evidence', {})
    stage = row['status'].partition('_')[0]
    if stage not in STAGES:
        stage = next(reversed(checks), None)
    return stage, checks.get(stage)


def selected(report):
    focus = report['day_focus']
    models = [row for row in report['models'] if not focus['model'] or focus['model'] == row['model']]
    variant = focus['side']
    first = models[0]['day_records']
    action = focus['action']
    if action is None:
        for key in first:
            if any(model['day_records'][key][variant]['ledger']['status'].startswith(('decision_', 'service_')) for model in models):
                action = key
                break
    if action is None:
        baseline = next(iter(labels(report)))
        action = next((key for key in first if any(
            model['day_records'][key][variant]['ledger']['status'] != model['day_records'][key][baseline]['ledger']['status']
            for model in models)), report.get('action') or next(iter(first)))
    return models, action or next(iter(first)), variant


def summarize(report):
    choices, action, side = selected(report)
    names = labels(report)
    title = (f'{report["evidence_day"]} · {names[side]} · {RESPONSE_ACTIONS[action]} · 총예산 {report["budget"]:,}원')
    lines = []
    for model in choices:
        record = model['day_records'][action][side]
        status = STATUS[record['ledger']['status']]
        stage, cash = checkpoint(record)
        text = f'{model["name"]} 모의 판정은 ‘{status}’입니다.'
        if cash is not None:
            text += (f' {STAGES[stage]}에 {cash["required_krw"]:,}원이 필요했고 '
                     f'{cash["available_krw"]:,}원을 쓸 수 있었습니다.')
            if stage == 'service' and cash['held_self_krw']:
                text += f' 이 시행 건의 예약금 {cash["held_self_krw"]:,}원은 이미 묶여 있었습니다.'
            if record['ledger']['status'].startswith(('decision_', 'service_')):
                details = [f'{AMOUNTS[key]} {cash[key]:,}원' for key in ('unreleased_krw','held_other_krw','pending_refund_krw') if cash[key]]
                if details:
                    text += f' 당시 {" · ".join(details)}.'
        elif record['ledger']['status'] == 'rule':
            text += f' 예보에 적용한 값은 {record["signal"]:.1f}µg/m³였고 조치 기준은 {record["trigger"]}였습니다.'
        lines.append(text)
    return title + '\n\n' + '\n\n'.join(lines)


def export(report):
    text = StringIO(newline='')
    writer = csv.writer(text)
    names = labels(report)
    writer.writerow(['시행일', '공지 후보', '총예산(원)', '예보', '변경안', '조치', '관측(µg/m³)', '확정일', '마지막 사용 관측',
                     '예보(µg/m³)', '판정', '확인 단계', '확인일', '사용 가능 계정',
                     *(f'{name}(원)' for name in AMOUNTS.values())])
    for model in report['models']:
        for action, variants in model['day_records'].items():
            for side, item in variants.items():
                row = item['ledger']
                leading = [report['evidence_day'], report['case'], report['budget'], model['name'], names[side],
                           RESPONSE_ACTIONS[action], item['observed'], row['decision_day'], row['as_of'],
                           item['signal'], STATUS[row['status']]]
                checks = row.get('cash_evidence') or {}
                if not checks:
                    writer.writerow([*leading, '잔액 확인 없음', '', '', *([''] * len(AMOUNTS))])
                for stage, value in checks.items():
                    writer.writerow([*leading, STAGES[stage], value['date'], account_labels(value['accounts']),
                                     *(value[key] for key in AMOUNTS)])
    return text.getvalue().encode('utf-8-sig')
