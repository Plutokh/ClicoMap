"""Calculated results, stale-state feedback, charts and downloads."""
from .evidence_notes import caption as evidence_caption
from datetime import datetime, timedelta, timezone
import numpy as np
import pandas as pd
import plotly.express as px
import streamlit as st
from . import policy_editor as editor, policy_map, theme, project_results, planning_navigation as navigation
from .planning_calculation import evaluate_plan
from clicomap.planning.contracts import PlanningInputs
from clicomap.planning.drafts import document_mode, period_label
from clicomap.planning.documents import is_stale
from .policy_presentation import change_label
from clicomap.planning.policy_goals import comparison_basis, GOAL_CONDITION
from clicomap.reporting.industrial_shutdown import cards_html
from clicomap.planning.industrial_shutdown import result_cards
from .planning_guidance import scope_notices, incremental_values, money_label
from clicomap.planning.policy_actions import NOTICE_PREFIX


def _target_notices(calculation, names):
    notices = [c for c in calculation['conditions'] if c.startswith(NOTICE_PREFIX)]
    for message in notices:
        for records in calculation['input']['plans'].values():
            for record in records:
                for code in record['targets']:
                    message = message.replace(f'· {code}:', f'· {names.get(code, code)}:')
        st.info(message.removeprefix(NOTICE_PREFIX))
    return notices


def _local_results(calculation, names):
    d = calculation['input']
    research = d['workflow'] == 'research'
    project = d.get('project_kind') in ('long_term', 'short_term')
    if project:
        basis = comparison_basis(d)
        st.markdown(f'**검토 수준 · {basis}**')
        if basis == '목표 달성 가정 포함':
            st.info(GOAL_CONDITION)
            evidence_caption('다음 확인: 이 목표를 달성할 수 있는 시행 규모와 예산을 검토하세요. 자료가 준비되면 세부 산정으로 보완할 수 있습니다.')
        elif basis == '전면중단 자료 산정 포함':
            evidence_caption('대상 설비의 배출자료와 중단 기간으로 산정합니다. 자료 출처와 추가 확인사항은 카드에서 볼 수 있습니다.')
        else:
            evidence_caption('입력한 시행 규모와 가정을 적용한 비교입니다. 실사례로 확인된 정책 효과와는 구분하세요.')
    local = [r for r in calculation['records'] if r['region'] == d['region']]
    st.markdown(f'### {names.get(d["region"], d["region"])}의 변화')
    calculated_at = datetime.fromisoformat(calculation['calculated_at']).astimezone(timezone(timedelta(hours=9)))
    evidence_caption(f'{period_label(d)} · 각 대안 − 기준 계획 · 마지막 계산 {calculated_at:%Y-%m-%d %H:%M} KST')
    notices = scope_notices(d, names)
    for message in notices:
        st.warning(message)
    target_notices = _target_notices(calculation, names)
    cards = cards_html(calculation)
    if cards:
        st.html(cards)
    card_plans = {card['plan'] for card in result_cards(calculation)}
    other_rows = [row for row in local if row['plan'] not in card_plans]
    columns = st.columns(len(other_rows)) if other_rows else []
    key, unit = ('delta_pm25', 'µg/m³') if research else ('delta_emission_tonnes', 't') if project else ('delta_emission_tpy', 't/년 상당')
    for col, row in zip(columns, other_rows):
        col.metric(f'{row["plan"]}안 · {"PM2.5 농도" if research else d["pollutant"] + (" 기간 총배출" if project else " 배출")}',
                   change_label(np.nan if row[key] is None else row[key], unit))
    if len(local) == 2:
        delta = local[1][key] - local[0][key] if all(r[key] is not None for r in local) else None
        if delta is None:
            st.info('자료가 부족해 두 안의 차이를 산출할 수 없습니다.')
        elif abs(delta) < 1e-9:
            if not notices and not target_notices:
                st.info('A안과 B안의 계산 결과가 같습니다. 등록한 대책·목표·적용 조건을 확인하세요.')
        elif research and abs(delta) < max(r['guard'] for r in local):
            st.info(f'우열 판단 어려움 · B안 − A안은 {change_label(delta, unit)}입니다. 설계상 차이 구별 기준 {max(r["guard"] for r in local):g} µg/m³보다 작습니다.')
        else:
            st.write(f'B안은 A안보다 {change_label(delta, unit)}입니다.')
            if research:
                evidence_caption('설계상 차이 기준을 넘는 모형 결과입니다. 실제 정책 우열의 검증을 뜻하지 않습니다.')
    elif local and local[0][key] == 0 and not notices and not target_notices:
        st.info('기준 대비 변화가 없습니다. 같은 계획인지, 정책 시행 전·종료 후인지 확인해 보세요.' if not research else '기준과 A안의 감축률이 같아 추가 변화가 0입니다.')
    if research:
        evidence_caption('물질별 배출 변화: 미산출 · 이 곡선은 산업 배출 묶음의 비율만 지원합니다. 절대 기준농도와 완전한 연평균도 제공하지 않습니다.')
    else:
        if calculation.get('impact', {}).get('concentration'):
            st.info('대표 가정으로 산정한 예비평가입니다. 농도·건강·비용의 적용 범위는 아래 결과에서 확인하세요.'
                    if 'representative' in calculation['input'].get('assessment', {}) else
                    '연결한 모형의 농도 변화와 적용 범위는 아래 정책 통합평가 결과에서 확인하세요.')
        else:
            st.info('이 조건의 PM2.5 농도 변화는 아직 산출할 수 없습니다. 배출 변화·주변 영향지표·계획 저장을 이용할 수 있습니다.')
        if 'emission_analysis' in calculation:
            evidence_caption('이 계산은 선택 시군구 내부 배출 원장입니다. 주변 영향과 농도는 미산출입니다.')
            return
        with st.expander('주변 지역의 영향 · 기술 참고'):
            for row in local:
                evidence_caption(f'{row["plan"]}안 · 내 지역의 주변 영향지표: {change_label(row["neighbor_emission_exposure_tpy"], "t/년 상당")} · 거리 가중치 대체일 비율 {row["weather_fallback_fraction"]:.0%}')
            evidence_caption('다른 지역의 정책을 선택해도 내 지역 결과를 먼저 보여줍니다. 직접 배출 변화 0과 주변 영향은 서로 다릅니다.')


