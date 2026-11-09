"""Show confirmation cash and service settlement in a compact comparison."""
import csv
from io import StringIO

import streamlit as st

from clicomap.assistant import forecast_advance_input as intake
from clicomap.assistant.forecast_action_rule_question import SUMMARY
from clicomap.planning.forecast_decision import RESPONSE_ACTIONS
from clicomap.reporting.forecast_advance_commitment import ADVANCE

from .forecast_policy_budget_view import _table, _won


STATUS = {
    'rule': '경보 기준 미충족', 'calendar': '운영일 제외', 'priority': '같은 시행일의 다른 조치 우선',
    'decision_release': '확정일에 지급 전', 'decision_budget': '확정일 잔액 부족',
    'service_release': '시행일에 지급 전', 'service_budget': '시행일 잔액 부족',
    'cancelled': '재확인 후 취소', 'responded': '시행',
}


def export(value):
    stream = StringIO(newline='')
    output = csv.writer(stream)
    if value['target'] is not None and 'focus' not in value:
        output.writerow(['방식', '최소 고농도 대응일', '최대 평상시 대응일', '충족 시작(원)', '충족 끝(원)'])
        for method, record in value['methods'].items():
            for first, last in record['intervals'] or [(None, None)]:
                output.writerow([method, value['target'], value['max_ordinary'], first, last])
    else:
        output.writerow(['방식', '총예산(원)', '시행일', '조치', '실측 고농도일', '마지막 사용 관측일', '확정일',
                         '확정일 사용 가능액(원)', '시행일 사용 가능액(원)', '예약금(원)', '환급액(원)',
                         '해당 조치 순집행액(원)', '결과'])
        for method, record in value['methods'].items():
            for row in record['rows']:
                if value.get('focus') and row['day'] != value['focus']:
                    continue
                output.writerow([method, value['amount'], row['day'], RESPONSE_ACTIONS[row['action']],
                    '예' if row['observed_high'] else '아니요', row['as_of'], row['decision_day'], row.get('decision_available_krw'),
                    row.get('service_available_krw'), row['hold_krw'], row['refund_krw'], row['spent_krw'], STATUS[row['status']]])
    return stream.getvalue().encode('utf-8-sig')


def render(value, identity):
    from .conversation_workspace import _queue

    methods = value['methods']
    rows = methods[ADVANCE]['rows']
    st.caption(f'같은 예산 {_won(value["amount"])} · '
               + ('전날 관측 예보로 시행 전 재확인' if value['recheck'] else '처음 경보로 시행 결정'))
    if day := value.get('focus'):
        st.caption(f'시행일 {day} · 사전 확정 내역')
        proof = []
        for row in rows:
            if row['day'] != day:
                continue
            committed = row['decision_day']
            if 'decision_available_krw' in row:
                committed += f' · 잔액 {_won(row["decision_available_krw"])} · 예약 {_won(row["hold_krw"])}'
            settled = STATUS[row['status']]
            if 'service_available_krw' in row:
                settled += f' · 잔액 {_won(row["service_available_krw"])}'
            if row['refund_krw']:
                settled += f' · 환급 {_won(row["refund_krw"])}'
            proof.append({'조치': RESPONSE_ACTIONS[row['action']], '예정 확정일과 잔액': committed, '시행일 판정과 잔액': settled})
        _table(proof, label='시행일과 사전 확정일의 현금 근거')
    elif value['target'] is not None:
        goal = f'고농도일 {value["target"]}일 이상'
        if value['max_ordinary'] is not None:
            goal += f' · 평상시 {value["max_ordinary"]}일 이하'
        st.caption(goal)
        _table([{'방식': method, '최소 예산': _won(row['intervals'][0][0]) if row['intervals'] else '목표 미충족'}
                for method, row in methods.items()], label='사전 확정과 시행일 결정의 최소 예산')
    else:
        _table([{'방식': method, '고농도 / 평상시': f'{row["high"]} / {row["ordinary"]}일',
                 '순집행액': _won(row['spent_krw'])} for method, row in methods.items()],
               label='사전 확정과 시행일 결정의 대응 비교')
        advanced = methods[ADVANCE]
        st.caption(f'반환된 예약금 {_won(advanced["refunded_krw"])} · 취소 뒤 남은 비용 {_won(advanced["cancellation_cost_krw"])}')
        st.caption('재확인 또는 잔액 부족으로 취소되면 입력한 환급액을 적용합니다. 분석 시작일 전 지급액은 0원으로 두었습니다.')
    first, second = st.columns(2)
    if day:
        first.button('사전 확정 결과', key='advance_results_' + identity, on_click=_queue, args=(intake.SUMMARY,))
    else:
        example = next((row for row in rows if row['refund_krw']), None)
        if example is None:
            example = next((row for row in rows if row['status'].startswith('decision_')), None)
        if example:
            first.button(f'{example["day"][5:]} 근거', key='advance_day_' + identity,
                         on_click=_queue, args=(f'{example["day"]} 근거 보기',))
        if value['target'] is None:
            second.button('최소 예산', key='advance_budget_' + identity, on_click=_queue, args=(intake.MINIMUM,))
    download, back = st.columns(2)
    download.download_button('CSV 저장', export(value), 'forecast-advance-commitment.csv', 'text/csv',
                             key='advance_csv_' + identity, on_click='ignore')
    back.button('관측 시점 비교', key='advance_back_' + identity, on_click=_queue, args=(SUMMARY,))
