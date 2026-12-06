"""Inspect one saved plan from public spending to monthly direct emissions."""
from math import fsum

import plotly.graph_objects as go
import streamlit as st

from clicomap.reporting.calendar_policy import SHAPES
from clicomap.reporting.calendar_process import build, compare
from clicomap.reporting.fiscal_ledger import LABELS as FUND_LABELS
from clicomap.reporting.policy_portfolio import number
from clicomap.scenarios.emission_inventory import SPECIES

from .adaptive_result_board import _table
from .theme import palette, style_fig


_MODES = {
    'fixed_effect': '지정한 실행 물량으로 지원액과 예산 충족 여부를 계산합니다.',
    'max_reduction': '예산·실행 상한 안에서 우선 물질의 감축이 큰 물량을 찾습니다.',
    'min_cost': '감축 목표를 충족하는 물량의 지원액을 구한 뒤 예산과 대조합니다.',
    'feasibility': '예산과 목표를 충족하는 평가 후보 중 실행 물량을 표시합니다.',
}

_STEPS = ('예산·실행량', '준비·활동량', '기준·실행안 배출', '농도·건강')


def _spending(trace, doc, plan):
    request = doc['request']
    st.caption(_MODES[request['mode']])
    _table([{'정책': name, '물량 (대)': qty, '대당 예약액 (만원)': rate/10000,
             '지원예약액 (만원)': qty*rate/10000}
            for name, qty, rate in zip(trace['action_names'], trace['quantities'], trace['unit_costs'], strict=True)])
    spent = number(plan['public_cost_krw']/10000)
    cap = request['budget_krw']
    if cap is None:
        st.caption(f'지원예약액 {spent}만원 · 총 공공지원 한도 미입력')
    else:
        delta = cap-plan['public_cost_krw']
        st.caption(f'예산 {number(cap/10000)}만원 → 지원예약액 {spent}만원 · '
                   f'{"잔액" if delta >= 0 else "초과"} {number(abs(delta)/10000)}만원')
    if plan.get('resource_ledger'):
        with st.popover('목적별 재원'):
            _table([{'재원': FUND_LABELS[item['id']], '한도 (원)': item['limit'],
                     '예약액 (원)': item['amount'], '차액 (원)': item['limit']-item['amount']}
                    for item in plan['resource_ledger']])


def _show_figure(figure, unit, key, *, mode='group'):
    figure.update_layout(height=140, barmode=mode, yaxis_title=unit,
                         legend=dict(orientation='h', y=1.04, x=0, font=dict(size=11)),
                         margin=dict(l=8, r=8, t=26, b=26), xaxis=dict(type='category', nticks=6))
    st.plotly_chart(style_fig(figure), theme=None, width='stretch', key=key, config={'displayModeBar': False})


def _activity(trace, key):
    rows = trace['rows']
    dates = [row['month'] for row in rows]
    options = {'가동 일수': ('active_days', '일')}
    if trace['quantities'][0]:
        options['차량 주행거리'] = ('vehicle_km', 'km')
    if trace['quantities'][1]:
        options['보일러 가스'] = ('gas_before_m3', 'm³')
    note, selector = st.columns([3, 2], vertical_alignment='center')
    note.caption(f'준비 {trace["lead_days"]}일 → {trace["active_start"]}부터 적용 · 평가기간 중 가동 {sum(row["active_days"] for row in rows)}일')
    activity = selector.selectbox('활동 항목', options, label_visibility='collapsed', key=key+'_activity')
    field, unit = options[activity]
    colors = palette()
    chart = go.Figure(go.Bar(x=dates, y=[row[field] for row in rows],
                             name='기준' if field == 'gas_before_m3' else activity, marker_color=colors['text_muted']))
    if field == 'gas_before_m3':
        chart.add_bar(x=dates, y=[row['gas_after_m3'] for row in rows], name='교체 후', marker_color=colors['accent'])
    else:
        chart.update_layout(showlegend=False)
    _show_figure(chart, unit, key+'_activity_chart')


