"""First-view charts for the main policy and public evidence results."""
import plotly.graph_objects as go
import streamlit as st

from clicomap.reporting.voc import display
from clicomap.reporting.policy_portfolio import UPTAKE_TITLE
from .answer_presentation import is_voc_material_result, render_voc_followup_conditions, VOC_MATERIAL_SIDES
from .theme import palette, style_fig


def result_header(title, actions, *, subtitle=None):
    with st.container(key='cw_result_heading', horizontal=True, horizontal_alignment='distribute',
                      vertical_alignment='center'):
        with st.container(key='cw_result_identity', width='content'):
            st.subheader(title, anchor=False)
            if subtitle:
                st.caption(subtitle)
        actions()


def _voc(result, _review, *, followup=None):
    values = result['document']['result']
    fields = ('contained_voc_kg', 'conditional_air_voc_kg')
    labels = ('함유 VOC', '공기방출 VOC')
    figure = go.Figure()
    for (side, name), color in zip(VOC_MATERIAL_SIDES, ('#8b9bab', palette()['accent'])):
        quantities = [values[side+'_'+field] for field in fields]
        figure.add_bar(name=name, x=labels, y=quantities, marker_color=color,
                       text=[display(value) if value is not None else '' for value in quantities],
                       textposition='outside', cliponaxis=False,
                       hovertemplate='%{x}<br>%{y:,.4~g} kg<extra>'+name+'</extra>')
    figure.update_layout(barmode='group', bargap=.33, bargroupgap=.08,
                         yaxis_title='VOC (kg)', yaxis_rangemode='tozero')
    delta = values['conditional_air_voc_change_kg']
    with st.container(key='cw_voc_overview_summary'):
        if delta is None:
            st.metric('공기방출 VOC', '공기배출분율 필요')
            st.caption('공기방출량을 계산하려면 기존·신규 공기배출분율을 알려주세요.')
        else:
            st.metric('공기방출 VOC '+('감소' if delta>0 else '증가' if delta<0 else '변화'),
                      f'{display(abs(delta))} kg')
        if any(row['판정']=='미충족' for row in result.get('tables', {}).get('명시 목표의 판정', [])):
            st.caption('입력한 VOC 감축 목표 미충족')
        if followup:
            render_voc_followup_conditions(*followup, compact=True)
    with st.container(key='cw_result_chart'):
        _draw(figure, 'cw_voc_overview', height=258)


def _road(result, _review):
    from clicomap.reporting.road_cleaning_study import GROUPS, PAIRS
    from .road_cleaning_study_result import _chart

    rows = result['tables'][PAIRS]
    average = result['tables'][GROUPS][0]
    st.metric('도로 재비산 PM10 전후 평균',
              f"{average['전 평균 (µg/m³)']:g} → {average['후 평균 (µg/m³)']:g} µg/m³")
    _chart(rows)
    st.caption(f'공개 현장 관측 · {len(rows)}구간 · 청소의 효과를 판단하려면 같은 시간대의 대조 구간이 필요합니다.')


def _portfolio(result, review):
    from clicomap.reporting.adaptive_results import build
    from .adaptive_result_board import render_portfolio_summary

    board = build(review)
    focus = next((row for row in board['allocation_rows'] if row['focused']), None)
    effects = [row for row in board['effects'] if row['pollutant']==board['primary']]
    chosen = next((row for row in effects if row['plan_id']==board['focus_id']), {})
    st.caption(f"{board['region']} · {board['period']} · 입력 조건의 순감축 추정")
    if focus and focus['quantities'] is not None:
        render_portfolio_summary(focus, result['document']['request'], board['primary'],
                                 chosen.get('minimum_tonnes'), chosen.get('maximum_tonnes'))
    visible = [row for row in effects if row['minimum_tonnes'] is not None]
    if not visible:
        st.info('비교할 순감축 추정치가 없습니다. 상세에서 필요한 근거를 확인할 수 있습니다.')
        return
    omitted = [row['plan'] for row in effects if row['minimum_tonnes'] is None]
    figure = go.Figure()
    for row in visible:
        minimum, maximum = row['minimum_tonnes'], row['maximum_tonnes']
        values = [minimum] if maximum is None or maximum==minimum else [minimum, maximum]
        figure.add_scatter(x=values, y=[row['plan']]*len(values), mode='lines+markers', name=row['plan'],
                           line=dict(width=5), marker=dict(size=8),
                           hovertemplate='%{y}<br>%{x:,.4~g} t<extra></extra>')
    figure.update_layout(showlegend=False, xaxis_title=board['primary']+' 순감축 추정 (t)')
    figure.update_yaxes(autorange='reversed')
    _draw(figure, 'cw_portfolio_overview', height=max(235, 68+39*len(visible)))
    if omitted:
        st.caption('미산정 대안 · '+', '.join(omitted))


def _capacity(result, review):
    from .compact_review_board import capacity

    capacity(review, summary_only=True)
    if months := review['observations'].get('monthly'):
        st.markdown('### 지역의 월별 PM2.5 관측')
        st.caption('관측은 지역의 과거 추세이며 지원사업에 따른 변화량은 별도입니다.')
        figure = go.Figure(go.Scatter(x=[row['month'] for row in months], y=[row['pm25'] for row in months],
                                      name='실제 관측', mode='lines+markers', connectgaps=False))
        figure.update_yaxes(title='PM2.5 (µg/m³)')
        _draw(figure, 'cw_result_capacity_trend')


def _pathway(result, _review):
    from .policy_pathway_workspace import render_result

    render_result(result, overview_only=True)


def _public_iam(result, _review):
    from .compact_regional_iam import _metrics

    document, figure = result['document'], go.Figure()
    selected = document['context']['selected_region']
    _metrics(document['assessment'], selected)
    for region in document['evidence']['regions']:
        code = region['id']
        if selected not in ('ALL',code):
            continue
        rows = [row for row in document['observations']['monthly'] if row['region'] == code]
        if rows:
            figure.add_scatter(x=[row['month'] for row in rows], y=[row['observed_pm25_ug_m3'] for row in rows],
                               name=region['name'], mode='lines', connectgaps=False)
    if figure.data:
        st.markdown('### 공개 사례의 월별 PM2.5 관측')
        st.caption('2019–2022 공통 관측소의 추세입니다. 지도에 표시한 정책 모의 차이는 별도입니다.')
        figure.update_yaxes(title='PM2.5 (µg/m³)')
        _draw(figure, 'cw_result_public_iam_trend')


def _draw(figure, key, *, height=252):
    figure.update_layout(height=height, margin=dict(l=12,r=20,t=35,b=20),
                         legend=dict(orientation='h', y=1.02, yanchor='bottom'))
    figure.update_xaxes(automargin=True)
    figure.update_yaxes(automargin=True)
    st.plotly_chart(style_fig(figure), key=key, theme=None, width='stretch', config={'displayModeBar':False})


def for_result(result):
    if is_voc_material_result(result):
        return _voc
    if result['kind']=='road_cleaning_study':
        return _road
    if (result['kind']=='portfolio' and result['document'].get('kind')=='municipal_policy_portfolio'
            and result['document'].get('best_ids') and not result.get('tables',{}).get(UPTAKE_TITLE)):
        return _portfolio
    if result['kind']=='capacity':
        return _capacity
    if result['kind']=='pathway':
        return _pathway
    if (result['kind']=='regional_iam' and result['document'].get('context',{}).get('mode')=='public_case'
            and not result['document'].get('sensitivity')):
        return _public_iam
    return None
