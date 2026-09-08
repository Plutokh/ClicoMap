"""Two-policy local scenario workspace with explicit missing-calibration state."""
from dataclasses import asdict
from datetime import date
import json

import pandas as pd
import plotly.express as px
import streamlit as st

from pipeline.common import PROCESSED, boundaries
from pipeline.spatial import weight_matrix
from scenarios.regional import PolicyScenario, simulate_regional, vehicle_share

LABELS = {'ev_transition': '전기차 전환', 'industrial_control': '대형 사업장 배출저감'}


@st.cache_data(ttl=60)
def load_inputs():
    geo = boundaries()
    capss_path, edges_path = PROCESSED / 'capss_sector_yearly.parquet', PROCESSED / 'spatial_edges.parquet'
    capss = pd.read_parquet(capss_path) if capss_path.exists() else None
    edges = pd.read_parquet(edges_path) if edges_path.exists() else None
    weather_path = PROCESSED / 'weather_sgg_daily.parquet'
    weather = pd.read_parquet(weather_path) if weather_path.exists() else None
    return geo, capss, edges, weather


def render():
    st.subheader('시군구별 전기차 · 사업장 정책')
    geo, capss, edges, weather = load_inputs()
    st.info('현재 결과는 CAPSS 배출량과 입력 가정에 기반합니다. 정책 실적·기상으로 검증한 PM2.5 감응계수는 아직 없습니다.')
    if capss is None or edges is None:
        st.warning('먼저 데이터 준비가 필요합니다: python -m clicomap.pipeline capss / spatial')
        return
    codes = geo.sgg_code.tolist()
    names = dict(zip(codes, geo.sido_name + ' ' + geo.sgg_short_name))
    st.session_state.setdefault('regional_policies', [])
    specs = st.session_state.regional_policies
    with st.form('regional_policy_form'):
        a, b = st.columns([1, 2])
        policy_type = a.selectbox('정책 종류', list(LABELS), format_func=LABELS.get)
        selected = b.multiselect('정책 대상 시군구 (여러 지역 선택 가능)', codes, format_func=names.get,
                                 default=[codes[0]])
        a, b, c = st.columns(3)
        start = a.date_input('시행 시작일', date(2024, 1, 1))
        end = b.date_input('시행 종료일', date(2024, 12, 31))
        ramp = c.number_input('도입 지연·확대 기간 (개월)', 0, 12, 0)
        reduction = st.slider('전기차 전환율 / 사업장 감축률 (%)', 0.0, 100.0, 20.0)
        coverage = st.slider('해당 정책이 적용되는 부문 배출량 비중 (%)', 0.0, 100.0, 100.0,
                             help='사업장 정책은 실제 대상 시설의 부문 배출 비중이 필요합니다. 100%는 부문 전체를 대상으로 한다는 가정입니다.')
        efficiency = st.slider('전환·감축 실현율 (%)', 0.0, 100.0, 100.0,
                               help='전기차는 대체되는 내연기관 배기배출 비중을 가정합니다. 타이어·도로 비산먼지는 제거되지 않습니다.')
        st.caption('두 정책 이외의 정책은 아직 지원하지 않습니다. 전기차는 도입 종료 뒤 보급 효과를 유지하며, 사업장 감축은 설정된 시행 기간에만 적용됩니다.')
        if st.form_submit_button('정책 추가', type='primary'):
            scenario = PolicyScenario(policy_type, tuple(selected), str(start), str(end), reduction,
                                      coverage / 100, efficiency / 100, int(ramp))
            try:
                scenario.validate(codes)
                specs.append(asdict(scenario))
            except ValueError as exc:
                st.error(str(exc))
    with st.expander('출고 대수에서 전환율 계산'):
        n = st.number_input('대체 전기차 대수', min_value=0, value=0)
        denominator = st.number_input('동일 지역·차종의 내연기관 등록대수', min_value=0, value=0)
        if denominator:
            try:
                st.write(f'위 정책 입력에 사용할 전환율: {vehicle_share(n, denominator):.3f}%')
            except ValueError as exc:
                st.error(str(exc))
        st.caption('등록지와 실제 운행지역은 다를 수 있으므로 차량 수만으로 배출변화가 확정되지는 않습니다.')
    if not specs:
        st.caption('정책을 추가하면 대상지 배출변화·주변 영향과 월별 변화를 확인할 수 있습니다.')
        return
    st.dataframe(pd.DataFrame(specs).assign(policy_type=lambda f: f.policy_type.map(LABELS)), hide_index=True)
    if st.button('정책 모두 초기화'):
        st.session_state.regional_policies = []
        st.rerun()
    a, b, c = st.columns(3)
    base_year = a.selectbox('CAPSS 기준연도', sorted(capss.year.unique(), reverse=True))
    when = b.date_input('영향을 확인할 날짜', date(2024, 7, 1))
    pollutant = c.selectbox('감축 대상 물질', ['NOx', 'SOx', 'PM2.5', 'VOC', 'NH3'])
    sensitivity = None
    max_km, decay_km, spill_ratio = 180.0, 70.0, 0.35
    with st.expander('공간확산·PM2.5 변환 가정'):
        max_km = st.slider('영향 최대 거리 (km)', 10.0, 500.0, 180.0)
        decay_km = st.slider('거리 감쇠 길이 (km)', 10.0, 200.0, 70.0)
        spill_ratio = st.slider('주변 PM 파급 비율 (가정)', 0.0, 1.0, 0.35)
        if st.checkbox('감응계수를 직접 가정해 ΔPM2.5 계산'):
            low = st.number_input('낮은 감응계수 (µg/m³ / t·yr⁻¹)', min_value=0.0, value=0.0, format='%.6f')
            mid = st.number_input('기준 감응계수', min_value=0.0, value=0.0, format='%.6f')
            high = st.number_input('높은 감응계수', min_value=0.0, value=0.0, format='%.6f')
            sensitivity = (low, mid, high)
            st.warning('직접 입력한 감응계수입니다. 결과 범위는 가정의 범위이며 신뢰구간이나 검증된 정책효과가 아닙니다.')
    policies = [PolicyScenario(**s) for s in specs]
    wind = None if weather is None else weather[weather.date.eq(pd.Timestamp(when))]
    try:
        transport = weight_matrix(edges, codes, wind, max_km, decay_km)
        result = simulate_regional(capss, edges, codes, policies, when, base_year, pollutant,
                                   wind, sensitivity, spill_ratio, max_km, decay_km, transport)
    except ValueError as exc:
        st.error(str(exc))
        return
    result['sgg_name'] = result.sgg_code.map(names)
    st.caption(f'기준 배출: CAPSS {base_year}년 · 바람 대체 {int(result.weather_fallback.sum())}/{len(result)}개 지역 · source→receptor 방향 가중치')
    layers = {'배출 변화 (t/년)': 'delta_emission_tpy', '주변 배출 영향 지표 (t/년)': 'neighbor_emission_exposure_tpy',
              '기상 대체 여부': 'weather_fallback'}
    if sensitivity is not None:
        layers.update({'직접 ΔPM2.5': 'direct_pm25', '주변 ΔPM2.5': 'spillover_pm25', '합계 ΔPM2.5': 'delta_pm25'})
    layer = st.radio('지도 표시', list(layers), horizontal=True)
    column = layers[layer]
    view = result.copy()
    view['weather_fallback'] = view.weather_fallback.astype(int)
    fig = px.choropleth_map(view, geojson=json.loads(geo.to_json()), locations='sgg_code',
                            featureidkey='properties.sgg_code', color=column, hover_name='sgg_name',
                            map_style='white-bg', center={'lat': 36.3, 'lon': 127.8}, zoom=5.4,
                            color_continuous_scale='Blues_r', height=500)
    st.plotly_chart(fig, width='stretch')
    if sensitivity is None:
        st.caption('ΔPM2.5는 감응계수 미확보로 계산하지 않았습니다. 주변 배출 영향 지표는 수용지역의 실제 배출량이 아닙니다.')
    st.dataframe(result[['sgg_name', 'delta_emission_tpy', 'direct_pm25', 'spillover_pm25', 'delta_pm25',
                         'delta_pm25_low', 'delta_pm25_high', 'weather_fallback', 'result_status']], hide_index=True)
    timeline_start = min(pd.Timestamp(p.start_date) for p in policies)
    timeline_end = max(pd.Timestamp(p.end_date) for p in policies)
    months = pd.date_range(timeline_start.to_period('M').start_time, timeline_end.to_period('M').start_time, freq='MS')
    if len(months) > 120:
        st.warning('월별 비교는 120개월 이하의 시나리오에서 제공됩니다.')
    else:
        rows = []
        targets = {c for p in policies for c in p.targets}
        for month in months:
            # Monthly snapshot at month end; transport fixed to the displayed date.
            snapshot = month + pd.offsets.MonthEnd(0)
            monthly = simulate_regional(capss, edges, codes, policies, snapshot, base_year, pollutant,
                                        wind, sensitivity, spill_ratio, max_km, decay_km, transport)
            target_mask = monthly.sgg_code.isin(targets)
            neighbor_mask = ~target_mask & monthly.neighbor_emission_exposure_tpy.ne(0)
            for group, mask in [('대상지 평균', target_mask), ('주변 지역 평균', neighbor_mask), ('전국 단순평균', monthly.sgg_code.notna())]:
                value = 'delta_pm25' if sensitivity is not None else ('neighbor_emission_exposure_tpy' if group == '주변 지역 평균' else 'delta_emission_tpy')
                if sensitivity is None:
                    group += ' · 주변 영향지표' if value == 'neighbor_emission_exposure_tpy' else ' · 직접 배출변화'
                rows.append({'month': snapshot, 'group': group, 'value': monthly.loc[mask, value].mean()})
        timeline = pd.DataFrame(rows)
        st.plotly_chart(px.line(timeline, x='month', y='value', color='group'), width='stretch')
        st.caption('월말 시점 비교이며 월평균이 아닙니다. CAPSS와 공간 가중치는 선택한 기준으로 고정합니다. 전국 수치는 인구 가중 없이 시군구를 동일 가중한 평균입니다.')
        if sensitivity is None:
            st.caption('계수 미입력 시 대상지·전국은 직접 배출변화, 주변은 가중 배출 영향지표를 표시합니다(t/년). 주변 지표는 그 지역의 실제 배출량 변화가 아닙니다.')
    payload = {'schema_version': 1, 'policies': specs, 'base_year': int(base_year), 'evaluation_date': str(when),
               'pollutant': pollutant, 'sensitivity': sensitivity, 'spillover_ratio': spill_ratio,
               'max_km': max_km, 'decay_km': decay_km, 'status': 'assumption_only'}
    st.download_button('시나리오 설정 JSON 저장', json.dumps(payload, ensure_ascii=False, indent=2),
                       'regional_scenario.json', 'application/json')
    st.download_button('시군구 결과 CSV 저장', result.to_csv(index=False).encode('utf-8-sig'),
                       'regional_scenario.csv', 'text/csv')
