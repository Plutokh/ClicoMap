"""Concentration maps with the scenario and data coverage stated next to the figure."""
import json
from math import ceil

import pydeck as pdk
import streamlit as st

from clicomap.data_access.paired_daily_pm25 import load_rotation_case, rotation_average, rotation_weather_series
from clicomap.reporting.concentration_comparison import SOURCE_URL
from . import planning_data, rotation_weather
from .model_daily_comparison import _rotation_figure
from .policy_concentration_map import UNIT, _boundaries, _public_rows, render_layer


@st.cache_data(show_spinner=False, max_entries=2)
def _seoul_boundaries(revisions):
    geography, boundary_source = planning_data.display_geography(revisions=revisions)
    districts = geography.loc[geography.sgg_code.str.startswith('11'), ['sgg_short_name', 'geometry']].copy()
    districts = districts.rename(columns={'sgg_short_name': 'region'}).to_crs(4326)
    geometry = json.loads(districts.to_json())
    if boundary_source:
        geometry['boundary_source'] = boundary_source
    return geometry


def _rotation_maps(case, geometry, date, district, weather=None, *, height=228):
    weather_day = next((day for day in weather['rows'] if day['date'] == date), None) if weather else None
    estimates = weather_day['districts'] if weather_day else {}
    rows = {}
    for name, item in case['districts'].items():
        values = next(row for row in item['rows'] if row['date'] == date)
        rows[name] = dict(name=name, baseline=values['base'], policy=values['base']+values['change'],
                          delta=values['change'], observed=values['observed'], weather=estimates.get(name, {}).get('weather'))
    if {feature['properties']['region'] for feature in geometry['features']} != set(rows):
        raise ValueError('서울 구별 모의와 행정구역 경계가 일치하지 않습니다.')
    original_rows = [row for item in case['districts'].values() for row in item['rows']]
    view = pdk.ViewState(latitude=37.56, longitude=127.01, zoom=8.3 if height < 200 else 8.5)
    if not weather:
        # Keep signed colors comparable when the date changes.
        limit = max(.1, ceil(max(abs(row['change']) for row in original_rows) * 2) / 2)
        render_layer(geometry, rows, 'delta', district, None, 'cw_result_rotation_delta', None, 2, (limit,None),
                     height=height, view=view, selection_key='cw_result_rotation_district')
        return

    maximum = max(*(row['observed'] for row in original_rows if row['observed'] is not None),
                  *(row['weather'] for day in weather['rows'] for row in day['districts'].values()))
    limits = (None, ceil(maximum/10)*10)
    with st.container(key='cw_result_map_pair'):
        before, after = st.columns(2, gap='small')
        columns = ((before, 'observed', '실제 관측'), (after, 'weather', rotation_weather.WEATHER_NAME))
        for column, layer, title in columns:
            with column:
                st.markdown('**'+title+'**')
                render_layer(geometry, rows, layer, district, None, 'cw_result_rotation_'+layer,
                             None, 2, limits, height=height, view=view)


def render_weather_maps(case, date, weather, *, height=228):
    try:
        geometry = _seoul_boundaries(planning_data.display_boundary_revisions())
        _rotation_maps(case, geometry, date, None, weather, height=height)
    except (OSError, KeyError, TypeError, ValueError):
        st.info('서울 자치구 경계를 확인할 수 없습니다.')
        return
    credit = planning_data.boundary_credit(geometry.get('boundary_source'))
    st.caption('공통 색 범위 · 재구성 24개 구 · 회색은 해당 날짜 자료 없음'+(' · '+credit if credit else ''))


