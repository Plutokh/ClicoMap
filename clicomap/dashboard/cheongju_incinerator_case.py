"""Inspect same-day furnace activity, concentrations and source coverage."""
import csv
from io import StringIO

import plotly.graph_objects as go
from plotly.subplots import make_subplots
import streamlit as st

from clicomap.data_access import cheongju_incinerator as data
from clicomap.data_access.cheongju_incinerator_annual import YEARS
from clicomap.reporting.cheongju_incinerator_evidence import (
    ANNUAL_LIMIT, COVERAGE_TABLE, DAILY_TABLE, LIMIT, PAIR_DAYS_TABLE, PAIR_TABLE, PERMIT_LIMIT, annual_review, review,
)
from .theme import palette, style_fig


def _figure(rows, furnaces, measure):
    name, unit = data.MEASURES[measure]
    colors = palette()
    figure = make_subplots(rows=2, cols=1, shared_xaxes=True, vertical_spacing=.12)
    for furnace in furnaces:
        color = colors['accent' if furnace == '1호기' else 'text_muted']
        records = [row for row in rows if row['furnace'] == furnace]
        dates = [row['date'] for row in records]
        figure.add_trace(go.Scatter(x=dates, y=[row['treated_tonnes'] for row in records], name=furnace,
                                    legendgroup=furnace, line=dict(color=color), mode='lines+markers',
                                    marker=dict(size=4), connectgaps=False,
                                    hovertemplate='%{x|%Y-%m-%d} · %{y:,.2f}톤<extra>%{fullData.name}</extra>'), row=1, col=1)
        figure.add_trace(go.Scatter(x=dates, y=[row[measure] if row['status'] == data.OBSERVED else None for row in records],
                                    name=furnace, legendgroup=furnace, showlegend=False, line=dict(color=color),
                                    mode='lines+markers', marker=dict(size=4), connectgaps=False,
                                    hovertemplate='%{x|%Y-%m-%d} · %{y:g} '+unit+'<extra>%{fullData.name}</extra>'), row=2, col=1)
    flagged = [row for row in rows if row['status'] in (data.ZERO_THROUGHPUT, data.ZERO_CONCENTRATIONS)]
    if flagged:
        figure.add_trace(go.Scatter(x=[row['date'] for row in flagged], y=[row['treated_tonnes'] for row in flagged],
                                    text=[row['furnace']+' · '+row['status'] for row in flagged], name='상태 확인 필요',
                                    mode='markers', marker=dict(size=8, symbol='diamond-open', color='#af681f'),
                                    hovertemplate='%{x|%Y-%m-%d} · %{text}<extra></extra>'), row=1, col=1)
    figure.update_yaxes(title_text='처리량 (톤/일)', row=1, col=1)
    figure.update_yaxes(title_text=f'{name} ({unit})', row=2, col=1)
    figure.update_layout(height=370, hovermode='x unified', legend=dict(orientation='h', y=1.17),
                         margin=dict(l=4, r=8, t=22, b=8))
    return style_fig(figure)


def _render_annual(selection):
    rows, table, summary = annual_review(selection)
    if not rows:
        st.caption(' '.join(summary))
        st.caption('연간 공공소각 원표는 2021~2024년 자료를 연결했습니다.')
        return
    figure = make_subplots(rows=2, cols=1, shared_xaxes=True, vertical_spacing=.12)
    colors = palette()
    for axis, field, label in ((1, 'treated_tonnes', '연간 처리량 (톤)'),
                               (2, 'maintenance_million_krw', '유지관리비 (백만원)')):
        for comparable, name, color in ((True, '시설명·허가일 일치', colors['accent']),
                                         (False, '시설 표기 대조 필요', colors['text_muted'])):
            group = [row for row in rows if row['comparable'] == comparable]
            if group:
                figure.add_trace(go.Scatter(x=[row['year'] for row in group], y=[row[field] for row in group], name=name,
                                            legendgroup=name, showlegend=axis == 1, line=dict(color=color),
                                            mode='lines+markers' if comparable else 'markers',
                                            marker=dict(size=8, symbol='circle' if comparable else 'diamond-open')),
                                 row=axis, col=1)
        figure.update_yaxes(title_text=label, row=axis, col=1)
    figure.update_xaxes(tickmode='array', tickvals=[row['year'] for row in rows])
    figure.update_layout(height=300, legend=dict(orientation='h', y=1.2), margin=dict(l=4, r=8, t=20, b=8))
    st.plotly_chart(style_fig(figure), theme=None, width='stretch', key='cw_cheongju_annual_chart', config={'displayModeBar': False})
    if any(not row['comparable'] for row in rows):
        st.caption(PERMIT_LIMIT)
    st.caption(ANNUAL_LIMIT)
    with st.expander('연도별 금액과 전국 폐기물 원표'):
        st.dataframe(table, hide_index=True, width='stretch',
                     column_config={'출처': st.column_config.LinkColumn(display_text='해당 연도 원표 열기')})


