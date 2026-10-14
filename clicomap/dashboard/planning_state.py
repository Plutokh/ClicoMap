"""Session transitions for planning documents and editable policy packages."""
from copy import deepcopy
from datetime import date
import streamlit as st
from clicomap.planning.drafts import document_mode, evaluation_window, new_draft
from clicomap.planning.documents import make_document
from clicomap.scenarios.policy_catalog import kinds_for
from .planning_keys import editor_key, is_editor_key
from clicomap.planning.state import copy_alternative
PACKAGES = {'reference': 'regional_reference_policies', 'A': 'regional_policies', 'B': 'regional_policies_b'}


def _editor_defaults(draft):
    start, end = evaluation_window(draft)
    preference = st.session_state.get('planning_input_preference', 'policy_action_v1')
    if preference == 'shutdown_annual_v1' and draft.get('project_kind') != 'short_term':
        preference = 'policy_action_v1'
    values = {'rp_province': '전체 지역', 'rp_targets': [draft['region']] if draft['workflow'] == 'emissions' else [],
            'rp_input_mode': preference,
            'rp_shutdown_amount': 0., 'rp_shutdown_source': '',
            'rp_shutdown_start': date.fromisoformat(start), 'rp_shutdown_end': date.fromisoformat(end),
            'rp_goal_reduction': 0., 'rp_goal_note': '', 'rp_action_amount': 0.,
            'rp_kind': next(iter(kinds_for(draft.get('project_kind', 'legacy'))), '전기차 전환'),
            'rp_reduction': 0., 'rp_coverage': 0., 'rp_efficiency': 100., 'rp_lag': 0, 'rp_ramp': 0,
            'rp_start': date.fromisoformat(start), 'rp_end': date.fromisoformat(end), 'rp_species': ['NOx'],
            'rp_excluded': 0., 'rp_compliance': 0., 'rp_activity_reduction': 0., 'rp_target_group': '',
            'rp_assumption_note': '', 'rp_hours': (0, 24), 'rp_last_hours': (0, 24), 'rp_time_activity': 100.}
    return {editor_key(key, document_mode(draft)): value for key, value in values.items()}


def set_from_draft(draft):
    # Run before widgets are instantiated; invalid imports never reach this mutation.
    for key in list(st.session_state):
        if (key.startswith('pw_') or is_editor_key(key)) and key not in ('pw_upload',):
            del st.session_state[key]
        if key.startswith('cx_') and key != 'cx_result':
            del st.session_state[key]
    for key, value in draft.items():
        st.session_state[f'pw_{key}'] = deepcopy(value)
    st.session_state['pw_mode'] = document_mode(draft)
    from .planning_analysis import selected_analysis
    st.session_state['pw_analysis_type'] = selected_analysis(draft)
    # Seed optional toggles explicitly: deleting a key alone can let a previous
    # React checkbox value resurrect a removed assessment after JSON import.
    for field, widget in [('assessment', 'pw_impact_enabled'), ('road_comparison', 'pw_road_enabled'),
                          ('compound_comparison', 'pw_compound_enabled'), ('multi_species', 'pw_multi_enabled'),
                          ('acute_health', 'pw_acute_enabled')]:
        st.session_state[widget] = field in draft
    if 'multi_species' in draft:
        st.session_state['pw_multi_overlap'] = draft['multi_species']['overlap']
    st.session_state['pw_start_date'] = date.fromisoformat(draft['start'])
    st.session_state['pw_end_date'] = date.fromisoformat(draft['end'])
    for key, package in PACKAGES.items():
        st.session_state[package] = deepcopy(draft['plans'][key])
    for key, value in draft['reductions'].items():
        st.session_state[f'pw_rate_{key}'] = float(value)
    # Explicit values also reset browser widget state; deleting keys alone can
    # resurrect the previous workspace's sliders/dates on the React client.
    st.session_state.update(_editor_defaults(draft))
    st.session_state.pop('regional_editing', None)
    st.session_state.pop('_regional_pending_edit', None)
    st.session_state.pop('_regional_cancel_edit', None)


