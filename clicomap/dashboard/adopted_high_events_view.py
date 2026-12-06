"""Explore where the adopted PM2.5 range missed observed high days."""
from hashlib import sha256
import json

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from clicomap.data_access.paths import REPOSITORY
from clicomap.reporting.outlook_events import PERIODS, busiest, display_rows, event_days, group_events, outside_seoul
from clicomap.reporting.outlook_validation import regional_daily

from .theme import style_fig


BUNDLE = REPOSITORY/'data/adopted_outlook_seasonal/2026-11-11/non-seoul-events'
PROVINCES = dict(zip(('26','27','28','29','30','31','36','41','42','43','44','45','46','47','48','50'),
                     ('부산','대구','인천','광주','대전','울산','세종','경기','강원','충북','충남','전북','전남','경북','경남','제주')))
FEATURES = {'pm_lag_1': '전날 PM2.5', 'pm_lag_2': '이틀 전 PM2.5', 'pm_lag_3': '사흘 전 PM2.5',
            'pm_lag_7': '일주일 전 PM2.5', 'pm_prior_mean_7': '이전 7일 평균 PM2.5',
            'pm_prior_mean_30': '이전 30일 평균 PM2.5', 'pm_prior_ewm_7': '최근 값에 가중치를 둔 PM2.5',
            'season_sin_1': '연중 계절 주기 사인', 'season_cos_1': '연중 계절 주기 코사인',
            'season_sin_2': '반년 계절 주기 사인', 'season_cos_2': '반년 계절 주기 코사인', 'weekend': '주말 여부',
            'wind_speed_mean_ms_lag_1': '전날 평균 풍속', 'pblh_m_lag_1': '전날 대기 혼합고',
            'precipitation_mm_lag_1': '전날 강수량', 'temperature_2m_c_lag_1': '전날 기온',
            'u10_ms_lag_1': '전날 동서 바람 성분', 'v10_ms_lag_1': '전날 남북 바람 성분',
            'dewpoint_temperature_2m_c_lag_1': '전날 이슬점', 'log_pblh_m_lag_1': '혼합고 로그 변환',
            'log_precipitation_mm_lag_1': '강수량 로그 변환'}


def load_evidence(parent_digest):
    evidence = json.loads((BUNDLE/'evidence.json').read_text(encoding='utf-8'))
    trace_bytes = (BUNDLE/'point-traces.json').read_bytes().replace(b'\r\n', b'\n')
    protocol = (BUNDLE/'protocol.json').read_bytes().replace(b'\r\n', b'\n')
    if (sha256(trace_bytes).hexdigest() != evidence['trace_sha256']
            or sha256(protocol).hexdigest() != evidence['protocol_sha256']):
        raise ValueError('Trace ledger fingerprint changed')
    traces = json.loads(trace_bytes)
    if traces['forecast_ledger_sha256'] != parent_digest:
        raise ValueError('Trace does not belong to this forecast ledger')
    return evidence['notices'], {(row['date'], row['region']): row for row in traces['traces']}


def timeline(days, selected):
    figure = go.Figure()
    for field, name, color in [('high_inside', '예상 범위 안', '#528683'), ('high_above', '상한 초과', '#a84e2a'),
                               ('high_below', '하한 미만', '#486589')]:
        figure.add_bar(x=days.index, y=days[field], name=name, marker_color=color, customdata=days.paired,
                       hovertemplate='%{x:%m/%d} · %{y}곳<br>예측과 관측을 맞춘 지역 %{customdata}곳<extra>'+name+'</extra>')
    if selected is not None:
        figure.add_vline(x=selected.to_pydatetime(), line_color='#526170', line_width=1, line_dash='dot')
    figure.update_layout(barmode='stack', height=155, margin=dict(l=0, r=8, t=8, b=0),
                         legend=dict(orientation='h', y=1.2), xaxis=dict(tickformat='%m/%d'), yaxis=dict(title='시군구 수'))
    return style_fig(figure)


def render_trace(trace):
    terms = [('과거 PM2.5', 'prior_pm'), ('달력', 'calendar'), ('전날 기상', 'weather'), ('0 아래 보정', 'floor')]
    if trace['method'] == 'persistence':
        st.write(f'중심 예측은 전날 관측 **{trace["center"]:.2f} µg/m³**를 사용했습니다.')
    else:
        additions = ' · '.join(f'{label} **{trace[field]:+.2f}**' for label, field in terms if field != 'floor' or trace[field])
        st.write(f'학습 기준 **{trace["intercept"]:.2f}** · {additions} → 중심 예측 **{trace["center"]:.2f} µg/m³**')
    st.write(f'직전 96일 농도에서 계산한 상단 간격 **+{trace["upper_increment"]:.2f} µg/m³**를 중심값에 더했습니다.')
    values = trace['features']
    contributions = trace['contributions']
    filled = trace['filled_features']
    st.dataframe([{'입력': FEATURES.get(key, key), '사용값': round(filled.get(key, values[key]), 3),
                   '결측 보정': '학습 중앙값' if key in filled else '', '중심값 기여 (µg/m³)': round(value, 3)}
                  for key, value in contributions.items()], hide_index=True, width='stretch', height=205)
    st.caption('표의 기여는 모형이 중심 예측에 더한 값입니다. 실제 농도가 오른 원인은 별도의 관측과 분석이 필요합니다.')


