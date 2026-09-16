"""Guided policy comparison. Scientific screening contracts remain unchanged."""
from copy import deepcopy
from dataclasses import asdict
from datetime import date
import json

import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from dashboard import theme
from dashboard.map_layer import _selected_sgg_from_event
from dashboard.policy_presentation import (PLAN_LABELS, SPECIES_LABELS, amount_label,
    change_label, policy_description, policy_identity, user_error)
from pipeline.common import PROCESSED, boundaries
from scenarios.regional import PolicyScenario, vehicle_share
from scenarios.assessment import ReferencePathway, simulate_paired, simulate_period

KINDS = {'전기차 전환': ('ev_transition', 'persistent'),
         '사업장 저감시설 도입': ('industrial_control', 'persistent'),
         '사업장 일시 가동제한': ('industrial_control', 'temporary')}


@st.cache_data(ttl=60)
def load_inputs():
    paths = [PROCESSED / name for name in ['capss_sector_yearly.parquet', 'spatial_edges.parquet', 'weather_sgg_daily.parquet']]
    return (boundaries(), *(pd.read_parquet(path) if path.exists() else None for path in paths))


@st.cache_data(max_entries=2, show_spinner=False)
def period_results(*args):
    return simulate_period(*args)


def _error(exc):
    st.error(user_error(exc))
    with st.expander('상세 원인'):
        st.code(str(exc), language=None)


def _queue_edit(package, index):
    st.session_state['_regional_pending_edit'] = (package, index)


def _load_editor():
    pending = st.session_state.pop('_regional_pending_edit', None)
    if pending is None:
        return
    package, index = pending
    spec = st.session_state[package][index]
    kind = next(label for label, pair in KINDS.items() if pair == (spec['policy_type'], spec['effect_mode']))
    values = {'province': '전체 지역', 'targets': list(spec['targets']), 'kind': kind,
              'reduction': float(spec['reduction_pct']), 'start': date.fromisoformat(spec['start_date']),
              'end': date.fromisoformat(spec['end_date']), 'ramp': int(spec.get('ramp_months', 0)),
              'lag': int(spec.get('implementation_lag_months', 0)),
              'coverage': float(spec.get('eligible_fraction', 1)) * 100,
              'efficiency': float(spec.get('efficiency', 1)) * 100,
              'species': list(spec.get('pollutants') or SPECIES_LABELS), 'package': package}
    for name, value in values.items():
        st.session_state[f'rp_{name}'] = value
    st.session_state['regional_editing'] = (package, index)
    if st.session_state.pop('_regional_cancel_edit', False):
        st.session_state.pop('regional_editing', None)


def _remove(package, index):
    st.session_state[package].pop(index)
    st.session_state.pop('regional_editing', None)  # indices shift after deletion
    st.session_state['regional_notice'] = '정책을 삭제했습니다. 결과 비교에서 다시 계산해 주세요.'


def _copy_to_reference(index):
    spec = deepcopy(st.session_state.regional_policies[index])
    reference = st.session_state.regional_reference_policies
    if policy_identity(spec) not in {policy_identity(s) for s in reference}:
        reference.append(spec)
        st.session_state['regional_notice'] = '비교 기준에 복사했습니다. 이제 새 정책 계획을 수정해 추가 효과를 비교하세요.'
    else:
        st.session_state['regional_notice'] = '비교 기준에 이미 같은 정책이 있습니다. 중복 추가하지 않았습니다.'


def _clear_plans():
    for package in PLAN_LABELS:
        st.session_state[package] = []
    st.session_state.pop('regional_editing', None)
    st.session_state['regional_notice'] = '두 계획을 비웠습니다. 원본 자료는 변경하지 않았습니다.'