def initialize(mode, geo, curve, base_year):
    docs = st.session_state.setdefault('planning_documents', {})
    if mode not in docs:
        region = '44' if mode == 'research' and curve else geo.sgg_code.iloc[0]
        workflow = 'research' if mode == 'research' else 'emissions'
        docs[mode] = make_document(new_draft(workflow, region, base_year,
                                  mode if mode in ('long_term', 'short_term') else None))
        if mode in ('long_term', 'short_term'):
            from clicomap.planning.impact_contract import empty_assessment
            from clicomap.planning.economics import empty_economics
            from clicomap.planning.representative import default_profile, default_cost_profile
            draft = docs[mode]['draft']
            draft['assessment'] = {**empty_assessment(), 'representative': default_profile()}
            from clicomap.data_access.population import with_regional_population
            draft['assessment']['representative'] = with_regional_population(draft['assessment']['representative'], region)
            from .observed_reference import with_observed_reference
            draft['assessment']['representative'] = with_observed_reference(draft['assessment']['representative'], region)
            if mode == 'short_term':
                from clicomap.planning.acute_health import default_profile as acute_profile
                context = draft['assessment']['representative'].get('population_context', {})
                draft['acute_health'] = acute_profile(context.get('total', 100000.))
            costs = empty_economics()
            if mode == 'long_term':
                from clicomap.planning.ev_subsidies import default_profile as activity_profile, NOTICE
                from .activity_cost_inputs import with_region
                costs.update(enabled=True, activity=with_region(activity_profile(), region), note=NOTICE)
            else:
                costs.update(enabled=True, representative=default_cost_profile(), note=default_cost_profile()['source'])
            draft['decision_support'] = dict(version=1, economics=costs)
    if st.session_state.get('planning_loaded_mode') != mode or 'pw_name' not in st.session_state:
        old_mode = st.session_state.get('planning_loaded_mode')
        editors = st.session_state.setdefault('planning_editors', {})
        if old_mode:
            editors[old_mode] = {key: deepcopy(value) for key, value in st.session_state.items()
                                if (is_editor_key(key, old_mode) and not key.endswith(('rp_submit', 'rp_weekdays', 'rp_reset', 'rp_cancel')))
                                or key in ('regional_editing', '_regional_pending_edit')}
        set_from_draft(docs[mode]['draft'])
        st.session_state.update(deepcopy(editors.get(mode, {})))
        st.session_state['planning_loaded_mode'] = mode
    return docs[mode]


def copy_plan(source, target):
    draft = deepcopy(st.session_state.planning_documents[st.session_state.pw_mode]['draft'])
    draft['reference_mode'] = st.session_state.pw_reference_mode
    draft['plans'] = {key: deepcopy(st.session_state[package]) for key, package in PACKAGES.items()}
    draft['reductions'] = {key: st.session_state.get(f'pw_rate_{key}', 0.) for key in PACKAGES}
    draft['b_enabled'] = st.session_state.pw_b_enabled
    copied = copy_alternative(draft, source, target)
    if 'multi_species' in copied:
        st.session_state['pw_multi_species'] = deepcopy(copied['multi_species'])
        st.session_state.planning_documents[st.session_state.pw_mode]['draft']['multi_species'] = deepcopy(copied['multi_species'])
        for key in list(st.session_state):
            if key.startswith(f'pw_multi_{target}_'):
                del st.session_state[key]
    if draft['workflow'] == 'research':
        st.session_state[f'pw_rate_{target}'] = copied['reductions'][target]
    else:
        st.session_state[PACKAGES[target]] = copied['plans'][target]
        # A copy commits saved policies only. An unsaved form must not survive
        # as a new policy or keep comparison disabled after that operation.
        reset_editor(st.session_state.pw_region)
        st.session_state[editor_key('rp_package')] = PACKAGES[target]
    st.session_state['pw_b_enabled'] = copied['b_enabled']
    st.session_state.pop('regional_editing', None)
    st.session_state['regional_notice'] = f'{"기준" if source == "reference" else source + "안"}을 복사해 {target}안을 만들었습니다. 기존 조치를 유지한 상태에서 규모를 수정하세요.'


def activate_plan(plan):
    """Select the destination before widgets mount; never move a saved policy."""
    if st.session_state.get('regional_editing') or st.session_state.get('_regional_pending_edit'):
        return
    mode=st.session_state.pw_mode
    buffers=preserve_active_editor()
    reset_editor(st.session_state.pw_region,preserve_buffer=True)
    st.session_state.update(deepcopy(buffers.get(PACKAGES[plan],{})))
    if plan == 'B':
        st.session_state['pw_b_enabled'] = True
    st.session_state[editor_key('rp_package')] = PACKAGES[plan]


def preserve_active_editor():
    mode=st.session_state.pw_mode
    buffers=st.session_state.setdefault('_planning_plan_editors',{}).setdefault(mode,{})
    previous=st.session_state.get(editor_key('rp_package'),PACKAGES['A'])
    buffers[previous]={key:deepcopy(st.session_state[key]) for key in st.session_state
        if is_editor_key(key,mode) and not key.endswith(('rp_submit','rp_weekdays','rp_reset','rp_cancel'))}
    return buffers


def reset_editor(region, *, preserve_buffer=False):
    if not preserve_buffer:
        mode=st.session_state.get('pw_mode','emissions')
        package=st.session_state.get(editor_key('rp_package'),PACKAGES['A'])
        st.session_state.get('_planning_plan_editors',{}).get(mode,{}).pop(package,None)
    for key in list(st.session_state):
        if is_editor_key(key):
            del st.session_state[key]
    draft = deepcopy(st.session_state.planning_documents[st.session_state.pw_mode]['draft'])
    draft['region'] = region
    st.session_state.update(_editor_defaults(draft))
    st.session_state.pop('regional_editing', None)
    st.session_state.pop('_regional_pending_edit', None)
    st.session_state.pop('_regional_cancel_edit', None)
