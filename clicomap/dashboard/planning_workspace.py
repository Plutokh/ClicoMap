"""A region-first workflow over the existing emission engine and bounded research curve."""
from copy import deepcopy
from datetime import date, datetime, timedelta, timezone
import json

import numpy as np
import pandas as pd
import plotly.express as px
import streamlit as st

from dashboard import regional_policy as regional, theme
from dashboard.plan_document import (active_reference, dumps, evaluation_window, fingerprint,
    is_stale, make_document, new_draft, parse_document, period_label, report_html,
    research_comparisons, snapshot, validate_draft)
from dashboard.policy_presentation import SPECIES_LABELS, change_label, policy_description
from pipeline.common import DATA, PROCESSED, boundaries
from scenarios.assessment import ReferencePathway, simulate_paired
from scenarios.regional import PolicyScenario, POLLUTANTS
from scenarios.response_curve import RegionalResponseCurve

MODES = {'research': '농도 변화 비교 · 연구용', 'emissions': '지역별 배출 계획'}
PACKAGES = {'reference': 'regional_reference_policies', 'A': 'regional_policies', 'B': 'regional_policies_b'}
CURVE_PATH = PROCESSED / 'lassocmaq_pilot_v2' / 'response_bundle.json'
EMISSION_CONDITIONS = [
    'CAPSS 재고에 이미 반영된 과거 정책은 추가 감축으로 등록하지 않습니다.',
    '기준과 A/B는 같은 재고·활동량 경로·기상·외부 조건을 공유합니다.',
    '배출률(t/년 상당)을 날짜별로 계산한 뒤 평가기간 평균을 표시합니다. 실제 감축 실적이 아닙니다.',
    '날짜별 바람 자료가 없으면 거리 가중치를 사용합니다. 국외 유입량은 정량 추정하지 않습니다.',
    '주변 영향지표는 다른 지역의 배출 변화와의 연결 정도이며 이동 질량이나 PM2.5 농도가 아닙니다.',
    '물질·지역·기간에 맞는 농도 반응 모델이 없어 PM2.5 농도 변화는 미산출입니다.',
]


@st.cache_data(show_spinner=False)
def geography():
    return boundaries()


def load_curve():
    return RegionalResponseCurve.load(CURVE_PATH) if CURVE_PATH.exists() else None


def data_versions(workflow, curve):
    if workflow == 'research':
        return {'response_model': curve.bundle['bundle_id'], 'bundle_sha256': fingerprint(curve.bundle),
                'boundary_sha256': curve.bundle['geography']['boundary_sha256'],
                'validation': 'same_emulator_interpolation_only', 'production_enabled': False}
    result = {'response_model': 'uncalibrated_distance_wind_screening', 'ui_calculation_contract': 1}
    # Cached reads and the snapshot use the same file revision, never merely a year label.
    for path in [DATA / 'static' / 'sgg.geojson', *(PROCESSED / p for p in
                 ('capss_sector_yearly.parquet', 'spatial_edges.parquet', 'weather_sgg_daily.parquet'))]:
        result[path.name] = f'{path.stat().st_size}:{path.stat().st_mtime_ns}' if path.exists() else 'missing'
    return result


def observed_context(revision):
    path = PROCESSED / 'pm25_sgg_daily.parquet'
    if not path.exists():
        return pd.DataFrame()
    # Reuse the map's cached observations so reference values follow the same display rule.
    from utils.data_loader import load_pm25_historical
    return load_pm25_historical().rename(columns={'valid_days': 'days'})