def _render_plans(names):
    for package, label in PLAN_LABELS.items():
        records = st.session_state[package]
        with st.expander(f'{label} · {len(records)}개 정책', expanded=bool(records)):
            if not records:
                st.caption('추가 조치 없음. 기준 배출자료에 이미 반영된 정책은 그대로 포함됩니다.')
            for index, spec in enumerate(records):
                st.markdown(f'**{policy_description(spec, names)}**')
                ending = '도입 후 효과 유지' if spec['effect_mode'] == 'persistent' else '운영 종료 후 해제'
                st.caption(f'{spec["start_date"]} ~ {spec["end_date"]} · {ending}')
                species = ', '.join(spec.get('pollutants') or SPECIES_LABELS)
                st.caption(f'{species} · 적용 비중 {spec.get("eligible_fraction", 1):.0%} · 실현율 {spec.get("efficiency", 1):.0%}')
                a, b, c = st.columns([1, 1, 1.6])
                a.button('수정', key=f'edit_{package}_{index}', on_click=_queue_edit, args=(package, index), width='stretch')
                b.button('삭제', key=f'delete_{package}_{index}', on_click=_remove, args=(package, index), width='stretch')
                if package == 'regional_policies':
                    c.button('기준에 복사', key=f'copy_{index}', on_click=_copy_to_reference, args=(index,), width='stretch',
                             help='같은 정책을 비교 기준에도 넣습니다. 이후 새 계획만 수정하면 추가 효과를 볼 수 있습니다.')
    if any(st.session_state[p] for p in PLAN_LABELS):
        with st.expander('계획 초기화'):
            confirm = st.checkbox('입력한 두 계획을 모두 비우겠습니다', key='rp_confirm_reset')
            st.button('두 계획 모두 비우기', disabled=not confirm, on_click=_clear_plans)


