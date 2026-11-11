"""Show recorded construction and maintenance payments with their contract scope."""
import plotly.graph_objects as go
import streamlit as st

from clicomap.data_access.yeongwol_filter_payments import LABELS, load, reconcile
from .theme import palette, style_fig


def render():
    case = load()
    records = case['records']
    summary = reconcile(records)
    project, service = st.columns(2)
    project.metric('교체 사업 확인 지급액', f"{summary['totals']['investment'] / 10_000:,.1f}만원",
                   help='2023년 본공사·실시설계·관급자재 3건의 지급총액을 합산했습니다.')
    service.metric('별도 여과포·청소 확인 지급액', f"{summary['totals']['maintenance'] / 10_000:,.1f}만원",
                   help='2021~2024년 확인된 관련 계약 5건의 지급총액입니다.')
    history, details = st.tabs(['계약 연도별 집행', '지급 내역과 출처'])
    with history:
        colors = palette()
        chart = go.Figure()
        for (scope, label), color in zip(LABELS.items(), ('accent', 'text_muted'), strict=True):
            years = [(str(year), amount[scope]/1e6) for year, amount in summary['by_contract_year'].items() if scope in amount]
            chart.add_bar(x=[year for year, _ in years], y=[paid for _, paid in years], name=label,
                          marker_color=colors[color], hovertemplate='%{x}년 · %{y:,.2f}백만원<extra>%{fullData.name}</extra>')
        chart.update_layout(height=172, barmode='group', yaxis_title='지급총액 (백만원)', xaxis_type='category',
                            xaxis_categoryorder='category ascending', legend=dict(orientation='h', y=1.21),
                            margin=dict(l=4, r=8, t=8, b=3))
        st.plotly_chart(style_fig(chart), theme=None, width='stretch', key='cw_yeongwol_paid_chart',
                        config={'displayModeBar': False})
        st.caption('공개된 계약의 지급총액을 계약연도에 모았습니다. 실제 선금·준공금의 월별 현금흐름은 지급 기록을 추가 확인해야 합니다.')
    with details:
        st.dataframe([{'구분': LABELS[row['scope']], '항목': row['label'], '계약일': row['signed'],
                       '장부 준공일': row['completed'], '지급 기재일': row['payment_date_listed'],
                       '선금 (원)': row['advance_krw'], '준공금 (원)': row['final_krw'],
                       '지급총액 (원)': row['paid_krw'], '공개 원문': row['url']} for row in records],
                     hide_index=True, height=170, width='stretch',
                     column_config={'공개 원문': st.column_config.LinkColumn(display_text='원문 열기')})
    st.caption('정비비는 같은 영월군 소각시설 명칭으로 확인된 계약의 합계입니다. 전체 전기·인력·약품비와 개별 배출구의 교체 전후 농도·유량·가동량은 추가 자료가 필요합니다.')