def _context(draft, geo, capss=None):
    with st.expander('관측 현황 · 자료 기준 확인'):
        path = PROCESSED / 'pm25_sgg_daily.parquet'
        annual = observed_context(path.stat().st_mtime_ns if path.exists() else None)
        if annual.empty:
            st.caption('현황을 보여줄 실측 자료가 없습니다. 정책 입력과 비교는 계속할 수 있습니다.')
        else:
            latest = int(annual.year.max())
            region = draft['region']
            selected = annual[annual.year.eq(latest) & (annual.sgg_code.str.startswith(region) if draft['workflow'] == 'research' else annual.sgg_code.eq(region))]
            valid = selected.pm25.notna()
            if valid.any():
                st.write(f'**{latest}년 관측 PM2.5: {selected.pm25.mean():.1f} µg/m³**')
                st.caption(f'AirKorea 실측 · 관측값이 있는 시군구 {valid.sum()}/{len(selected)}곳 · 각 지역은 보유 관측일 평균, 시도값은 이 지역들의 단순평균')
                partial = int((valid & selected.coverage.lt(.75)).sum())
                if partial:
                    st.caption(f'유효 관측일이 연간 일수의 75% 미만인 시군구 {partial}곳도 포함합니다.')
            else:
                st.caption(f'{latest}년에는 이 지역의 유효 관측값이 없습니다.')
        if draft['workflow'] == 'research':
            st.caption('농도 변화 계산은 공개 모형의 2015년 배출재고·2017년 기상 조건입니다. 위 관측 현황에 변화량을 더해 미래 농도로 표시하지 않습니다.')
        elif capss is not None:
            column = POLLUTANTS[draft['pollutant']]
            part = capss[capss.year.eq(draft['base_year']) & capss.sgg_code.eq(draft['region'])]
            if column in part and part[column].notna().any():
                major = part.sort_values(column, ascending=False).iloc[0]
                st.write(f'주요 배출 부문 · {major.sector}: {major[column]:,.1f} t/년 ({draft["pollutant"]}, {draft["base_year"]}년 CAPSS)')
            else:
                st.caption('선택 지역·물질의 부문별 배출자료가 없습니다.')
            st.caption('관측연도, 배출재고 기준연도, 평가연도는 서로 다릅니다. 평가연도의 실제 날씨나 농도를 예보하지 않습니다.')


def _set_from_draft(draft):
    # Run before widgets are instantiated; invalid imports never reach this mutation.
    for key in list(st.session_state):
        if key.startswith(('pw_', 'rp_')) and key not in ('pw_upload',):
            del st.session_state[key]
    for key, value in draft.items():
        st.session_state[f'pw_{key}'] = deepcopy(value)
    st.session_state['pw_mode'] = draft['workflow']
    for key, package in PACKAGES.items():
        st.session_state[package] = deepcopy(draft['plans'][key])
    for key, value in draft['reductions'].items():
        st.session_state[f'pw_rate_{key}'] = float(value)
    st.session_state['rp_targets'] = [draft['region']] if draft['workflow'] == 'emissions' else []
    st.session_state.pop('regional_editing', None)
    st.session_state.pop('_regional_pending_edit', None)


def _initialize(mode, geo, curve, base_year):
    docs = st.session_state.setdefault('planning_documents', {})
    if mode not in docs:
        region = '44' if mode == 'research' and curve else geo.sgg_code.iloc[0]
        docs[mode] = make_document(new_draft(mode, region, base_year))
    if st.session_state.get('planning_loaded_mode') != mode or 'pw_name' not in st.session_state:
        _set_from_draft(docs[mode]['draft'])
        st.session_state['planning_loaded_mode'] = mode
    return docs[mode]


def _copy_plan(source, target):
    if st.session_state.pw_mode == 'research':
        st.session_state[f'pw_rate_{target}'] = st.session_state.get(f'pw_rate_{source}', 0.) if source != 'reference' or st.session_state.pw_reference_mode == 'planned' else 0.
    else:
        specs = st.session_state[PACKAGES[source]] if source != 'reference' or st.session_state.pw_reference_mode == 'planned' else []
        st.session_state[PACKAGES[target]] = deepcopy(specs)
    if target == 'B':
        st.session_state['pw_b_enabled'] = True
    st.session_state.pop('regional_editing', None)
    st.session_state['regional_notice'] = f'{"기준" if source == "reference" else source + "안"}을 복사해 {target}안을 만들었습니다. 기존 조치를 유지한 상태에서 규모를 수정하세요.'


def _reset_editor(region):
    st.session_state['rp_province'] = '전체 지역'
    st.session_state['rp_targets'] = [region]
    st.session_state['rp_reduction'] = 0.
    st.session_state['rp_coverage'] = 0.
    st.session_state['rp_start'] = date(st.session_state.pw_year, 1, 1)
    st.session_state['rp_end'] = date(st.session_state.pw_year, 12, 31)
    st.session_state.pop('regional_editing', None)


def _import_panel(geo, curve):
    with st.expander('저장한 계획 불러오기'):
        uploaded = st.file_uploader('계획 JSON 파일', type=['json'], key='pw_upload',
                                    help='v4 계획 또는 이전 v3 설정 파일. 파일 선택만으로 현재 계획을 바꾸지 않습니다.')
        st.caption('불러오면 이 비교 유형의 현재 입력을 대체합니다. 필요한 계획은 먼저 상단의 계획 파일 저장으로 내려받으세요.')
        if st.button('파일 확인 후 불러오기', disabled=uploaded is None, key='pw_import'):
            try:
                receptors = curve.bundle['receptor_ids'] if curve else geo.sgg_code.str[:2].unique().tolist()
                document, legacy = parse_document(uploaded.getvalue(), geo.sgg_code.tolist(), receptors)
                mode = document['draft']['workflow']
                st.session_state.setdefault('planning_documents', {})[mode] = document
                st.session_state['planning_pending_import'] = mode
                st.session_state['planning_import_notice'] = ('이전 v3 설정을 변환했습니다. ' if legacy else '계획을 불러왔습니다. ') + '입력과 자료 버전을 확인하고 다시 계산해 주세요. 저장된 결과는 이전 기록으로 보존합니다.'
                st.rerun()
            except (ValueError, UnicodeError) as exc:
                st.error(f'{exc} 현재 계획은 유지했습니다.')


