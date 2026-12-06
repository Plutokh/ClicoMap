"""Explore existing paired PM2.5 simulations without changing the current policy record."""
import json
from copy import deepcopy
from functools import partial
from math import isfinite
from urllib.parse import quote

import numpy as np
import pandas as pd
import pydeck as pdk
import streamlit as st

from clicomap.data_access.regional_iam import load_regional_iam
from clicomap.reporting.concentration_comparison import SOURCE_URL, published_pair
from . import planning_data, theme
from .analysis_sectors import CONCENTRATION_MAP_VIEW as VIEW, open_view
from .map_layer import selected_geojson_region
from .side_panel import docked, select as select_panel


INDUSTRIAL_CASE = '충남 산업 감축 모의'
PUBLIC_CASE = '전국 공동 정책 사례'
SEOUL_CASE = '서울 차량 2부제'
LAYERS = {'delta': '농도 변화량', 'baseline': '정책 미적용', 'policy': '정책 적용'}
LAYER_TITLES = {**LAYERS, 'weather': '기상 반영 재구성', 'observed': '실제 관측'}
UNIT = 'µg/m³'


def open_public_case(region='ALL'):
    st.session_state['cw_concentration_case'] = PUBLIC_CASE
    if region != 'ALL':
        st.session_state['cw_concentration_focus_public'] = region
    open_view(VIEW)


@st.cache_data(max_entries=4, show_spinner=False)
def _boundaries(revisions, groups, source):
    districts = planning_data.load_geography()
    province = districts.sgg_code.str[:2]
    districts = districts[['geometry']].assign(region=province.map(dict(groups)).fillna(province))
    areas = districts.dissolve(by='region', as_index=False).to_crs(4326)
    neighbors, source_point = (), None
    if source in areas.region.values:
        source_shape = areas.loc[areas.region.eq(source), 'geometry'].iloc[0]
        neighbors = tuple(areas.loc[areas.intersects(source_shape) & areas.region.ne(source), 'region'])
        point = source_shape.representative_point()
        source_point = (point.x, point.y)
    display, boundary_source = planning_data.display_geography(revisions=revisions)
    if boundary_source:
        province = display.sgg_code.str[:2]
        display = display[['geometry']].assign(region=province.map(dict(groups)).fillna(province))
        areas = display.dissolve(by='region',as_index=False).to_crs(4326)
    geometry = json.loads(areas.to_json())
    if boundary_source:
        geometry['boundary_source'] = boundary_source
    return geometry, neighbors, source_point


def _industrial_rows(curve, rate):
    simulation = curve.compare(0, rate / 100)
    values = curve.bundle.get('baseline_concentrations_ug_m3', [])
    ids = curve.bundle['receptor_ids']
    baseline = dict(zip(ids, values)) if len(ids) == len(values) else {}
    rows = {}
    for entry in simulation['results']:
        code = entry['receptor_id']
        base = baseline.get(code)
        if base is not None and (not isfinite(base) or base < 0):
            base = None
        delta = entry['delta_ug_m3']
        rows[code] = dict(name=entry['receptor_name'], baseline=base,
                          policy=base + delta if base is not None else None, delta=delta)
    return rows


def _public_rows(evidence, population_weighted):
    rows = {}
    for region in evidence['regions']:
        code = region['id']
        name, _, _, delta, _ = published_pair(evidence, code, population_weighted=population_weighted)
        rows[code] = dict(name=name, baseline=None, policy=None, delta=delta)
    return rows


def _apply_map_selection(chart, scope, options):
    code = selected_geojson_region(st.session_state.get(chart), 'region')
    if code in options:
        st.session_state['cw_concentration_focus_'+scope] = code
        st.session_state['cw_concentration_region_'+scope] = code
        select_panel('cw_concentration_drawer', scope)


def _select_region_value(chart, widget, options):
    region = selected_geojson_region(st.session_state.get(chart), 'region')
    if region in options:
        st.session_state[widget] = region


