"""Show where released cash went before one simulated operating day."""
import streamlit as st

from clicomap.assistant.forecast_operation_question import DATES
from clicomap.reporting.forecast_operation_cash import export

from .forecast_policy_budget_view import _table, _won


def _picker(report, identity, queue):
    dates = report['choices']
    if not dates:
        return
    current = report.get('day')
    picked = st.selectbox('예산을 확인할 날짜', dates, index=dates.index(current) if current in dates else 0,
                          label_visibility='collapsed', key='operation_cash_date_'+identity)
    st.button('이 날짜 확인', on_click=queue, args=(f'{picked} 이전 예산 사용 내역',), key='operation_cash_pick_'+identity)


def render(report, identity, queue, context):
    if 'prompt' in report:
        st.info(report['prompt'])
        _picker(report, identity, queue)
        return
    st.caption(f'{report["day"]} 집행 전 · 관측 {report["observed"]:.1f}µg/m³ · 총예산 {_won(report["budget"])}')
    options, date = st.columns([4, 2], vertical_alignment='center')
    panel = options.segmented_control('예산 내역 보기', ('잔액 구성', '이전 집행일'), default='잔액 구성',
                                      label_visibility='collapsed', key='operation_cash_panel_'+identity)
    with date.popover('날짜 선택'):
        _picker(report, identity, queue)
    if panel == '이전 집행일':
        rows = report['cash']
        pick = st.selectbox('집행일을 볼 예보', range(len(rows)), format_func=lambda i: rows[i]['name'],
                            label_visibility='collapsed', key='operation_cash_model_'+identity)
        spent = rows[pick]['prior']
        if spent:
            _table([{'이전 집행일': item['date'], '관측 기준': '고농도일' if item['high'] else '평상시',
                     '집행액': _won(item['amount'])} for item in reversed(spent)], label='선택 날짜 이전의 모의 집행일')
        else:
            st.info('이 예보에서 해당 날짜 이전의 모의 집행이 없었습니다.')
    else:
        _table([{'예보': row['name'], '이전 평상시': _won(row['ordinary_spent']), '이전 고농도일': _won(row['high_spent']),
                 '미지급': _won(row['unreleased']), '당일 가용액': _won(row['available'])}
                for row in report['cash']], label='선택 날짜의 모의 집행 전 예산')
        st.caption('당일 가용액은 그날까지 지급된 금액에서 이전 집행을 뺀 값입니다.'
                   + (' 전체 계정 합계이며, 조치별로 쓸 수 있는 금액은 전용 재원에 따라 달라집니다.'
                      if any(row['earmarked'] for row in report['cash']) else ''))
    csv, back = st.columns([3, 2])
    csv.download_button('이전 집행 CSV', export(report, context), 'forecast-before-day-spending.csv', 'text/csv',
                        on_click='ignore', key='operation_cash_csv_'+identity)
    back.button('날짜 비교로', on_click=queue, args=(DATES,), key='operation_cash_dates_'+identity)
