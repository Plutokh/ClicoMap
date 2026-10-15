"""Policy editor and its explicit callbacks; shared by all planning alternatives."""
from .evidence_notes import caption as evidence_caption
from dataclasses import asdict
from datetime import date
import streamlit as st
from .planning_keys import editor_key, is_editor_key
from clicomap.scenarios.regional import PolicyScenario, vehicle_share
from clicomap.planning.policy_goals import validate_goal_overlap, is_goal
from clicomap.planning.policy_actions import no_industrial_target, action_defaults, automatic_absence
from clicomap.scenarios.industrial_shutdown import BASIS as SHUTDOWN, is_shutdown
from clicomap.scenarios.policy_catalog import kinds_for, validate_project_policy
from . import policy_schedule_inputs
from .planning_state import reset_editor
from .policy_presentation import PLAN_LABELS, SPECIES_LABELS, policy_identity, user_error

KINDS = kinds_for('legacy')


def render_error(exc):
    st.error(user_error(exc))
    with st.expander('상세 원인'):
        st.code(str(exc), language=None)


def queue_edit(package, index):
    st.session_state['_regional_pending_edit'] = (package, index)


def load_editor():
    if st.session_state.pop('_regional_action_saved', False):
        st.session_state[editor_key('rp_action_amount')] = 0.
        for name in ('rp_action_range', 'rp_action_start', 'rp_action_end', 'rp_action_dates', 'rp_action_dates_options'):
            st.session_state.pop(editor_key(name), None)
    if st.session_state.pop('_regional_shutdown_saved', False):
        st.session_state[editor_key('rp_shutdown_amount')] = 0.
        st.session_state[editor_key('rp_shutdown_source')] = ''
    if st.session_state.pop('_regional_goal_saved', False):
        st.session_state[editor_key('rp_goal_reduction')] = 0.
        st.session_state[editor_key('rp_goal_note')] = ''
    pending = st.session_state.pop('_regional_pending_edit', None)
    if pending is None:
        return
    package, index = pending
    spec = st.session_state[package][index]
    st.session_state[editor_key('rp_input_mode')] = spec.get('input_basis', 'detailed')
    st.session_state[editor_key('rp_goal_reduction')] = float(spec['reduction_pct']) if is_goal(spec) else 0.
    st.session_state[editor_key('rp_goal_note')] = spec.get('assumption_note', '') if is_goal(spec) else ''
    kind = next(label for label, pair in KINDS.items() if pair == (spec['policy_type'], spec['effect_mode']))
    if spec.get('input_basis') == 'policy_action_v1':
        st.session_state[editor_key('rp_kind')] = kind
        st.session_state[editor_key('rp_package')] = package
        st.session_state[editor_key('rp_action_amount')] = float(spec['reduction_pct'])
        for field, source in [('coverage', 'eligible_fraction'), ('efficiency', 'efficiency'),
                              ('compliance', 'compliance_fraction'), ('activity', 'activity_reduction_fraction')]:
            st.session_state[editor_key(f'rp_action_{spec["policy_type"]}_{spec["effect_mode"]}_{field}')] = float(spec[source]) * 100
        if no_industrial_target(spec):
            st.session_state[editor_key(f'rp_action_{spec["policy_type"]}_{spec["effect_mode"]}_coverage')] = action_defaults(spec['policy_type'], spec['effect_mode'])['coverage']
        begin, finish = date.fromisoformat(spec['start_date']), date.fromisoformat(spec['end_date'])
        st.session_state[editor_key('rp_action_range')] = (begin, finish)
        st.session_state[editor_key('rp_action_start')] = begin
        st.session_state[editor_key('rp_action_end')] = finish
        from .schedule_picker import date_options
        options = date_options(begin, finish)
        st.session_state[editor_key('rp_action_dates')] = list(spec['active_dates']) if spec.get('active_dates') is not None else options
        st.session_state[editor_key('rp_action_dates_options')] = options
        st.session_state['regional_editing'] = (package, index)
        return
    if is_shutdown(spec):
        for field, value in {'amount': float(spec['shutdown_baseline_tpy']), 'source': spec['shutdown_source'],
                             'start': date.fromisoformat(spec['start_date']), 'end': date.fromisoformat(spec['end_date'])}.items():
            st.session_state[editor_key('rp_shutdown_' + field)] = value
        st.session_state[editor_key('rp_shutdown_range')] = (date.fromisoformat(spec['start_date']), date.fromisoformat(spec['end_date']))
        st.session_state[editor_key('rp_package')] = package
        st.session_state['regional_editing'] = (package, index)
        if st.session_state.pop('_regional_cancel_edit', False):
            st.session_state.pop('regional_editing', None)
            st.session_state[editor_key('rp_shutdown_amount')] = 0.
            st.session_state[editor_key('rp_shutdown_source')] = ''
        return
    if is_goal(spec):
        # Net emission goals are not vehicle adoption/activity percentages.
        # Never copy them into the detailed form's physically different inputs.
        st.session_state[editor_key('rp_kind')] = kind
        st.session_state[editor_key('rp_package')] = package
        st.session_state['regional_editing'] = (package, index)
        if st.session_state.pop('_regional_cancel_edit', False):
            st.session_state.pop('regional_editing', None)
            st.session_state[editor_key('rp_goal_reduction')] = 0.
            st.session_state[editor_key('rp_goal_note')] = ''
        return
    values = {'province': '전체 지역', 'targets': list(spec['targets']), 'kind': kind,
              'reduction': float(spec['reduction_pct']), 'start': date.fromisoformat(spec['start_date']),
              'end': date.fromisoformat(spec['end_date']), 'ramp': int(spec.get('ramp_months', 0)),
              'lag': int(spec.get('implementation_lag_months', 0)),
              'coverage': float(spec.get('eligible_fraction', 1)) * 100,
              'efficiency': float(spec.get('efficiency', 1)) * 100,
              'species': list(spec.get('pollutants') or SPECIES_LABELS), 'package': package}
    for name, value in values.items():
        st.session_state[editor_key(f'rp_{name}')] = value
    st.session_state[editor_key('rp_range')] = (values['start'], values['end'])
    for name, field, default in [('excluded', 'excluded_fraction', 0.), ('compliance', 'compliance_fraction', 1.),
                                  ('activity_reduction', 'activity_reduction_fraction', 1.), ('time_activity', 'time_activity_fraction', 1.)]:
        st.session_state[editor_key(f'rp_{name}')] = float(spec.get(field, default)) * 100
    st.session_state[editor_key('rp_target_group')] = spec.get('target_group', '')
    st.session_state[editor_key('rp_assumption_note')] = spec.get('assumption_note', '')
    st.session_state[editor_key('rp_hours')] = (spec.get('daily_start_hour', 0), spec.get('daily_end_hour', 24))
    st.session_state[editor_key('rp_last_hours')] = st.session_state[editor_key('rp_hours')]
    if spec.get('active_dates') is not None:
        st.session_state[editor_key('rp_active_dates')] = list(spec['active_dates'])
    else:
        st.session_state.pop(editor_key('rp_active_dates'), None)
    from .schedule_picker import date_options
    st.session_state[editor_key('rp_active_dates_options')] = date_options(values['start'], values['end'])
    st.session_state['regional_editing'] = (package, index)
    if st.session_state.pop('_regional_cancel_edit', False):
        st.session_state.pop('regional_editing', None)


