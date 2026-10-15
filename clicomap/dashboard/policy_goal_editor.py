"""Small goal-entry form; detailed activity assumptions stay in policy_editor."""
from .evidence_notes import caption as evidence_caption
from clicomap.planning.policy_goals import make_goal
from clicomap.scenarios.policy_catalog import kinds_for
from clicomap.scenarios.regional import PolicyScenario
import streamlit as st

from .planning_keys import editor_key
from .planning_state import reset_editor
from .policy_presentation import PLAN_LABELS, SPECIES_LABELS, policy_identity


def render(codes, names, base_year, project_kind, start, end, save, render_error, *, capss=None, target_context=None):
    editing = st.session_state.get('regional_editing')
    packages = ['regional_policies']
    if st.session_state.pw_b_enabled:
        packages.append('regional_policies_b')
    if st.session_state.pw_reference_mode == 'planned':
        packages.append('regional_reference_policies')
    if editing and editing[0] not in packages:
        reset_editor(st.session_state.pw_region)
        st.rerun()
    if st.session_state.get(editor_key('rp_package')) not in packages:
        st.session_state[editor_key('rp_package')] = packages[0]
    if len(packages) > 1 and editing:
        with st.expander('등록 위치 변경', expanded=False):
            package = st.selectbox('편집할 계획', packages, format_func=PLAN_LABELS.get, key=editor_key('rp_package'))
    else:
        package = st.session_state.get(editor_key('rp_package'), packages[0])
    kinds = kinds_for(project_kind)
    if st.session_state.get(editor_key('rp_kind')) not in kinds:
        st.session_state[editor_key('rp_kind')] = next(iter(kinds))
    kind = st.selectbox('검토할 대책', list(kinds), key=editor_key('rp_kind'))
    policy_type, effect = kinds[kind]
    targets, pollutant = [st.session_state.pw_region], st.session_state.pw_pollutant
    if editing:
        original = st.session_state[editing[0]][editing[1]]
        targets, start, end = original['targets'], original['start_date'], original['end_date']
        pollutant = original['pollutants'][0]
        evidence_caption('수정 중인 목표의 지역·기간·물질은 등록 당시 값을 유지합니다. 다른 조건은 새 정책으로 작성하세요.')
    from clicomap.planning.policy_readiness import assess_targets, all_absent
    from .policy_target_status import render as render_target_status
    reports = assess_targets(capss, targets, base_year, policy_type, pollutant, target_context)
    no_target = policy_type == 'industrial_control' and all_absent(reports)
    region_label = ', '.join(names.get(code, code) for code in targets)
    sector = '사업장 부문' if policy_type == 'industrial_control' else '도로교통 부문'
    st.write(f'**{region_label} · {start} ~ {end}**')
    evidence_caption(f'{sector}의 {SPECIES_LABELS[pollutant]} 배출을 비교합니다. 지역 전체의 모든 배출을 뜻하지 않습니다.')
    reduction = st.number_input(f'{sector} {pollutant} 배출이 몇 % 줄어든다고 가정할까요?', 0., 100., step=1.,
        key=editor_key('rp_goal_reduction'), disabled=no_target, help='목표가 달성되는 경우의 배출량입니다. 정책 시행 규모에서 달성률을 예측하는 입력이 아닙니다.')
    evidence_caption('예: 10을 입력하면 이 부문의 배출량이 10% 감소한 경우를 비교합니다. 예시 숫자이며 권장 목표는 아닙니다.')
    if policy_type in ('ev_transition', 'vehicle_restriction'):
        evidence_caption('차량 전환·운행제한 비율을 알고 있다면 위 입력 방식 메뉴에서 시행 규모로 산정할 수 있습니다.')
    with st.expander('적용 범위와 검토 메모 (선택)'):
        st.write('입력한 목표는 권장 감축률이나 실사례에서 검증된 효과가 아닙니다. 시행 규모와 달성 가능성은 별도 확인이 필요합니다.')
        if policy_type in ('ev_transition', 'vehicle_restriction'):
            st.write('이 비율은 전기차 보급률·운행 제한 차량 비율이 아닙니다. 대책을 통해 달성하려는 도로 배출 감축 목표입니다.')
        st.write('사업장 부문은 에너지산업 연소·제조업 연소·생산공정 합계입니다.' if policy_type == 'industrial_control'
                 else '도로교통 부문은 배출자료의 도로이동오염원입니다.')
        st.write('선택 기간의 모든 날에 같은 목표가 달성된 경우를 비교합니다. 공휴일·시간대 제한·단계적 도입은 세부 자료로 산정에서 설정하세요.')
        if effect == 'persistent':
            evidence_caption('장기 대책은 시작일부터 목표가 달성되고 도입 종료 후에도 그 수준이 유지되는 가정입니다.')
        note = st.text_area('검토 메모', key=editor_key('rp_goal_note'), max_chars=4000,
                            placeholder='예: 부서 협의용 목표. 구체적인 시행 규모와 예산은 추가 확인.')
    record = make_goal(policy_type, effect, targets, start, end, pollutant, reduction, note)
    render_target_status(reports, base_year, pollutant, target_context)
    pending = editing is not None or (reduction > 0 and
        policy_identity(record) not in {policy_identity(s) for s in st.session_state[package]})
    if st.button(f'{PLAN_LABELS[package]} 수정 반영' if editing else f'{PLAN_LABELS[package]}에 목표 추가', type='primary', width='stretch',
                 key=editor_key('rp_submit'), disabled=reduction <= 0 and not no_target):
        try:
            save(PolicyScenario(**record), package, codes, base_year, project_kind)
        except ValueError as exc:
            if '겹칩니다' in str(exc):
                st.error(str(exc))
            else:
                render_error(exc)
    if editing and st.button('수정 취소', key=editor_key('rp_cancel'), width='stretch'):
        st.session_state['_regional_pending_edit'] = editing
        st.session_state['_regional_cancel_edit'] = True
        st.session_state.pop('regional_editing', None)
        st.rerun()
    if not editing and (reduction > 0 or note):
        st.button('새 정책 입력 초기화', on_click=reset_editor, args=(st.session_state.pw_region,),
                  width='stretch', key=editor_key('rp_reset'))
    if pending:
        evidence_caption('아직 대안에 반영하지 않은 목표입니다. 위 추가·수정 버튼을 누른 뒤 결과를 비교하세요.')
    return pending