def _regional_details(calculation, names, geo):
    d = calculation['input']
    if 'emission_analysis' in calculation:
        # This local ledger has no transport calculation or other-region rows.
        # Keep missing spatial effects out of legacy map/number formatting.
        frame = pd.DataFrame(calculation['records'])
        st.dataframe(frame[['plan', 'reference_emission_tonnes', 'scenario_emission_tonnes',
                            'delta_emission_tonnes', 'reduction_tonnes']].rename(columns={
            'plan': '대안', 'reference_emission_tonnes': '기준 배출(t)', 'scenario_emission_tonnes': '대안 배출(t)',
            'delta_emission_tonnes': '기준 대비 변화(t)', 'reduction_tonnes': '감축(t)'}),
            hide_index=True, width='stretch')
        evidence_caption('선택 시군구 내부의 기간 질량입니다. 주변 영향·다른 지역의 변화는 미산출입니다. 빈칸은 자료 부족 또는 미평가입니다.')
        return
    research = d['workflow'] == 'research'
    project = d.get('project_kind') in ('long_term', 'short_term')
    frame = pd.DataFrame(calculation['records'])
    frame['지역'] = frame.region.map(names)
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
        evidence_caption('17개 시도 경계의 면적 가중 평균입니다. 인구 가중 노출이나 시군구별 결과가 아닙니다.')
    else:
        emission = 'delta_emission_tonnes' if project else 'delta_emission_tpy'
        unit = 't' if project else 't/년 상당'
        layers = {'직접 배출 변화': (emission, f'배출 변화 ({unit})'),
                  '주변 영향지표': ('neighbor_emission_exposure_tpy', '주변 영향지표 (t/년 상당)')}
        layer = st.radio('지도에서 볼 결과', list(layers), horizontal=True, key='pw_map_layer')
        field, label = layers[layer]
        part['sgg_code'] = part.region
        part['sgg_name'] = part['지역']
        policy_map.render(geo, part, field, label)
        evidence_caption('파랑: 감소 · 주황: 증가 · 옅은 색: 작은 변화 · 점: 정책 적용 지역')
        if st.session_state.get('rp_detail_region') not in part.region.tolist():
            st.session_state['rp_detail_region'] = d['region']
        selected = st.selectbox('지역별 결과 찾아보기', part.region.tolist(), format_func=names.get, key='rp_detail_region')
        row = part.set_index('region').loc[selected]
        st.write(f'**{names[selected]} · {change_label(row[emission], unit)}**')
        evidence_caption(f'이 지역에 연결된 주변 영향지표: {change_label(row.neighbor_emission_exposure_tpy, "t/년 상당")}')
        display = part[['지역', 'reference_emission_tpy', 'scenario_emission_tpy', 'delta_emission_tpy', 'neighbor_emission_exposure_tpy']].rename(columns={
            'reference_emission_tpy': '기준 (t/년 상당)', 'scenario_emission_tpy': f'{plan}안 (t/년 상당)',
            'delta_emission_tpy': '배출 변화 (t/년 상당)', 'neighbor_emission_exposure_tpy': '주변 영향지표 (t/년 상당)'})
        if project:
            display = part[['지역', 'reference_emission_tonnes', 'scenario_emission_tonnes', 'reduction_tonnes']].rename(columns={
                'reference_emission_tonnes': '기준 기간 배출량 (t)', 'scenario_emission_tonnes': '대안 기간 배출량 (t)',
                'reduction_tonnes': '감축량 (t, 양수는 감소)'})
    st.dataframe(display, hide_index=True, width='stretch')
    evidence_caption('빈칸은 미산출 또는 자료 부족입니다. 감축량 열은 양수가 감소이며, 변화량 지도는 음수가 감소입니다.' if project else
               '빈칸은 미산출 또는 자료 부족입니다. 감소는 음수, 증가는 양수입니다.')


