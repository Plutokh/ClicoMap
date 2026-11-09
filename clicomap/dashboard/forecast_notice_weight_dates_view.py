"""Show which actions and cash dates differ between two eligible candidates."""
import csv
from io import StringIO

import streamlit as st

from clicomap.planning.forecast_decision import RESPONSE_ACTIONS
from clicomap.reporting.forecast_action_rule_replay import short_model
from clicomap.reporting.forecast_notice_weight_dates import CASH, compare, default_pair

from .forecast_policy_budget_view import _table, _won


_STATUS = {
    'responded': '시행',
    'notice_cancelled': '공지로 예약 취소',
    'cancelled': '재확인 후 취소',
    'service_refund': '시행일 환급 대기',
    'service_release': '시행일 지급 대기',
    'service_release_refund': '시행일 지급·환급 대기',
    'service_budget': '시행일 잔액 부족',
}
_CASH_LABELS = ('예약금(원)', '순집행액(원)', '환급액(원)', '기간 내 입금액(원)', '취소일', '환급 예정일')


def _model(key):
    return short_model(key) if key else '기준 예보 조합'


def _label(days):
    return ' / '.join(days)


def _summary(result):
    return f'기준일 +{result["gained_high"]}/−{result["lost_high"]}일 · 기준 밖 +{result["gained_ordinary"]}/−{result["lost_ordinary"]}일'


def _cell(record, other):
    if record is None:
        return '시행·집행 없음'
    words = [_STATUS.get(record['status'], record['status']), _won(record['spent_krw'])]
    refund = '환급 예정' if (record.get('refund_credited_krw') or 0) < (record.get('refund_krw') or 0) else '환급'
    for key, label in (('cancelled_on', '취소'), ('refund_credit_day', refund)):
        if record.get(key) and record[key] != (other or {}).get(key):
            words.append(f'{label} {record[key][5:]}')
    return ' · '.join(words)


def export(results, first, second, context, budget):
    buffer = StringIO(newline='')
    output = csv.writer(buffer)
    basics = ['검토 조건', '총예산(원)', '첫 조합', '둘째 조합', '예보', '행 구분']
    totals = ['기준일 추가', '기준일 제외', '기준 밖 추가', '기준 밖 제외', '첫 조합 집행액', '둘째 조합 집행액']
    days = ['시행 예정일', '조치', '관측 농도', '기준일', '시행 여부 변경', '첫 조합 상태', '둘째 조합 상태']
    cash = [f'{side} {key}' for side in ('첫 조합', '둘째 조합') for key in _CASH_LABELS]
    output.writerow([*basics, *totals, *days, *cash])
    for item in results:
        base = [context, budget, _label(first), _label(second), _model(item['model'])]
        output.writerow([*base, '기간 합계', *(item[key] for key in ('gained_high', 'lost_high', 'gained_ordinary',
                                                                   'lost_ordinary', 'before', 'after')),
                         *([''] * (len(days) + len(cash)))])
        for row in item['rows']:
            before, after = row['before'] or {}, row['after'] or {}
            output.writerow([*base, '날짜별 차이', *([''] * len(totals)), row['day'], RESPONSE_ACTIONS[row['action']],
                             row['observed'], row['high'], row['action_changed'],
                             _STATUS.get(before.get('status'), before.get('status')), _STATUS.get(after.get('status'), after.get('status')),
                             *(record.get(key) for record in (before, after) for key in CASH)])
    return buffer.getvalue().encode('utf-8-sig')


def render(report, identity, context):
    initial = default_pair(report)
    if len(initial) < 2:
        st.info('이 금액에서 기존 목표를 충족한 조합이 두 개 이상일 때 날짜를 비교할 수 있습니다.')
        return
    choices = [row['dates'] for row in report['eligible']]
    with st.popover('비교할 공지일·예보'):
        first = st.selectbox('첫 공지일 조합', choices, index=choices.index(initial[0]['dates']),
                             format_func=_label, key='notice_weight_dates_first_' + identity)
        alternatives = [row for row in choices if row != first]
        target = initial[1]['dates']
        second = st.selectbox('둘째 공지일 조합', alternatives, index=alternatives.index(target) if target in alternatives else 0,
                              format_func=_label, key='notice_weight_dates_second_' + identity)
        try:
            results = compare(report, first, second)
        except ValueError as exc:
            st.info(str(exc))
            return
        default = max(range(len(results)), key=lambda i: (sum(row['action_changed'] for row in results[i]['rows']),
                                                           len(results[i]['rows'])))
        index = st.selectbox('예보', range(len(results)), index=default, format_func=lambda i: _model(results[i]['model']),
                             key='notice_weight_dates_model_' + identity) if len(results) > 1 else 0
    result = results[index]
    st.caption(f'{_label(first)} → {_label(second)} · {_model(result["model"])}')
    st.caption(f'{_summary(result)} · 모의 집행 {_won(result["before"])} → {_won(result["after"])}')
    rows = sorted(result['rows'], key=lambda row: (not row['action_changed'], not row['high'], row['day'], row['action']))
    if rows:
        _table([{'예정일 · 조치': f'{row["day"][5:]} · {RESPONSE_ACTIONS[row["action"]]} · {row["observed"]:.1f}',
                 '첫 조합': _cell(row['before'], row['after']), '둘째 조합': _cell(row['after'], row['before'])}
                for row in rows[:2]], label='공지일 조합의 달라진 날짜·조치와 비용')
    else:
        st.info('이 예보에서는 시행·예약·집행·환급 기록이 같습니다.')
    st.download_button('날짜 비교 CSV 저장', export(results, first, second, context, report['budget']),
                       'notice-response-date-comparison.csv', 'text/csv', on_click='ignore',
                       key='notice_weight_dates_csv_' + identity)
