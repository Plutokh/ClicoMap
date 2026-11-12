"""Observed funding and delivery for the 2025 Incheon Seo-gu monitoring grant."""
import plotly.graph_objects as go
import streamlit as st

from .theme import palette, style_fig


def summarize(case):
    """Compare the page-one public funding figures for the same IoT project."""
    budget = sum(case['public_budget_krw'].values())
    paid = case['public_paid_krw']
    sites = case['sites']
    applied, approved, completed = (sites[stage] for stage in ('신청', '승인', '준공·지급'))
    if not (0 < completed <= approved <= applied and 0 < paid <= budget):
        raise ValueError('신청·승인·지급 사업장 수와 공공사업비의 범위를 확인해 주세요.')
    return {
        'public_budget_krw': budget,
        'public_paid_krw': paid,
        'completed_sites': completed,
        'paid_per_completed_krw': paid / completed,
        'budget_share': paid / budget,
        'completion_share': completed / approved,
    }


def render(case):
    summary = summarize(case)
    completed = summary['completed_sites']
    paid = summary['public_paid_krw']
    first, second, third = st.columns(3)
    first.metric('공공지원금 지급', f'{paid / 10_000:,.1f}만원', help='보고서에 기록된 실제 보조금 지급액입니다.')
    second.metric('준공·지급 사업장', f'{completed}곳', help='준공심사를 마치고 지원금을 지급받은 사업장입니다.')
    third.metric('지급 사업장당 평균 지원금', f"{summary['paid_per_completed_krw'] / 10_000:,.1f}만원",
                 help=f'{paid:,}원 ÷ {completed}곳. 개별 사업장의 설치 견적은 별도로 확인합니다.')

    stages = ['신청', '승인', '준공·지급']
    counts = [case['sites'][stage] for stage in stages]
    chart = go.Figure(go.Bar(x=counts, y=stages, orientation='h', marker_color=palette()['accent'],
                             text=[f'{count}곳' for count in counts], textposition='outside',
                             hovertemplate='%{y} %{x}곳<extra></extra>'))
    chart.update_layout(height=152, margin=dict(l=4, r=4, t=3, b=3),
                        xaxis=dict(range=[0, max(counts) * 1.23], visible=False),
                        yaxis=dict(autorange='reversed'))
    st.plotly_chart(style_fig(chart), theme=None, width='stretch', key='cw_incheon_iot_stages',
                    config={'displayModeBar': False})
    st.caption(f"승인 사업장의 {summary['completion_share']:.1%}가 준공·지급까지 완료했습니다. "
               f"공공사업비 {summary['public_budget_krw'] / 10_000:,.0f}만원 중 {summary['budget_share']:.1%}를 지급했습니다.")
    st.markdown('**설치 후 확인하는 것** · 전류·차압·온도·pH 등 설비 상태를 그린링크로 보내 가동을 확인합니다. '
                f"지원 조건은 기기 {case['minimum_operating_years']}년 이상 운영입니다.")
    st.caption('감축량을 계산하려면 개선 조치 기록과 같은 배출구의 전후 오염물질 농도·유량·가동시간이 필요합니다.')

    with st.popover('집계 범위와 출처'):
        split = ' · '.join(f'{name} {value / 10_000:,.0f}만원' for name, value in case['public_budget_krw'].items())
        st.write(f'공공사업비 재원 구성 · {split}')
        annual = case['annual_ledger']
        st.caption(f"보고서 연간 집행표는 총 {annual['total_krw'] / 1e6:,.0f}백만원이며 "
                   f"민자·기타 {annual['private_other_krw'] / 1e6:,.0f}백만원이 포함됩니다. "
                   '사업장별 자부담과 운영비는 이 표로 확인할 수 없어 평균은 공공 지급액으로 계산했습니다.')
        st.link_button('공식 이행 보고서 1~3쪽', case['source'])
        st.link_button('측정기기와 그린링크 안내', case['monitoring_source'])
