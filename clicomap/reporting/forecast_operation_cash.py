"""Reconcile spending strictly before a selected day in an archived operation."""
import csv
from io import StringIO

from .forecast_action_rule_replay import short_model


def build(days, cases, budget, target):
    output = []
    for position, case in enumerate(cases):
        scheduled = 'cumulative_release_krw' in days[0]['alternatives'][position]
        paid = 0 if scheduled else budget
        high_spent = ordinary_spent = 0
        prior = []
        for row in days:
            ledger = row['alternatives'][position]
            cost = ledger['spent_krw']
            day_payment = ledger.get('released_today_krw', 0)
            paid += day_payment
            before = paid - high_spent - ordinary_spent
            if (not 0 <= cost <= before <= paid <= budget
                    or budget - high_spent - ordinary_spent - cost != ledger['remaining_krw']
                    or scheduled and (ledger['cumulative_release_krw'], ledger['available_krw'], ledger['unreleased_krw'])
                    != (paid, before-cost, budget-paid)):
                raise ValueError('저장된 일별 지급·집행·잔액이 일치하지 않습니다.')
            if row['day'] == target:
                output.append(dict(model=case['model'], name=short_model(case['model']), paid=paid, available=before,
                                   high_spent=high_spent, ordinary_spent=ordinary_spent, day_payment=day_payment,
                                   unreleased=budget-paid, today_spent=cost, prior=prior,
                                   reason=ledger['reason'], earmarked='reserved_remaining_krw' in ledger))
                break
            if cost:
                prior.append(dict(date=row['day'], high=row['high'], amount=cost))
                if row['high']:
                    high_spent += cost
                else:
                    ordinary_spent += cost
    if len(output) != len(cases):
        raise ValueError('해당 날짜의 예보별 지급과 지출 기록을 확인할 수 없습니다.')
    return output


def export(report, context):
    stream = StringIO(newline='')
    writer = csv.writer(stream)
    writer.writerow(['검토 범위', '시행안', '총예산(원)', '선택 날짜', '예보', '구분', '집행일', '고농도 기준일', '금액(원)'])
    for case in report['cash']:
        base = [context, report['group'], report['budget'], report['day'], case['name']]
        for item in case['prior']:
            writer.writerow([*base, '이전 집행', item['date'], int(item['high']), item['amount']])
        for label, value in [('당일까지 지급', 'paid'), ('당일 지급', 'day_payment'), ('미지급', 'unreleased'),
                             ('집행 전 가용액', 'available'), ('당일 집행', 'today_spent')]:
            writer.writerow([*base, label, report['day'], '', case[value]])
    return stream.getvalue().encode('utf-8-sig')
