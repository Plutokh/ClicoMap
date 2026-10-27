"""Explicit company choice, without routing annual accounting amounts into policy budgets."""
import streamlit as st
from clicomap.data_access.operator_finance import revisions,OPERATOR
from clicomap.reporting import operator_finance as report


def selector(region):
    revision=revisions()
    if st.session_state.get('qh_finance_region')!=region:
        # A deleted widget key can be repopulated by the browser's previous value.
        st.session_state['qh_operator_id']=None;st.session_state['qh_finance_region']=region
    if not region or not region.startswith('11'):return None,revision
    with st.expander('버스회사 실제 회계비용도 검토하기 (선택)',expanded=False):
        st.caption('회사 전체의2022~2025 연간 회계금액입니다. 노선·일별 지급·연료 청구·전기버스 전환비로 배분한 금액과 구분합니다.')
        selected=st.selectbox('연간 회계비용 참고자료를 검토할 회사',[OPERATOR['id']],index=None,
                             format_func=lambda _:OPERATOR['name']+' · 회사 전체 연간',key='qh_operator_id')
        st.caption('직접 선택한 경우에만 아래 관측 조회와 보고서에 포함합니다. 회사 순이익은 정책의 투자수익을 뜻하지 않습니다.')
    return selected,revision


def render(doc):
    context=doc.get('operator_finance_context')
    if context is None:return
    st.write(report.summary(context))
    with st.expander('선택 회사의 연간 회계비용·취득·보조금 참고 근거',expanded=False):
        st.markdown(report.chart_svg(context),unsafe_allow_html=True)
        st.dataframe(report.operating_rows(context),hide_index=True,width='stretch')
        st.caption('영업비용=매출원가+판매관리비. 하위 운송원가는 중복 가산하지 않았습니다. 원자료의 원 단위 금액은 아래 셀 근거에서 확인할 수 있습니다.')
        with st.expander('차량 장부취득·보조금·현금흐름 원문 부호'):
            st.dataframe(report.asset_rows(context),hide_index=True,width='stretch')
            st.caption('자산 주석은 천원→원으로 환산했습니다. 정부보조금은 차감계정의 장부 증감입니다. 현금흐름표 차량 취득의 연도별 부호 차이를 보존하며 정책 지급액은 미확보입니다.')
        st.dataframe(report.period_rows(context),hide_index=True,width='stretch')
        st.caption('확보 묶음의 최저 공시일은 최초 공개일이 아닙니다. 회계기간·공시 시점·질문 기간을 구분하고 연간액을 일할 배분하지 않습니다.')
        with st.expander('146번의 공동 운영·시점·거리 단위 교차 검토'):
            cross=context['route_crosscheck'];st.write(cross['inference'])
            st.dataframe(cross['authorization_rows'],hide_index=True,width='stretch')
            st.caption('2026년 인가표의 회사별 대수를2025년 운행·비용 비중으로 사용하지 않습니다. 원본 거리단위 확정과 같은 날짜의 연료·연식별 차량 투입 이력은 미확보입니다.')
        for link in report.links(context):st.link_button(link['label'],link['url'])
        for note in context['limitations']:st.caption(note)
        with st.expander('원문 셀·원/천원·당기/전기 근거'):
            st.dataframe(report.fact_rows(context),hide_index=True,width='stretch')