def _editor(geo, codes, names, when, base_year):
    editing = st.session_state.get('regional_editing')
    packages = ['regional_policies']
    if st.session_state.get('pw_b_enabled'):
        packages.append('regional_policies_b')
    if st.session_state.get('pw_reference_mode') == 'planned':
        packages.append('regional_reference_policies')
    if st.session_state.get('rp_package') not in packages:
        st.session_state['rp_package'] = packages[0]
    package = st.selectbox('편집할 계획', packages, format_func=PLAN_LABELS.get, key='rp_package')
    st.markdown('**정책을 적용할 지역**')
    province = st.selectbox('시·도', ['전체 지역', *geo.sido_name.drop_duplicates().tolist()], key='rp_province')
    available = codes if province == '전체 지역' else geo.loc[geo.sido_name.eq(province), 'sgg_code'].tolist()
    if 'rp_targets' in st.session_state and any(code not in available for code in st.session_state.rp_targets):
        st.session_state.rp_targets = [code for code in st.session_state.rp_targets if code in available]
    selected = st.multiselect('정책을 적용할 시군구', available, format_func=names.get,
                              default=None if 'rp_targets' in st.session_state else [available[0]],
                              key='rp_targets', placeholder='지역 이름으로 검색하세요')
    st.caption('여러 지역을 함께 선택할 수 있습니다. 지역마다 다른 정책은 하나씩 추가하세요.')
    st.markdown('**대책과 규모**')
    kind = st.selectbox('정책 종류', list(KINDS), key='rp_kind')
    policy_type, effect = KINDS[kind]
    is_ev = policy_type == 'ev_transition'
    st.caption('내연기관 차량 일부를 전기차로 대체하는 상황입니다.' if is_ev else
               ('저감시설 도입 뒤 효과가 유지되는 상황입니다.' if effect == 'persistent' else '지정한 기간 동안만 배출을 줄이는 상황입니다.'))
    reduction = st.slider('전기차로 바꿀 비율 (%)' if is_ev else '대상 배출량을 줄일 비율 (%)',
                           0.0, 100.0, 0.0, key='rp_reduction')
    st.caption('같은 비율의 배기배출 감소를 가정합니다. 실제 보급률·권장 목표가 아닙니다.' if is_ev
               else '에너지산업 연소·제조업 연소·생산공정의 후보 부문 합계입니다. 특정 시설의 실제 감축률은 아닙니다.')
    coverage = st.slider('부문 배출량 중 정책 대상 비중 (%)', 0.0, 100.0, 0.0, key='rp_coverage')
    st.caption('대상 비중은 감축률과 다릅니다. 확인한 대상의 배출 비중을 입력하거나 가정임을 아래에 기록하세요.')
    with st.expander('기간 · 물질 · 실현율', expanded=editing is not None):
        start = st.date_input('정책 시작일', date(when.year, 1, 1), key='rp_start')
        end = st.date_input('신규 도입 종료일' if effect == 'persistent' else '운영 종료일', date(when.year, 12, 31), key='rp_end')
        if effect == 'persistent':
            st.caption('신규 도입이 끝나도 도입된 차량·시설의 효과는 남습니다. 퇴출·노후화는 아직 계산하지 않습니다.')
        a, b = st.columns(2)
        lag = a.number_input('가동 지연 (개월)', 0, 60, 0, key='rp_lag', help='실제 효과가 시작되기까지의 기간')
        ramp = b.number_input('점진적 확대 (개월)', 0, 60, 0, key='rp_ramp', help='실제 가동부터 목표 비율까지 늘어나는 기간')
        affected = st.multiselect('직접 줄이는 배출물질', list(SPECIES_LABELS), default=['NOx'], format_func=SPECIES_LABELS.get, key='rp_species')
        efficiency = st.slider('감축 실현율 (%)', 0.0, 100.0, 100.0, key='rp_efficiency')
        st.caption('최종 감축 비율 = 설정 비율 × 대상 비중 × 실현율 × 확대 정도. 중첩 정책은 남은 배출량에 차례로 적용하는 가정입니다.')
        if is_ev:
            st.caption('타이어·도로 먼지와 추가 전력생산 배출은 별도입니다. 전기차가 모든 배출을 없애지는 않습니다.')
            with st.expander('차량 대수로 전환율 알아보기'):
                count = st.number_input('대체할 차량 수', min_value=0, value=0)
                total = st.number_input('같은 지역·차종의 내연기관 차량 수', min_value=0, value=0)
                if total:
                    try:
                        st.write(f'위 비율 입력에 사용할 값: {vehicle_share(count, total):.2f}%')
                    except ValueError:
                        st.warning('대체 차량 수는 전체 내연기관 차량 수보다 클 수 없습니다.')
    draft = PolicyScenario(policy_type, tuple(selected), str(start), str(end), reduction,
                            coverage / 100, efficiency / 100, int(ramp), effect, int(lag), tuple(affected))
    st.caption(f'{start:%Y.%m.%d} 시작 · {len(selected)}개 지역 · {PLAN_LABELS[package]}에 {"수정" if editing else "추가"}')
    if editing:
        st.info('정책 수정 중 · 저장 후 결과 비교에서 다시 계산해 주세요.')
    if st.button('정책 수정 저장' if editing else '계획에 정책 추가', width='stretch', key='rp_submit'):
        try:
            draft.validate(codes)
            if reduction <= 0 or coverage <= 0:
                st.error('감축 비율과 정책 대상 비중을 0보다 크게 입력해 주세요. 추가 대책이 없으면 빈 계획으로 비교할 수 있습니다.')
                return
            if draft.effective_start().year <= base_year:
                raise ValueError('Policy commissioning would double-counting historical controls')
            candidate = asdict(draft)
            destination = st.session_state[package]
            duplicates = [s for i, s in enumerate(destination) if not editing or (package, i) != tuple(editing)]
            if policy_identity(candidate) in {policy_identity(s) for s in duplicates}:
                raise ValueError('Duplicate identical measure')
            if editing:
                old_package, index = editing
                if old_package == package:
                    destination[index] = candidate
                else:
                    st.session_state[old_package].pop(index)
                    destination.append(candidate)
            else:
                destination.append(candidate)
            st.session_state.pop('regional_editing', None)
            st.session_state['regional_notice'] = '정책을 계획에 저장했습니다. 결과 비교에서 계산해 주세요.'
            st.rerun()
        except ValueError as exc:
            _error(exc)
    if editing and st.button('수정 취소', width='stretch'):
        st.session_state['_regional_pending_edit'] = editing
        st.session_state['_regional_cancel_edit'] = True
        st.session_state.pop('regional_editing', None)
        st.rerun()
    st.caption('정책을 추가하거나 수정 저장한 뒤, 결과 비교에서 계산하세요. 저장 전 입력은 계획 파일에 포함되지 않습니다.')
    pending = editing is not None or (reduction > 0 and coverage > 0 and
        policy_identity(asdict(draft)) not in {policy_identity(s) for s in st.session_state[package]})
    if pending:
        st.caption('아직 저장하지 않은 정책 입력입니다. 계획에 추가하거나 수정 저장해 주세요.')
    return pending


