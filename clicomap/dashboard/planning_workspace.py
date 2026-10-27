"""Compose the region-first planning workflow from focused screen modules."""
from .evidence_notes import caption as evidence_caption
from copy import deepcopy
from datetime import date
import streamlit as st
from .planning_keys import editor_key, is_editor_key
from clicomap.scenarios.regional import POLLUTANTS
from . import (planning_data as data, planning_inputs as inputs_ui, planning_results as results,
               planning_state as state, policy_editor as editor, planning_navigation as navigation, decision_support)
from .planning_state import PACKAGES
from clicomap.planning.documents import dumps, document_for_save
from clicomap.planning.drafts import evaluation_window, period_label
from clicomap.planning.validation import validate_draft
from .policy_presentation import SPECIES_LABELS
from . import planning_settings
from .planning_guidance import scope_notices
from clicomap.planning.state import update_draft

MODES = navigation.MODES


def render():
    revisions = data.input_revision()
    geo = data.load_geography()
    try:
        curve = data.load_curve()
        curve_error = None
    except (ValueError, KeyError, OSError) as exc:
        curve, curve_error = None, str(exc)
    pending = st.session_state.pop('planning_pending_import', None)
    if pending:
        st.session_state.setdefault('_planning_plan_editors',{}).pop(pending,None)
        st.session_state.setdefault('_planning_analysis_archive', {}).pop(pending, None)
        state.set_from_draft(st.session_state.planning_documents[pending]['draft'])
        st.session_state['planning_loaded_mode'] = pending
        st.session_state['planning_imported_mode'] = pending
    st.title('우리 지역의 저감대책 비교')
    if st.session_state.get('pw_mode', st.session_state.get('planning_active_mode')) == 'short_term':
        st.write('비상저감조치의 시행일과 강도를 정하고, 예산·NOx 감축량·근거를 함께 비교하세요.')
    else:
        st.write('대책과 시행 규모를 정하고, 감축 효과와 적용 가정·근거를 함께 비교하세요.')
    # Initialize state before the radio is created, including when switching workflow.
    mode = st.session_state.get('pw_mode', st.session_state.get('planning_active_mode', 'long_term'))
    document = state.initialize(mode, geo, curve, 2023)
    # Recording an observation can rerun before the collapsed settings mount.
    # Keep their common fields (and the name at the end) through widget cleanup.
    for field, value in document['draft'].items():
        if field not in ('plans', 'reductions'):
            widget = f'pw_{field}'
            st.session_state[widget] = st.session_state.get(widget, deepcopy(value))
    for key in list(st.session_state):
        if (is_editor_key(key) and not key.endswith(('rp_submit', 'rp_weekdays', 'rp_reset', 'rp_cancel'))) or key.startswith(('planning_purpose_', 'planning_step_')):
            st.session_state[key]=st.session_state[key]
    modes = [key for key in MODES if key != 'emissions' or key == mode]
    mode = st.radio('비교할 내용', modes, format_func=MODES.get, horizontal=True, key='pw_mode', label_visibility='collapsed')
    if mode != st.session_state.planning_loaded_mode:
        st.rerun()
    st.session_state['planning_active_mode'] = mode
    navigation.render_compatibility_tools(mode, 'emissions' in st.session_state.planning_documents)
    navigation.render_mode_guide(mode)
    guide = navigation.journey(mode)
    # Hidden reference/B widgets must not erase their saved inputs on later reruns.
    for key in PACKAGES:
        widget = f'pw_rate_{key}'
        st.session_state[widget] = st.session_state.get(widget, document['draft']['reductions'][key])
    note = st.session_state.pop('planning_import_notice', None) or st.session_state.pop('regional_notice', None)
    if note:
        st.success(note)
    if mode == 'research' and curve is None:
        st.info('연구용 농도 반응 자료가 준비되지 않았습니다. 위의 장기 투자 계획 또는 단기 비상 대응에서 대책을 구성하고 저장할 수 있습니다.')
        if curve_error:
            with st.expander('자료 확인'):
                st.text(curve_error)
        inputs_ui.render_import_panel(geo, curve)
        return
    inputs = (None, None, None)
    if mode != 'research':
        _, capss, edges, weather = data.load_inputs()
        if capss is None or edges is None or capss.empty or edges.empty:
            st.info('지역 배출자료가 아직 준비되지 않았습니다. 농도 변화 비교는 위의 연구용 경로에서 이용할 수 있습니다.')
            inputs_ui.render_import_panel(geo, curve)
            return
        inputs = (capss, edges, weather)
        years = sorted(map(int, capss.year.unique()))
        if st.session_state.pw_base_year not in years:
            st.warning('저장한 배출 기준연도가 현재 자료에 없습니다. 전문가 설정에서 사용 가능한 연도를 확인하세요.')
            st.session_state.pw_base_year = years[-1]
    names = dict(zip(curve.bundle['receptor_ids'], curve.bundle['receptor_names'])) if mode == 'research' else dict(zip(geo.sgg_code, geo.sido_name + ' ' + geo.sgg_short_name))
    draft = deepcopy(document['draft'])
    period_valid = True
    # Region and period are shared by the policy editor and budget search.
    budget_tab = None
    project=mode in ('long_term','short_term')
    if project:
        step_summary = st.empty()
        context_step, policy_step, result_tab = navigation.render_steps(mode)
        with context_step:
            region_column = st.container()
        with policy_step:
            budget_tab,scenario_tab=st.tabs(['예산 내 정책 찾기','정책 비교'],default='정책 비교',
                key='planning_purpose_'+mode,on_change='rerun')
        save_tab = result_tab
    else:
        region_column = st.container()
        if st.session_state.get('planning_view') == '예산 안에서 정책 찾기':
            st.session_state['planning_view'] = '시나리오 설정'
        scenario_tab, result_tab, save_tab = st.tabs(['시나리오 설정', '결과 보기', '저장·공유'],
                                                   key='planning_view', on_change='rerun')
    with scenario_tab:
        policy_column = st.container()
    if not project:
        with save_tab:
            inputs_ui.render_import_panel(geo, curve)
    with region_column, st.container(border=True, key='planning_context'):
        st.subheader(guide['context'])
        region_select,material_select=st.columns([2,1]) if project else (st.container(),None)
        region_select.selectbox('결과를 볼 지역', list(names), format_func=names.get, key='pw_region',
                    help='결과를 확인할 지역입니다. 이미 등록한 정책의 적용 지역은 바뀌지 않습니다.')
        if project:
            material_select.selectbox('비교할 배출물질',[p for p,col in POLLUTANTS.items() if col in capss],
                format_func=SPECIES_LABELS.get,key='pw_pollutant')
        with st.container() if project else st.expander('비교 기준 변경', expanded=False):
            st.selectbox('비교 기준', ['none', 'planned'], format_func=lambda v: '추가 대책 없음' if v == 'none' else '예정 계획 유지', key='pw_reference_mode')
            evidence_caption('기본은 추가 대책이 없는 경우와 비교합니다. 이미 예정된 조치가 있다면 기준 계획에 등록하세요.')
        if mode == 'research':
            st.info('지원 범위 · 충남 Industry 배출 묶음 0~30% 감축 → 17개 시도 농도 변화 · 대표 4개월 평균')
            evidence_caption('공개 모형의 고정 조건입니다. 시군구·개별 시설·NOx 단독 감축, 완전한 연평균과 미래 농도 예보는 지원하지 않습니다.')
        elif mode in ('long_term', 'short_term'):
            period_valid = inputs_ui.render_project_period(draft, capss)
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
            evidence_caption(f'CAPSS {base_year}년 기준 · 최대 366일 · 평가기간 내 일별 배출률의 평균 · 농도 변화 미지원')
        for key in draft:
            if key not in ('plans', 'reductions'):
                draft[key] = deepcopy(st.session_state.get(f'pw_{key}', draft[key]))
        if mode != 'research':
            from .history_replay import render as render_replay
            render_replay(draft['region'], dict(zip(geo.sgg_code, geo.sido_name + ' ' + geo.sgg_short_name)),project_kind=mode)
        source_panel=st.expander('지역 현황과 자료 출처',expanded=False,key='pw_context_open',on_change='rerun')
        with source_panel:
            if source_panel.open:
                inputs_ui.render_context(draft, geo, capss if mode != 'research' else None)
            # Observation/forecast inputs must remain mounted to retain entered
            # evidence through policy saves and period changes; their I/O is cached.
            decision_support.render_context(draft, geo, capss if mode != 'research' else None)
        source_summary = st.empty()
        if project:
            name,load=st.columns([3,1],vertical_alignment='bottom')
            name.text_input('계획 이름',max_chars=120,key='pw_name')
            with load.popover('계획 불러오기',width='stretch'):
                inputs_ui.render_import_panel(geo,curve,compact=True)
            save_slot=st.container()
            st.button('② 정책 입력으로 계속', key='pw_context_next',
                      on_click=navigation.go_to_step, args=(mode, 1), disabled=not period_valid)
    with region_column, st.expander('세부 설정 · 배출·농도·건강·비용', expanded=False):
        if mode != 'research':
            inputs_ui.render_emission_settings(draft, capss, include_pollutant=False)
        for key in draft:
            if key not in ('plans', 'reductions'):
                draft[key] = deepcopy(st.session_state.get(f'pw_{key}', draft[key]))
        decision_support.render_economics(draft, blocked=not period_valid, calculation=document.get('calculation'))
        from .impact import render_inputs as render_impact_inputs
        render_impact_inputs(draft, document.get('calculation'))
        st.text_area('입력 근거 · 주요 가정', max_chars=4000, key='pw_input_note',
                     placeholder='예: 대상 비중의 출처, 아직 확인하지 못한 효율, 비교 목적')
    if project:
        step_summary.caption(f'{names.get(draft["region"], draft["region"])} · '
                             f'{SPECIES_LABELS.get(draft["pollutant"], draft["pollutant"])} · '
                             + (period_label(draft) if period_valid else '평가기간을 확인해 주세요.'))
    if project and budget_tab.open and not result_tab.open:
        draft['name']=st.session_state.pw_name
        draft['plans']={key:deepcopy(st.session_state[package]) for key,package in PACKAGES.items()}
        draft['b_enabled']=st.session_state.pw_b_enabled
        with source_summary.container():planning_settings.render_summary(draft)
        with budget_tab:
            if mode=='long_term':
                from .long_term_candidates import render as render_budget
            else:
                from .candidate_explorer import render as render_budget
            render_budget(draft,capss,data.data_versions(mode,curve),blocked=not period_valid,**({'standalone':True} if mode=='short_term' else {}))
        document=update_draft(document,draft)
        st.session_state.planning_documents[mode]=document
        with save_slot:
            _save_plan(draft,document,mode,geo,curve,False,period_valid)
        return
    current_scope = dict(draft, plans={key: st.session_state[package] for key, package in PACKAGES.items()})
    with scenario_tab:
        for message in scope_notices(current_scope, names):
            st.warning(message)
    editor_pending = False
    plans_slot = None
    with policy_column, st.container(border=True, key='policy_editor_card'):
        st.subheader(guide['policies'])
        if mode != 'research':
            editor.load_editor()
        # Enable B before the editor computes its selectable packages.
        if mode == 'research':
            inputs_ui.render_copy_controls(draft)
            draft['b_enabled'] = st.session_state.pw_b_enabled
            inputs_ui.render_research_inputs(draft)
        else:
            from .planning_layout import inject_composer_style
            inject_composer_style()
            with st.container(key='policy_composer'):
                overview, form = st.columns([1, 1.35], gap='large')
                with overview, st.container(key='policy_overview'):
                    st.markdown('#### 현재 계획')
                    inputs_ui.render_copy_controls(draft)
                    draft['b_enabled'] = st.session_state.pw_b_enabled
                    plans_slot = st.empty()
                with form:
                    form_slot = st.container(key='policy_form')
            if not st.session_state.get(editor_key('rp_targets')):
                st.session_state[editor_key('rp_targets')] = [draft['region']]
            if mode == 'emissions':
                with st.expander('새 정책 작성 · 입력 초기화', expanded=False):
                    st.button('내 지역에 새 정책 작성', on_click=state.reset_editor, args=(draft['region'],), key='pw_use_region')
            with form_slot:
                selected = st.session_state.get(editor_key('rp_package'), PACKAGES['A'])
                label = next(k for k, value in PACKAGES.items() if value == selected)
                st.markdown('#### ' + ('기준 계획' if label == 'reference' else label + '안') + ' · 정책 입력')
                evidence_caption('정책을 저장하면 왼쪽 목록에 추가됩니다. 한 안의 정책은 함께 적용됩니다.')
                editor_pending = editor.render_editor(geo, geo.sgg_code.tolist(), names, date(draft['year'], 1, 1),
                    draft['base_year'], draft.get('project_kind', 'legacy'), *evaluation_window(draft), capss=capss)
            editor_pending = bool(editor_pending or st.session_state.get('regional_editing'))
    draft['input_note'] = st.session_state.pw_input_note
    draft['plans'] = {key: deepcopy(st.session_state[package]) for key, package in PACKAGES.items()}
    draft['reductions'] = {key: st.session_state.get(f'pw_rate_{key}', 0.) for key in PACKAGES}
    draft['b_enabled'] = st.session_state.pw_b_enabled
    # Widget events update state before this run; include the latest saved name.
    draft['name'] = st.session_state.pw_name
    with scenario_tab, st.container() if project else st.popover('분석 범위·판단 조건', width='stretch'):
        from .planning_analysis import render_inputs as render_analysis_inputs
        render_analysis_inputs(draft)
        from .decision_review import render_inputs as render_review_inputs
        render_review_inputs(draft)
    if budget_tab is not None and not project:
        with budget_tab:
            st.subheader('예산 안에서 정책 찾기')
            evidence_caption('예산·최대 제한일·최소 감축 목표를 입력하고 후보를 확인하세요. A/B 대안을 먼저 구성할 필요는 없습니다.')
            evidence_caption('현재 탐색 범위: 차량 운행제한 · 한 시군구 · 단기 도로이동 NOx. 차량＋사업장 조합의 예산 탐색은 지원하지 않습니다.')
            if draft['pollutant'] != 'NOx':
                st.info('이 메뉴는 NOx 후보 탐색을 지원합니다. 위 세부 설정에서 비교할 배출물질을 NOx로 선택하세요.')
            else:
                from .candidate_explorer import render as render_candidates
                render_candidates(draft, capss, data.data_versions(mode, curve),
                    blocked=editor_pending or not period_valid, standalone=True)
    if mode == 'short_term':
        from .acute_health import render_inputs as render_acute_inputs
        with scenario_tab:
            render_acute_inputs(draft)
    with source_summary.container():
        planning_settings.render_summary(draft)
    if project:
        with scenario_tab:
            st.button('③ 효과·근거 비교로 이동', key='pw_policy_next',
                      on_click=navigation.go_to_step, args=(mode, 2))
    document = update_draft(document, draft)
    st.session_state.planning_documents[mode] = document
    versions = data.data_versions(mode, curve)
    if revisions != data.input_revision():
        st.warning('자료를 읽는 중 파일이 변경되었습니다. 화면을 새로고침해 주세요.')
        return
    if not project:
        with policy_column:
            st.button('결과 계산하기', key='pw_run_scenario', type='primary', width='stretch',
                      disabled=editor_pending or not period_valid, on_click=_show_results)
    with result_tab, st.container(border=True, key='policy_result_card'):
        results.render(draft, document, versions, names, geo, curve, inputs, editor_pending, revisions, period_valid=period_valid)
    if plans_slot is not None:
        with plans_slot.container():
            inputs_ui.render_plans(draft, names, document.get('calculation'), compact=True)
    if project:
        with save_slot:
            _save_plan(draft,document,mode,geo,curve,editor_pending,period_valid)
        with result_tab:
            results.render_downloads(draft,document,versions,names,geo,curve,inputs,editor_pending or not period_valid,revisions)
        return
    with save_tab, st.container(border=True, key='planning_save'):
        st.subheader('4. 저장·공유')
        evidence_caption('계획 파일은 다음 작업을 이어갈 때, 보고서·CSV는 계산 결과를 공유할 때 사용하세요.')
        with st.expander('계획 이름 변경', expanded=False):
            st.text_input('계획 이름', max_chars=120, key='pw_name')
        invalid = None
        saved = ''
        try:
            validate_draft(draft, geo.sgg_code.tolist(), curve.bundle['receptor_ids'] if curve else [])
            saved = dumps(document_for_save(document))
        except (ValueError, TypeError, KeyError) as exc:
            invalid = str(exc)
        signature = planning_settings.render_save_status(mode, saved)
        st.download_button('계획 파일 내려받기', saved,
                           'clicomap-plan.json', 'application/json', key='pw_save', width='stretch',
                           on_click=planning_settings.mark_download, args=(mode, signature),
                           disabled=bool(invalid) or bool(editor_pending) or not period_valid)
        if invalid:
            evidence_caption(f'저장 전 확인: {invalid}')
        if editor_pending:
            evidence_caption('저장 전 정책 입력을 먼저 추가·수정 저장하거나 취소하세요. 편집 중인 입력은 계획 파일에 포함되지 않습니다.')
        results.render_downloads(draft, document, versions, names, geo, curve, inputs, editor_pending or not period_valid, revisions)
    with save_tab:
        evidence_caption('대안에 추가한 입력은 현재 세션에 보존됩니다. 다음 작업을 위해 계획 파일을 내려받아 보관하세요.')


def _show_results():
    st.session_state['planning_view'] = '결과 보기'
    st.session_state['planning_run_requested'] = True


def _save_plan(draft,document,mode,geo,curve,editing,period_valid):
    invalid=None;payload=''
    try:
        validate_draft(draft,geo.sgg_code.tolist(),curve.bundle['receptor_ids'] if curve else [])
        payload=dumps(document_for_save(document))
    except (ValueError,TypeError,KeyError) as exc:invalid=str(exc)
    signature=planning_settings.render_save_status(mode,payload)
    st.download_button('계획 파일 내려받기',payload,'clicomap-plan.json','application/json',key='pw_save',
        on_click=planning_settings.mark_download,args=(mode,signature),disabled=bool(invalid) or editing or not period_valid)
    if editing:evidence_caption('현재 입력을 먼저 A안/B안에 저장하세요. 저장한 정책과 이전 계산은 유지됩니다.')
    else:evidence_caption('파일에는 각 안에 저장한 정책을 담습니다. 작성 중인 입력은 현재 세션에만 보존됩니다.')
    if invalid:evidence_caption('저장 전 확인: '+invalid)
