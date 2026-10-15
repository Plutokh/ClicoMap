"""Two-question policy editor with advanced assumptions kept collapsed."""
from .evidence_notes import caption as evidence_caption
from datetime import date
import streamlit as st
from clicomap.planning.policy_actions import (ACTION_LABELS, action_defaults, make_action, missing_baseline,
    NO_TARGET, zero_industrial_baseline)
from clicomap.scenarios.policy_catalog import kinds_for
from clicomap.scenarios.regional import PolicyScenario
from .planning_keys import editor_key
from .policy_presentation import PLAN_LABELS
from .planning_state import reset_editor
from .schedule_picker import date_range, date_options, day_calendar


def render(codes, names, base_year, project_kind, start, end, capss, save, render_error):
    editing = st.session_state.get('regional_editing')
    package = st.session_state.get(editor_key('rp_package'), 'regional_policies')
    kinds = kinds_for(project_kind)
    if st.session_state.get(editor_key('rp_kind')) not in kinds:
        st.session_state[editor_key('rp_kind')] = next(iter(kinds))
    kind = st.selectbox('어떤 정책을 실행할까요?', list(kinds), key=editor_key('rp_kind'), disabled=bool(editing))
    policy_type, effect = kinds[kind]
    targets, pollutant = [st.session_state.pw_region], st.session_state.pw_pollutant
    if editing:
        old = st.session_state[editing[0]][editing[1]]
        targets, start, end, pollutant = old['targets'], old['start_date'], old['end_date'], old['pollutants'][0]
    label, hint = ACTION_LABELS[(policy_type, effect)]
    no_target = policy_type == 'industrial_control' and st.checkbox('정책 대상 사업장 없음',
        key=editor_key('rp_action_no_target'),
        help='산업단지 유무와 별개로 이 정책을 적용할 사업장이 없는 경우 선택하세요. 사용자 확인으로 기록되며 저감효과는 0입니다.')
    amount = st.number_input(label, 0., 100., step=5., key=editor_key('rp_action_amount'), disabled=no_target)
    evidence_caption(hint)
    evidence_caption(f'{", ".join(names.get(code, code) for code in targets)} · {start[:4] if effect == "persistent" else start}부터 적용')
    with st.container():
        begin, finish = date_range('정책 운영 기간' if effect == 'temporary' else '신규 도입 기간',
            editor_key('rp_action_range'), editor_key('rp_action_start'), editor_key('rp_action_end'),
            start=date.fromisoformat(start), end=date.fromisoformat(end))
        valid_dates = isinstance(begin, date) and isinstance(finish, date) and begin <= finish
        if not valid_dates:
            st.error('정책 시작일과 종료일을 모두 입력하고 종료일을 시작일 이후로 선택하세요.')
        selected = None
        options = []
        if effect == 'temporary' and valid_dates:
            options = date_options(begin, finish)
            selected = day_calendar('이 정책을 시행할 날짜', options, editor_key('rp_action_dates'))
            if not selected:
                st.error('시행할 날짜를 한 개 이상 선택하세요.')
        if valid_dates:
            start, end = begin.isoformat(), finish.isoformat()
        if effect == 'persistent':
            evidence_caption('도입 종료 뒤에도 도입된 차량·시설의 효과가 유지됩니다.')
    defaults = action_defaults(policy_type, effect)
    profile = {}
    with st.expander('계산 가정 조정', expanded=False):
        evidence_caption('실행 비율을 배출량으로 자동 환산합니다. 차량·사업장별 배출 차이를 모르는 경우 동일 배출을 가정합니다.')
        for field, title in [('coverage', '부문 배출 중 정책 대상 비중 (%)'), ('efficiency', '대상 1대·1곳의 배출 저감 효율 (%)'),
                             ('compliance', '시행 준수율 (%)'), ('activity', '참여 차량의 하루 운행 감소율 (%)')]:
            if (field in ('compliance', 'activity') and policy_type != 'vehicle_restriction') or (field == 'efficiency' and policy_type == 'vehicle_restriction'):
                profile[field] = defaults[field]
                continue
            key = editor_key(f'rp_action_{policy_type}_{effect}_{field}')
            profile[field] = st.number_input(title, 0., 100., value=defaults[field], step=5., key=key, disabled=no_target)
        if policy_type == 'industrial_control' and effect == 'persistent':
            evidence_caption('초기 저감 효율 70%는 참고 가정입니다. 실제 시설 사양이 있으면 바꿔 주세요.')
        if policy_type == 'ev_transition':
            evidence_caption('전기차의 배기배출 감소를 계산합니다. 타이어·도로 먼지와 추가 발전 배출은 별도입니다.')
        evidence_caption('등록 시점의 지역·기간·계수는 계획 파일에 함께 저장됩니다.')
    missing = not no_target and missing_baseline(capss, targets, base_year, policy_type, pollutant)
    if no_target:
        st.info('정책 대상 사업장이 없어 배출 저감효과를 0으로 계산합니다. 사용자 확인으로 저장됩니다.')
    elif policy_type == 'industrial_control' and zero_industrial_baseline(capss, targets, base_year, pollutant):
        st.info(f'{base_year}년 {pollutant} 대상 산업 부문 배출량이 0이므로 배출 저감효과는 0입니다.')
    if missing:
        message = '산업 배출자료만으로 대상 유무를 확인할 수 없습니다. 실제 정책 대상 사업장이 없으면 위의 ‘정책 대상 사업장 없음’을 선택하세요.' if policy_type == 'industrial_control' else '이 지역·정책의 배출자료가 부족합니다. 지역 또는 정책을 바꾸면 계산 가능 여부를 다시 확인합니다.'
        (st.warning if amount > 0 or editing else evidence_caption)(message)
    if base_year == 2020:
        st.warning('2020년 배출자료는 보정본 연결 전입니다. 다른 기준연도를 선택해 주세요.')
    record = make_action(policy_type, effect, targets, start, end, pollutant, amount, profile, no_target=no_target)
    if selected is not None:
        old_dates = old.get('active_dates') if editing else None
        record['active_dates'] = None if selected == options and old_dates is None else tuple(selected)
    if editing:
        # Simple ratio editing must not erase imported hours, exclusions or notes.
        for field in ('daily_start_hour', 'daily_end_hour', 'time_activity_fraction', 'excluded_fraction',
                      'target_group', 'assumption_note', 'ramp_months', 'implementation_lag_months'):
            record[field] = old[field]
        note = record['assumption_note'].removeprefix(NO_TARGET).lstrip()
        record['assumption_note'] = (NO_TARGET + ' ' if no_target else '') + note
    costs = st.session_state.get('pw_decision_support', {}).get('economics', {})
    activity = costs.get('activity') if costs.get('enabled') else None
    if effect == 'persistent' and activity and st.session_state.pw_region in targets and not no_target:
        stock = activity['regions'].get(st.session_state.pw_region)
        if stock:
            share = amount / 100 * profile['coverage'] / 100
            if policy_type == 'ev_transition':
                evidence_caption(f'선택 지역 전환 예정 약 {stock["vehicles"] * share:,.1f}대 · 대상 차량 {stock["vehicles"]:,.0f}대 기준. '
                           '수량·단가는 세부 설정에서 수정합니다.')
            elif policy_type == 'industrial_control':
                v = activity['industry']
                quantity = stock['sites'] * share * v['units_per_site']
                evidence_caption(f'선택 지역 도입 예정 약 {quantity:,.1f}대 · 총 처리용량 {quantity * v["capacity_per_unit"]:,.1f}{v["capacity_unit"]}. '
                           '대상 사업장·대표 설비는 세부 설정의 가정을 따릅니다.')
    pending = bool(editing or amount > 0 or no_target)
    if st.button(f'{PLAN_LABELS[package]} 수정 저장' if editing else f'{PLAN_LABELS[package]}에 저장',
                 key=editor_key('rp_submit'), type='primary', width='stretch',
                 disabled=(not no_target and (amount <= 0 or profile['coverage'] <= 0)) or missing or base_year == 2020 or not valid_dates
                    or selected is not None and not selected):
        try:
            save(PolicyScenario(**record), package, codes, base_year, project_kind)
        except ValueError as exc:
            render_error(exc)
    if editing:
        if st.button('수정 취소', key=editor_key('rp_cancel')):
            reset_editor(st.session_state.pw_region)
            st.rerun()
    elif amount > 0:
        st.button('입력 비우기', key=editor_key('rp_reset'), on_click=reset_editor, args=(st.session_state.pw_region,))
    return pending