def _model_settings(capss):
    with st.expander('분석 설정 · 전문가용'):
        base_year = st.selectbox('기준 배출자료 연도', sorted(capss.year.unique(), reverse=True), key='rp_base_year')
        st.caption('CAPSS는 국가 배출량 통계입니다. 이미 포함된 과거 정책을 다시 감축으로 넣지 않습니다.')
        activity = st.number_input('공통 활동량 연 증감률 (%)', -30.0, 30.0, 0.0)
        factor = st.number_input('공통 잔여 배출계수 연 증감률 (%)', -30.0, 30.0, 0.0)
        st.caption('0%는 기준 배출량 유지 가정입니다. 미래의 현행정책 전망이 완성됐다는 뜻은 아닙니다.')
        background = st.text_input('공유 외부 조건 이름', 'shared_East_Asia_boundary_unquantified')
        max_km = st.slider('영향 최대 거리 (km)', 10.0, 500.0, 180.0)
        decay_km = st.slider('거리 감쇠 길이 (km)', 10.0, 200.0, 70.0)
        spill = st.slider('주변 농도 반응 비율 (가정)', 0.0, 1.0, 0.35)
        sensitivity = None
        if st.checkbox('연구용: 농도 변환계수를 직접 입력', key='rp_manual_pm'):
            st.warning('검증된 농도 예측이 아닙니다. 입력 범위는 신뢰구간이 아닙니다.')
            low = st.number_input('낮은 계수', min_value=0.0, value=0.0, format='%.6f')
            mid = st.number_input('기준 계수', min_value=0.0, value=0.0, format='%.6f')
            high = st.number_input('높은 계수', min_value=0.0, value=0.0, format='%.6f')
            st.caption('단위: µg/m³ ÷ (t/년). 물질·계절별 화학 반응은 아직 반영하지 않습니다.')
            sensitivity = (low, mid, high)
    return int(base_year), ReferencePathway(activity, factor), background, max_km, decay_km, spill, sensitivity


def _map_selection(key):
    code = _selected_sgg_from_event(st.session_state.get(key))
    if code:
        st.session_state['rp_detail_region'] = code


def _map(geo, frame, column, label, empty=False):
    limit = max(float(frame[column].abs().max()), 1e-6) if not empty else 1
    fig = px.choropleth_map(frame, geojson=json.loads(geo.to_json()), locations='sgg_code',
                            featureidkey='properties.sgg_code', color=column, hover_name='sgg_name',
                            custom_data=['sgg_code'], map_style='white-bg',
                            center={'lat': 36.2, 'lon': 127.8}, zoom=5.35, height=440,
                            color_continuous_scale=['#328bbc', '#293544' if theme.is_dark() else '#edf1f4', '#c76539'], range_color=(-limit, limit),
                            labels={column: label})
    fig.update_traces(marker_line_width=.6, marker_line_color='#536579' if theme.is_dark() else '#bdc8ce',
                      hovertemplate='%{hovertext}<extra></extra>' if empty else
                      '%{hovertext}<br>' + label + ': %{z:,.3g}<extra></extra>')
    theme.style_fig(fig)
    if not empty:
        selected = geo[geo.sgg_code.isin(frame.loc[frame.targeted, 'sgg_code'])].to_crs(4326)
        points = selected.geometry.representative_point()
        fig.add_trace(go.Scattermap(lat=points.y, lon=points.x, mode='markers',
                                    marker=dict(size=9, color='#176e87' if not theme.is_dark() else '#7ccdec'),
                                    customdata=[[code] for code in selected.sgg_code],
                                    text=selected.sgg_code.map(frame.set_index('sgg_code').sgg_name),
                                    hovertemplate='%{text}<br>정책 입력 지역<extra></extra>', showlegend=False))
    fig.update_layout(margin=dict(l=0, r=0, t=0, b=0), coloraxis_showscale=not empty,
                      coloraxis_colorbar=dict(title='', thickness=10, len=.65), clickmode='event+select')
    if empty:
        st.plotly_chart(fig, width='stretch', config={'displayModeBar': False, 'scrollZoom': False})
    else:
        key = f'rp_map_{column}'
        st.plotly_chart(fig, width='stretch', key=key, on_select=lambda: _map_selection(key),
                        selection_mode='points', config={'displayModeBar': False, 'scrollZoom': False})