def _research_inputs(draft):
    st.subheader('2. 비교할 대안 구성')
    st.caption('감축 대상은 충청남도 전체 Industry 배출 묶음입니다. 결과 지역을 바꿔도 감축 대상은 이동하지 않습니다.')
    if draft['reference_mode'] == 'planned':
        st.number_input('기준 계획 감축률 (%)', 0., 30., step=1., key='pw_rate_reference')
        st.caption('기준과 대안의 감축률은 모두 원모형 재고 대비 누적 비율입니다.')
    st.number_input('A안 감축률 (%)', 0., 30., step=1., key='pw_rate_A')
    if st.session_state.pw_b_enabled:
        st.number_input('B안 감축률 (%)', 0., 30., step=1., key='pw_rate_B')
    st.caption('지원 범위 0~30% · 권장 감축률은 제공하지 않습니다. 0%는 추가 감축 없음입니다.')
    with st.expander('감축률 입력 예시'):
        st.write('기준 10%, A안 20%는 원모형 재고에서 각각 10%, 20%를 줄인 두 상태를 비교합니다. 기준에서 추가로 20%를 줄인다는 뜻이 아닙니다.')


def _copy_controls(draft):
    a, b = st.columns(2)
    with a:
        has_a = bool(st.session_state.get('pw_rate_A', 0)) if draft['workflow'] == 'research' else bool(st.session_state.regional_policies)
        if has_a:
            with st.expander('기준으로 A안 다시 만들기'):
                st.caption('A안의 현재 입력이 기준 계획의 복사본으로 바뀝니다.')
                st.button('A안을 기준으로 교체', on_click=_copy_plan, args=('reference', 'A'), key='pw_copy_reference')
        else:
            st.button('기준에서 A안 만들기', on_click=_copy_plan, args=('reference', 'A'), width='stretch', key='pw_copy_reference')
    with b:
        if st.session_state.pw_b_enabled:
            with st.expander('B안 관리'):
                st.caption('복사하면 현재 B안이 A안의 복사본으로 바뀝니다.')
                st.button('A안으로 B안 교체', on_click=_copy_plan, args=('A', 'B'), key='pw_copy_b')
                st.button('B안 비교에서 제외', key='pw_hide_b', on_click=lambda: st.session_state.update(pw_b_enabled=False))
        else:
            st.button('A안 복사해 B안 만들기', on_click=_copy_plan, args=('A', 'B'), width='stretch', key='pw_copy_b')


def _plans(draft, names):
    for key in ('reference', 'A', 'B'):
        if key == 'B' and not draft['b_enabled']:
            continue
        if key == 'reference' and draft['reference_mode'] == 'none':
            continue
        package = PACKAGES[key]
        records = st.session_state[package]
        with st.expander(f'{"기준 계획" if key == "reference" else key + "안"} · 저장된 정책 {len(records)}개', expanded=bool(records)):
            if not records:
                st.caption('추가 조치 없음 · 기준 재고에 포함된 과거 정책은 유지합니다.')
            for index, spec in enumerate(records):
                st.write(f'**{policy_description(spec, names)}**')
                st.caption(f'{spec["start_date"]} ~ {spec["end_date"]} · 대상 {spec.get("eligible_fraction", 1):.0%} · 실현율 {spec.get("efficiency", 1):.0%} · {", ".join(spec.get("pollutants") or SPECIES_LABELS)}')
                if spec.get('pollutants') is None:
                    st.warning('이전 파일에 적용 물질이 지정되지 않아 모든 물질 감축으로 가정합니다. 수정에서 실제 대상 물질을 선택해 주세요.')
                a, b = st.columns(2)
                a.button('수정', key=f'edit_{package}_{index}', on_click=regional._queue_edit, args=(package, index), width='stretch')
                b.button('삭제', key=f'delete_{package}_{index}', on_click=regional._remove, args=(package, index), width='stretch')
    if draft['reference_mode'] == 'planned':
        st.caption('A/B는 독립적인 전체 계획입니다. 기준 변경이 A/B에 자동 적용되지는 않습니다. 유지할 조치는 기준에서 다시 복사하거나 해당 안에서 수정하세요.')