def remove_policy(package, index):
    st.session_state[package].pop(index)
    # Indices shift, and the deleted policy must not remain as a pending add.
    reset_editor(st.session_state.pw_region)
    st.session_state['regional_notice'] = '정책을 삭제했습니다. 결과 비교에서 다시 계산해 주세요.'


def render_editor(geo, codes, names, when, base_year, project_kind='legacy', evaluation_start=None, evaluation_end=None, *, capss=None):
    from .planning_data import load_target_context
    context = load_target_context()
    def save(policy, package, known_codes, inventory_year, kind):
        return save_policy(policy, package, known_codes, inventory_year, kind,
                           capss=capss, target_context=context)
    editing = st.session_state.get('regional_editing')
    packages = ['regional_policies']
    if st.session_state.get('pw_b_enabled'):
        packages.append('regional_policies_b')
    if st.session_state.get('pw_reference_mode') == 'planned':
        packages.append('regional_reference_policies')
    if ((editing and editing[0] not in packages) or
            st.session_state.get(editor_key('rp_package'), packages[0]) not in packages):
        # Reset before mounting the mode widget; clearing it afterwards loses
        # Streamlit's widget identity on the next mode switch.
        reset_editor(st.session_state.pw_region)
        st.info('비교에서 제외한 계획의 정책 입력을 초기화했습니다. 저장된 정책은 유지됩니다.')
    # Preserve each form's unfinished input when it is not mounted by Streamlit.
    for key in list(st.session_state):
        if is_editor_key(key) and not key.endswith(('rp_submit', 'rp_weekdays', 'rp_cancel', 'rp_reset')):
            st.session_state[key] = st.session_state[key]
    if project_kind in ('long_term', 'short_term'):
        labels = {'policy_action_v1': '정책과 실행 비율 입력', 'emission_goal': '배출 감축률 직접 입력', 'detailed': '차량·시설 시행 규모로 산정'}
        if project_kind == 'short_term':
            labels[SHUTDOWN] = '가동중단 자료로 산정'
        with st.expander('입력 방식 변경 · 시행 자료로 세부 산정', expanded=False):
            mode = st.radio('대책 입력 방식', list(labels), format_func=labels.get,
                            horizontal=True, key=editor_key('rp_input_mode'),
                            disabled=bool(st.session_state.get('regional_editing')))
            evidence_caption('정책과 실행 비율만 입력하면 배출량을 자동 산정합니다. 세부 시행 자료나 직접 감축률 입력도 사용할 수 있습니다.')
            st.button('내 지역에 새 정책 작성', on_click=reset_editor, args=(st.session_state.pw_region,), key='pw_use_region')
        if mode != 'policy_action_v1':
            evidence_caption(f'현재 입력 방식 · {labels[mode]}')
        st.session_state['planning_input_preference'] = mode
        if mode == 'policy_action_v1':
            from .policy_action_editor import render
            return render(codes, names, base_year, project_kind, evaluation_start, evaluation_end, capss, save, render_error, context)
        if mode == SHUTDOWN:
            from .industrial_shutdown_editor import render
            return render(codes, names, base_year, evaluation_start, evaluation_end, capss, save)
        if mode == 'emission_goal':
            from .policy_goal_editor import render
            return render(codes, names, base_year, project_kind, evaluation_start, evaluation_end,
                          save, render_error, capss=capss, target_context=context)
        evidence_caption('대상 비중·실현율 등의 자료가 있을 때 사용합니다. 입력을 자세히 해도 실제 효과가 검증되는 것은 아닙니다.')
    return _render_detailed_editor(geo, codes, names, when, base_year, project_kind, evaluation_start, evaluation_end,
                                   save=save, capss=capss, target_context=context)