def _empty(geo, codes, names, when):
    st.subheader('3. 결과를 확인하세요')
    st.markdown('### 첫 정책을 만들어 보세요')
    st.write('지역과 정책을 고른 뒤 **이 정책으로 비교하기**를 누르면 해당 지역의 배출 변화와 주변 영향이 지도에 표시됩니다.')
    if st.button(f'{names[codes[0]]} · 전기차 20% 예제로 시작', key='rp_example'):
        spec = PolicyScenario('ev_transition', (codes[0],), f'{when.year}-01-01', f'{when.year}-12-31', 20, pollutants=('NOx',))
        st.session_state.regional_policies.append(asdict(spec))
        st.session_state['regional_notice'] = '사용법을 위한 가정 예제를 추가했습니다. 실제 정책이나 권장 감축률이 아닙니다.'
        st.rerun()
    st.caption('예제는 사용법 확인용입니다. 실제 정책·예측값을 불러오지 않습니다.')
    view = pd.DataFrame({'sgg_code': codes, 'sgg_name': [names[c] for c in codes], 'empty': 0})
    _map(geo, view, 'empty', '', empty=True)
    st.caption('정책 입력 전 · 회색은 미계산 상태이며 오염도가 낮다는 뜻이 아닙니다.')


def _detail(result, names, sensitivity):
    codes = result.sgg_code.tolist()
    options = result.sort_values('targeted', ascending=False, kind='stable').sgg_code.tolist()
    if st.session_state.get('rp_detail_region') not in codes:
        st.session_state['rp_detail_region'] = options[0]
    code = st.selectbox('지역별 결과 찾아보기', options, format_func=names.get, key='rp_detail_region')
    row = result.set_index('sgg_code').loc[code]
    a, b = st.columns(2)
    a.metric('비교 기준 배출량', amount_label(row.reference_emission_tpy))
    b.metric('새 계획 배출량', amount_label(row.scenario_emission_tpy))
    st.write(f'**해당 지역 배출: {change_label(row.delta_emission_tpy)}**')
    if not row.reference_inventory_complete:
        st.caption('일부 부문 자료가 없어 전체 배출량은 표시하지 않았습니다. 확인 가능한 정책 대상 부문의 변화만 계산했습니다.')
    if not row.targeted:
        st.caption('이 지역에는 직접 입력한 정책이 없습니다. 다른 지역에서 발생한 변화의 영향은 아래 지표로 구분합니다.')
    st.caption(f'주변에서 오는 영향지표 변화: {row.neighbor_emission_exposure_tpy:+,.3g} t/년 상당 · 실제 지역 배출량이나 농도가 아닙니다.')
    if sensitivity is not None:
        st.write(f'수동 계수에 따른 농도 변화: {change_label(row.delta_pm25, "µg/m³")}')