def render(holdout, region_names, parent_digest):
    rows = outside_seoul(holdout)
    period = st.segmented_control('검증 기간', list(PERIODS), default='1~2월', required=True,
                                  label_visibility='collapsed', key='adopted_event_period')
    days = event_days(rows, period)
    if days.empty or not days.paired.any():
        st.info('이 기간에는 서울 밖에서 예측과 짝지을 수 있는 자료가 없습니다.')
        return
    st.caption('2026년 서울 외 시군구의 일평균 PM2.5 검증 · 실측 35 µg/m³ 초과 기준')
    peak = busiest(days)
    date_choices = list(days.index)
    date_box, province_box = st.columns(2)
    date = date_box.selectbox('검증 날짜', date_choices, index=date_choices.index(peak) if peak is not None else 0,
                              format_func=lambda value: f'{value:%m/%d}'+(' · 상한 이탈 최다' if value == peak else ''),
                              key=f'adopted_event_date_{period}')
    day = rows.loc[rows.date.eq(date)]
    by_province = group_events(day, 'province')
    provinces = by_province.sort_values('high_above', ascending=False, kind='stable').index.tolist()
    province = province_box.selectbox('시도', provinces, format_func=lambda code: PROVINCES.get(code, code),
                                      key=f'adopted_event_province_{date:%Y%m%d}')
    selected = days.loc[date]
    st.markdown(f'**{selected.paired}곳 중 {selected.high}곳에서 35 초과** · 예상 범위 안 **{selected.high_inside}곳** · '
                f'상한 초과 **{selected.high_above}곳**')
    st.caption(f'실제로 35를 초과한 곳 중 중심 예측도 35를 넘긴 곳은 {selected.point_high}곳입니다. '
               '같은 날 여러 지역의 관측이 함께 움직일 수 있습니다.')
    st.plotly_chart(timeline(days, date), theme=None, width='stretch', config={'displayModeBar': False}, key='adopted_event_timeline')

    local = day.loc[day.province.eq(province) & day.paired].sort_values(
        ['above_by', 'observed', 'region'], ascending=[False, False, True])
    totals = by_province.loc[province]
    st.markdown(f'**{PROVINCES.get(province, province)}** · 유효 관측 {totals.paired}곳 · 35 초과 {totals.high}곳 · 상한 초과 {totals.high_above}곳')
    try:
        notices, traces = load_evidence(parent_digest)
    except (OSError, ValueError, TypeError, KeyError):
        notices, traces = {}, {}
    notice = notices.get(date.date().isoformat())
    if notice and notice['province'] == province:
        st.caption(f'{notice["region"]}은 {notice["issued"]} PM2.5 주의보를 발령했습니다. '
                   f'발령 농도 {notice["concentration"]} µg/m³는 권역 단위 공고 수치입니다. [{notice["publisher"]} 공고]({notice["url"]})')
    with st.popover('시군구 관측·계산 과정'):
        if not local.empty:
            chosen = st.selectbox('시군구', local.region.tolist(), format_func=lambda code: region_names.get(code, code),
                                  key=f'adopted_event_district_{date:%Y%m%d}_{province}')
            row = local.loc[local.region.eq(chosen)].iloc[0]
            st.markdown(f'전날 관측 **{row.previous:.1f}** → 중심 예측 **{row.center:.1f}** · 예상 범위 '
                        f'**{row.hybrid_lower:.1f}~{row.hybrid_upper:.1f}** · 실제 관측 **{row.observed:.1f} µg/m³**')
            trace = traces.get((date.date().isoformat(), chosen))
            observation_tab, trace_tab = st.tabs(('앞뒤 농도 흐름', '입력별 계산'))
            with observation_tab:
                from .adopted_model_view import regional_figure

                start = max(rows.date.min(), date-pd.Timedelta(days=7))
                end = min(rows.date.max(), date+pd.Timedelta(days=3))
                daily = regional_daily(rows, {'evaluation_start': start, 'evaluation_end': end}, chosen)
                figure = regional_figure(daily)
                figure.add_vline(x=date.to_pydatetime(), line_color='#526170', line_width=1, line_dash='dot')
                st.plotly_chart(figure, theme=None, width='stretch', config={'displayModeBar': False},
                                key='adopted_event_district_timeline')
            with trace_tab:
                if trace:
                    render_trace(trace)
                else:
                    st.caption('입력별 계산은 대표 사례인 1월 15일 경기와 3월 24일 경북에서 재현했습니다.')
        else:
            st.caption('해당 시도에서 관측과 예측이 모두 있는 시군구가 없습니다.')
        st.caption('유효 관측으로 검증한 과거 재현입니다. 주의보의 발령 기준과 일평균 35 초과 기준은 각각 다릅니다.')
        st.download_button('이 날짜의 시군구 대조 CSV', display_rows(day).to_csv(index=False).encode('utf-8-sig'),
                           f'outlook-district-check-{date:%Y-%m-%d}.csv', 'text/csv', on_click='ignore', key='adopted_event_csv')
