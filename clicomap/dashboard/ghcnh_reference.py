"""Presentation choices never change the frozen GHCNh question record."""
import streamlit as st
from clicomap.planning.ghcnh_reference import METHODS
from clicomap.reporting import ghcnh_reference as report


def render(doc):
    context=doc.get('ghcnh_reference_context')
    if context is None:
        note=doc['source_snapshot'].get('ghcnh_reference_status')
        if note:st.info(note)
        return
    st.write(report.summary(context))
    with st.expander('후속 지상 보고·계산값 제외·ISD 버전 대조',expanded=False):
        st.caption('별도로 선택한 GHCNh 참고입니다. 원천223·품질Good·FM12만 정시 표본에 넣으며 계산표시4·제거표시5·다른 보고형·정시 외 보고는 집계에서 구분합니다.')
        if context['legacy_source_version'] is None:st.caption('선택 지역의 기본 ISD 참고는 미확보입니다. 이 후속 보고와 다른 도시의 ISD를 이어 붙이지 않습니다.')
        st.dataframe(report.period_rows(context),hide_index=True,width='stretch')
        windows={w['window']:w for w in context['windows']}
        if st.session_state.get('qh_ghcnh_view_hash')!=doc['content_hash']:
            st.session_state.update(qh_ghcnh_view_hash=doc['content_hash'],qh_ghcnh_window='requested',qh_ghcnh_method='three_hour')
        selected=st.selectbox('후속 지상 시계열 기간',list(windows),key='qh_ghcnh_window',format_func=lambda k:report.window_label(k)+' · '+windows[k]['start']+'부터 '+windows[k]['end']+'까지')
        method=st.selectbox('후속 지상 보고 표본',list(METHODS),key='qh_ghcnh_method',format_func=METHODS.get)
        st.markdown(report.chart_svg(context,selected,method),unsafe_allow_html=True)
        st.caption('실선은 GHCNh, 긴 점선은 동일 시각 ERA5 공간 대용, 짧은 점선은 대조 가능한 ISD입니다. 빈 구간은 연결하지 않습니다. 자료 버전 차이는 정책효과나 정확도 우열이 아닙니다.')
        st.caption('높이·평균시간·위치의 동등성을 검증하지 않았으며 기상보정에 쓰지 않습니다.')
        st.dataframe(report.daily_rows(context),hide_index=True,width='stretch')
        with st.expander('후속 원문·계산표시·정시 외 보고·현재 장비정보'):
            days=[r['date'] for r in context['daily'] if r['window']==selected and r['method']==method]
            if st.session_state.get('qh_ghcnh_source_window')!=selected or st.session_state.get('qh_ghcnh_source_date') not in days:
                st.session_state.update(qh_ghcnh_source_window=selected,qh_ghcnh_source_date=days[0])
            stamp=st.selectbox('후속 원문 확인 날짜',days,key='qh_ghcnh_source_date')
            st.dataframe(report.source_rows(context,stamp,method,selected),hide_index=True,width='stretch')
            off=report.off_clock_rows(context,stamp)
            st.caption('아래는 같은 날짜·공고시간의 정시 외 보고입니다. 선택한 정시 평균에는 넣지 않습니다.')
            if off:st.dataframe(off,hide_index=True,width='stretch')
            else:st.caption('이 날짜·공고시간에 보존된 정시 외 보고가 없습니다.')
            meta=context['source_version']['station_metadata'];current=meta['kma_current']
            st.caption(f"현재 공개 국내 지점 {meta['kma_standard_id']}의 풍속계 높이는 {current['wind_sensor_height_m']:g}m입니다. 과거 보관 보고의 높이·위치·평균시간이 같다는 확인은 남아 있습니다.")
            st.dataframe(report.metadata_rows(context),hide_index=True,width='stretch')
            st.json(meta,expanded=False)
            for source in context['source_version']['definitions']:
                st.link_button(source['id']+' · 후속 참고 출처',source['url']);st.caption('SHA256 '+source['sha256'])
        for note in context['limitations']:st.caption(note)