def _period(capss, edges, codes, policies, references, when, settings, pollutant, weather):
    base_year, pathway, background, max_km, decay_km, spill, sensitivity = settings
    st.write('선택한 기간의 날짜별 계산을 평균합니다.')
    if not st.checkbox('기간별 변화 계산하기', key='rp_period_enabled'):
        st.caption('필요할 때 켜세요. 일별 결과와 월별 평균을 저장할 수 있습니다.')
        return None
    a, b = st.columns(2)
    start = a.date_input('평가 시작일', pd.Timestamp(when).replace(day=1).date(), key='rp_period_start')
    end = b.date_input('평가 종료일', (pd.Timestamp(when) + pd.offsets.MonthEnd(0)).date(), key='rp_period_end')
    try:
        with st.spinner('날짜별로 두 계획을 비교하고 있습니다…'):
            daily, monthly = period_results(capss, edges, codes, policies, str(start), str(end), base_year, pollutant,
                                             references, pathway, weather, sensitivity, spill, max_km, decay_km, background)
    except ValueError as exc:
        _error(exc)
        return None
    value = 'delta_pm25' if sensitivity is not None else 'delta_emission_tpy'
    title = '수동 가정 농도 변화 (µg/m³)' if sensitivity is not None else f'{pollutant} 배출 변화 (t/년 상당)'
    summaries = []
    for group, mask in [('정책 대상 지역 평균', monthly.targeted), ('전국 지역 단순평균', monthly.sgg_code.notna())]:
        part = monthly.loc[mask].groupby('month')[value].mean().reset_index()
        part['month'] = part.month.dt.strftime('%Y-%m')
        summaries.append(part.assign(group=group))
    chart = px.line(pd.concat(summaries), x='month', y=value, color='group', markers=True,
                    labels={'month': '평가 월', value: title, 'group': ''}, color_discrete_sequence=['#1a7a9a', '#bd754a'])
    chart.update_layout(legend=dict(orientation='h', y=1.15), margin=dict(l=0, r=0, t=35, b=0))
    chart.update_xaxes(type='category')  # A single month must not become a millisecond time axis.
    st.plotly_chart(theme.style_fig(chart), width='stretch')
    st.caption('실제 일별 계산의 평균입니다. 일부 월만 선택하면 해당 일수만 평균합니다. 전국값은 지역 단순평균이며 인구 가중 평균이나 전국 총량이 아닙니다.')
    st.caption(f'바람 대체 {daily.weather_fallback.mean():.1%} · 최대 366일 · 배출 일변동 자료가 없어 연간 배출률을 365/366일로 균등 배분합니다.')
    if sensitivity is not None:
        st.caption('농도 범위는 같은 수동 계수를 모든 날짜에 적용한 가정 범위이며 신뢰구간이 아닙니다.')
    a, b = st.columns(2)
    a.download_button('일별 결과 CSV', daily.to_csv(index=False).encode('utf-8-sig'), 'paired_daily.csv', 'text/csv', width='stretch')
    b.download_button('월별 평균 CSV', monthly.to_csv(index=False).encode('utf-8-sig'), 'paired_monthly.csv', 'text/csv', width='stretch')
    return {'start': str(start), 'end': str(end)}