def _result_details(calculation, names, geo):
    d = calculation['input']
    research = d['workflow'] == 'research'
    # Retain selections when lazy content is absent from a closed expander.
    for key in ('pw_detail_plan', 'pw_map_layer', 'rp_detail_region'):
        if key in st.session_state:
            st.session_state[key] = st.session_state[key]
    details = st.expander('선택 지역 배출량 · 상세 표' if 'emission_analysis' in calculation else '다른 지역의 변화 · 지도 · 상세 표',
                         key='pw_result_details', on_change='rerun')
    if details.open:
        with details:
            _regional_details(calculation, names, geo)


def _conditions(calculation):
    d = calculation['input']
    with st.expander('계산에 사용한 입력 · 적용 조건'):
        for condition in calculation['conditions']:
            st.write('• ' + condition)
        if d['workflow'] == 'research':
            evidence_caption('같은 공개 축약모형의 보류 시나리오로 보간을 검수했습니다. 실측 정책효과·원 CMAQ 독립 검증·신뢰구간은 아닙니다.')
        st.json({'입력': d, '자료·모델 버전': calculation['versions']}, expanded=False)


def render(draft, document, versions, names, geo, curve, inputs, editor_pending=False, revisions=(), *, period_valid=True):
    from .planning_data import load_target_context
    target_context = load_target_context() if draft['workflow'] == 'emissions' else None
    guide = navigation.journey(document_mode(draft))
    st.subheader(guide['results'])
    calculation = document.get('calculation')
    run_requested = st.session_state.pop('planning_run_requested', False)
    imported = st.session_state.get('planning_imported_mode') == document_mode(draft)
    stale = is_stale(calculation, draft, versions) or imported
    calculation_status = st.empty()
    if not period_valid:
        calculation_status.warning('평가기간을 먼저 확인해 주세요. 아래에는 마지막 계산 기록을 유지합니다.')
    elif stale and calculation:
        calculation_status.warning('설정이 변경되었거나 불러온 기록입니다. 아래는 이전 계산 결과입니다. 다시 계산해 현재 계획에 반영하세요.')
    elif calculation and not editor_pending:
        calculation_status.caption('현재 등록한 계획의 계산 결과입니다. 입력을 바꾸면 다시 계산해 주세요.')
    elif not run_requested:
        evidence_caption('기준과 대안을 같은 조건에서 계산합니다. 정책 편집 중이면 먼저 수정 저장해 주세요.')
    navigation.render_pending_recovery(draft, editor_pending)
    comparison = '기준 · A안 · B안' if draft['b_enabled'] else '기준 · A안'
    if calculation is None and not run_requested:
        evidence_caption(f'이번 계산: {comparison} · 같은 지역·기간·공통 조건으로 비교합니다.')
    clicked = st.button('다시 계산' if calculation or run_requested else '기준과 대안 비교하기', type='primary', key='pw_calculate',
                 disabled=not period_valid or editor_pending or bool(st.session_state.get('regional_editing')))
    if (clicked or run_requested) and period_valid and not editor_pending and not st.session_state.get('regional_editing'):
        try:
            evaluation_inputs = PlanningInputs(tuple(geo.sgg_code), versions, *inputs, curve, revisions, target_context)
            from clicomap.planning.decision_evidence import capture_evidence
            evidence = capture_evidence(draft, st.session_state.get('airkorea_live_observation'),
                                        st.session_state.get('airkorea_live_forecast'))
            with st.spinner('같은 조건에서 기준과 대안을 계산하고 있습니다…'):
                calculation = evaluate_plan(draft, evaluation_inputs, decision_evidence=evidence)
            document['calculation'] = calculation
            st.session_state.pop('planning_imported_mode', None)
            stale = False
            calculation_status.caption('계산 완료 · 현재 입력의 결과입니다. 저장·공유 탭에서 내려받을 수 있습니다.')
        except (ValueError, KeyError) as exc:
            editor.render_error(exc)
    if calculation is None:
        st.session_state.pop('planning_daily_export', None)
        st.markdown('### 첫 비교를 준비하고 있어요')
        st.write(guide['empty'])
        evidence_caption('아직 계산하지 않았습니다. 0인 결과나 임의의 예측값을 미리 표시하지 않습니다.')
        return
    if stale:
        evidence_caption('이전 결과의 지역·기간·입력은 아래 계산 기록을 따릅니다. 현재 편집 내용으로 해석하지 마세요.')
    elif editor_pending:
        evidence_caption('아래는 편집 전 등록 정책의 계산 결과입니다. 저장 전 입력은 반영되지 않았습니다.')
    project = calculation['input'].get('project_kind') in ('long_term', 'short_term')
    if project:
        from .history_replay import open_panel
        st.button('과거 근거 살펴보기', key='pw_history_result_open', on_click=open_panel,
                  help='현재 선택 지역의 실제 시행 사례와 관측 근거를 확인합니다.')
        from .result_cards import render as render_cards
        render_cards(calculation, names, stale=stale or editor_pending)
        _target_notices(calculation, names)
    else:
        _local_results(calculation, names)
    evidence_caption('근거 수준 · 입력 가정에 따른 비교입니다. 실측 정책효과 검증과 구분하며, 가정별 범위는 예측 신뢰구간이 아닙니다.')
    effect_tab, evidence_tab, value_tab = st.tabs(['효과 비교', '근거·신뢰성', '비용·건강 평가'])
    difference = incremental_values(calculation)
    if difference is not None:
        with effect_tab, st.expander('B안을 선택하면 A안보다', expanded=False):
            a, b, c = st.columns(3)
            amount = difference['reduction']
            a.metric('추가 배출 감축', '미산출' if amount is None else f'{amount:+,.1f} t' if amount else '0 t')
            b.metric('추가 순비용', money_label(difference['cost'], signed=True))
            c.metric('추가 건강편익', money_label(difference['health'], signed=True))
            evidence_caption('B안 − A안 · +는 해당 항목의 증가, −는 감소입니다. 순비용은 비용에서 절감액을 뺀 금액이며, 금액은 평가기간 합계 현재가치입니다.')
            evidence_caption('단기 건강편익은 국내 단기 연구와 농도 환산 대표 가정에 따른 금전 환산액입니다. 연간 건강편익과 합산하지 않습니다.'
                       if calculation['input']['project_kind'] == 'short_term' else
                       '건강편익은 평가에 포함한 건강 항목만 반영합니다. 농도·인구·단가의 가정과 함께 비교하세요.')
            if stale or editor_pending or not period_valid:
                st.warning('이 차이는 이전 계산 기록입니다. 현재 입력으로 다시 계산하세요.')
    from .impact import render_results as render_impact_results
    from .multi_species import render_results as render_multi_results
    from .decision_review import render_results as render_review_results
    from .compound_comparison import render_results as render_compound_results
    with evidence_tab:
        if project:
            with st.expander('배출·농도 변화와 적용 범위', expanded=False):
                _local_results(calculation, names)
        render_multi_results(calculation, stale=stale or editor_pending or not period_valid)
        render_compound_results(calculation, stale or editor_pending or not period_valid)
        render_review_results(calculation, stale or editor_pending or not period_valid)
        _conditions(calculation)
    with value_tab:
        from .acute_health import render_results as render_acute_results
        render_acute_results(calculation)
        render_impact_results(calculation, stale=stale or editor_pending or not period_valid)
    if calculation['input'].get('project_kind') in ('long_term', 'short_term'):
        from clicomap.reporting.calculation_explanation import explanation_html
        with evidence_tab, st.expander('이 결과가 나온 과정 · 재료와 계산 가정', expanded=False):
            if stale or editor_pending or not period_valid:
                evidence_caption('이전 계산 당시의 입력·자료·가정입니다.')
            st.html(explanation_html(calculation))
    from clicomap.reporting.decision_support import support_html
    if calculation['input'].get('decision_support', {}).get('economics', {}).get('enabled'):
        with value_tab, st.expander('비용 산정 근거 · 단가·절감액', expanded=False):
            if stale or editor_pending or not period_valid:
                st.warning('이전 계산의 비용입니다. 현재 입력을 반영하려면 다시 계산하세요.')
            from .impact import _html
            _html(support_html(calculation['input'], calculation))
    if calculation.get('decision_evidence'):
        from clicomap.reporting.decision_evidence import evidence_html
        with evidence_tab, st.expander('계산 당시 관측·공식 예보', expanded=False):
            evidence_caption('계산 당시의 기록입니다. 위의 최신 조회가 바뀌어도 유지되며, 다시 계산할 때 갱신합니다.')
            st.html(evidence_html(calculation, names))
            if stale:
                from clicomap.reporting.detailed_report import detailed_report_html
                st.download_button('이전 계산 기록 보고서 저장',
                    detailed_report_html(calculation, names, stale=True),
                    'clicomap-saved-calculation.html', 'text/html', key='pw_saved_evidence_report',
                    help='현재 편집 내용과 최신 조회를 반영하지 않은, 보존된 계산 기록입니다.')
    elif calculation['input'].get('project_kind') == 'short_term':
        with evidence_tab:
            evidence_caption('이전 계산에는 관측·공식 예보 기록이 없습니다. 다시 계산하면 현재 조회 상태를 함께 기록합니다.')
    if calculation['input'].get('project_kind') in ('long_term', 'short_term'):
        road_analysis = 'road_analysis' in calculation
        with effect_tab, st.expander('도로이동 NOx A/B 분석 · 일별 추이와 준수율' if road_analysis
                         else '연도별·시행일별 상세 추이', expanded=road_analysis):
            project_results.render(calculation, stale=stale or editor_pending or not period_valid)
    # Direct-cost result integration belongs here, alongside the calculated
    # alternatives and before detailed results and the separate save/share step.
    with effect_tab:
        _result_details(calculation, names, geo)


def render_downloads(draft, document, versions, names, geo, curve, inputs, editor_pending=False, revisions=()):
    """Share only the displayed snapshot; keep project exports explicitly requested."""
    calculation = document.get('calculation')
    if calculation is None:
        evidence_caption('계획 입력은 지금 저장할 수 있습니다. 보고서·CSV는 3단계에서 계산한 뒤 내려받으세요.')
        return
    imported = st.session_state.get('planning_imported_mode') == document_mode(draft)
    stale = is_stale(calculation, draft, versions) or imported
    editing = editor_pending or bool(st.session_state.get('regional_editing'))
    if stale:
        evidence_caption('계획 파일에는 현재 등록 입력과 이전 계산 기록을 보존합니다. 현재 결과를 공유하려면 다시 계산하세요.')
    evidence_caption('요약은 브라우저에서 열어 인쇄할 수 있습니다. 계획 JSON에는 입력·계산 결과·자료 버전을 함께 저장합니다.')
    from .planning_downloads import render as render_downloads_panel
    from .planning_data import load_target_context
    render_downloads_panel(calculation, PlanningInputs(tuple(geo.sgg_code), versions, *inputs, curve, revisions, load_target_context()),
                           names, stale=stale, editing=editing)
