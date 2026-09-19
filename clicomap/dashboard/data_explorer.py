"""Observation and illustrative projection journeys, with explicit missing coverage."""

import json
from collections.abc import Mapping
from urllib.parse import quote

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import pydeck as pdk
import streamlit as st

from clicomap.dashboard import theme
from clicomap.utils.data_loader import load_bau_prediction, load_pm25_historical, load_sgg_geojson


VALUE_COLUMNS = {'Historical': 'pm25', 'BAU': 'pm25_bau'}
MISSING_COLOR = '#929fab'
COLORS = [[0, '#237e91'], [.375, '#82c9b3'], [.625, '#efbd65'], [1, '#b84940']]


def complete_map_frame(geo, data, year, mode):
    """Use boundaries as the universe; a missing row and a missing value both stay visible."""
    value_col = VALUE_COLUMNS[mode]
    labels = geo[['sgg_code', 'sido_name', 'sgg_short_name']].copy()
    labels['sgg_code'] = labels.sgg_code.astype(str).str.zfill(5)
    labels['sgg_name'] = labels.sido_name + ' ' + labels.sgg_short_name
    selected = data.loc[data.year == year].drop(columns=['sgg_name', 'sido'], errors='ignore').copy()
    selected['sgg_code'] = selected.sgg_code.astype(str).str.strip().str.replace(r'\.0$', '', regex=True).str.zfill(5)
    frame = labels.merge(selected, on='sgg_code', how='left', validate='one_to_one')
    frame['year'] = int(year)
    frame[value_col] = pd.to_numeric(frame[value_col], errors='coerce').replace([np.inf, -np.inf], np.nan)
    missing_reason = '관측값 없음' if mode == 'Historical' else '2024년 기준값 부족 · 예시 미산출'
    if 'value_status' not in frame:
        frame['value_status'] = None
    frame['value_status'] = frame.value_status.fillna(
        frame[value_col].notna().map({True: '자료 있음' if mode == 'Historical' else '시연용 예시', False: missing_reason}))
    frame.loc[frame[value_col].isna() & ~frame.value_status.str.contains('부족|없음|미산출'), 'value_status'] = missing_reason
    return frame


def _rgb(color):
    return [int(color[i:i + 2], 16) for i in (1, 3, 5)]


def build_map(geo, frame, mode, selected=None, focus=False):
    """One pickable geometry per region, including missing data; no external basemap."""
    p = theme.palette()
    value_col = VALUE_COLUMNS[mode]
    shapes = json.loads(geo[['sgg_code', 'geometry']].to_json())
    rows = frame.set_index('sgg_code')
    stops = [stop for stop, _ in COLORS]
    colors = np.array([_rgb(color) for _, color in COLORS])
    for feature in shapes['features']:
        code = str(feature['properties']['sgg_code'])
        row = rows.loc[code]
        value = row[value_col]
        fill = (_rgb(MISSING_COLOR) if pd.isna(value) else
                [int(np.interp(value / 40, stops, colors[:, channel])) for channel in range(3)])
        feature['properties'].update(
            sgg_code=code, name=row.sgg_name, status=row.value_status,
            value_label=f'{value:.2f} μg/m³' if pd.notna(value) else '자료 부족',
            available=bool(pd.notna(value)), fill_color=fill,
            line_color=_rgb(p['text'] if code == selected else p['surface']),
            line_width=3 if code == selected else .6,
        )
    center, zoom = dict(latitude=35.85, longitude=127.8), 5.15
    if focus and selected in rows.index:
        bounds = geo.loc[geo.sgg_code == selected].total_bounds
        center = dict(longitude=float((bounds[0] + bounds[2]) / 2), latitude=float((bounds[1] + bounds[3]) / 2))
        span = max(bounds[2] - bounds[0], (bounds[3] - bounds[1]) * 1.3, .02)
        zoom = float(np.clip(np.log2(180 / span), 6, 11))
    layer = pdk.Layer('GeoJsonLayer', shapes, id='regions', pickable=True,
        filled=True, stroked=True, get_fill_color='properties.fill_color',
        get_line_color='properties.line_color', get_line_width='properties.line_width',
        line_width_units="'pixels'", auto_highlight=True, highlight_color=[80, 130, 180, 70])
    # Streamlit substitutes its online basemap for None, so supply a source-free style.
    background = {'version': 8, 'sources': {}, 'layers': [
        {'id': 'background', 'type': 'background', 'paint': {
            'background-color': '#16222c' if theme.is_dark() else '#e8eff3'}}]}
    style_url = 'data:application/json,' + quote(json.dumps(background))
    return pdk.Deck(layers=[layer], map_provider='carto', map_style=style_url,
        initial_view_state=pdk.ViewState(**center, zoom=zoom),
        views=[pdk.View(type='MapView', controller={'scrollZoom': False, 'dragRotate': False})],
        tooltip={'text': '{name}\n{value_label}\n{status}'})