def _activity_label(case, quantities):
    bus, boiler = quantities
    timing = [f'차량 {case["speed_kmh"]:g} km/h'] if bus else []
    if boiler:
        timing.append('보일러 연료 '+('월별 비중' if case['activity_shape']=='national_monthly' else '일별 균등'))
    return ' · '.join(timing) or '추가 실행 없음'


def _emission_totals(trace):
    return tuple(fsum(row[field] for row in trace['rows']) for field in ('reference_kg','scenario_kg'))


def render_selected_calculation(result):
    """Trace the same plan, activity case and pollutant currently displayed in the chart."""
    selection = st.session_state.get('cw_calendar_visible_case')
    if not selection or selection[0]!=result['seal']:
        return
    _,plan_id,case_id,pollutant = selection
    doc = result['document']
    plan = next(row for row in doc['candidates'] if row['id']==plan_id)
    case = next(row for row in doc['unit_response']['scenarios'] if row['id']==case_id)
    trace = build(doc,plan,case,pollutant)
    st.markdown('### 결과 화면에서 선택한 활동 조건')
    st.caption(f"차량 {plan['quantities'][0]}대 · 보일러 {plan['quantities'][1]}대 · "+_activity_label(case,plan['quantities']))
    if trace['reduction_kg'] is None:
        st.caption(f'{pollutant} 순감축을 계산하려면 선택한 정책의 배출계수가 필요합니다.')
        return
    before,after = _emission_totals(trace)
    st.write(f"**{pollutant} 순감축** · 기준 {number(before)} kg − 실행안 {number(after)} kg ≈ {number(trace['reduction_kg'])} kg")


def _emissions(trace, pollutant, key):
    rows = trace['rows']
    total = trace['reduction_kg']
    if total is None:
        st.caption(f'{pollutant} · 일부 정책의 계수가 없어 전체 기준·실행안 배출과 순변화를 평가할 수 없습니다.')
    else:
        reference,scenario = _emission_totals(trace)
        effect = '순감축' if total > 0 else '순증가' if total < 0 else '변화'
        st.caption(f'선택 물량의 {pollutant} · 기준 {number(reference)}kg → 실행안 {number(scenario)}kg · {effect} {number(abs(total))}kg')
    chart = go.Figure()
    colors = palette()
    dates = [row['month'] for row in rows]
    if total is not None:
        for field, label, color in [('reference_kg', '기준 배출', colors['text_muted']),
                                    ('scenario_kg', '실행안 배출', colors['accent'])]:
            chart.add_scatter(x=dates, y=[row[field] for row in rows], name=label, mode='lines+markers',
                              line=dict(color=color, dash='dot' if field == 'reference_kg' else 'solid'),
                              connectgaps=False)
    else:
        for arm, qty, label in zip(('bus', 'boiler'), trace['quantities'], trace['action_names'], strict=True):
            values = [row[f'{arm}_reduction_kg'] for row in rows]
            if qty and any(value is not None for value in values):
                chart.add_bar(x=dates, y=values, name=label)
    if chart.data:
        if total is None:
            st.caption('아래는 계수가 있는 정책만 표시한 순감축량입니다.')
        _show_figure(chart, '직접 배출 (kg)' if total is not None else '산정한 순감축 (kg)', key+'_chart', mode='relative')