def _emission_settings(draft, capss):
    with st.expander('배출자료 · 공통 조건 · 전문가 설정'):
        st.selectbox('배출재고 기준연도', sorted(map(int, capss.year.unique()), reverse=True), key='pw_base_year')
        st.number_input('공통 활동량 연 증감률 (%)', -30., 30., key='pw_activity')
        st.number_input('공통 잔여 배출계수 연 증감률 (%)', -30., 30., key='pw_factor')
        st.caption('0%는 재고 유지 가정입니다. 검증된 미래 전망이 아닙니다.')
        st.text_input('공통 외부 조건 이름', key='pw_background')
        st.slider('영향 최대 거리 (km)', 10., 500., key='pw_max_km')
        st.slider('거리 감쇠 길이 (km)', 10., 200., key='pw_decay_km')
        if draft['sensitivity'] is not None:
            st.caption('이전 파일의 수동 농도계수는 입력 기록에 보존했습니다. 이 화면은 검증되지 않은 수동 농도를 보고 결과로 제공하지 않습니다.')


@st.cache_data(show_spinner=False, max_entries=8)
def calculate_emissions(draft_json, versions_json, _capss, _edges, _weather, codes):
    d = json.loads(draft_json)
    start, end = evaluation_window(d)
    references = [PolicyScenario(**s) for s in active_reference(d)]
    records = []
    for plan in ('A', 'B') if d['b_enabled'] else ('A',):
        policies = [PolicyScenario(**s) for s in d['plans'][plan]]
        pathway = ReferencePathway(d['activity'], d['factor'])
        has_weather = _weather is not None and pd.to_datetime(_weather.date).between(start, end).any()
        if not has_weather:
            # Exact grouping, not end-of-year sampling: with distance-only transport,
            # the existing engine depends only on year and every policy's daily fraction.
            # Enumerate ALL days so temporary policies, ramps and leap days are retained.
            groups = {}
            for day in pd.date_range(start, end):
                key = (day.year, *(p.fraction(day) for p in [*references, *policies]))
                if key not in groups:
                    groups[key] = [day, 0]
                groups[key][1] += 1
            blocks = []
            for day, days in groups.values():
                block = simulate_paired(_capss, _edges, codes, policies, day, d['base_year'],
                    d['pollutant'], references, pathway, None, None, d['spill'], d['max_km'],
                    d['decay_km'], d['background'])
                blocks.append(block.assign(evaluated_days=days))
            daily = pd.concat(blocks, ignore_index=True)
        else:
            daily, _ = regional.period_results(_capss, _edges, codes, policies, start, end, d['base_year'],
                d['pollutant'], references, pathway, _weather,
                None, d['spill'], d['max_km'], d['decay_km'], d['background'])
            daily['evaluated_days'] = 1
        columns = ['reference_emission_tpy', 'scenario_emission_tpy', 'delta_emission_tpy', 'neighbor_emission_exposure_tpy']
        totals = daily.groupby('sgg_code').evaluated_days.sum()
        weighted = daily[columns].mul(daily.evaluated_days, axis=0)
        summary = weighted.groupby(daily.sgg_code).sum(min_count=1).div(totals, axis=0)
        # Never hide missing daily baselines inside a partial period average.
        counts = daily.groupby('sgg_code')[columns].count()
        summary = summary.where(counts.eq(daily.groupby('sgg_code').size(), axis=0))
        summary['weather_fallback_fraction'] = (daily.weather_fallback * daily.evaluated_days).groupby(daily.sgg_code).sum() / totals
        summary['targeted'] = daily.groupby('sgg_code').targeted.max()
        summary['region'] = summary.index
        summary['plan'] = plan
        summary['delta_pm25'] = np.nan
        summary['concentration_status'] = '이 지역·정책·기간의 농도 반응 모델 미지원'
        summary['result_status'] = 'assumption_only'
        summary['policy_effect_validated'] = False
        records.extend(json.loads(summary.to_json(orient='records', double_precision=15)))
    return records