def _selected_map_region(event):
    if not isinstance(event, Mapping):
        return None
    selection = event.get('selection', {})
    objects = selection.get('objects', {}) if isinstance(selection, Mapping) else {}
    regions = objects.get('regions', []) if isinstance(objects, Mapping) else []
    if regions and isinstance(regions[-1], Mapping):
        return regions[-1].get('properties', {}).get('sgg_code')
    return None


def _persist_map_selection(widget_key):
    code = _selected_map_region(st.session_state.get(widget_key))
    if code:
        st.session_state['selected_sgg'] = str(code)
        st.session_state['_map_selection_version'] = int(st.session_state.get('_map_selection_version', 0)) + 1


def _map_legend():
    p = theme.palette()
    st.markdown(
        f'<div style="font-size:12px;color:{p["text"]};padding:0 10px">PM2.5 · μg/m³'
        '<div style="height:10px;margin:5px 0;background:linear-gradient(to right,#237e91 0%,#82c9b3 37.5%,#efbd65 62.5%,#b84940 100%)"></div>'
        '<div style="display:flex;justify-content:space-between"><span>0</span><span>10</span><span>20</span><span>30</span><span>40+</span></div></div>',
        unsafe_allow_html=True)


def _change_region():
    st.session_state['selected_sgg'] = st.session_state['explorer_region'] or None


def _change_year(mode):
    st.session_state.setdefault('_explorer_years', {})[mode] = st.session_state[f'explorer_year_{mode}']


def _jump_year(mode, year):
    st.session_state.setdefault('_explorer_years', {})[mode] = int(year)
    st.session_state[f'explorer_year_{mode}'] = int(year)


def _show_observation():
    st.session_state['view_mode'] = 'Historical'


def _table(frame, mode):
    columns = ['sgg_code', 'sgg_name', 'year', VALUE_COLUMNS[mode], 'value_status']
    columns += [c for c in ['valid_days', 'expected_days', 'coverage'] if c in frame]
    if mode == 'BAU':
        columns += [c for c in ['baseline_year', 'baseline_pm25', 'baseline_status'] if c in frame]
    return frame[columns].rename(columns={
        'sgg_code': '지역 코드', 'sgg_name': '지역', 'year': '연도', 'pm25': '관측 PM2.5 (μg/m³)',
        'pm25_bau': '예시 PM2.5 (μg/m³)', 'value_status': '자료 상태', 'valid_days': '유효 관측일',
        'expected_days': '연간 일수', 'coverage': '유효일 비율', 'baseline_year': '기준연도',
        'baseline_pm25': '기준값 (μg/m³)', 'baseline_status': '기준자료 상태'})


def trend_figure(history, mode, year):
    value_col = VALUE_COLUMNS[mode]
    fig = go.Figure(go.Scatter(x=history.year, y=history[value_col], mode='lines+markers',
        connectgaps=False, line=dict(color=theme.palette()['accent'], width=2.5,
        dash='dash' if mode == 'BAU' else 'solid'), marker=dict(size=7),
        hovertemplate='%{x}년<br>%{y:.2f} μg/m³<extra></extra>'))
    fig.add_vline(x=year, line_dash='dot', line_color=theme.palette()['text_muted'])
    fig.update_layout(height=240, margin=dict(l=0, r=12, t=12, b=0), showlegend=False,
        xaxis=dict(dtick=1, tickformat='d', title=None), yaxis=dict(title='PM2.5 · μg/m³', rangemode='tozero'))
    return theme.style_fig(fig)