def _results(geo, capss, edges, weather, codes, names, when, pollutant, settings):
    base_year, pathway, background, max_km, decay_km, spill, sensitivity = settings
    specs, ref_specs = st.session_state.regional_policies, st.session_state.regional_reference_policies
    if not specs and not ref_specs:
        _empty(geo, codes, names, when)
        return
    policies, references = [PolicyScenario(**s) for s in specs], [PolicyScenario(**s) for s in ref_specs]
    wind = None if weather is None else weather.loc[pd.to_datetime(weather.date).eq(pd.Timestamp(when))]
    st.subheader('3. 무엇이 달라지나요?')
    try:
        result = simulate_paired(capss, edges, codes, policies, when, base_year, pollutant, references,
                                 pathway, wind, sensitivity, spill, max_km, decay_km, background)
    except ValueError as exc:
        _error(exc)
        return
    result['sgg_name'] = result.sgg_code.map(names)
    st.caption(f'{when:%Y년 %m월 %d일} 기준 · 새 정책 계획 − 비교 기준 계획 · {pollutant}')
    st.warning('가정 기반 비교입니다. 배출량 변화는 계산하지만, 검증된 미세먼지 농도 예측은 아직 제공하지 않습니다.')
    a, b, c = st.columns([1, 1.5, 1.4])
    a.metric('정책 대상 지역', f'{int(result.targeted.sum())}곳')
    b.metric(f'{pollutant} 총 배출 변화', change_label(result.delta_emission_tpy.sum()))
    c.metric('미세먼지 농도 예측', '계산 준비 중' if sensitivity is None else '수동 가정 모드')
    st.caption('t/년은 선택한 날의 배출률이 1년 유지될 때의 양입니다. 하루 배출량이나 실제 감축 실적은 아닙니다.')
    fallback = int(result.weather_fallback.sum())
    st.caption(f'국가 배출자료 {base_year}년 · 바람 대체 {fallback}/{len(result)}곳 · 국외 유입량 미추정')
    if fallback:
        st.caption('바람 자료가 없거나 무풍·방향 조건상 계산이 어려운 지역은 거리만으로 주변 영향을 계산했습니다.')
    if result.legacy_all_pollutant_assumption.any():
        st.warning('이전 입력 중 배출물질을 지정하지 않은 정책이 있습니다. 정책 수정을 눌러 적용 물질을 확인해 주세요.')
    relevant = [p for p in [*policies, *references] if p.pollutants is None or pollutant in p.pollutants]
    if not relevant:
        st.info('선택한 배출물질을 줄이는 정책이 없습니다. 결과 물질을 바꾸거나 정책의 적용 물질을 수정하세요.')
    elif all(p.fraction(when) == 0 for p in relevant):
        st.info('확인 날짜에는 효과가 시작되지 않았거나 임시 운영이 끝났습니다. 정책 기간 또는 확인 날짜를 바꿔 보세요.')
    elif np.allclose(result.delta_emission_tpy, 0):
        st.info('두 계획의 배출량이 같습니다. 기준에도 동일한 정책을 넣었다면 추가 변화가 0인 것이 맞습니다.')
    map_tab, period_tab, data_tab = st.tabs(['지도 · 지역별 결과', '기간별 변화', '상세 자료 · 저장'],
                                           key='rp_result_tabs', on_change='rerun')
    with map_tab:
        layers = {'해당 지역 배출 변화': ('delta_emission_tpy', f'{pollutant} 배출 변화 (t/년 상당)'),
                  '주변으로 퍼지는 영향': ('neighbor_emission_exposure_tpy', '주변 영향지표 (t/년 상당)')}
        if sensitivity is not None:
            layers['농도 변화 · 수동 가정'] = ('delta_pm25', '가정 농도 변화 (µg/m³)')
        # A manual-PM layer may disappear when the assumption is turned off.
        if st.session_state.get('rp_map_layer') not in layers:
            st.session_state['rp_map_layer'] = next(iter(layers))
        layer = st.radio('지도에서 볼 결과', list(layers), horizontal=True, key='rp_map_layer')
        column, label = layers[layer]
        if column == 'neighbor_emission_exposure_tpy':
            st.info('다른 지역의 배출 변화가 이 지역에 얼마나 연결되는지 보는 지표입니다. 실제 이동 질량이나 농도가 아닙니다.')
        st.caption('파랑: 감소 · 주황: 증가 · 옅은 색: 변화가 작음 · 점: 정책 입력 지역. 지도나 아래 검색에서 지역을 고르세요.')
        _map(geo, result, column, label)
        _detail(result, names, sensitivity)
    with period_tab:
        window = _period(capss, edges, codes, policies, references, when, settings, pollutant, weather)
    with data_tab:
        columns = {'sgg_name': '시군구', 'reference_emission_tpy': '비교 기준 (t/년)',
                   'scenario_emission_tpy': '새 계획 (t/년)', 'delta_emission_tpy': '배출 변화 (t/년)',
                   'neighbor_emission_exposure_tpy': '주변 영향지표 (t/년 상당)'}
        if sensitivity is not None:
            columns.update({'delta_pm25': '가정 농도 변화 (µg/m³)', 'delta_pm25_low': '가정 범위 하한', 'delta_pm25_high': '가정 범위 상한'})
        display = result[list(columns)].rename(columns=columns)
        display['바람 계산'] = np.where(result.weather_fallback, '거리로 대체', '입력 바람 사용')
        st.dataframe(display, hide_index=True, width='stretch')
        st.caption('빈칸은 자료 부족 또는 미계산입니다. CSV에는 원래 필드명·단위·가정 상태를 함께 보존합니다.')
        payload = {'schema_version': 3, 'policies': specs, 'reference_policies': ref_specs,
                   'reference_pathway': asdict(pathway), 'base_year': base_year, 'evaluation_date': str(when),
                   'evaluation_period': window, 'calendar_timezone': 'Asia/Seoul',
                   'pollutant': pollutant, 'sensitivity': sensitivity, 'spillover_ratio': spill,
                   'max_km': max_km, 'decay_km': decay_km, 'status': 'assumption_only',
                   'comparison': 'policy_package_minus_reference_package', 'background_case': background,
                   'background_mode': 'shared_external_boundary_not_quantified',
                   'temporal_allocation': 'uniform_annual_rate_no_activity_profile',
                   'response_model': 'uncalibrated_distance_wind_screening'}
        a, b = st.columns(2)
        a.download_button('지역별 결과 CSV', result.to_csv(index=False).encode('utf-8-sig'), 'regional_scenario.csv', 'text/csv', width='stretch')
        b.download_button('비교 설정 JSON', json.dumps(payload, ensure_ascii=False, indent=2), 'regional_scenario.json', 'application/json', width='stretch')
        st.caption('JSON은 현재 설정의 기록입니다. 화면에서 다시 불러오는 기능은 아직 없습니다.')
    with st.expander('이 결과를 어디까지 믿어도 되나요?'):
        st.markdown('**지금 가능한 것**: 같은 조건에서 두 계획의 배출 변화와 지역 간 영향지표 비교.\n\n'
                    '**아직 안 되는 것**: 정확한 PM2.5 농도 예측, 국외 유입량 계산, 건강·비용 편익 산출.\n\n'
                    '관측 농도의 전후 차이를 정책효과로 보지 않습니다. 날씨와 외부 조건을 양쪽에 같게 두지만, '
                    '현재 외부 조건 이름은 기록용이고 국외 유입량을 계산하지는 않습니다. '
                    '수동 농도 계수도 화학수송모델로 검증된 반응계수를 대신하지 못합니다.')