def _local_results(calculation, names):
    d = calculation['input']
    research = d['workflow'] == 'research'
    local = [r for r in calculation['records'] if r['region'] == d['region']]
    st.markdown(f'### {names.get(d["region"], d["region"])}의 변화')
    calculated_at = datetime.fromisoformat(calculation['calculated_at']).astimezone(timezone(timedelta(hours=9)))
    st.caption(f'{period_label(d)} · 각 대안 − 기준 계획 · 마지막 계산 {calculated_at:%Y-%m-%d %H:%M} KST')
    columns = st.columns(max(len(local), 1))
    key, unit = ('delta_pm25', 'µg/m³') if research else ('delta_emission_tpy', 't/년 상당')
    for col, row in zip(columns, local):
        col.metric(f'{row["plan"]}안 · {"PM2.5 농도" if research else d["pollutant"] + " 배출"}',
                   change_label(np.nan if row[key] is None else row[key], unit))
    if len(local) == 2:
        delta = local[1][key] - local[0][key] if all(r[key] is not None for r in local) else None
        if delta is None:
            st.info('자료가 부족해 두 안의 차이를 산출할 수 없습니다.')
        elif abs(delta) < 1e-9:
            st.info('A안과 B안의 결과가 같습니다. 서로 다른 규모나 대책으로 수정한 뒤 다시 계산해 보세요.')
        elif research and abs(delta) < max(r['guard'] for r in local):
            st.info(f'우열 판단 어려움 · B안 − A안은 {change_label(delta, unit)}입니다. 설계상 차이 구별 기준 {max(r["guard"] for r in local):g} µg/m³보다 작습니다.')
        else:
            st.write(f'B안은 A안보다 {change_label(delta, unit)}입니다.')
            if research:
                st.caption('설계상 차이 기준을 넘는 모형 결과입니다. 실제 정책 우열의 검증을 뜻하지 않습니다.')
    elif local and local[0][key] == 0:
        st.info('기준 대비 변화가 없습니다. 같은 계획인지, 정책 시행 전·종료 후인지 확인해 보세요.' if not research else '기준과 A안의 감축률이 같아 추가 변화가 0입니다.')
    if research:
        st.caption('물질별 배출 변화: 미산출 · 이 곡선은 산업 배출 묶음의 비율만 지원합니다. 절대 기준농도와 완전한 연평균도 제공하지 않습니다.')
    else:
        st.info('이 조건의 PM2.5 농도 변화는 아직 산출할 수 없습니다. 배출 변화·주변 영향지표·계획 저장을 이용할 수 있습니다.')
        for row in local:
            st.caption(f'{row["plan"]}안 · 내 지역의 주변 영향지표: {change_label(row["neighbor_emission_exposure_tpy"], "t/년 상당")} · 거리 가중치 대체일 비율 {row["weather_fallback_fraction"]:.0%}')
        st.caption('다른 지역의 정책을 선택해도 내 지역 결과를 먼저 보여줍니다. 직접 배출 변화 0과 주변 영향은 서로 다릅니다.')


def _result_details(calculation, names, geo):
    d = calculation['input']
    research = d['workflow'] == 'research'
    frame = pd.DataFrame(calculation['records'])
    frame['지역'] = frame.region.map(names)
    with st.expander('다른 지역의 변화 · 지도 · 상세 표'):
        if st.session_state.get('pw_detail_plan') not in frame.plan.unique():
            st.session_state['pw_detail_plan'] = 'A'
        plan = st.radio('자세히 볼 대안', list(frame.plan.unique()), format_func=lambda v: v + '안', horizontal=True, key='pw_detail_plan')
        part = frame[frame.plan.eq(plan)].copy()
        if research:
            chart = px.bar(part, x='delta_pm25', y='지역', orientation='h',
                           labels={'delta_pm25': '기준 대비 PM2.5 변화 (µg/m³)'}, height=500,
                           color_discrete_sequence=[theme.palette()['accent']])
            chart.update_layout(margin=dict(l=0, r=0, t=0, b=0), yaxis=dict(autorange='reversed'))
            st.plotly_chart(theme.style_fig(chart), width='stretch')
            display = part[['지역', 'delta_pm25', 'guard']].rename(columns={'delta_pm25': '농도 변화 (µg/m³)', 'guard': '설계상 차이 구별 기준 (µg/m³)'})
            st.caption('17개 시도 경계의 면적 가중 평균입니다. 인구 가중 노출이나 시군구별 결과가 아닙니다.')
        else:
            layers = {'직접 배출 변화': ('delta_emission_tpy', '배출 변화 (t/년 상당)'),
                      '주변 영향지표': ('neighbor_emission_exposure_tpy', '주변 영향지표 (t/년 상당)')}
            layer = st.radio('지도에서 볼 결과', list(layers), horizontal=True, key='pw_map_layer')
            field, label = layers[layer]
            part['sgg_code'] = part.region
            part['sgg_name'] = part['지역']
            regional._map(geo, part, field, label)
            st.caption('파랑: 감소 · 주황: 증가 · 옅은 색: 작은 변화 · 점: 정책 적용 지역')
            if st.session_state.get('rp_detail_region') not in part.region.tolist():
                st.session_state['rp_detail_region'] = d['region']
            selected = st.selectbox('지역별 결과 찾아보기', part.region.tolist(), format_func=names.get, key='rp_detail_region')
            row = part.set_index('region').loc[selected]
            st.write(f'**{names[selected]} · {change_label(row.delta_emission_tpy, "t/년 상당")}**')
            st.caption(f'이 지역에 연결된 주변 영향지표: {change_label(row.neighbor_emission_exposure_tpy, "t/년 상당")}')
            display = part[['지역', 'reference_emission_tpy', 'scenario_emission_tpy', 'delta_emission_tpy', 'neighbor_emission_exposure_tpy']].rename(columns={
                'reference_emission_tpy': '기준 (t/년 상당)', 'scenario_emission_tpy': f'{plan}안 (t/년 상당)',
                'delta_emission_tpy': '배출 변화 (t/년 상당)', 'neighbor_emission_exposure_tpy': '주변 영향지표 (t/년 상당)'})
        st.dataframe(display, hide_index=True, width='stretch')
        st.caption('빈칸은 미산출 또는 자료 부족입니다. 감소는 음수, 증가는 양수입니다.')
    with st.expander('계산에 사용한 입력 · 적용 조건'):
        for condition in calculation['conditions']:
            st.write('• ' + condition)
        if research:
            st.caption('같은 공개 축약모형의 보류 시나리오로 보간을 검수했습니다. 실측 정책효과·원 CMAQ 독립 검증·신뢰구간은 아닙니다.')
        st.json({'입력': d, '자료·모델 버전': calculation['versions']}, expanded=False)