def _detail(geo, frame, data, mode, year, selected, years):
    value_col = VALUE_COLUMNS[mode]
    if selected:
        row = frame.loc[frame.sgg_code == selected].iloc[0]
        st.subheader(row.sgg_name)
        value = row[value_col]
        st.metric(f'{year}년 ' + ('관측 연평균' if mode == 'Historical' else '예시 전망'),
                  f'{value:.2f} μg/m³' if pd.notna(value) else '자료 부족')
        if pd.isna(value):
            st.info(row.value_status)
            if mode == 'BAU':
                st.caption('2024년 기준 관측값이 없어 이 지역의 예시를 산출할 수 없습니다.')
                st.button('이 지역 관측 자료 보기', on_click=_show_observation, key='explorer_observed')
        if mode == 'Historical' and pd.notna(row.get('coverage')):
            st.progress(float(np.clip(row.coverage, 0, 1)),
                        text=f'유효 관측 {int(row.valid_days)} / {int(row.expected_days)}일 · {row.coverage:.1%}')
            st.caption('관측된 날의 농도만 평균합니다. 유효일이 75% 미만이어도 값을 표시하며, 관측하지 않은 날은 평균에서 제외합니다.')
        if mode == 'BAU' and pd.notna(row.get('baseline_pm25')):
            st.caption(f'2024년 기준값 {row.baseline_pm25:.2f} μg/m³에 매년 2% 감소 가정을 적용한 예시입니다.')
            if '75% 미만' in str(row.get('baseline_status', '')):
                st.caption(f'기준자료: {row.baseline_status}')
        # Reindex to all offered years so absent rows break the line, too.
        history = pd.concat([complete_map_frame(geo, data, y, mode).query('sgg_code == @selected') for y in years])
        available = history.loc[history[value_col].notna(), 'year']
        if pd.isna(value) and mode == 'Historical' and not available.empty:
            recent = int(available.max())
            st.button(f'자료가 있는 최근 연도 {recent}년 보기', key='explorer_recent',
                      on_click=_jump_year, args=(mode, recent))
    else:
        st.subheader('전국 개요')
        st.markdown('지도에서 지역을 누르거나 **지역 찾기**에서 이름을 검색하면 연도별 값과 자료 상태를 확인할 수 있습니다.')
        history = pd.DataFrame([{'year': y, value_col: complete_map_frame(geo, data, y, mode)[value_col].mean()}
                                for y in years])
        st.caption('아래 추이는 각 연도에 값이 있는 시군구의 단순평균입니다. 관측 가능 지역이 연도마다 다를 수 있습니다.')
    if history[value_col].notna().any():
        st.markdown('**관측 추이**' if mode == 'Historical' else '**연도별 예시**')
        st.plotly_chart(trend_figure(history, mode, year), width='stretch', key=f'explorer_trend_{mode}',
                        config={'displayModeBar': False})
        if mode == 'BAU':
            st.caption('점선은 시연 가정에 따른 변화입니다. 실제 예측이나 정책효과가 아닙니다.')
    elif not selected:
        st.info('표시할 연도별 값이 없습니다. 아래 자료 표에서 상태를 확인할 수 있습니다.')
    if selected:
        with st.expander('이 지역 연도별 자료'):
            st.dataframe(_table(history, mode), hide_index=True, width='stretch')


