"""Presentation-only choices for source-qualified ground observation references."""
import streamlit as st
from clicomap.reporting import surface_reference as report
from clicomap.planning.surface_reference import METHODS


def render(doc):
    context=doc.get('surface_reference_context')
    if context is None:
        note=doc['source_snapshot'].get('surface_reference_status')
        if note:st.info(note)
        return
    st.write(report.summary(context))
    with st.expander('지상 관측보고·보고 간격·재분석 대조',expanded=False):
        st.caption('기온·보고 풍속의 지점 참고입니다. NOAA 품질부호1/5와 실제 보고 시각만 사용하며, 현재 국내 지점 장비정보는 과거 센서의 유효기간과 구분합니다.')
        st.dataframe(report.period_rows(context),hide_index=True,width='stretch')
        windows={w['window']:w for w in context['windows']}
        if st.session_state.get('qh_surface_reference_hash')!=doc['content_hash']:
            st.session_state['qh_surface_reference_hash']=doc['content_hash']
            st.session_state['qh_surface_reference_window']='requested';st.session_state['qh_surface_reference_method']='three_hour'
        selected=st.selectbox('지상 참고 시계열 기간',list(windows),key='qh_surface_reference_window',
            format_func=lambda k:report.window_label(k)+' · '+windows[k]['start']+'부터 '+windows[k]['end']+'까지')
        method=st.selectbox('지상 보고 표본 방법',list(METHODS),key='qh_surface_reference_method',format_func=METHODS.get)
        st.markdown(report.chart_svg(context,selected,method),unsafe_allow_html=True)
        st.caption('실선은 지상 보고, 점선은 같은 선택 시각의 ERA5 지역 면적대용입니다. 평균시간·높이·위치가 동일하다는 뜻이 아니며 결측을 연결하지 않습니다.0일은 공고의 달력 기준점입니다.')
        st.dataframe(report.daily_rows(context),hide_index=True,width='stretch')
        with st.expander('지상 원문 시각·품질부호·행·현재 장비정보'):
            days=[r['date'] for r in context['daily'] if r['window']==selected and r['method']==method]
            if st.session_state.get('qh_surface_reference_source_window')!=selected or st.session_state.get('qh_surface_reference_date') not in days:
                st.session_state['qh_surface_reference_source_window']=selected;st.session_state['qh_surface_reference_date']=days[0]
            stamp=st.selectbox('지상 원문을 확인할 날짜',days,key='qh_surface_reference_date')
            st.dataframe(report.source_rows(context,stamp,method,selected),hide_index=True,width='stretch')
            source=context['source_version'];meta=source['station_metadata'];current=meta['current_parameters']
            st.caption(f"NOAA 보관 식별자 {context['station']} · 관련 국내 지점 {meta['kma_standard_id']} · 현재 공개 풍속계 높이 {current['wind_sensor_height_m']:g}m. 과거 높이·센서 동일성·평균시간 확인은 남아 있습니다.")
            st.json(meta,expanded=False)
            for item in source['definitions']:
                st.link_button(item['id']+' · 원문',item['url'])
                st.caption('SHA256 '+item['sha256'])
        for note in context['limitations']:st.caption(note)
        st.caption(context['source_version']['acquisition_note'])