def render(selection=None, *, annual=None, show_summary=True):
    selection = selection or data.default_selection()
    daily_tabs = ['처리량과 굴뚝 농도', '같은 날 비교', '원자료와 해석']
    annual_tab = None
    if annual is None:
        selected, comparison, quality = st.tabs(daily_tabs)
    elif annual['priority']:
        annual_tab, selected, comparison, quality = st.tabs(['연간 비용·처리량', *daily_tabs])
    else:
        selected, comparison, quality, annual_tab = st.tabs([*daily_tabs, '연간 비용·처리량'])
    evidence, tables, summary = review(selection)
    if show_summary:
        st.caption(' '.join(summary))
    if annual_tab is not None:
        with annual_tab:
            _render_annual(annual)
    with selected:
        label = '일별 참고 기간' if annual and annual['priority'] else '조회 기간'
        st.caption(f"{label} {selection['start']} ~ {selection['end']} · {' · '.join(selection['furnaces'])}")
        if any(row['recorded_days'] for row in evidence['coverage']):
            measures = list(data.MEASURES)
            measure = st.selectbox('표시할 오염물질', measures, index=measures.index(selection['measure']),
                                   format_func=lambda key: data.MEASURES[key][0], key='cw_cheongju_'+selection['measure'])
            st.plotly_chart(_figure(evidence['days'], selection['furnaces'], measure), theme=None, width='stretch',
                            key='cw_cheongju_daily_chart', config={'displayModeBar': False})
            st.caption('마름모는 처리량 또는 측정상태를 확인할 날입니다. 농도선의 빈 구간은 기록이 없거나 검토가 필요한 날입니다.')
        else:
            st.caption('공개 자료 범위는 2024년 12월 1일~2025년 3월 31일입니다.')
    with comparison:
        if tables[PAIR_TABLE]:
            st.dataframe(tables[PAIR_TABLE], hide_index=True, width='stretch')
            st.caption('평균은 두 소각로 모두 처리량이 양수이고, 각각 농도 5종 중 하나 이상 양수인 같은 날짜만 사용합니다. 일별 차이의 중앙값은 2호기 값에서 1호기 값을 뺀 뒤 계산했습니다.')
        else:
            st.caption('같은 날짜의 농도 평균은 두 호기의 유효한 기록이 함께 있어야 계산할 수 있습니다.')
        if tables.get(PAIR_DAYS_TABLE):
            with st.expander('요청한 물질의 날짜별 공표값'):
                st.dataframe(tables[PAIR_DAYS_TABLE], hide_index=True, width='stretch', height=164)
    with quality:
        st.dataframe(tables[COVERAGE_TABLE], hide_index=True, width='stretch')
        if tables[DAILY_TABLE]:
            with st.expander('날짜별 공표 수치와 상태'):
                rows = tables[DAILY_TABLE]
                st.dataframe(rows, hide_index=True, width='stretch', height=238)
                buffer = StringIO(newline='')
                writer = csv.DictWriter(buffer, list(rows[0]))
                writer.writeheader()
                writer.writerows(rows)
                st.download_button('선택 기간 일별 CSV', buffer.getvalue().encode('utf-8-sig'),
                                   'cheongju-furnace-days.csv', 'text/csv', on_click='ignore')
        st.caption('공개 파일 248행을 날짜와 소각로로 맞춰 같은 값이 반복된 37행을 정리했습니다. 2024년 12월에는 2호기 기록이 없습니다.')
        st.caption(LIMIT)
        st.link_button('공공데이터포털 원자료와 과거 파일', data.SOURCE)


def render_catalog(daily=None, annual=None):
    render(daily, annual=annual or dict(years=list(YEARS), priority=False))
