"""A concise clock reference and folded source support; presentation only."""
import streamlit as st
from clicomap.reporting import traffic_clock as report


def render(doc):
    context=doc.get('traffic_clock_context')
    if context is None:
        note=doc['source_snapshot'].get('traffic_clock_status')
        if note:st.info(note)
        return
    st.write(report.summary(context))
    with st.expander('공고 시간대의 완결성·과거 비교·원문 셀',expanded=False):
        st.caption('공고 시간 범위를 다른 비교 날짜에도 적용한 관측입니다. 해당 날짜의 조치 시행이나 그 밖 시간의 비처리 상태를 가정하지 않습니다.')
        st.dataframe(report.window_rows(context),hide_index=True,width='stretch')
        st.dataframe(report.case_rows(context),hide_index=True,width='stretch')
        case=context['case_comparison']
        st.caption('같은 공고 시각 범위의 직후−직전3일 평균 차이: '+report.value(case['clock_after_minus_before'])+
            '대 · 공고일−전주 같은 요일: '+report.value(case['clock_event_minus_prior_week'])+'대. 요일·휴일 보정과 정책 인과효과는 미검증입니다.')
        st.markdown(report.chart_svg(context),unsafe_allow_html=True)
        st.dataframe(report.daily_rows(context),hide_index=True,width='stretch')
        st.caption(context['timezone_basis'])
        with st.expander('시간 열의 원문 셀 확인',expanded=False):
            dates=sorted({r['date'] for r in context['source_rows']})
            if dates:
                default=context['reference_announcement']['date'] if context['reference_announcement']['date'] in dates else dates[0]
                if st.session_state.get('qh_clock_view_hash')!=doc['content_hash'] or st.session_state.get('qh_clock_cell_date') not in dates:
                    st.session_state['qh_clock_cell_date']=default;st.session_state['qh_clock_view_hash']=doc['content_hash']
                stamp=st.selectbox('원문 시간 셀을 확인할 날짜',dates,key='qh_clock_cell_date')
                st.dataframe(report.source_rows(context,stamp),hide_index=True,width='stretch')
                st.caption('원문 행·열은 Excel1부터 셉니다.0시는 열7,23시는 열30입니다. 공란과 숫자0을 구분하며 전체 배열은 보고서JSON에 보존합니다.')
            else:st.info('이 고정 지점·기간의 원문 시간 셀이 없습니다. 미확보는0이 아닙니다.')
        for note in context['limitations']:st.caption(note)
