"""First-view evidence and a compact detail panel for known interventions."""

import plotly.graph_objects as go
import streamlit as st

from clicomap.data_access.paired_daily_pm25 import ROTATION_ISSUED, load_rotation_case, rotation_weather_series
from clicomap.reporting.policy_effect_validation import CASE_NAMES, effect_text, finding, validate_result, verdict

from . import rotation_weather
from .result_concentration import render_weather_maps
from .result_overview import _draw, result_header
from .side_panel import docked, select


PANEL = 'cw_policy_validation_detail'
ROTATION_MODE = 'cw_validation_rotation_mode'
SERIES = (
    ('without', '미적용 추정', '#617488', 'dash'),
    ('applied', '적용 추정', '#16796a', 'solid'),
    ('observed', '실제 관측', '#273340', 'dot'),
)


def figure(case):
    rows = case['rows']
    x = [row['label'] for row in rows]
    chart = go.Figure()
    mapping = SERIES
    if case['style'] == 'campaigns':
        mapping = (*SERIES, ('reference', case['reference_label'], '#92733e', 'dash'))
    for key, name, color, dash in mapping:
        values = [row[key] for row in rows]
        if case['style'] == 'timeline' and key == 'applied':
            name = '적용 가정 · 차량 활동 50% 감소'
        tip = f'%{{x}}<br>%{{y:.2f}} {case["unit"]}<extra>{name}</extra>'
        if case['style'] == 'timeline':
            chart.add_scatter(x=x, y=values, name=name, mode='lines+markers', hovertemplate=tip,
                              line=dict(color=color, width=2.5, dash=dash), connectgaps=False)
        else:
            chart.add_bar(x=x, y=values, name=name, marker_color=color, hovertemplate=tip)
    if case['style'] == 'timeline':
        # Label real measure days without turning hypothetical traces into implementation records.
        dates = [row['label'][5:].replace('-', '/') + (' · 조치' if row['scored'] else '') for row in rows]
        chart.update_xaxes(tickvals=x, ticktext=dates)
    chart.update_layout(barmode='group', yaxis_title=case['unit'], hovermode='x unified')
    chart.update_yaxes(rangemode='tozero')
    return chart


def _detail(case, document):
    unit = case['unit']
    st.markdown('### 적용값과 수식')
    st.caption(f"{case['place']} · {case['period']}")
    st.code(case['calculation'], language=None)
    st.dataframe([{'입력': v['label'], '적용값': v['value'], '근거': v['basis']} for v in case['inputs']],
                 hide_index=True, width='stretch', key='cw_policy_validation_inputs')
    st.markdown(f"**미적용 추정**  \n{case['untreated']}")
    st.markdown(f"**적용 추정**  \n{case['treated']}")
    st.markdown('### 추정과 관측 대조')
    st.caption(f"단위 {unit} · {case['comparison']}")
    rows = []
    for row in case['rows']:
        values = {'구간·시점': row['label'], '범위': '평가' if row['scored'] else '참고'}
        for key,label in (('without','미적용'), ('applied','적용'), ('observed','관측')):
            values[label] = f"{row[key]:.2f}" if row[key] is not None else '—'
        values['오차'] = f"{row['applied']-row['observed']:+.2f}" if row['scored'] else '—'
        values['감소 추정'] = f"{row['without']-row['applied']:+.2f}" if row['scored'] else '—'
        rows.append(values)
    st.dataframe(rows, hide_index=True, width='stretch', key='cw_policy_validation_rows')
    st.caption(case['selector'])
    st.caption(f"{document['sign_convention']} 평균 절대오차는 평가 행별 |적용 추정−관측|의 평균입니다. "
               f"평균 방향 오차 {case['stats']['bias']:+.2f} {unit}.")
    st.markdown('### 관측과 해석 범위')
    st.write(case['limits'])
    st.caption(document['evaluation_scope'])
    st.markdown('### 공개자료 출처')
    for source in case['sources']:
        st.markdown(f"[{source['title']}]({source['url']})")
    with st.expander('고정 자료 식별값'):
        st.text(f"절차 SHA-256 {document['protocol_sha256']}\n원장 SHA-256 {case['source_sha256']}")


