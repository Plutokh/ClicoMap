"""Show dated policy simulations and their independently sourced observations."""

import plotly.graph_objects as go
from plotly.subplots import make_subplots
import streamlit as st

from clicomap.data_access.paired_daily_pm25 import (
    CASE_ID, ROTATION_CASE_ID, SEOUL_CASE_ID, load_clock_review, load_rotation_case, load_seoul_case, rotation_average,
    rotation_weather_series,
)
from . import rotation_weather
from .theme import palette, style_fig


DAILY_POLICY_TITLE = '실제 정책의 농도 비교'
CASES = {
    ROTATION_CASE_ID: '서울 · 차량 2부제 (2018)',
    SEOUL_CASE_ID: '서울 · 계절관리제 (2020)',
    CASE_ID: '서산 · 날짜 점검',
}
CASE_LINKS = tuple(CASES)


def _rotation_figure(rows, issued, selected):
    colors = palette()
    fig = make_subplots(rows=2, cols=1, shared_xaxes=True, row_heights=[.68, .32], vertical_spacing=.12)
    days = [int(row['date'][-2:]) for row in rows]
    for key, label, color, dash in (
        ('observed', '실제 관측', colors['text'], 'solid'),
        ('base', '미적용 모의', '#a65439', 'dash'),
        ('applied', '2부제 가정 모의', colors['accent'], 'solid'),
    ):
        fig.add_scatter(x=days, y=[row[key] for row in rows], name=label, mode='lines+markers',
                        line=dict(color=color, dash=dash, width=2), marker=dict(size=6),
                        hovertemplate='%{y:.2f} µg/m³', row=1, col=1)
    fig.add_bar(x=days, y=[-row['change'] for row in rows], name='모의 감축',
                marker_color=[colors['accent'] if row['date'] in issued else '#a9b5bc' for row in rows],
                hovertemplate='%{y:.2f} µg/m³', showlegend=False, row=2, col=1)
    fig.add_vline(x=int(selected[-2:]), line=dict(color=colors['text_muted'], width=1, dash='dot'))
    ticks = [f'{day}일'+(' · 시행' if row['date'] in issued else '') for day, row in zip(days, rows, strict=True)]
    fig.update_xaxes(tickmode='array', tickvals=days, ticktext=ticks, range=[days[0]-.5, days[-1]+.5])
    fig.update_yaxes(title='PM₂.₅ (µg/m³)', automargin=True, row=1, col=1)
    fig.update_yaxes(title='모의 감축', rangemode='tozero', automargin=True, row=2, col=1)
    fig.update_layout(height=332, margin=dict(l=4, r=8, t=39, b=12), hovermode='x unified', hoversubplots='axis',
                      legend=dict(orientation='h', y=1.02, x=0, yanchor='bottom', font=dict(size=11)), font=dict(size=11))
    return style_fig(fig)


def _rotation():
    data = load_rotation_case()
    weather = rotation_weather.available_data(data)
    st.markdown('#### 서울 · 비상저감조치 차량 2부제')
    st.caption('2018년 1월 13–18일 일평균 · 실제 조치 시행일 15·17·18일')
    selected_mode = rotation_weather.mode(weather, 'cw_model_rotation_mode')
    use_weather = selected_mode == rotation_weather.WEATHER_VIEW
    plot, details = st.columns([2.25, 1], gap='medium')
    with details:
        district = st.selectbox('비교 지역', (None, *data['districts']), key='cw_model_rotation_district',
                                format_func=lambda value: value or '서울 · 관측이 있는 공통 자치구 평균')
        count, rows = rotation_average(data, district)
        if district is None:
            st.caption(f'{count}개 구 동일 가중 · 전 기간 유효 관측 기준')
        issued = data['issued_days']
        selected = st.selectbox('확인할 날짜', [row['date'] for row in rows], index=4, key='cw_model_rotation_day',
                                format_func=lambda value: f'1월 {int(value[-2:])}일' + (' · 시행' if value in issued else ''))
        if use_weather:
            rows = rotation_weather_series(weather, rows, district)
        row = next(row for row in rows if row['date'] == selected)
        if use_weather:
            st.caption(rotation_weather.signal_line(row))
            if row['weather'] is None:
                st.caption('이 지역의 전 기간 비교에 필요한 유효 관측이 부족해 재구성에서 제외됐습니다.')
            else:
                st.markdown(f'**기상 반영 {row["weather"]:.2f} µg/m³**')
                st.caption(f'전날 관측 기반 {row["lag_only"]:.2f} · 실제 관측 {row["observed"]:.2f} µg/m³')
            rotation_weather.method_detail(weather)
        else:
            _rotation_policy_detail(data, row)
    with plot:
        chart = rotation_weather.figure(rows, issued, selected) if use_weather else _rotation_figure(rows, issued, selected)
        st.plotly_chart(chart, width='stretch', theme=None, key='cw_model_rotation_policy', config={'displayModeBar': False})
        if use_weather:
            rotation_weather.method_note(weather)


