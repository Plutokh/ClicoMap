"""Open the selected historic evidence from the answer workspace."""
import pandas as pd
import streamlit as st

from clicomap.reporting.incinerator_reference import CAPITAL_TABLE, validate_result
from clicomap.reporting.yangpyeong_incinerator_cost import TABLE as FINANCE_TABLE, accounts
from .policy_process_cases import load, render_case


def _display_rows(rows):
    field = '운영_지출_원_톤'
    return [{**row, field: f'{row[field]:,}'} if type(row.get(field)) is int else row for row in rows]


def _finance_values(result, settings):
    records = []
    places = settings['places']
    for row in result['tables'][FINANCE_TABLE]:
        tonnes = row['소각량_톤']
        values = {'연도': row['연도'], '소각량 (톤)': f'{tonnes:,}' if tonnes is not None else '자료 미확보'}
        for label, amount_key, ratio_key, _ in accounts(settings['scope']):
            amount, ratio = row[amount_key], row[ratio_key]
            values[label+' (원)'] = f'{amount:,}' if amount is not None else '자료 미확보'
            values[label+' (원/톤)'] = f'{ratio:,.{places}f}' if ratio is not None else '계산 보류'
        records.append(values)
    st.dataframe(records, hide_index=True, width='stretch', height=min(157, 39 + 35*len(records)))
    with st.popover('원표와 계산 범위'):
        for paragraph in result['limitations']:
            st.caption(paragraph)
        for source in result['document']['source_snapshot']['sources']:
            st.markdown(f"- [{source['title']}]({source['url']})")


def _operating_settlement(rows):
    accounts = (
        ('운영 예산현액', '운영_예산현액_원'),
        ('운영 실제 지출', '운영_실제지출_원'),
        ('운영 집행잔액', '운영_집행잔액_원'),
    )
    table = [{'회계연도': row['회계연도'], '항목': label, '금액 (원)': f"{row[key]:,}"}
             for row in rows for label,key in accounts]
    with st.container(key='cw_settlement_values'):
        frame = pd.DataFrame(table)
        if len(rows)==1:
            frame = frame.drop(columns='회계연도')
        st.table(frame.set_index('항목'))
    st.caption('예산현액은 그해 결산서에 표시된 집행 가능 예산입니다. 실제 지출은 결산에서 확인한 지급액이며, 시설 증설 회계는 별도입니다.')


def render(result, *, actions=None):
    validate_result(result)
    st.subheader(result['title'])
    fields = result['adapter_request']['fields']
    daily = fields.get('daily')
    annual = fields.get('annual')
    if result['document']['case_ids'] == ['cheongju_incinerator_days']:
        from .cheongju_incinerator_case import render as render_daily

        if daily and daily.get('compare_months'):
            st.caption('월별 공표 처리량과 농도 평균입니다. 농도 평균에서 제외한 날짜는 원자료와 해석에서 확인하세요.')
        else:
            st.caption(result['summary'])
        if actions:
            actions()
        render_daily(daily, annual=annual, in_result=True)
        return
    focus = fields.get('focus')
    operating = result['tables'].get('양평군 소각시설 운영·증설 결산') if focus=='operating' else None
    if operating and not fields.get('finance'):
        years = ', '.join(str(row['회계연도']) for row in operating)
        st.caption(f'공개 결산 · {years}년')
    else:
        st.caption(result['summary'])
    payment_months = fields.get('payment_months')
    values, history = st.tabs(['요청 월 지급 내역' if payment_months else '요청 연도 자료', '전체 사례와 시계열'])
    with values:
        tables = result['tables']
        if finance := fields.get('finance'):
            _finance_values(result, finance)
        labels = {'contracts': '영월 교체·정비 계약금과 지급액', 'operating': '양평군 소각시설 운영·증설 결산',
                  'observations': '양평 배출구 1번 연간 공표 평균', 'monthly_nox': '양평 질소산화물 연간 공표값',
                  'capital_settlements': CAPITAL_TABLE}
        selected_table = labels.get(focus)
        if focus=='operating' and tables.get(selected_table):
            _operating_settlement(tables[selected_table])
        elif selected_table in tables:
            st.dataframe(_display_rows(tables[selected_table]), hide_index=True, width='stretch', height=157)
        elif result['metrics'] and not finance:
            st.dataframe([dict(항목=row['label'], 값=row['value'], 단위=row['unit'], 근거=row['basis'])
                          for row in result['metrics']], hide_index=True, width='stretch', height=157)
        if not finance:
            with st.popover('다른 공개 표 보기'):
                for label, rows in tables.items():
                    with st.expander(label):
                        st.dataframe(_display_rows(rows), hide_index=True, width='stretch')
    with history:
        catalog = {case['id']: case for case in load()}
        cases = [catalog[case_id] for case_id in result['document']['case_ids']]
        selected = cases[0] if len(cases) == 1 else st.selectbox(
            '시설 선택', cases, format_func=lambda case: case['name'], key='cw_incinerator_site')
        render_case(selected, daily=daily, annual=annual)
    if actions:
        actions()
