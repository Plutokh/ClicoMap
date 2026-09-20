"""Compose the region-first planning workflow from focused screen modules."""
from copy import deepcopy
from datetime import date
import streamlit as st
from .planning_keys import editor_key
from clicomap.scenarios.regional import POLLUTANTS
from . import (planning_data as data, planning_inputs as inputs_ui, planning_results as results,
               planning_state as state, policy_editor as editor)
from .planning_state import PACKAGES
from clicomap.planning.documents import dumps, document_for_save
from clicomap.planning.drafts import evaluation_window
from clicomap.planning.validation import validate_draft
from .policy_presentation import SPECIES_LABELS
from clicomap.planning.state import update_draft

MODES = {'long_term': '장기 저감 계획', 'short_term': '단기 저감 실행',
         'research': '농도 변화 비교 · 연구용', 'emissions': '기존 배출 계획'}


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
        state.set_from_draft(st.session_state.planning_documents[pending]['draft'])
        st.session_state['planning_loaded_mode'] = pending
        st.session_state['planning_imported_mode'] = pending
    st.markdown('<div class="policy-eyebrow">대책 검토 → 같은 조건의 비교 → 계획 저장</div>', unsafe_allow_html=True)
    st.title('우리 지역의 저감대책 비교')
    st.write('기준 계획에서 대안을 만들고, 우리 지역과 주변 지역의 변화를 확인하세요.')
    # Initialize state before the radio is created, including when switching workflow.
    mode = st.session_state.get('pw_mode', st.session_state.get('planning_active_mode', 'long_term'))
    document = state.initialize(mode, geo, curve, 2023)
    modes = [key for key in MODES if key != 'emissions' or key in st.session_state.planning_documents]
    mode = st.radio('비교할 내용', modes, format_func=MODES.get, horizontal=True, key='pw_mode', label_visibility='collapsed')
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
    name_col, save_col = st.columns([3, 1], vertical_alignment='bottom')
    with name_col:
        st.text_input('계획 이름', max_chars=120, key='pw_name')
    save_slot = save_col.empty()
    inputs_ui.render_import_panel(geo, curve)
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
        elif mode in ('long_term', 'short_term'):
            inputs_ui.render_project_period(draft, capss)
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
            inputs_ui.render_emission_settings(draft, capss)
        for key in draft:
            if key not in ('plans', 'reductions'):
                draft[key] = deepcopy(st.session_state.get(f'pw_{key}', draft[key]))
        inputs_ui.render_context(draft, geo, capss if mode != 'research' else None)
    left, right = st.columns([1, 1.45], gap='large')
    editor_pending = False
    with left:
        with st.container(border=True, key='policy_editor_card'):
            if mode == 'research':
                inputs_ui.render_research_inputs(draft)
            else:
                st.subheader('2. 대책과 적용 규모')
                editor.load_editor()
                if not st.session_state.get(editor_key('rp_targets')):
                    st.session_state[editor_key('rp_targets')] = [draft['region']]
                st.button('내 지역에 새 정책 작성', on_click=state.reset_editor, args=(draft['region'],), key='pw_use_region')
                editor_pending = editor.render_editor(geo, geo.sgg_code.tolist(), names, date(draft['year'], 1, 1),
                    draft['base_year'], draft.get('project_kind', 'legacy'), *evaluation_window(draft))
            inputs_ui.render_copy_controls(draft)
            st.text_area('입력 근거 · 주요 가정', max_chars=4000, key='pw_input_note',
                         placeholder='예: 대상 비중의 출처, 아직 확인하지 못한 효율, 비교 목적')
            st.caption('빈 기본값은 권장 목표가 아닙니다. 실제 근거가 없으면 가정임을 남겨 주세요.')
        if mode != 'research':
            inputs_ui.render_plans(draft, names)
    draft['input_note'] = st.session_state.pw_input_note
    draft['plans'] = {key: deepcopy(st.session_state[package]) for key, package in PACKAGES.items()}
    draft['reductions'] = {key: st.session_state.get(f'pw_rate_{key}', 0.) for key in PACKAGES}
    draft['b_enabled'] = st.session_state.pw_b_enabled
    document = update_draft(document, draft)
    st.session_state.planning_documents[mode] = document
    versions = data.data_versions(mode, curve)
    if revisions != data.input_revision():
        st.warning('자료를 읽는 중 파일이 변경되었습니다. 화면을 새로고침해 주세요.')
        return
    with right:
        with st.container(border=True, key='policy_result_card'):
            results.render(draft, document, versions, names, geo, curve, inputs, editor_pending, revisions)
    with save_slot.container():
        invalid = None
        saved = ''
        try:
            validate_draft(draft, geo.sgg_code.tolist(), curve.bundle['receptor_ids'] if curve else [])
            saved = dumps(document_for_save(document))
        except (ValueError, TypeError, KeyError) as exc:
            invalid = str(exc)
        st.download_button('계획 파일 저장', saved,
                           'clicomap-plan.json', 'application/json', key='pw_save', width='stretch', disabled=bool(invalid))
        if invalid:
            st.caption(f'저장 전 확인: {invalid}')
    st.caption('입력은 현재 세션에만 보존됩니다. 다음에 이어서 작업하려면 계획 파일을 저장하세요.')