def _detail(trace, row, doc, plan, pollutant, activity_shape):
    st.markdown('**1. 예산과 실행 물량**')
    request = doc['request']
    st.caption(_MODES[request['mode']])
    if request['budget_krw'] is not None:
        st.caption(f'입력 공공지원 한도 {number(request["budget_krw"])}원')
    _table([{'조치': name, '선택 물량': qty, '대당 지원예약액 (원)': rate, '계획 지원예약액 (원)': qty*rate}
            for name, qty, rate in zip(trace['action_names'], trace['quantities'], trace['unit_costs'], strict=True)])
    st.caption(f'합계 {number(plan["public_cost_krw"])}원 · 전체 사업비와 실제 지급일은 별도 자료로 확인합니다.')
    st.markdown('**2. 준비기간과 월별 활동**')
    st.caption(f'준비 {trace["lead_days"]}일 → {trace["active_start"]}부터 효과 적용 · {row["month"]} 적용 {row["active_days"]}일')
    if trace['quantities'][0]:
        st.caption(f'차량 대당 하루 {number(trace["distance_per_day"])}km → 효과 계산에 쓴 월 주행거리 {number(row["vehicle_km"])}km · '
                   f'{trace["distance_basis"]} · 대당 장치 인정 거리 {number(trace["warranty_km"])}km')
    if trace['quantities'][1]:
        st.caption(f'대당 연간 기준 가스 {number(trace["annual_reference_gas"])}m³ · {SHAPES[activity_shape]} → '
                   f'월 가스 {number(row["gas_before_m3"])} → {number(row["gas_after_m3"])}m³ · '
                   f'같은 열량 기준 효율 {number(100*trace["reference_efficiency"])}% → {number(100*trace["policy_efficiency"])}%')
    st.markdown(f'**3. 배출계수와 {pollutant} 변화**')
    if factor := trace['vehicle_factor']:
        st.caption(f'차량 {trace["vehicle_month"]} 제작 · 도로 계수 {factor[0]:.5g}g/km × 열화 {row["vehicle_aging"]:.4g} · '
                   f'장치 감축률 {trace["vehicle_control"]:.1%} · 계수 {factor[1]}')
    if trace['quantities'][1] and trace['boiler_factors'][0] is not None:
        before, after = trace['boiler_factors']
        basis = 'CAPSS 공통 연료계수 대용' if trace['boiler_proxy'] else '기준·대안 보일러 실험계수 전용'
        st.caption(f'보일러 {before:.5g} → {after:.5g}kg/1,000m³ · {basis}')
    _table([{'조치': name, '기준 (kg)': row[f'{key}_before_kg'], '대안 (kg)': row[f'{key}_after_kg'],
             '순감축 (kg)': row[f'{key}_reduction_kg']} for key, name in zip(('bus', 'boiler'), trace['action_names'], strict=True)])


def _comparison(doc, plan, case, pollutant, key):
    options = {item['id']: item for item in doc['candidates'] if item['id'] != plan['id']}
    reference_id = st.selectbox('기준 실행안', list(options), format_func=lambda item: options[item]['name'], key=key+'_reference')
    reference = options[reference_id]
    try:
        delta = compare(doc, plan, reference, case, pollutant)
    except ValueError as exc:
        st.info(str(exc))
        return
    st.caption(f'기준 실행안 → {plan["name"]} · 같은 일정과 활동 조건 적용')
    reduction = delta['reduction_kg']
    effect = '근거 확인 필요' if reduction is None else f'{number(reduction)}kg'
    st.write(f'지원예약액 차이 **{number(delta["cost_delta"])}원** · {pollutant} 순감축량 차이 **{effect}**')
    _table([{'조치': action['name'], '기준 대수': action['before'], '선택 대수': action['after'],
             '지원예약액 차이 (원)': action['cost_delta']} for action in delta['actions']])
    if plan.get('resource_ledger'):
        ref_funds = {item['id']: item['amount'] for item in reference['resource_ledger']}
        _table([{'재원': FUND_LABELS[item['id']], '한도 (원)': item['limit'], '기준 예약액 (원)': ref_funds[item['id']],
                 '선택 예약액 (원)': item['amount'], '선택안 잔액 (원)': item['limit']-item['amount']}
                for item in plan['resource_ledger']])
    st.caption('차이는 선택안에서 기준 실행안을 뺀 값입니다. 양수 순감축량 차이는 감축이 늘었다는 뜻입니다.')
    _table([{'월': row['month'], '주행거리 차이 (km)': row['vehicle_km'],
             '교체 후 가스 차이 (m³)': row['gas_after_m3'], '차량 순감축 차이 (kg)': row['bus_reduction_kg'],
             '보일러 순감축 차이 (kg)': row['boiler_reduction_kg'], '전체 순감축 차이 (kg)': row['reduction_kg']}
            for row in delta['rows']], height=170)


