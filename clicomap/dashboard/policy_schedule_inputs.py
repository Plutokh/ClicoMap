"""Explicit operating dates and activity assumptions for temporary measures."""
from datetime import date, timedelta
import streamlit as st
from .planning_keys import editor_key


def render(start, end, *, vehicle):
    if start is None or end is None or end < start:
        # An incomplete date edit is not a new schedule. Preserve the hidden
        # widgets through Streamlit cleanup so correcting dates restores them.
        for name in ('active_dates', 'hours', 'last_hours', 'time_activity',
                     'target_group', 'excluded', 'compliance', 'activity_reduction'):
            key = editor_key(f'rp_{name}')
            if key in st.session_state:
                st.session_state[key] = st.session_state[key]
        return {}
    span = (end - start).days + 1
    options = [str(start + timedelta(days=i)) for i in range(span)] if 0 < span <= 366 else []
    if editor_key('rp_active_dates') not in st.session_state:
        st.session_state[editor_key('rp_active_dates')] = options.copy()
    st.session_state[editor_key('rp_active_dates')] = [day for day in st.session_state[editor_key('rp_active_dates')] if day in options]
    if options and st.button('평일로 시행일 채우기', key=editor_key('rp_weekdays')):
        st.session_state[editor_key('rp_active_dates')] = [day for day in options if date.fromisoformat(day).weekday() < 5]
    selected = st.multiselect('실제 시행일', options, key=editor_key('rp_active_dates'),
        format_func=lambda value: f'{value} ({"월화수목금토일"[date.fromisoformat(value).weekday()]})')
    st.caption('공휴일 자료는 아직 연결하지 않았습니다. 달력에서 공휴일·제외일을 직접 빼 주세요.')
    hours = st.slider('일별 운영 시간 (시)', 0, 24, (0, 24), key=editor_key('rp_hours'))
    old_hours = st.session_state.get(editor_key('rp_last_hours'), hours)
    if tuple(old_hours) != tuple(hours):
        st.session_state[editor_key('rp_time_activity')] = 100. if tuple(hours) == (0, 24) else 0.
    st.session_state[editor_key('rp_last_hours')] = hours
    share = st.slider('운영 시간대의 배출 활동 비중 (%)', 0., 100., 100., key=editor_key('rp_time_activity'),
        disabled=tuple(hours) == (0, 24),
        help='대상 차량·시설의 하루 배출 활동 중 이 시간대가 차지하는 비중입니다. 시간 수를 24로 나눈 값과 다릅니다.')
    st.caption(f'실제 시행 {len(selected)}일 · 매일 {hours[0]:02d}~{hours[1]:02d}시 · 해당 시간대 활동 {share:g}%')
    values = dict(active_dates=tuple(selected), daily_start_hour=hours[0], daily_end_hour=hours[1],
                  time_activity_fraction=share / 100)
    if vehicle:
        group = st.text_input('대상 차량군', key=editor_key('rp_target_group'), max_chars=200,
                              placeholder='예: 해당 지역 공공기관의 내연기관 승용차')
        excluded = st.slider('대상 안의 제외 배출 비중 (%)', 0., 100., 0., key=editor_key('rp_excluded'))
        compliance = st.slider('제한 대상의 예상 준수율 (%)', 0., 100., 0., key=editor_key('rp_compliance'))
        activity = st.slider('준수 차량의 실제 주행 감소율 (%)', 0., 100., 0., key=editor_key('rp_activity_reduction'))
        st.caption('대상 비중은 제외 전입니다. 제외 비중·제한 비중·준수율·주행 감소·시간대 활동 비중을 각각 한 번씩 곱합니다.')
        st.caption('기간 밖으로 운행을 옮기거나 다른 교통수단을 이용한 영향은 별도입니다. 근거 또는 가정 범위를 기록하세요.')
        values.update(target_group=group, excluded_fraction=excluded / 100,
                      compliance_fraction=compliance / 100, activity_reduction_fraction=activity / 100)
    return values
