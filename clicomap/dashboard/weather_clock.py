"""Read-only display controls for same-clock weather context."""
import streamlit as st
from clicomap.reporting import weather_clock as report


def render(doc):
    context=doc.get('weather_clock_context')
    if context is None:
        note=doc['source_snapshot'].get('weather_clock_status')
        if note:st.info(note)
        return
    st.write(report.summary(context))
    with st.expander('기상 시간대의 완결성·시계열·출처',expanded=False):
        st.caption('실제 정책 판단을 위한 배경 비교입니다. 재분석은 현장 관측과 구분하며 기상보정·인과효과·비용·건강 산출에 자동 대입하지 않습니다.')
        st.dataframe(report.period_rows(context),hide_index=True,width='stretch')
        st.dataframe(report.period_rows(context,True),hide_index=True,width='stretch')
        windows={w['period']:w for w in context['windows']}
        if st.session_state.get('qh_weather_clock_graph_hash')!=doc['content_hash'] or st.session_state.get('qh_weather_clock_window') not in windows:
            st.session_state['qh_weather_clock_window']='requested';st.session_state['qh_weather_clock_graph_hash']=doc['content_hash']
        selected=st.selectbox('기상 시계열을 대조할 기간',list(windows),key='qh_weather_clock_window',format_func=lambda k:report.window_label(k)+' · '+windows[k]['start']+'부터 '+windows[k]['end']+'까지')
        st.markdown(report.chart_svg(context,selected),unsafe_allow_html=True)
        st.caption('각 변수의 단위와 축이 다릅니다. 과거 날짜의0일은 같은 월일의 기준점이며 같은 정책의 시행을 뜻하지 않습니다. 보기 선택은 보고서의 값과 비교 창을 바꾸지 않습니다.')
        st.dataframe(report.daily_rows(context),hide_index=True,width='stretch')
        with st.expander('기상 원본 시각·격자 가중치 확인',expanded=False):
            dates=sorted({r['date'] for r in context['daily']});default=context['reference_announcement']['date']
            if st.session_state.get('qh_weather_clock_source_hash')!=doc['content_hash'] or st.session_state.get('qh_weather_clock_date') not in dates:
                st.session_state['qh_weather_clock_date']=default if default in dates else dates[0];st.session_state['qh_weather_clock_source_hash']=doc['content_hash']
            stamp=st.selectbox('기상 원본 시각을 확인할 날짜',dates,key='qh_weather_clock_date')
            st.dataframe(report.source_rows(context,stamp),hide_index=True,width='stretch')
            st.dataframe(context['source_version']['region_weights']['cells'],hide_index=True,width='stretch')
            st.caption('파생값은 원본 격자의 면적가중 결과이며 원시 관측값이 아닙니다. UTC 좌표 위치는 원본의 정렬된 시간축에서0부터 셉니다. 풍속은 각 격자의u·v로 크기를 계산한 후 면적가중합니다.')
        st.caption(context['source_version']['acquisition_note'])
        for note in context['limitations']:st.caption(note)
