"""Show the physical and financial steps behind one calendar calculation."""
import plotly.graph_objects as go
import streamlit as st

from clicomap.reporting.calendar_policy import SHAPES
from clicomap.reporting.calendar_process import build, compare
from clicomap.reporting.fiscal_ledger import LABELS as FUND_LABELS
from clicomap.reporting.policy_portfolio import number
from clicomap.scenarios.emission_inventory import SPECIES

from .adaptive_result_board import _table
from .theme import style_fig


_MODES = {
    'fixed_effect': '지정한 실행 물량으로 지원액과 예산 충족 여부를 계산합니다.',
    'max_reduction': '예산·실행 상한 안에서 우선 물질의 감축이 큰 물량을 찾습니다.',
    'min_cost': '감축 목표를 충족하는 물량의 지원액을 구한 뒤 예산과 대조합니다.',
    'feasibility': '예산과 목표를 충족하는 평가 후보 중 실행 물량을 표시합니다.',
}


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
    left, right = st.columns([1, 2])
    species = tuple(SPECIES)
    pollutant = left.selectbox('물질', species, index=species.index(request['goal'] if request['goal'] in SPECIES else 'NOx'),
                               key=key+'_pollutant')
    case = right.selectbox('활동 조건', scenarios, format_func=lambda value: f'{SHAPES[value["activity_shape"]]} · {value["speed_kmh"]:g}km/h',
                           key=key+'_case')
    try:
        trace = build(doc, plan, case, pollutant)
    except ValueError as exc:
        st.info(str(exc))
        return
    rows = trace['rows']
    summary, details = st.columns([3, 2])
    total = trace['reduction_kg']
    summary.caption(f'준비 {trace["lead_days"]}일 · ' + ('일부 조치의 효과 근거 필요' if total is None else f'기간 합계 {number(total)}kg'))
    with details.popover('계산 단계 보기', width='stretch'):
        periods = {row['month']: row for row in rows}
        first_active = next((i for i, row in enumerate(rows) if row['active_days']), 0)
        month = st.selectbox('확인할 월', list(periods), index=first_active, key=key+'_month')
        _detail(trace, periods[month], doc, plan, pollutant, case['activity_shape'])
    if len(doc['candidates']) > 1:
        comparison = summary.popover('실행안 차이 보기', key=key+'_compare', on_change='rerun')
        if comparison.open:
            with comparison:
                _comparison(doc, plan, case, pollutant, key)
    chart = go.Figure()
    for arm, qty, label in zip(('bus', 'boiler'), trace['quantities'], trace['action_names'], strict=True):
        values = [row[f'{arm}_reduction_kg'] for row in rows]
        if qty and any(value is not None for value in values):
            chart.add_bar(x=[row['month'] for row in rows], y=values, name=label)
    if total is not None:
        chart.add_scatter(x=[row['month'] for row in rows], y=[row['reduction_kg'] for row in rows], name='전체 순감축', mode='lines+markers')
    if chart.data:
        chart.update_layout(height=137, barmode='relative', yaxis_title=f'{pollutant} (kg)', legend=dict(orientation='h', y=1.15),
                            margin=dict(l=5, r=8, t=8, b=4), xaxis=dict(type='category', nticks=6))
        st.plotly_chart(style_fig(chart), theme=None, width='stretch', key=key+'_chart', config={'displayModeBar': False})
    st.caption('모형의 월별 직접 배출 변화 · 관측 농도는 과거 관측 탭에서 확인')