def save_policy(draft, package, codes, base_year, project_kind, *, capss=None, target_context=None):
    """Validate the complete destination before changing any saved policy."""
    editing = st.session_state.get('regional_editing')
    draft.validate(codes)
    from clicomap.planning.policy_readiness import assess_targets
    if capss is not None and draft.policy_type == 'industrial_control' and not is_shutdown(asdict(draft)):
        reports = [r for species in draft.pollutants or [st.session_state.pw_pollutant]
                   for r in assess_targets(capss, draft.targets, base_year, draft.policy_type, species, target_context)]
        draft = PolicyScenario(**automatic_absence(asdict(draft), reports))
        draft.validate(codes)
    validate_project_policy(project_kind, draft)
    if (draft.reduction_pct <= 0 or draft.eligible_fraction <= 0) and not no_industrial_target(asdict(draft)):
        raise ValueError('감축 비율과 정책 대상 비중을 0보다 크게 입력해 주세요.')
    if draft.effective_start().year <= base_year:
        raise ValueError('Policy commissioning would double-counting historical controls')
    candidate = asdict(draft)
    destination = st.session_state[package]
    others = [s for i, s in enumerate(destination) if not editing or (package, i) != tuple(editing)]
    if len(others) >= 100:
        raise ValueError('한 계획에는 최대 100개 정책을 담을 수 있습니다.')
    if policy_identity(candidate) in {policy_identity(s) for s in others}:
        raise ValueError('Duplicate identical measure')
    validate_goal_overlap([*others, candidate])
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
    if draft.input_basis == 'emission_goal':
        st.session_state['_regional_goal_saved'] = True
    if draft.input_basis == 'policy_action_v1':
        st.session_state['_regional_action_saved'] = True
    if draft.input_basis == SHUTDOWN:
        st.session_state['_regional_shutdown_saved'] = True
    st.session_state['regional_notice'] = f'{PLAN_LABELS[package]}에 정책을 {"수정 반영" if editing else "추가"}했습니다. 결과 비교에서 계산한 뒤 계획 파일을 내려받으세요.'
    st.rerun()