def _rotation_policy_detail(data, row):
    st.markdown(f'**모의 감축 {abs(row["change"]):.2f} µg/m³**' if row['change'] <= 0
                else f'**모의 증가 {row["change"]:.2f} µg/m³**')
    observed = '유효 관측 없음' if row['observed'] is None else f'{row["observed"]:.2f}'
    st.caption(f'미적용 {row["base"]:.2f} · 2부제 가정 {row["applied"]:.2f} · 관측 {observed} µg/m³')
    st.caption('연구는 대상 차량 운행과 배출을 각각 50% 줄인 경우를 모든 날짜에 모의했습니다. '
               '실제 조치일의 참여율과 다른 비상조치의 효과는 이 계산에 포함되지 않습니다.')
    with st.popover('출처와 산출 방법'):
        source = data['source']
        st.markdown(f'[한국환경연구원 보고서 · 표 {source["base_table"]}·{source["change_table"]}]({source["pdf"]}) · '
                    f'[에어코리아 확정자료]({source["observation"]}) · [서울시 발령문]({source["notices"][1]})')
        st.markdown('**2부제 가정 농도 = 미적용 농도 + 연구가 표에 공개한 모의 변화량**')
        st.caption('모의는 보고서 표기일의 1 km 격자 구별 평균입니다. 관측은 각 구 도시대기측정소 한 곳에서 '
                   f'한국시간으로 유효 {data["minimum_observed_hours"]}시간 이상을 평균했습니다. '
                   '두 모의의 차이는 연구 가정의 효과이고, 관측과 모의 사이 차이에는 기상·배출 재현 오차 등이 포함될 수 있습니다.')


def _seoul_figure(rows, selected):
    colors = palette()
    fig = make_subplots(rows=2, cols=1, shared_xaxes=True, row_heights=[.64, .36], vertical_spacing=.13)
    hours = [row['hour'] for row in rows]
    fig.add_scatter(x=hours, y=[row['observed'] for row in rows], name='실제 관측 · 25개 측정소',
                    mode='lines+markers', line=dict(color=colors['text'], width=2),
                    marker=dict(size=4), hovertemplate='%{y:.2f} µg/m³', row=1, col=1)
    fig.add_scatter(x=hours, y=[row['estimated_without'] for row in rows], name='미시행 추정 · 정부 도표',
                    mode='lines+markers', line=dict(color='#a65439', dash='dash', width=2),
                    marker=dict(size=4), hovertemplate='약 %{y:.1f} µg/m³', row=1, col=1)
    differences = [row['estimated_without'] - row['observed'] for row in rows]
    fig.add_bar(x=hours, y=differences, name='미시행 추정 − 관측', marker_color=colors['accent'],
                hovertemplate='약 %{y:.1f} µg/m³', showlegend=False, row=2, col=1)
    fig.add_vline(x=selected, line=dict(color=colors['text_muted'], width=1, dash='dot'))
    ticks = [1, 4, 8, 12, 16, 20, 24]
    fig.update_xaxes(tickmode='array', tickvals=ticks, ticktext=[f'{h:02d}시' for h in ticks], range=[.4, 24.6])
    fig.update_yaxes(title='PM₂.₅ (µg/m³)', automargin=True, row=1, col=1)
    fig.update_yaxes(title='차이 (µg/m³)', rangemode='tozero', automargin=True, row=2, col=1)
    fig.update_layout(height=302, margin=dict(l=4, r=8, t=37, b=12), hovermode='x unified',
                      hoversubplots='axis', legend=dict(orientation='h', y=1.02, x=0, yanchor='bottom', font=dict(size=11)),
                      font=dict(size=11))
    return style_fig(fig)


