"""Choose one compatible calculation path without changing its saved contract."""
from .evidence_notes import caption as evidence_caption
from copy import deepcopy
import streamlit as st

ANALYSES = {
    'standard': '기본 배출 비교',
    'road': '도로이동 NOx · 활동 패턴·준수율',
    'compound': '차량＋사업장 NOx · 비용·민감도',
    'multi': '다물질 · 정책별 배출 근거 원장',
}
FIELDS = {'road': 'road_comparison', 'compound': 'compound_comparison', 'multi': 'multi_species'}
TOGGLES = {'road': 'pw_road_enabled', 'compound': 'pw_compound_enabled', 'multi': 'pw_multi_enabled'}


def selected_analysis(draft):
    return next((kind for kind in ('multi', 'compound', 'road') if FIELDS[kind] in draft), 'standard')


def _change_analysis():
    mode = st.session_state['planning_active_mode']
    draft = st.session_state['planning_documents'][mode]['draft']
    previous = selected_analysis(draft)
    selected = st.session_state['pw_analysis_type']
    archive = st.session_state.setdefault('_planning_analysis_archive', {}).setdefault(mode, {})
    for kind, field in FIELDS.items():
        if field in draft:
            archive[field] = deepcopy(draft[field])
        if kind != selected:
            draft.pop(field, None)
            st.session_state.pop('pw_' + field, None)
        elif field in archive:
            draft[field] = deepcopy(archive[field])
            st.session_state['pw_' + field] = deepcopy(draft[field])
        st.session_state[TOGGLES[kind]] = kind == selected
    if selected == 'multi':
        if 'assessment' in draft:
            archive['assessment'] = deepcopy(draft.pop('assessment'))
        st.session_state.pop('pw_assessment', None)
        st.session_state['pw_impact_enabled'] = False
    elif previous == 'multi' and 'assessment' in archive:
        draft['assessment'] = deepcopy(archive['assessment'])
        st.session_state['pw_assessment'] = deepcopy(draft['assessment'])
        st.session_state['pw_impact_enabled'] = True


def render_inputs(draft):
    if draft.get('project_kind') != 'short_term':
        return
    st.session_state.setdefault('pw_analysis_type', selected_analysis(draft))
    selected = st.radio('계산할 분석', list(ANALYSES), format_func=ANALYSES.get,
                        key='pw_analysis_type', on_change=_change_analysis)
    evidence_caption('계산 범위가 다른 분석은 하나씩 선택합니다. 전환한 설정은 세션 안에서 보관하며 등록한 정책과 이전 계산은 유지합니다.')
    if selected == 'road':
        from .road_comparison import render_inputs as render
    elif selected == 'compound':
        from .compound_comparison import render_inputs as render
    elif selected == 'multi':
        from .multi_species import render_inputs as render
    else:
        return
    render(draft, managed=True)