def _render_detailed_editor(geo, codes, names, when, base_year, project_kind='legacy', evaluation_start=None, evaluation_end=None, *, save=save_policy, capss=None, target_context=None):
    editing = st.session_state.get('regional_editing')
    packages = ['regional_policies']
    if st.session_state.get('pw_b_enabled'):
        packages.append('regional_policies_b')
    if st.session_state.get('pw_reference_mode') == 'planned':
        packages.append('regional_reference_policies')
    if st.session_state.get(editor_key('rp_package')) not in packages:
        st.session_state[editor_key('rp_package')] = packages[0]
    with st.expander('등록 위치 변경', expanded=False):
        package = st.selectbox('편집할 계획', packages, format_func=PLAN_LABELS.get, key=editor_key('rp_package'))
    st.markdown('**정책을 적용할 지역**')
    province = st.selectbox('시·도', ['전체 지역', *geo.sido_name.drop_duplicates().tolist()], key=editor_key('rp_province'))
    available = codes if province == '전체 지역' else geo.loc[geo.sido_name.eq(province), 'sgg_code'].tolist()
    if editor_key('rp_targets') in st.session_state and any(code not in available for code in st.session_state[editor_key('rp_targets')]):
        st.session_state[editor_key('rp_targets')] = [code for code in st.session_state[editor_key('rp_targets')] if code in available]
    selected = st.multiselect('정책을 적용할 시군구', available, format_func=names.get,
                              default=None if editor_key('rp_targets') in st.session_state else [available[0]],
                              key=editor_key('rp_targets'), placeholder='지역 이름으로 검색하세요')
    evidence_caption('여러 지역을 함께 선택할 수 있습니다. 지역마다 다른 정책은 하나씩 추가하세요.')
    st.markdown('**대책과 규모**')
    kinds = kinds_for(project_kind)
    if st.session_state.get(editor_key('rp_kind')) not in kinds:
        st.session_state[editor_key('rp_kind')] = next(iter(kinds))
    kind = st.selectbox('정책 종류', list(kinds), key=editor_key('rp_kind'))
    policy_type, effect = KINDS[kind]
    is_ev = policy_type == 'ev_transition'
    is_vehicle = policy_type == 'vehicle_restriction'
    evidence_caption('선택한 차량군의 홀짝 운행제한을 가정합니다.' if is_vehicle else '내연기관 차량 일부를 전기차로 대체하는 상황입니다.' if is_ev else
               ('저감시설 도입 뒤 효과가 유지되는 상황입니다.' if effect == 'persistent' else '지정한 기간 동안만 배출을 줄이는 상황입니다.'))
    reduction = st.slider('제한 차량군의 활동 비중 (%)' if is_vehicle else '전기차로 바꿀 비율 (%)' if is_ev else '대상 배출량을 줄일 비율 (%)',
                           0.0, 100.0, 0.0, key=editor_key('rp_reduction'))
    evidence_caption('홀짝을 50%로 놓으려면 확인한 비중 또는 가정으로 입력하세요. 도시 전체의 50% 감축을 뜻하지 않습니다.' if is_vehicle else
               '같은 비율의 배기배출 감소를 가정합니다. 실제 보급률·권장 목표가 아닙니다.' if is_ev
               else '에너지산업 연소·제조업 연소·생산공정의 후보 부문 합계입니다. 특정 시설의 실제 감축률은 아닙니다.')
    coverage = st.slider('부문 배출량 중 정책 대상 비중 (%)', 0.0, 100.0, 0.0, key=editor_key('rp_coverage'))
    evidence_caption('대상 비중은 감축률과 다릅니다. 확인한 대상의 배출 비중을 입력하거나 가정임을 아래에 기록하세요.')
    extras = {}
    with st.expander('기간 · 물질 · 실현율', expanded=False):
        if project_kind == 'short_term':
            from .schedule_picker import date_range
            start, end = date_range('정책 운영 기간', editor_key('rp_range'), editor_key('rp_start'), editor_key('rp_end'),
                start=date.fromisoformat(evaluation_start), end=date.fromisoformat(evaluation_end))
        else:
            start = st.date_input('정책 시작일', date.fromisoformat(evaluation_start) if evaluation_start else date(when.year, 1, 1), key=editor_key('rp_start'), format='YYYY-MM-DD')
            end = st.date_input('신규 도입 종료일' if effect == 'persistent' else '운영 종료일',
                                date.fromisoformat(evaluation_end) if evaluation_end else date(when.year, 12, 31), key=editor_key('rp_end'), format='YYYY-MM-DD')
        valid_dates = isinstance(start, date) and isinstance(end, date) and start <= end
        if start is None or end is None:
            st.error('정책 시작일과 종료일의 날짜를 모두 입력해 주세요.')
        elif not valid_dates:
            st.error('종료일은 시작일과 같거나 그 이후 날짜로 입력해 주세요.')
        if effect == 'persistent':
            evidence_caption('신규 도입이 끝나도 도입된 차량·시설의 효과는 남습니다. 퇴출·노후화는 아직 계산하지 않습니다.')
        lag = ramp = 0
        if effect == 'persistent' or project_kind == 'legacy' and not is_vehicle:
            a, b = st.columns(2)
            lag = a.number_input('가동 지연 (개월)', 0, 60, 0, key=editor_key('rp_lag'), help='실제 효과가 시작되기까지의 기간')
            ramp = b.number_input('점진적 확대 (개월)', 0, 60, 0, key=editor_key('rp_ramp'), help='실제 가동부터 목표 비율까지 늘어나는 기간')
        affected = st.multiselect('직접 줄이는 배출물질', list(SPECIES_LABELS), default=['NOx'], format_func=SPECIES_LABELS.get, key=editor_key('rp_species'))
        efficiency = 100. if is_vehicle else st.slider('감축 실현율 (%)', 0.0, 100.0, 100.0, key=editor_key('rp_efficiency'))
        if not is_vehicle:
            evidence_caption('최종 감축 비율 = 설정 비율 × 대상 비중 × 실현율 × 확대 정도. 중첩 정책은 남은 배출량에 차례로 적용하는 가정입니다.')
        if effect == 'temporary' and (project_kind == 'short_term' or is_vehicle):
            extras = policy_schedule_inputs.render(start, end, vehicle=is_vehicle)
        if is_ev:
            evidence_caption('타이어·도로 먼지와 추가 전력생산 배출은 별도입니다. 전기차가 모든 배출을 없애지는 않습니다.')
            with st.expander('차량 대수로 전환율 알아보기'):
                count = st.number_input('대체할 차량 수', min_value=0, value=0)
                total = st.number_input('같은 지역·차종의 내연기관 차량 수', min_value=0, value=0)
                if total:
                    try:
                        st.write(f'위 비율 입력에 사용할 값: {vehicle_share(count, total):.2f}%')
                    except ValueError:
                        st.warning('대체 차량 수는 전체 내연기관 차량 수보다 클 수 없습니다.')
        note = st.text_area('이 대책의 근거 · 가정', key=editor_key('rp_assumption_note'), max_chars=4000,
                            placeholder='대상·비율의 출처, 기준시점, 아직 확인하지 못한 가정을 적어 주세요.')
    draft = PolicyScenario(policy_type, tuple(selected), str(start), str(end), reduction,
                            coverage / 100, efficiency / 100, int(ramp), effect, int(lag), tuple(affected),
                            assumption_note=note, **extras)
    if selected and affected:
        from clicomap.planning.policy_readiness import assess_targets
        from .policy_target_status import render as render_target_status
        render_target_status(assess_targets(capss, selected, base_year, policy_type, affected[0], target_context),
                             base_year, affected[0], target_context)
    start_label = f'{start:%Y.%m.%d} 시작' if start is not None else '시작 날짜 미입력'
    evidence_caption(f'{start_label} · {len(selected)}개 지역 · {PLAN_LABELS[package]}에 {"수정" if editing else "추가"}')
    if editing:
        st.info('정책 수정 중 · 저장 후 결과 비교에서 다시 계산해 주세요.')
        if editing[0] != package:
            evidence_caption(f'저장하면 {PLAN_LABELS[editing[0]]}의 {editing[1] + 1}번째 정책을 {PLAN_LABELS[package]}으로 이동합니다.')
    if st.button('정책 수정 저장' if editing else '계획에 정책 추가', width='stretch', key=editor_key('rp_submit'), disabled=not valid_dates):
        try:
            save(draft, package, codes, base_year, project_kind)
        except ValueError as exc:
            if reduction <= 0 or coverage <= 0:
                st.error('감축 비율과 정책 대상 비중을 0보다 크게 입력해 주세요. 추가 대책이 없으면 빈 계획으로 비교할 수 있습니다.')
            else:
                render_error(exc)
    if editing and st.button('수정 취소', width='stretch', key=editor_key('rp_cancel')):
        st.session_state['_regional_pending_edit'] = editing
        st.session_state['_regional_cancel_edit'] = True
        st.session_state.pop('regional_editing', None)
        st.rerun()
    if not editing:
        st.button('새 정책 입력 초기화', on_click=reset_editor, args=(st.session_state.pw_region,),
                  width='stretch', key=editor_key('rp_reset'))
    evidence_caption('정책을 추가하거나 수정 저장한 뒤, 결과 비교에서 계산하세요. 저장 전 입력은 계획 파일에 포함되지 않습니다.')
    pending = editing is not None or not valid_dates or (reduction > 0 and coverage > 0 and
        policy_identity(asdict(draft)) not in {policy_identity(s) for s in st.session_state[package]})
    if pending:
        evidence_caption('아직 저장하지 않은 정책 입력입니다. 계획에 추가하거나 수정 저장해 주세요.')
    return pending