def render():
    geo, capss, edges, weather = load_inputs()
    st.markdown('<div class="policy-eyebrow">지역 정책 비교</div>', unsafe_allow_html=True)
    st.title('우리 동네의 변화, 이웃 지역까지')
    st.write('전기차 전환과 사업장 배출저감 정책을 만들고, 비교 기준보다 무엇이 달라지는지 살펴보세요.')
    if capss is None or edges is None or capss.empty or edges.empty:
        st.info('아직 비교에 필요한 지역 배출자료가 준비되지 않았습니다. 임의의 예측값을 표시하지 않습니다.')
        with st.expander('자료 준비 방법', expanded=True):
            st.write('CAPSS 배출량과 시군구 경계의 공간 연결 자료를 먼저 준비해 주세요.')
            st.code('python -m clicomap.pipeline capss\npython -m clicomap.pipeline spatial', language='bash')
        return
    codes = geo.sgg_code.tolist()
    names = dict(zip(codes, geo.sido_name + ' ' + geo.sgg_short_name))
    for package in PLAN_LABELS:
        st.session_state.setdefault(package, [])
        for spec in st.session_state[package]:
            spec.setdefault('effect_mode', 'temporary' if spec['policy_type'] == 'industrial_control' else 'persistent')
    _load_editor()
    notice = st.session_state.pop('regional_notice', None)
    if notice:
        st.success(notice)
    left, right = st.columns([1, 1.9], gap='large')
    with left:
        with st.container(border=True, key='policy_editor_card'):
            editor_slot = st.container()
            evaluation_slot = st.container()
            settings = _model_settings(capss)
            base_year = settings[0]
            first, last = date(base_year + 1, 1, 1), date(base_year + 5, 12, 31)
            if 'rp_when' in st.session_state and not first <= st.session_state.rp_when <= last:
                st.session_state.rp_when = min(max(st.session_state.rp_when, first), last)
            with evaluation_slot:
                st.markdown('**결과 확인 조건**')
                when = st.date_input('변화를 확인할 날짜', min(max(date.today(), first), last),
                                     min_value=first, max_value=last, key='rp_when',
                                     help='미래 기상 예측이 아닙니다. 날짜별 기상이 없으면 거리 가중치로 대체합니다.')
                pollutant = st.selectbox('결과에서 비교할 배출물질', list(SPECIES_LABELS), format_func=SPECIES_LABELS.get, key='rp_pollutant',
                                         help='NOx 등은 미세먼지 생성에 영향을 주는 물질입니다. 배출량(t/년)과 농도(µg/m³)는 다릅니다.')
            with editor_slot:
                _editor(geo, codes, names, when, base_year)
        _render_plans(names)
    with right:
        with st.container(border=True, key='policy_result_card'):
            _results(geo, capss, edges, weather, codes, names, when, pollutant, settings)
