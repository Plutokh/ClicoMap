"""Show the archived signal and ledger behind each model's decision on one service date."""
import csv
from io import StringIO

import streamlit as st

from clicomap.planning.forecast_decision import RESPONSE_ACTIONS, RESPONSE_RULES
from clicomap.reporting.forecast_action_rule_replay import short_model

from .forecast_advance_models_view import _millions
from .forecast_advance_view import STATUS
from .forecast_policy_budget_view import _table


PANEL = '날짜별 판단'


def export(key, group, *, case=None, budget=None):
    day, action = key
    stream = StringIO(newline='')
    writer = csv.writer(stream)
    fields = ['후보 번호', '총예산(원)'] if case is not None else []
    writer.writerow([*fields, '시행일', '조치', '예보', '관측 농도(µg/m³)', '실측 고농도일', '조치 발동 기준', '예보값 종류',
                     '예약에 사용한 예보(µg/m³)', '마지막 사용 관측일', '경보 기준 충족', '재확인 예보(µg/m³)',
                     '재확인 마지막 관측일', '예약·시행 판정', '확정일', '확정 전 가용 잔액(원)', '확정일 환급 대기액(원)',
                     '시행 전 가용 잔액(원)', '예약금(원)', '적용 공지일', '실제 취소일', '환급 예정일',
                     '환급 예정액(원)', '기간 내 입금액(원)', '조치 순집행액(원)'])
    for item in group['models']:
        row = item['ledger']
        model = item.get('model_label') or short_model(item['model'])
        prefix = [case, budget] if case is not None else []
        writer.writerow([*prefix, day, RESPONSE_ACTIONS[action], model, group['observed'], int(group['observed_high']),
                         group['trigger'], RESPONSE_RULES[group['field']], item['signal'], row['as_of'], int(item['initial_eligible']),
                         item['recheck'], item['recheck_as_of'], STATUS[row['status']], row['decision_day'],
                         row.get('decision_available_krw'), row.get('decision_pending_refund_krw', 0),
                         row.get('service_available_krw'), row['hold_krw'], row.get('notice_day'), row.get('cancelled_on'),
                         row.get('refund_credit_day'), row['refund_krw'], row.get('refund_credited_krw', 0), row['spent_krw']])
    return stream.getvalue().encode('utf-8-sig')


def _preferred(review, available):
    direct = [key for key in available if any(item.covers(*key) for item in review['notices'])]
    for key in direct:
        outcomes = {item['ledger']['status'] for item in available[key]['models']}
        if len(outcomes) > 1 and 'notice_cancelled' in outcomes:
            return key
    return (direct or list(available))[0]


def render(review, identity):
    evidence = review['date_evidence']
    available = {key: group for key, group in evidence.items() if not review.get('focus') or key[0] == review['focus']}
    focus = (review.get('focus'), review.get('focus_action'))
    default = focus if focus in available else _preferred(review, available)
    keys = tuple(evidence)
    selected = st.selectbox('시행일과 조치', keys, index=keys.index(default),
                            format_func=lambda key: f'{key[0]} · {RESPONSE_ACTIONS[key[1]]}',
                            label_visibility='collapsed', key='notice_model_service_' + identity)
    group = evidence[selected]
    traces = group['models']
    first = traces[0]['ledger']
    st.caption(f'{group["trigger"]} · 실측 {group["observed"]:g}µg/m³ · 마지막 사용 관측 {first["as_of"]}')
    rows = []
    for item in traces:
        row = item['ledger']
        balance = row.get('decision_available_krw')
        rows.append({'예보': short_model(item['model']), RESPONSE_RULES[group['field']]: f'{item["signal"]:.2f}',
                     '판정': STATUS[row['status']], '확정 전 잔액': _millions(balance) if balance is not None else '미검토'})
    _table(rows, label='같은 날짜의 예보별 예약·취소 판단과 잔액')
    st.caption('예보값은 µg/m³, 잔액은 백만 원입니다. 예약금·환급일과 재확인 예보는 CSV에 담았습니다.')
    return selected, group
