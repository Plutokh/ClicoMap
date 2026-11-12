"""Show a compact breakdown of the money usable by the selected action."""
import streamlit as st

from clicomap.reporting.forecast_advance_commitment import STATUS
from clicomap.reporting.forecast_notice_cash_evidence import STAGES, account_labels, export

from .forecast_policy_budget_view import _table, _won


def render(value, group, action, budget, identity):
    models = group['models']
    stages = tuple(stage for stage in STAGES if any(stage in item['ledger'].get('cash_evidence', {}) for item in models))
    if stages:
        default = next((item['ledger']['status'].split('_', 1)[0] for item in models
                        if item['ledger']['status'].split('_', 1)[0] in stages), stages[-1])
        stage = (st.segmented_control('잔액 확인 시점', stages, default=default, format_func=STAGES.get,
                                      label_visibility='collapsed', key='notice_cash_stage_' + identity + action)
                 if len(stages) > 1 else default) or default
        rows, dates, accounts = [], set(), set()
        for item in models:
            row = item['ledger']
            check = row.get('cash_evidence', {}).get(stage)
            if check is None:
                rows.append({'예보': item['model_label'], '가용 / 필요': STATUS[row['status']], '다른 예약금': '—',
                             '미지급 / 환급 대기': '—'})
                continue
            dates.add(check['date'])
            accounts.add(account_labels(check['accounts']))
            rows.append({'예보': item['model_label'],
                         '가용 / 필요': f'{_won(check["available_krw"])} / {_won(check["required_krw"])}',
                         '다른 예약금': _won(check['held_other_krw']),
                         '미지급 / 환급 대기': f'{_won(check["unreleased_krw"])} / {_won(check["pending_refund_krw"])}'})
        st.caption(f'{STAGES[stage]} · {" / ".join(sorted(dates))} · 사용 가능 계정 {" / ".join(sorted(accounts))}')
        _table(rows, label='확정 또는 시행 직전 조치별 가용 예산')
    else:
        st.info('이 조치의 판정은 잔액 확인 전에 끝났습니다.')
        _table([{'예보': item['model_label'], '판정': STATUS[item['ledger']['status']]} for item in models],
               label='잔액 확인 전 판정')
    st.download_button('예산 흐름 CSV', export(value, group, action, budget), f'notice-cash-{value["day"]}-{action}.csv',
                       'text/csv', on_click='ignore', key='notice_cash_csv_' + identity + action)