def _calculate_panel(draft, document, versions, names, geo, curve, inputs, editor_pending=False):
    st.subheader('3. 결과 비교 · 저장')
    calculation = document.get('calculation')
    imported = st.session_state.get('planning_imported_mode') == draft['workflow']
    stale = is_stale(calculation, draft, versions) or imported
    calculation_status = st.empty()
    if stale and calculation:
        calculation_status.warning('설정이 변경되었거나 불러온 기록입니다. 아래는 이전 계산 결과입니다. 다시 계산해 현재 계획에 반영하세요.')
    else:
        st.caption('기준과 대안을 같은 조건에서 계산합니다. 정책 편집 중이면 먼저 수정 저장해 주세요.')
    if editor_pending:
        st.info('저장하지 않은 정책 입력이 있습니다. 정책 입력에서 추가·수정 저장한 뒤 계산하세요.')
    if st.button('다시 계산' if calculation else '기준과 대안 비교하기', type='primary', width='stretch', key='pw_calculate',
                 disabled=editor_pending or bool(st.session_state.get('regional_editing'))):
        try:
            validate_draft(draft, geo.sgg_code.tolist(), curve.bundle['receptor_ids'] if curve else [])
            with st.spinner('같은 조건에서 기준과 대안을 계산하고 있습니다…'):
                records = research_comparisons(draft, curve) if draft['workflow'] == 'research' else calculate_emissions(
                    dumps(draft), dumps(versions), *inputs, geo.sgg_code.tolist())
                conditions = curve.bundle['conditions'] if draft['workflow'] == 'research' else EMISSION_CONDITIONS
                calculation = snapshot(draft, versions, records, conditions)
            document['calculation'] = calculation
            st.session_state.pop('planning_imported_mode', None)
            stale = False
            calculation_status.success('계산을 완료했습니다. 현재 입력의 결과를 확인하고 저장하세요.')
        except (ValueError, KeyError) as exc:
            regional._error(exc)
    if calculation is None:
        st.markdown('### 첫 비교를 준비하고 있어요')
        st.write('기준을 확인하고 A안의 규모를 입력한 뒤 비교하세요. A안을 복사하면 B안도 함께 볼 수 있습니다.')
        st.caption('아직 계산하지 않았습니다. 0인 결과나 임의의 예측값을 미리 표시하지 않습니다.')
        return
    if stale:
        st.caption('이전 결과의 지역·기간·입력은 아래 계산 기록을 따릅니다. 현재 편집 내용으로 해석하지 마세요.')
    _local_results(calculation, names)
    a, b = st.columns(2)
    a.download_button('요약 보고서 내려받기', report_html(calculation, names), 'clicomap-summary.html', 'text/html',
                      disabled=stale, width='stretch', key='pw_report')
    export = pd.DataFrame(calculation['records'])
    export['region_name'] = export.region.map(names)
    export['evaluation_period'] = period_label(calculation['input'])
    export['calculated_at'] = calculation['calculated_at']
    export['input_hash'] = calculation['input_hash']
    export['model_version'] = calculation['versions']['response_model']
    export['concentration_unit'] = 'µg/m³'
    export['emission_unit'] = 't/년 상당'
    b.download_button('지역별 결과 CSV', export.to_csv(index=False).encode('utf-8-sig'), 'clicomap-results.csv', 'text/csv',
                      disabled=stale, width='stretch', key='pw_csv')
    st.caption('요약은 브라우저에서 열어 인쇄할 수 있습니다. 계획 JSON에는 입력·계산 결과·자료 버전을 함께 저장합니다.')
    _result_details(calculation, names, geo)