def _weather_comparison(case, weather):
    rows = rotation_weather_series(weather, [{'date': row['period'], 'observed': row['observed']} for row in case['rows']])
    chart, maps = st.columns([5, 7], gap='medium')
    with maps:
        date = st.selectbox('지도와 추세에서 확인할 날짜', [row['date'] for row in rows], index=4,
                            key='cw_validation_rotation_date',
                            format_func=lambda day: day+(' · 시행' if day in ROTATION_ISSUED else ''))
        render_weather_maps(load_rotation_case(), date, weather, height=186)
    with chart:
        _draw(rotation_weather.figure(rows, ROTATION_ISSUED, date), 'cw_policy_validation_chart', height=251)
        st.caption(rotation_weather.signal_line(next(row for row in rows if row['date'] == date)))
        rotation_weather.method_note(weather)


def render(result):
    validate_result(result)
    document = result['document']
    with st.container(key='cw_visual_result'):
        selected = document['cases'][document['selected']]
        if selected['style'] in ('shutdown', 'shutdown_comparison'):
            from . import shutdown_comparison

            from_boryeong = selected['style'] == 'shutdown'
            if not from_boryeong or st.session_state.get(shutdown_comparison.COMPARE_VIEW) == result['seal']:
                shutdown_comparison.render(result, from_boryeong=from_boryeong)
                return
        if selected['style'] == 'shutdown':
            from .boryeong_shutdown_case import render as render_shutdown
            render_shutdown(result, selected)
            return
        choice = st.segmented_control('검증 사례', tuple(document['cases']), default=document['selected'],
                                      format_func=CASE_NAMES.__getitem__, label_visibility='collapsed', required=True,
                                      key='cw_policy_validation_case_' + result['seal'][:16])
        case = document['cases'][choice or document['selected']]

        def actions():
            st.button('검증 상세', key='cw_policy_validation_open', on_click=select, args=(PANEL,result['seal']))

        weather = rotation_weather.available_data() if case['id'] == 'seoul-rotation' else None
        weather_visible = weather is not None and st.session_state.get(ROTATION_MODE) == rotation_weather.WEATHER_VIEW
        subtitle = ('일평균 PM₂.₅ · 2018년 1월 13–18일 · 서울 24개 공통 자치구'
                    if weather_visible else f"{case['endpoint']} · {case['scope']}")
        result_header(case['title'], actions, subtitle=subtitle)
        with st.container(horizontal=True, horizontal_alignment='distribute', vertical_alignment='center'):
            chart_mode = rotation_weather.mode(weather, ROTATION_MODE)
            if chart_mode == rotation_weather.WEATHER_VIEW:
                rotation_weather.method_detail(weather)
        if chart_mode == rotation_weather.WEATHER_VIEW:
            _weather_comparison(case, weather)
        else:
            stats, unit = case['stats'], case['unit']
            with st.container(key='cw_policy_validation_summary'):
                for column, (key,label,*_) in zip(st.columns(3,gap='small'), SERIES, strict=True):
                    column.metric(label, f"{stats[key]:.2f} {unit}")
                st.markdown(f"**추정 효과** {effect_text(stats['modeled_reduction'], unit)}　·　{finding(case)}")
                st.caption(f"**검증 결과** {verdict(case)}")
                st.caption(f"**해석 범위** {case['limits']}")
            _draw(figure(case), 'cw_policy_validation_chart', height=248)
        if document['unavailable']:
            st.caption('자료 확인 필요 · ' + ', '.join(CASE_NAMES[item] for item in document['unavailable']))
    if st.session_state.get(PANEL) == result['seal']:
        with docked('검증 상세', PANEL), st.container(key='cw_result_detail_content'):
            _detail(case, document)