def render(doc, plan, seal):
    if plan is None:
        st.info('비교할 실행안이 정해지면 월별 활동과 배출 계산을 표시합니다. 실행 대안·목표 탭에서 판정 근거를 확인하세요.')
        return
    request = doc['request']
    scenarios = doc['unit_response']['scenarios']
    key = 'cw_calendar_process_' + seal
    plans = {item['id']: item for item in doc['candidates']}
    def plan_label(plan_id):
        item = plans[plan_id]
        if plan_id == doc.get('diagnostic_plan_id'):
            return '목표 미달 참고안'
        if item['kind'] == 'baseline':
            return '추가 실행 없는 대안'
        return ' · '.join(f'{name} {quantity}대' for name, quantity in zip(('차량', '보일러'), item['quantities']) if quantity)

    def condition_label(settings):
        speed, shape = settings
        labels = [f'{speed:g} km/h'] if speed is not None else []
        if shape is not None:
            labels.append('월별 비중' if shape == 'national_monthly' else '일별 균등')
        return ' · '.join(labels) or '추가 실행 없음'

    with st.container(key='cw_process_toolbar'):
        step_column, settings, details, compare_plan = st.columns([5, 1.45, 1.35, 1.6],
                                                                  vertical_alignment='center', gap='small')
        step = step_column.segmented_control('계산 단계', _STEPS, default=_STEPS[2], required=True,
                                            label_visibility='collapsed', key=key+'_step')
        with settings.popover('표시 설정'):
            selected = st.selectbox('실행안', plans, index=list(plans).index(plan['id']),
                                    format_func=plan_label, key=key+'_plan')
            plan = plans[selected]
            species = tuple(SPECIES)
            pollutant = st.selectbox('물질', species, index=species.index(request['goal'] if request['goal'] in SPECIES else 'NOx'),
                                     key=key+'_pollutant')
            bus, boiler = plan['quantities']
            active_cases = {}
            for scenario in scenarios:
                activity = (scenario['speed_kmh'] if bus else None, scenario['activity_shape'] if boiler else None)
                active_cases.setdefault(activity, scenario)
            condition = st.selectbox('활동 조건', active_cases, format_func=condition_label, key=key+'_case_'+selected,
                                     disabled=len(active_cases)==1)
    case = active_cases[condition]
    try:
        trace = build(doc, plan, case, pollutant)
    except ValueError as exc:
        st.info(str(exc))
        return
    st.session_state['cw_calendar_visible_case'] = (seal,selected,case['id'],pollutant)
    if step != _STEPS[3]:
        with details.popover('월별 계산식'):
            periods = {row['month']: row for row in trace['rows']}
            first_active = next((i for i, row in enumerate(trace['rows']) if row['active_days']), 0)
            month = st.selectbox('확인할 월', list(periods), index=first_active, key=key+'_month')
            _detail(trace, periods[month], doc, plan, pollutant, case['activity_shape'])
        if len(plans) > 1:
            comparison = compare_plan.popover('실행안 차이 보기', key=key+'_compare', on_change='rerun')
            if comparison.open:
                with comparison:
                    _comparison(doc, plan, case, pollutant, key+'_'+selected)
    if step == _STEPS[0]:
        _spending(trace, doc, plan)
    elif step == _STEPS[1]:
        _activity(trace, key+'_'+selected)
    elif step == _STEPS[2]:
        st.caption('그래프의 활동 조건 · '+_activity_label(case,plan['quantities']))
        _emissions(trace, pollutant, key)
    else:
        st.markdown('**산정 범위 · 사업 대상의 직접 배출 변화**')
        st.caption('직접 배출 변화에서 지역 PM2.5 농도를 구하려면 해당 지역·기간·배출 위치에 맞는 대기화학 계산이 필요합니다.')
        st.caption('주민 건강영향은 농도 변화에 인구 노출과 건강 자료를 연결해 계산합니다. 관측 시계열은 「과거 관측」에서 확인하세요.')