def render():
    geo = geography()
    try:
        curve = load_curve()
        curve_error = None
    except (ValueError, KeyError, OSError) as exc:
        curve, curve_error = None, str(exc)
    pending = st.session_state.pop('planning_pending_import', None)
    if pending:
        _set_from_draft(st.session_state.planning_documents[pending]['draft'])
        st.session_state['planning_loaded_mode'] = pending
        st.session_state['planning_imported_mode'] = pending
    st.markdown('<div class="policy-eyebrow">대책 검토 → 같은 조건의 비교 → 계획 저장</div>', unsafe_allow_html=True)
    st.title('우리 지역의 저감대책 비교')
    st.write('기준 계획에서 대안을 만들고, 우리 지역과 주변 지역의 변화를 확인하세요.')
    # Initialize state before the radio is created, including when switching workflow.
    mode = st.session_state.get('pw_mode', st.session_state.get('planning_active_mode', 'research'))
    document = _initialize(mode, geo, curve, 2023)
    mode = st.radio('비교할 내용', list(MODES), format_func=MODES.get, horizontal=True, key='pw_mode', label_visibility='collapsed')
    if mode != st.session_state.planning_loaded_mode:
        st.rerun()
    st.session_state['planning_active_mode'] = mode
    # Hidden reference/B widgets must not erase their saved inputs on later reruns.
    for key in PACKAGES:
        widget = f'pw_rate_{key}'
        st.session_state[widget] = st.session_state.get(widget, document['draft']['reductions'][key])
    note = st.session_state.pop('planning_import_notice', None) or st.session_state.pop('regional_notice', None)
    if note:
        st.success(note)
    if mode == 'research' and curve is None:
        st.info('연구용 농도 반응 자료가 준비되지 않았습니다. 위의 지역별 배출 계획에서 대책을 구성하고 저장할 수 있습니다.')
        if curve_error:
            with st.expander('자료 확인'):
                st.text(curve_error)
        _import_panel(geo, curve)
        return
    inputs = (None, None, None)
    if mode == 'emissions':
        revision = fingerprint(data_versions(mode, curve))
        if st.session_state.get('planning_input_revision') != revision:
            if hasattr(regional.load_inputs, 'clear'):
                regional.load_inputs.clear()
            st.session_state['planning_input_revision'] = revision
        _, capss, edges, weather = regional.load_inputs()
        if capss is None or edges is None or capss.empty or edges.empty:
            st.info('지역 배출자료가 아직 준비되지 않았습니다. 농도 변화 비교는 위의 연구용 경로에서 이용할 수 있습니다.')
            _import_panel(geo, curve)
            return
        inputs = (capss, edges, weather)
        years = sorted(map(int, capss.year.unique()))
        if st.session_state.pw_base_year not in years:
            st.warning('저장한 배출 기준연도가 현재 자료에 없습니다. 전문가 설정에서 사용 가능한 연도를 확인하세요.')
            st.session_state.pw_base_year = years[-1]
    names = dict(zip(curve.bundle['receptor_ids'], curve.bundle['receptor_names'])) if mode == 'research' else dict(zip(geo.sgg_code, geo.sido_name + ' ' + geo.sgg_short_name))
    draft = deepcopy(document['draft'])
    name_col, save_col = st.columns([3, 1], vertical_alignment='bottom')
    with name_col:
        st.text_input('계획 이름', max_chars=120, key='pw_name')
    save_slot = save_col.empty()
    _import_panel(geo, curve)
    with st.container(border=True, key='planning_context'):
        st.subheader('1. 내 지역과 비교 기준')
        a, b = st.columns(2)
        a.selectbox('결과를 볼 지역', list(names), format_func=names.get, key='pw_region',
                    help='결과를 확인할 지역입니다. 이미 등록한 정책의 적용 지역은 바뀌지 않습니다.')
        b.selectbox('비교 기준', ['none', 'planned'], format_func=lambda v: '추가 대책 없음' if v == 'none' else '예정 계획 유지', key='pw_reference_mode')
        st.caption('추가 대책 없음 = 기준 재고의 과거 정책은 유지. 예정 계획 유지 = 직접 입력한 예정 조치를 기준에 포함.')
        if mode == 'research':
            st.info('지원 범위 · 충남 Industry 배출 묶음 0~30% 감축 → 17개 시도 농도 변화 · 대표 4개월 평균')
            st.caption('공개 모형의 고정 조건입니다. 시군구·개별 시설·NOx 단독 감축, 완전한 연평균과 미래 농도 예보는 지원하지 않습니다.')
        else:
            a, b, c = st.columns([1, 1, 1.3])
            a.selectbox('평가 단위', ['annual', 'custom'], format_func=lambda v: '연평균' if v == 'annual' else '직접 기간 선택', key='pw_period_mode')
            base_year = st.session_state.pw_base_year
            first, last = date(base_year + 1, 1, 1), date(base_year + 5, 12, 31)
            if st.session_state.pw_year not in range(first.year, last.year + 1):
                st.session_state.pw_year = first.year
            b.selectbox('평가연도', list(range(first.year, last.year + 1)), key='pw_year')
            available_species = [p for p, col in POLLUTANTS.items() if col in capss]
            if st.session_state.pw_pollutant not in available_species:
                st.session_state.pw_pollutant = available_species[0]
            c.selectbox('비교할 배출물질', available_species, format_func=SPECIES_LABELS.get, key='pw_pollutant')
            if st.session_state.pw_period_mode == 'custom':
                a, b = st.columns(2)
                start = a.date_input('평가 시작일', date.fromisoformat(st.session_state.pw_start), key='pw_start_date')
                end = b.date_input('평가 종료일', date.fromisoformat(st.session_state.pw_end), key='pw_end_date')
                st.session_state.pw_start, st.session_state.pw_end = str(start), str(end)
            st.caption(f'CAPSS {base_year}년 기준 · 최대 366일 · 평가기간 내 일별 배출률의 평균 · 농도 변화 미지원')
            _emission_settings(draft, capss)
        for key in draft:
            if key not in ('plans', 'reductions'):
                draft[key] = deepcopy(st.session_state.get(f'pw_{key}', draft[key]))
        _context(draft, geo, capss if mode == 'emissions' else None)
    left, right = st.columns([1, 1.45], gap='large')
    editor_pending = False
    with left:
        with st.container(border=True, key='policy_editor_card'):
            if mode == 'research':
                _research_inputs(draft)
            else:
                st.subheader('2. 대책과 적용 규모')
                regional._load_editor()
                if not st.session_state.get('rp_targets'):
                    st.session_state['rp_targets'] = [draft['region']]
                st.button('내 지역에 새 정책 작성', on_click=_reset_editor, args=(draft['region'],), key='pw_use_region')
                editor_pending = regional._editor(geo, geo.sgg_code.tolist(), names, date(draft['year'], 1, 1), draft['base_year'])
            _copy_controls(draft)
            st.text_area('입력 근거 · 주요 가정', max_chars=4000, key='pw_input_note',
                         placeholder='예: 대상 비중의 출처, 아직 확인하지 못한 효율, 비교 목적')
            st.caption('빈 기본값은 권장 목표가 아닙니다. 실제 근거가 없으면 가정임을 남겨 주세요.')
        if mode == 'emissions':
            _plans(draft, names)
    draft['input_note'] = st.session_state.pw_input_note
    draft['plans'] = {key: deepcopy(st.session_state[package]) for key, package in PACKAGES.items()}
    draft['reductions'] = {key: st.session_state.get(f'pw_rate_{key}', 0.) for key in PACKAGES}
    draft['b_enabled'] = st.session_state.pw_b_enabled
    document['draft'] = deepcopy(draft)
    versions = data_versions(mode, curve)
    with right:
        with st.container(border=True, key='policy_result_card'):
            _calculate_panel(draft, document, versions, names, geo, curve, inputs, editor_pending)
    with save_slot.container():
        invalid = None
        try:
            validate_draft(draft, geo.sgg_code.tolist(), curve.bundle['receptor_ids'] if curve else [])
        except (ValueError, TypeError, KeyError) as exc:
            invalid = str(exc)
        st.download_button('계획 파일 저장', dumps(make_document(draft, document.get('calculation'), document['created_at'])),
                           'clicomap-plan.json', 'application/json', key='pw_save', width='stretch', disabled=bool(invalid))
        if invalid:
            st.caption(f'저장 전 확인: {invalid}')
    st.caption('입력은 현재 세션에만 보존됩니다. 다음에 이어서 작업하려면 계획 파일을 저장하세요.')