def render_layer(geometry, rows, layer, selected, source_point, key, scope, decimals, limits, *, height=405, view=None,
                 selection_key=None):
    geometry = deepcopy(geometry)
    dark = theme.is_dark()
    if layer == 'delta':
        limit = limits[0]
        stops = (-limit, 0, limit)
        colors = ('#2463a5', '#536675' if dark else '#dce7f2', '#bd5b32')
    else:
        limit = limits[1]
        stops = (0, limit / 2, limit)
        colors = ('#e9f2fa', '#78a7ce', '#174d81')
    ramp = [[int(color[i:i+2], 16) for i in (1, 3, 5)] for color in colors]
    value_format = f'+.{decimals}f' if layer == 'delta' else f'.{decimals}f'
    for feature in geometry['features']:
        props = feature['properties']
        code = props['region']
        row = rows.get(code)
        value = row[layer] if row else None
        fill = ([105, 119, 134] if dark else [171, 181, 192]) if value is None else [
            int(np.interp(value, stops, channel)) for channel in zip(*ramp)]
        value_label = f'{value:{value_format}} {UNIT}' if value is not None else '자료 없음'
        if layer == 'delta' and row and row['baseline'] is not None and row['policy'] is not None:
            value_label += (f"\n미적용 {row['baseline']:.{decimals}f} → 적용 {row['policy']:.{decimals}f} {UNIT}")
        props.update(name=row['name'] if row else '제주', value=value, fill=fill,
                     value_label=value_label,
                     outline=([241, 248, 252] if dark else [23, 54, 75]) if code == selected else
                     ([138, 151, 164] if dark else [247, 250, 252]),
                     width=3 if code == selected else 1)
    layers = [pdk.Layer('GeoJsonLayer', geometry, id='regions', pickable=True,
                       filled=True, stroked=True, get_fill_color='properties.fill',
                       get_line_color='properties.outline', get_line_width='properties.width',
                       line_width_units="'pixels'", auto_highlight=True, highlight_color=[42, 111, 152, 64])]
    if source_point:
        layers.append(pdk.Layer('ScatterplotLayer', [{'position':source_point}], get_position='position',
                               get_radius=6, radius_units="'pixels'", pickable=False,
                               get_fill_color=[255, 212, 133] if dark else [39, 28, 19]))
    background = '#1e2731' if dark else '#f1f5f9'
    map_style = {'version': 8, 'sources': {}, 'layers': [
        {'id': 'background', 'type': 'background', 'paint': {'background-color': background}}]}
    deck = pdk.Deck(layers=layers, map_provider='carto', map_style='data:application/json,'+quote(json.dumps(map_style)),
                    initial_view_state=view or pdk.ViewState(latitude=36.0, longitude=127.6, zoom=5.15),
                    views=[pdk.View(type='MapView', controller={'scrollZoom': False, 'dragRotate': False})],
                    tooltip={'text':'{name}\n{value_label}'})
    on_select = 'ignore'
    if selection_key:
        on_select = partial(_select_region_value, key, selection_key, tuple(rows))
    elif scope is not None:
        on_select = partial(_apply_map_selection, key, scope, tuple(rows))
    st.pydeck_chart(deck, height=height, width='stretch', key=key,
                   on_select=on_select, selection_mode='single-object')
    legend = ''.join(f'<span>{value:{value_format}}</span>' if value else '<span>0</span>' for value in stops)
    title = LAYER_TITLES[layer]
    st.html(
        f'<div style="font-size:.75rem;max-width:360px" aria-label="{title} 범례">'
        f'{title} ({UNIT})'
        f'<div style="height:8px;background:linear-gradient(to right,{",".join(colors)});margin:3px 0"></div>'
        f'<div style="display:flex;justify-content:space-between">{legend}</div></div>')


def _show_region(row, decimals):
    left, right = row['baseline'], row['policy']
    delta = row['delta']
    signed = f'{delta:+.{decimals}f}' if delta else f'{0:.{decimals}f}'
    label = '농도 감소' if delta < 0 else '농도 증가' if delta > 0 else '농도 변화 없음'
    st.metric(label, f'{signed} {UNIT}')
    if left is not None and right is not None:
        st.write(f'미적용 **{left:.{decimals}f}** → 적용 **{right:.{decimals}f} {UNIT}**')
        st.caption('농도 차이는 반올림 전 값으로 계산했습니다.')
    else:
        st.caption('정책 적용·미적용의 차이만 공개된 지역입니다.')


def render():
    with st.container(key='cw_concentration_workspace'):
        st.subheader(VIEW)
        selector, controls = st.columns([1.55, 1], gap='medium')
        case = selector.radio('비교할 사례', (INDUSTRIAL_CASE, PUBLIC_CASE, SEOUL_CASE), horizontal=True,
                              key='cw_concentration_case')
        if case == INDUSTRIAL_CASE:
            _render_industrial(controls)
        elif case == PUBLIC_CASE:
            _render_public(controls)
        else:
            from .result_concentration import render_seoul_case
            render_seoul_case()


def _render_industrial(controls):
    try:
        curve = planning_data.load_curve()
    except (OSError, ValueError, KeyError, TypeError):
        curve = None
    if curve is None:
        st.info('이 환경에서는 충남 산업 감축 모의 자료를 열 수 없습니다. 위에서 전국 공동 정책 사례를 선택할 수 있습니다.')
        return
    upper = float(100 * curve.bundle['construction_reductions'][-1])
    rate = controls.slider('충남 산업 배출 감축률 (%)', 0., upper, min(15., upper), step=1.,
                           format='%g%%', key='cw_concentration_reduction')
    st.caption('PM2.5 · 2015년 배출목록 · 2017년 기상 · 대표 4개월 평균')
    source = curve.bundle['source_region_id']
    rows = _industrial_rows(curve, rate)
    curves = dict(zip(curve.bundle['receptor_ids'], curve.bundle['delta_ug_m3']))
    change_limit = max(.01, float(np.max(np.abs(list(curves.values())))))
    level_limit = max((row['baseline'] + max(curves[code]) for code, row in rows.items()
                       if row['baseline'] is not None), default=1.) or 1.
    _render_comparison(rows, (), 'industrial', source=source, decimals=3, limits=(change_limit, level_limit))
    st.caption('같은 모형의 보간 결과입니다. 실제 정책의 효과를 판단하려면 검토하는 사업과 일치하는 대기모의가 필요합니다. '
               '[LassoCMAQ 연구](https://doi.org/10.1371/journal.pone.0347073)')


