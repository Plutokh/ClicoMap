"""Concise clock PM answer and display-only source controls."""
import streamlit as st
from clicomap.reporting import pm_clock as report


def render(doc):
    if doc['source_snapshot'].get('pm_catalog_status'):st.info(doc['source_snapshot']['pm_catalog_status'])
    if doc['source_snapshot'].get('pm_history_status'):st.info(doc['source_snapshot']['pm_history_status'])
    context=doc.get('pm_clock_context')
    if context is None:
        note=doc['source_snapshot'].get('pm_clock_status')
        if note:st.info(note)
        return
    # Streamlit interprets paired tildes as strike-through, including date ranges.
    st.write(report.summary(context).replace('~','–'))
    with st.expander('PM 시간대의 완결성·시계열·원문',expanded=False):
        if context.get('version')==2:
            st.caption('원문 주소 대조와 실제 측정 위치·기기 이력의 검증은 구분합니다.')
            if report.identity_rows(context):st.dataframe(report.identity_rows(context),hide_index=True,width='stretch')
            else:st.info('고정 비교에 포함할 측정소가 없습니다. 지역 원문 관측 유무와 제외 이유를 아래에서 확인할 수 있습니다.')
            if report.exclusion_rows(context):
                st.caption('고정 비교에서 제외한 측정소와 이유')
                st.dataframe(report.exclusion_rows(context),hide_index=True,width='stretch')
        if report.month_rows(context):
            st.caption('조회·과거 비교에 필요한 월별 원문과 지역 관측. 원문 시간 행에는 공란이 포함되며 고정 시간대 완비일과 다릅니다.')
            st.dataframe(report.month_rows(context),hide_index=True,width='stretch')
        st.caption('평균 농도는µg/m³, 교통은통과 대수입니다. 같은 시각 자료의 동시 확보는 동일 측정 위치·대조군·정책 효과 검증을 뜻하지 않습니다.')
        st.dataframe(report.window_rows(context),hide_index=True,width='stretch')
        st.dataframe(report.case_rows(context),hide_index=True,width='stretch')
        windows={w['window']:w for w in context['windows']}
        if st.session_state.get('qh_pm_clock_graph_hash')!=doc['content_hash'] or st.session_state.get('qh_pm_clock_window') not in windows:
            st.session_state['qh_pm_clock_window']='requested';st.session_state['qh_pm_clock_graph_hash']=doc['content_hash']
        selected=st.selectbox('PM 시간대로 시계열을 대조할 기간',list(windows),key='qh_pm_clock_window',
            format_func=lambda k:report.window_label(k)+' · '+windows[k]['start']+'부터 '+windows[k]['end']+'까지')
        st.markdown(report.chart_svg(context,selected),unsafe_allow_html=True)
        st.caption('기간 선택은 시계열의 보기만 바꾸며 모든 비교 창을 보고서에 보존합니다. 과거 날짜에도 같은 조치가 시행되었다는 뜻이 아니며 결측은 연결하지 않습니다.')
        st.dataframe(report.daily_rows(context),hide_index=True,width='stretch')
        st.caption('PM 원문은 종료시각입니다. '+report.label(context)+'의 원문 표기는 '+
            '·'.join(f'{h:02}시' for h in context['selected_published_end_hours'])+'입니다. 시간대 전체 완비 조건은 기존18시간 일평균 규칙과 구분합니다.')
        with st.expander('PM 원문 시간값·자료 행 확인',expanded=False):
            dates=sorted({r['date'] for r in context['source_rows']})
            if dates:
                default=context['reference_announcement']['date'] if context['reference_announcement']['date'] in dates else dates[0]
                if st.session_state.get('qh_pm_clock_view_hash')!=doc['content_hash'] or st.session_state.get('qh_pm_clock_cell_date') not in dates:
                    st.session_state['qh_pm_clock_cell_date']=default;st.session_state['qh_pm_clock_view_hash']=doc['content_hash']
                stamp=st.selectbox('PM 원문 시간값을 확인할 날짜',dates,key='qh_pm_clock_cell_date')
                st.dataframe(report.source_cell_rows(context,stamp),hide_index=True,width='stretch')
                st.caption('행 위치는 실제 Excel1부터 셉니다. 읽은 원문 값은 셀 해석값이며 XML의 숫자 표기 문자열 자체는 아닙니다.0과 공란·행 미확보를 구분합니다.')
            else:st.info('선택한 기간·지역의 PM 시간 원문은 미확보입니다. 기존 일평균의 결측과 구분합니다.')
        st.caption(context['timezone_basis']);st.caption(context['source_version']['acquisition_note']);st.caption(context['source_version']['publication_note'])
        for note in context['limitations']:st.caption(note.replace('~','–'))