def render(mode):
    st.subheader('관측 자료 살펴보기' if mode == 'Historical' else '예시 전망 살펴보기')
    with st.spinner('지역별 자료를 불러오는 중입니다…'):
        geo = load_sgg_geojson()
        data = load_pm25_historical() if mode == 'Historical' else load_bau_prediction()
    value_col = VALUE_COLUMNS[mode]
    if mode == 'Historical':
        real = 'data_source' in data and data.data_source.eq('observed_daily').all()
        if real:
            st.caption('AirKorea 도시대기 일별 관측 → 해당 연도에 관측된 날의 평균 · 관측일 비율과 관계없이 표시하며, 회색은 관측값이 없는 지역입니다.')
        else:
            st.warning('현재 자료에는 시연용 값이 포함되어 있습니다. 실제 관측만으로 구성된 자료가 아닙니다.')
    else:
        st.info('2024년 값을 기준으로 매년 2% 감소를 가정한 화면 시연용 예시입니다. 실제 미래 예측이나 정책 비교의 기준으로 사용할 수 없습니다.')
    years = sorted(data.year.dropna().astype(int).unique())
    if not years:
        st.info('표시할 연도 자료가 없습니다.' if mode == 'Historical' else '2024년 기준자료가 없어 예시 전망을 산출할 수 없습니다.')
        if mode == 'BAU':
            st.button('관측 자료 보기', on_click=_show_observation)
        return
    year_key = f'explorer_year_{mode}'
    remembered = st.session_state.get('_explorer_years', {}).get(mode, years[-1])
    st.session_state[year_key] = remembered if remembered in years else years[-1]
    codes = geo.sgg_code.astype(str).tolist()
    selected = st.session_state.get('selected_sgg')
    selected = selected if selected in codes else None
    st.session_state['explorer_region'] = selected or ''
    labels = dict(zip(codes, geo.sido_name + ' ' + geo.sgg_short_name))
    col_year, col_region = st.columns([1, 2])
    with col_year:
        year = st.selectbox('관측 연도' if mode == 'Historical' else '예시 연도', years,
                            format_func=lambda y: f'{y}년', key=year_key, on_change=_change_year, args=(mode,))
    with col_region:
        st.selectbox('지역 찾기', ['', *codes], format_func=lambda c: labels.get(c, '전국 개요 · 지역 이름으로 검색'),
                     key='explorer_region', on_change=_change_region)
    frame = complete_map_frame(geo, data, year, mode)
    count = int(frame[value_col].notna().sum())
    avg = frame[value_col].mean()
    c1, c2, c3 = st.columns(3)
    c1.metric(f'{year}년 시군구 평균' + (' · 예시' if mode == 'BAU' else ''), f'{avg:.2f} μg/m³' if count else '미산출')
    c2.metric('값이 있는 지역', f'{count} / {len(frame)}곳')
    c3.metric('자료 부족 지역', f'{len(frame) - count}곳')
    st.caption('평균은 값이 있는 시군구만 단순평균합니다. 인구 가중 평균이 아니며 자료 부족 지역은 0으로 계산하지 않습니다.')
    col_map, col_detail = st.columns([1.4, 1], gap='large')
    with col_map:
        focus = st.toggle('선택 지역 확대', key='explorer_focus', disabled=selected is None)
        fig = build_map(geo, frame, mode, selected, focus)
        version = int(st.session_state.get('_map_selection_version', 0))
        map_key = f'explorer_map_{mode}_{year}_{version}'
        st.pydeck_chart(fig, width='stretch', height=480, key=map_key,
            selection_mode='single-object', on_select=lambda: _persist_map_selection(map_key))
        _map_legend()
        st.caption('회색 = 자료 부족 · 진한 테두리 = 선택 지역 · 지역을 누르면 상세 보기')
    with col_detail:
        _detail(geo, frame, data, mode, year, selected, years)
    missing = frame.loc[frame[value_col].isna()]
    with st.expander(f'{year}년 자료 부족 지역 {len(missing)}곳 · 사유 확인', expanded=False):
        if missing.empty:
            st.success('모든 지역에 표시할 값이 있습니다.')
        else:
            st.caption('유효한 관측값이 전혀 없는 지역입니다. 하루라도 유효 관측값이 있으면 그 관측일의 평균을 표시합니다.' if mode == 'Historical'
                       else '2024년 기준 관측값이 없는 지역은 예시를 산출하지 않습니다.')
            st.dataframe(_table(missing, mode), hide_index=True, width='stretch')
    with st.expander(f'{year}년 전체 지역 자료 · CSV 저장'):
        st.dataframe(_table(frame, mode), hide_index=True, width='stretch')
        st.download_button('선택 연도 자료 CSV 저장', _table(frame, mode).to_csv(index=False).encode('utf-8-sig'),
            file_name=f'clicomap_{mode.lower()}_{year}.csv', mime='text/csv', key='explorer_csv')
        st.caption('빈 농도 칸은 자료 부족을 뜻합니다. 자료 상태와 기준자료 정보를 함께 저장합니다.')
