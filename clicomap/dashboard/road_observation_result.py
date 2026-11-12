"""Display an exact public query with direction, provenance and action timing."""
import streamlit as st

from clicomap.reporting.road_observation import MEASUREMENTS, REGISTRATIONS, SUMMARY, validate_result
from .road_dust_observations import plot_observations


def _segment(row):
    return row['도로'], row['시작점'], row['종점']


def render(result):
    validate_result(result)
    st.subheader(result['title'])
    st.caption(result['summary'])
    timeline, actions, basis = st.tabs(['관측 시계열', '알림·조치', '출처·비교 범위'])
    tables = result['tables']
    with timeline:
        segments = list(dict.fromkeys(_segment(row) for row in tables[MEASUREMENTS]))
        segment = segments[0]
        if len(segments) > 1:
            segment = st.selectbox('관측 구간과 방향', segments, key='cw_road_series_direction',
                                   format_func=lambda key: f'{key[0]} · {key[1]} → {key[2]}')
        else:
            st.caption(f'{segment[1]} → {segment[2]}')
        rows = [row for row in tables[MEASUREMENTS] if _segment(row) == segment]
        marks = [row['청소 완료 등록'] for row in tables[REGISTRATIONS] if _segment(row) == segment and row['첫 후속 관측']]
        plot_observations([row['측정일시'] for row in rows], [row['PM10 (µg/m³)'] for row in rows], marks)
        if marks:
            st.caption('점선은 청소 완료 등록 시각입니다.')
        columns = ('측정일시', 'PM10 (µg/m³)', '거리(km)', '기온(℃)', '습도(%)', '원표 위치')
        st.dataframe([{key: row[key] for key in columns} for row in rows], hide_index=True, height=130, width='stretch')
    with actions:
        if tables[REGISTRATIONS]:
            fields = ('도로', '기준초과 측정', '기준초과 PM10 (µg/m³)', '알림 등록', '청소 계획 등록', '청소 완료 등록',
                      '첫 후속 관측', '후속 PM10 (µg/m³)', '완료 등록 후 경과(일)', '원문 위치')
            st.dataframe([{key: row[key] for key in fields} for row in tables[REGISTRATIONS]], hide_index=True, width='stretch', height=114)
        else:
            st.caption('조회한 구간·기간에 공표 관측과 유일하게 연결되는 알림·조치 기록이 없습니다.')
        st.caption('완료일시는 시스템 등록값입니다. 작업일지와 같은 시간대의 대조 관측이 있어야 감축 효과를 검증할 수 있습니다.')
    with basis:
        st.caption(result['document']['method'])
        st.dataframe(tables[SUMMARY], hide_index=True, width='stretch', height=126)
        for source in result['document']['source_snapshot']['sources']:
            st.link_button(source['title'], source['url'])
