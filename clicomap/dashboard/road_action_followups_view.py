"""Trace a road dust measurement to a registered action and later measurement."""
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from clicomap.data_access.road_action_followups import load_followups

from .theme import style_fig


STATUS = {
    'matched': '동일 구간 재측정 연결',
    'completion_unregistered': '완료 등록 없음',
    'completion_date_only': '완료 날짜만 등록',
    'completion_before_alert': '알림보다 이른 완료 시각',
    'followup_window_incomplete': '90일 관측 기간 미확보',
    'before_ambiguous': '초과 측정 후보가 여러 건',
    'before_district_mismatch': '시군구 표기가 달라 연결 보류',
    'before_not_found': '알림과 일치하는 측정 미확인',
    'before_segment_unavailable': '초과 측정의 구간 정보 없음',
    'repeat_distance_changed': '재측정 거리가 허용 범위 밖',
    'repeat_not_found': '90일 이내 동일 방향 구간 재측정 미확인',
    'repeat_ambiguous': '동일 시각 재측정 후보가 여러 건',
}


def timeline(row):
    measured = [pd.Timestamp(row.before_at), pd.Timestamp(row.after_at)]
    pm10 = [row.pm10, row.after_pm10]
    chart = go.Figure(go.Scatter(x=measured, y=pm10, mode='markers+text', name='재비산 PM10',
                                 marker=dict(size=10, color=['#a84e2a', '#487e79']),
                                 text=[str(int(v)) for v in pm10], textposition='top center',
                                 hovertemplate='%{x|%m월 %d일 %H:%M}<br>%{y:.0f} µg/m³<extra></extra>'))
    completed = pd.Timestamp(row.completed_at)
    chart.add_shape(type='line', x0=completed, x1=completed, y0=0, y1=1, yref='paper',
                    line=dict(color='#6f7772', dash='dot'))
    chart.add_annotation(x=completed, y=1.0, yref='paper', text='완료 등록', showarrow=False,
                         xanchor='left', yanchor='bottom', font=dict(size=10))
    chart.update_layout(height=155, margin=dict(l=0, r=6, t=20, b=0), yaxis=dict(title='µg/m³', rangemode='tozero'),
                        xaxis=dict(tickformat='%m/%d'))
    return style_fig(chart)


def measurement_context(label, before, after, unit):
    if pd.isna(before) or pd.isna(after):
        return f'{label} 일부 기록 없음'
    return f'{label} {before:.0f} → {after:.0f}{unit}'


def render(case):
    try:
        all_rows, report = load_followups()
    except (OSError, ValueError, KeyError, TypeError):
        st.info('도로별 알림과 재측정 자료를 열 수 없습니다.')
        return
    scope, record_column = st.columns([2, 3], vertical_alignment='center')
    period = scope.selectbox('기록 기간', ['상반기', '1분기', '2분기'], key='cw_road_action_period')
    quarter = {'1분기': 'q1', '2분기': 'q2'}.get(period)
    rows = all_rows if quarter is None else all_rows.loc[all_rows.quarter.eq(quarter)]
    scores = report['total'] if quarter is None else report['by_quarter'][quarter]
    ordered = rows.assign(connected=rows.status.eq('matched')).sort_values(['connected', 'alert_at'], ascending=[False, True])

    def label(index):
        row = rows.loc[index]
        return f'{row.measured_date[5:]} · {row.province} {row.district} {row.road} · {STATUS[row.status]}'

    selection = record_column.selectbox('도로 기록', list(ordered.index), format_func=label,
                                        key=f'cw_road_action_record_{period}')
    row = rows.loc[selection]
    notice, completed, followup = st.columns(3)
    notice.metric('초과 알림', f'{scores["entries"]}건')
    completed.metric('완료 등록', f'{scores["registered"]}건')
    followup.metric('동일 구간 재측정 연결', f'{scores["matched"]}건')
    if pd.notna(row.completed_at):
        st.caption(f'{row.measured_date} 초과 알림 {row.pm10} µg/m³ · {row.completed_at} 완료 등록 · 한국시간')
    else:
        st.caption(f'{row.measured_date} 초과 알림 {row.pm10} µg/m³ · 완료 등록 없음')
    if row.status == 'matched':
        st.plotly_chart(timeline(row), theme=None, width='stretch', key='cw_road_action_timeline',
                        config={'displayModeBar': False})
        st.caption(f'등록된 완료 시각에서 {row.lag_days:.1f}일 뒤 {row.after_pm10:.0f} µg/m³를 측정했습니다. '
                   '초과 알림에서 시작한 표본의 관측 차이입니다. 순효과 추정에는 비교 구간과 중간 작업·교통·기상 자료가 필요합니다.')
    else:
        st.info(f'{STATUS[row.status]}.')
    with st.popover('연결 기준과 기록 받기'):
        st.write(f'알림과 등록된 완료 시각을 비교할 수 있는 {scores["timed"]}건에서 두 시각 차이의 중앙값은 '
                 f'{scores["median_registration_hours"]:.1f}시간이었고, {scores["within_24h"]}건은 24시간 이내였습니다.')
        if row.status == 'matched':
            st.write(f'측정 방향 **{row.start} → {row.end}** · 거리 {row.before_km:.2f} → {row.after_km:.2f} km')
            temperature = measurement_context('기온', row.before_temperature, row.after_temperature, '℃')
            humidity = measurement_context('습도', row.before_humidity, row.after_humidity, '%')
            st.caption(f'{temperature} · {humidity} · 그 사이 1~3분기 공개 초과 알림 {row.intervening_alerts:.0f}건')
        st.write('시도·시군구·도로명과 초과 측정 날짜·농도를 먼저 맞췄습니다. '
                 '완료 후 90일 이내 같은 시작·종점과 방향에서 길이 차이가 0.02km와 기존 길이의 1% 중 큰 값 이내인 첫 측정을 연결했습니다. '
                 '청소 등록에는 작업 시작·종점이 없어 실제 작업 범위는 확인되지 않습니다.')
        st.write(' · '.join(f'{STATUS[status]} {count}건' for status, count in scores['status'].items()))
        st.download_button('도로별 알림·완료·재측정 CSV', rows.to_csv(index=False).encode('utf-8-sig'),
                           'cleanroad-action-followups-2026.csv', 'text/csv', key='cw_road_action_csv', on_click='ignore')
        st.link_button('한국환경공단 분기별 조치 기록', case['source'])
        st.link_button('한국환경공단 도로별 측정표', 'https://www.cleanroad.or.kr/main/dataOpen.do')