def _seoul():
    data = load_seoul_case()
    day = data['reported_day']
    rows = data['rows']
    st.markdown('#### 서울 · 제2차 미세먼지 계절관리제')
    st.caption(f'{data["date"]} · 서울 도시대기측정소 {data["station_count"]}곳 · 한국시간 01–24시')
    plot, details = st.columns([2.25, 1], gap='medium')
    with details:
        st.markdown('**정부 발표 일평균**')
        st.markdown(f'실제 관측 **{day["observed"]:.1f}** · 미시행 추정 **{day["estimated_without"]:.1f}** µg/m³')
        st.caption(f'일평균 격차 {day["estimated_without"]-day["observed"]:.1f} µg/m³. 발표된 시간별 격차 '
                   f'{data["reported_hour_range"][0]:.1f}–{data["reported_hour_range"][1]:.1f} µg/m³.')
        hour = st.selectbox('값을 확인할 시각', tuple(row['hour'] for row in rows), index=14,
                            format_func=lambda value: f'{value:02d}시', key='cw_model_seoul_policy_hour')
        slot = rows[hour-1]
        st.markdown(f'**{hour:02d}시 · 미시행 추정−관측 약 {slot["estimated_without"]-slot["observed"]:.1f} µg/m³**')
        st.caption(f'미시행 추정 약 {slot["estimated_without"]:.1f} · 관측 {slot["observed"]:.2f} µg/m³')
        st.caption('시간별 미시행 추정은 공식 도표 판독값입니다. 시행 조건의 독립 모의는 공개 자료에서 확인되지 않았습니다.')
        with st.popover('출처와 산출 방법'):
            source = data['source']
            st.markdown(f'[{data["date"]} 서울 그래프와 일평균 발표값 · 보도자료 6쪽]({source["pdf"]})')
            st.caption('관측은 에어코리아 확정자료 도시대기측정소 25곳의 시간별 산술평균입니다. '
                       '미시행 추정은 도표의 주황색 점을 축에 맞춰 읽었습니다. 시간별 값에는 그림 판독 오차가 있으며 '
                       '일평균과 시간별 범위는 정부 발표값을 사용합니다.')
            st.markdown('[국가미세먼지정보센터의 지자체용 모의 시스템 안내]'
                        '(https://air.go.kr/article/view.do?articleId=456&boardId=2&menuId=177)')
            st.caption('센터는 신청한 지자체에 모의 시스템과 종합계획 입력자료를 제공합니다. '
                       '서울 2020년 12월 11일의 시행 조건 농도 파일은 안내의 공개 목록에서 확인되지 않았습니다.')
    with plot:
        st.plotly_chart(_seoul_figure(rows, hour), width='stretch', theme=None,
                        key='cw_model_seoul_policy', config={'displayModeBar': False})


def _seosan():
    audit = load_clock_review()
    st.markdown('#### 서산 동문동 · 관측일과 모의 시각 점검')
    st.caption('관측일 2017-01-13 · 모의 배열의 13번째 일 슬롯 · 단위 µg/m³')
    st.markdown(f'**실제 관측 {audit["observed"]:.2f} µg/m³** · 유효 {audit["observed_hours"]}/24시간')
    rows = [{'확인 항목': '기존 13번째 슬롯 · 기준 / 감축',
             'PM₂.₅ (µg/m³)': f'{audit["base"]:.2f} / {audit["policy"]:.2f}'}]
    rows.extend({'확인 항목': f'기준의 24시간 창 · {window["offset"]:+d}시간',
                 'PM₂.₅ (µg/m³)': f'{window["mean"]:.2f}'} for window in audit['baseline_windows'] if window['offset'])
    lo, hi = audit['neighborhood']
    rows.append({'확인 항목': '13번째 슬롯 · 주변 3×3 격자의 기준 농도', 'PM₂.₅ (µg/m³)': f'{lo:.2f}–{hi:.2f}'})
    st.dataframe(rows, hide_index=True, width='stretch')
    st.caption('모의 배열의 날짜와 시간대가 확인되지 않아 13번째 슬롯을 1월 13일 관측과 같은 시계열에 놓지 않았습니다. '
               '±9시간과 인접 격자 비교에서도 큰 차이가 남았습니다.')
    st.caption(f'원 연구는 {audit["model_inventory_year"]}년 배출목록과 2017년 기상으로 배출 변화에 대한 반응을 분석했습니다. '
               '측정소와 9km 격자 외에 배출 조건도 달라, 하루의 격차를 요인별로 나눌 자료는 확보되지 않았습니다. '
               f'[LassoCMAQ 논문]({audit["source"]["paper"]}) · [에어코리아 확정자료]({audit["source"]["observation"]})')


def render(case_id=None):
    choice = st.radio('비교 사례', CASE_LINKS, index=CASE_LINKS.index(case_id) if case_id in CASES else 0,
                      horizontal=True, format_func=CASES.__getitem__, label_visibility='collapsed', key='cw_model_daily_case')
    try:
        if choice == ROTATION_CASE_ID:
            _rotation()
        elif choice == SEOUL_CASE_ID:
            _seoul()
        else:
            _seosan()
    except (OSError, ValueError, KeyError, TypeError):
        st.info('이 실행 환경에서는 선택한 정책 비교 자료를 확인할 수 없습니다.')