def _reference_maps():
    try:
        case = load_rotation_case()
        geometry = _seoul_boundaries(planning_data.display_boundary_revisions())
    except (OSError, KeyError, TypeError, ValueError):
        st.info('이 환경에서 서울의 공개 비교 자료나 지도 경계를 확인할 수 없습니다.')
        return
    weather = rotation_weather.available_data(case)
    with st.container(horizontal=True, horizontal_alignment='distribute', vertical_alignment='center'):
        selected_mode = rotation_weather.mode(weather, 'cw_result_rotation_mode')
        if selected_mode == rotation_weather.WEATHER_VIEW:
            rotation_weather.method_detail(weather)
    use_weather = weather if selected_mode == rotation_weather.WEATHER_VIEW else None
    st.caption('**서울 차량 2부제 공개 사례** · 2018년 1월 13–18일 · 현재 분석과 별개'
               + (' · 운행·배출 50% 감소 가정' if use_weather is None else ''))
    controls, selector = st.columns(2, gap='small')
    issued = case['issued_days']
    with controls:
        district = st.selectbox('지도·추세 지역', (None,*case['districts']), key='cw_result_rotation_district',
                                format_func=lambda name: name or '서울 · 공통 관측 자치구 평균')
    count, rows = rotation_average(case, district)
    with selector:
        date = st.selectbox('지도 날짜', [row['date'] for row in rows], index=4, key='cw_result_rotation_date',
                            format_func=lambda day:day+(' · 실제 조치일' if day in issued else ''))
    try:
        _rotation_maps(case, geometry, date, district, use_weather)
    except ValueError as error:
        st.info(str(error))
    credit = planning_data.boundary_credit(geometry.get('boundary_source'))
    suffix = ' · '+credit if credit else ''
    if use_weather:
        rows = rotation_weather_series(use_weather, rows, district)
        st.caption('공통 색 범위 · 재구성 24개 구 · 회색은 해당 날짜 자료 없음'+suffix)
    else:
        selected = next(row for row in rows if row['date']==date)
        label = district or f'서울 {count}개 구 평균'
        st.markdown(f"**{label} {selected['change']:+.2f} {UNIT}** · 미적용 {selected['base']:.2f} → 적용 {selected['applied']:.2f} {UNIT}")
        st.caption('PM₂.₅ 변화량 = 적용 모의 − 미적용 모의 · 파랑은 감소, 주황은 증가 · 25개 구 · 날짜별 공통 색 범위 · '
                   f'[한국환경연구원 표 {case["source"]["base_table"]}·{case["source"]["change_table"]}]'
                   f'({case["source"]["report"]}) · [에어코리아 확정자료]({case["source"]["observation"]})'+suffix)
    return rows, issued, date, count if district is None else None, use_weather


def _reference_trend(rows, issued, date, count, weather):
    if weather:
        st.markdown('### 서울 사례 · 기상과 관측')
        figure = rotation_weather.figure(rows, issued, date, height=270)
    else:
        figure = _rotation_figure(rows, issued, date)
        figure.update_layout(height=286)
    st.plotly_chart(figure, theme=None, width='stretch',
                    key='cw_result_rotation_trend', config={'displayModeBar':False})
    if weather:
        st.caption(rotation_weather.signal_line(next(row for row in rows if row['date'] == date)))
        rotation_weather.method_note(weather)
    elif count is not None:
        st.caption(f'전 기간에 관측값이 있는 {count}개 구의 평균')


def _public_delta(document):
    evidence = document['evidence']
    try:
        rows = _public_rows(evidence, False)
        groups = tuple((prefix, region['id']) for region in evidence['regions'] for prefix in region['sgg_prefixes'])
        geometry, _, _ = _boundaries(planning_data.display_boundary_revisions(), groups, None)
    except (OSError, KeyError, TypeError, ValueError):
        st.info('공개 공동 정책 사례의 지도 자료를 확인할 수 없습니다.')
        return
    st.caption('공개 CAMx 공동 정책 모의 · 동일한 2022년 기상의 연평균 · 권역별 적용 − 미적용 농도만 공개')
    selected = document['context']['selected_region']
    limit = max(.1, *(abs(row['delta']) for row in rows.values()))
    render_layer(geometry, rows, 'delta', selected, None, 'cw_result_public_delta', None, 1, (limit,None), height=270)
    credit = planning_data.boundary_credit(geometry.get('boundary_source'))
    st.caption(f'[공개 CAMx 연구 · 그림 6]({SOURCE_URL})'+(' · '+credit if credit else ''))


def render_seoul_case():
    trend, maps = st.columns([5, 7], gap='medium')
    with maps:
        reference = _reference_maps()
    if reference is not None:
        with trend:
            _reference_trend(*reference)


def render(result, *, overview=None):
    """Keep the graph column and map column aligned in the main results view."""
    document = result['document']
    is_public = (result['kind'] == 'regional_iam' and document.get('context',{}).get('mode') == 'public_case'
                 and not document.get('sensitivity'))
    with st.container(key='cw_result_concentration'):
        if overview is None:
            maps = st.container()
            trend = st.container()
        else:
            trend, maps = st.columns([5, 7], gap='medium')
        with maps, st.container(key='cw_result_map_column'):
            with st.container(horizontal=True, horizontal_alignment='distribute', vertical_alignment='center'):
                st.markdown('### 농도 지도', width='content')
                show_reference = st.toggle('서울 차량 2부제 공개 사례 보기',
                                           value=overview is not None and not is_public,
                                           key='cw_result_map_example_'+result['seal'][:16], width='content')
            reference = None
            if show_reference:
                reference = _reference_maps()
            elif is_public:
                _public_delta(document)
            else:
                st.caption('현재 분석에 연결된 적용·미적용 농도 모의 자료가 없습니다.')
        with trend, st.container(key='cw_result_trend_column'):
            if reference is not None and reference[-1] is not None:
                _reference_trend(*reference)
            elif overview is not None and reference is not None:
                current, comparison = st.tabs(('현재 분석', '서울 사례 추세'),
                                              default='서울 사례 추세' if is_public else '현재 분석')
                with current:
                    overview()
                with comparison:
                    _reference_trend(*reference)
            elif overview is not None:
                overview()
            elif reference is not None:
                _reference_trend(*reference)