def _render_public(controls):
    try:
        evidence, _ = load_regional_iam()
        population = controls.radio('권역 집계 방식', ('지역 평균', '인구가중 노출'), horizontal=True,
                                    key='cw_concentration_public_weights') == '인구가중 노출'
        rows = _public_rows(evidence, population)
    except (OSError, ValueError, KeyError, TypeError):
        st.info('이 환경에서는 공개 공동 정책 사례 자료를 열 수 없습니다.')
        return
    st.caption('PM2.5 · 공개 CAMx · 2019년 기준 배출과 2022년 저감 반영 배출 · 같은 2022년 기상의 연평균 비교')
    groups = tuple((prefix, region['id']) for region in evidence['regions'] for prefix in region['sgg_prefixes'])
    change_limit = max(.01, *(abs(region[field]) for region in evidence['regions']
                             for field in ('delta_pm25_area_ug_m3', 'delta_pm25_pwc_ug_m3')))
    _render_comparison(rows, groups, 'public', decimals=1, limits=(change_limit, None))
    st.caption('여러 지역과 배출원이 함께 변한 사례입니다. [CAMx 연구 §2.2·§3.2, 그림 6]('+SOURCE_URL+')')


def _render_comparison(rows, groups, key, *, source=None, decimals, limits):
    try:
        geometry, neighbors, point = _boundaries(planning_data.display_boundary_revisions(), groups, source)
    except (OSError, ValueError, KeyError, TypeError):
        geometry, neighbors, point = None, (), None
    focus_key = 'cw_concentration_focus_'+key
    region_key = 'cw_concentration_region_'+key
    options = tuple(rows)
    default = source or options[0]
    selected = st.session_state.get(focus_key, default)
    if selected not in rows:
        selected = default
    opened = st.session_state.get('cw_concentration_drawer') == key
    with st.container(horizontal=True,horizontal_alignment='distribute',vertical_alignment='center'):
        layers = tuple(LAYERS) if geometry and any(row['baseline'] is not None for row in rows.values()) else ('delta',)
        layer = (st.radio('지도 표시', layers, format_func=LAYERS.__getitem__, horizontal=True,
                          label_visibility='collapsed', key='cw_concentration_layer_'+key) if len(layers)>1 else 'delta')
        if not opened:
            st.button('지역 상세', key='cw_concentration_details', type='tertiary', icon=':material/chevron_right:',
                      on_click=select_panel,args=('cw_concentration_drawer',key))
    if geometry:
        render_layer(geometry, rows, layer, selected, point, 'cw_concentration_chart_'+key, key, decimals, limits)
        if layer == 'delta':
            st.caption('지역을 눌러 값을 확인할 수 있습니다. 파랑은 감소, 주황은 증가, 회색은 자료 없음입니다.'
                       + (' 점은 감축 설정 지역입니다.' if point else ''))
        else:
            st.caption('미적용과 적용 농도는 같은 색 범위를 씁니다. 점은 감축 설정 지역입니다.')
        if source_credit := planning_data.boundary_credit(geometry.get('boundary_source')):
            st.caption(source_credit)
    else:
        st.info('지역 경계를 읽을 수 없습니다. 지역 상세에서 농도 수치를 확인할 수 있습니다.')
    if opened:
        with docked('지역별 농도', 'cw_concentration_drawer'):
            st.selectbox('농도를 볼 지역', options, index=options.index(selected),
                         format_func=lambda code:rows[code]['name'], key=region_key,
                         on_change=lambda:st.session_state.update({focus_key:st.session_state[region_key]}))
            _show_region(rows[selected], decimals)
            nearby = [code for code in neighbors if code in rows]
            compared = nearby or [code for code in rows if code != selected]
            st.markdown(f'**{rows[source]["name"]}와 맞닿은 시도**' if nearby else '**다른 지역의 농도 차이**')
            st.dataframe(
                pd.DataFrame([{'지역': rows[code]['name'], '적용 − 미적용': rows[code]['delta']}
                              for code in sorted(compared, key=lambda code:rows[code]['delta'])]),
                hide_index=True, width='stretch',
                column_config={'적용 − 미적용': st.column_config.NumberColumn(
                    f'적용 − 미적용 ({UNIT})', format=f'%+.{decimals}f')})
