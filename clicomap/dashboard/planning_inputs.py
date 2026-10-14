"""Planning input sections and import controls."""
from .evidence_notes import caption as evidence_caption
from hashlib import sha256
from contextlib import nullcontext
import streamlit as st
from clicomap.scenarios.regional import POLLUTANTS
from . import planning_data as data, planning_state as state, policy_editor as editor
from .planning_state import PACKAGES
from clicomap.planning.drafts import document_mode, new_draft
from clicomap.planning.documents import migration_source_bytes
from clicomap.planning.project_migration import preview_migration, migrate_project
from .policy_presentation import SPECIES_LABELS, policy_description
from clicomap.planning.state import replace_document


def render_context(draft, geo, capss=None):
    with st.expander('관측 현황 · 자료 기준 확인'):
        annual = data.observed_context(None)
        if annual.empty:
            evidence_caption('현황을 보여줄 실측 자료가 없습니다. 정책 입력과 비교는 계속할 수 있습니다.')
        else:
            latest = int(annual.year.max())
            region = draft['region']
            selected = annual[annual.year.eq(latest) & (annual.sgg_code.str.startswith(region) if draft['workflow'] == 'research' else annual.sgg_code.eq(region))]
            valid = selected.pm25.notna()
            if valid.any():
                st.write(f'**{latest}년 관측 PM2.5: {selected.pm25.mean():.1f} µg/m³**')
                evidence_caption(f'AirKorea 실측 · 관측값이 있는 시군구 {valid.sum()}/{len(selected)}곳 · 각 지역은 보유 관측일 평균, 시도값은 이 지역들의 단순평균')
                partial = int((valid & selected.coverage.lt(.75)).sum())
                if partial:
                    evidence_caption(f'유효 관측일이 연간 일수의 75% 미만인 시군구 {partial}곳도 포함합니다.')
            else:
                evidence_caption(f'{latest}년에는 이 지역의 유효 관측값이 없습니다.')
        if draft['workflow'] == 'research':
            evidence_caption('농도 변화 계산은 공개 모형의 2015년 배출재고·2017년 기상 조건입니다. 위 관측 현황에 변화량을 더해 미래 농도로 표시하지 않습니다.')
        elif capss is not None:
            column = POLLUTANTS[draft['pollutant']]
            part = capss[capss.year.eq(draft['base_year']) & capss.sgg_code.eq(draft['region'])]
            if column in part and part[column].notna().any():
                major = part.sort_values(column, ascending=False).iloc[0]
                st.write(f'주요 배출 부문 · {major.sector}: {major[column]:,.1f} t/년 ({draft["pollutant"]}, {draft["base_year"]}년 CAPSS)')
            else:
                evidence_caption('선택 지역·물질의 부문별 배출자료가 없습니다.')
            evidence_caption('관측연도, 배출재고 기준연도, 평가연도는 서로 다릅니다. 평가연도의 실제 날씨나 농도를 예보하지 않습니다.')


def render_import_panel(geo, curve, *, compact=False):
    with nullcontext() if compact else st.expander('저장한 계획 불러오기'):
        uploaded = st.file_uploader('계획 JSON 파일', type=['json'], key='pw_upload',
                                    help='v5/v4 계획 또는 이전 v3 설정 파일. 파일 선택만으로 현재 계획을 바꾸지 않습니다.')
        evidence_caption('불러오면 이 비교 유형의 현재 입력을 대체합니다. 필요한 계획은 먼저 4단계의 계획 파일 내려받기로 보관하세요.')
        current = st.session_state.get('planning_documents', {}).get(st.session_state.get('planning_active_mode'), {})
        original = migration_source_bytes(current)
        if original is not None:
            st.download_button('이관 전 원본 파일 내려받기', original, 'clicomap-original.json',
                               'application/json', key='pw_original')
            evidence_caption('이관 전 원문과 이전 계산은 계획 파일 안에 보존됩니다. 새 목적의 결과는 다시 계산해야 합니다.')
        preview, raw = None, None
        receptors = curve.bundle['receptor_ids'] if curve else geo.sgg_code.str[:2].unique().tolist()
        codes = geo.sgg_code.tolist()
        action = 'compatibility'
        if uploaded is not None:
            try:
                raw = uploaded.getvalue()
                preview = preview_migration(raw, codes, receptors)
                identity = sha256(raw).hexdigest()
                if st.session_state.get('planning_import_file') != identity:
                    st.session_state['pw_import_action'] = 'compatibility'
                    st.session_state['planning_import_file'] = identity
                labels = {'compatibility': '저장된 유형으로 열기', 'long_term': '장기 저감 계획으로 이관',
                          'short_term': '단기 저감 실행으로 이관'}
                choices = ['compatibility'] + [kind for kind, option in preview['options'].items() if option['available']]
                if st.session_state.get('pw_import_action') not in choices:
                    st.session_state['pw_import_action'] = 'compatibility'
                if preview['source_schema'] in (3, 4):
                    action = st.radio('불러오는 방법', choices, format_func=labels.get, key='pw_import_action')
                    for kind, option in preview['options'].items():
                        if not option['available']:
                            evidence_caption(f'{labels[kind]} 불가: {option["reason"]}')
                    if action != 'compatibility':
                        st.info('정책·가정·평가기간을 유지해 새 목적의 입력을 만듭니다. 원본은 보존하고 새 계산은 비워 둡니다.')
            except (ValueError, UnicodeError) as exc:
                st.error(f'{exc} 현재 계획은 유지했습니다.')
        if st.button('파일 확인 후 불러오기', disabled=preview is None, key='pw_import'):
            try:
                document = (preview['document'] if action == 'compatibility'
                            else migrate_project(raw, action, codes, receptors))
                mode = document_mode(document['draft'])
                st.session_state.setdefault('planning_editors', {}).pop(mode, None)
                st.session_state.setdefault('_planning_plan_editors', {}).pop(mode, None)
                st.session_state['planning_documents'] = replace_document(
                    st.session_state.get('planning_documents', {}), document)
                st.session_state['planning_pending_import'] = mode
                st.session_state['planning_import_notice'] = ('원본을 보존하고 새 목적의 계획으로 이관했습니다. ' if action != 'compatibility'
                    else '계획을 불러왔습니다. ') + '입력과 자료 버전을 확인하고 다시 계산해 주세요. 저장된 결과는 이전 기록으로 보존합니다.'
                st.rerun()
            except (ValueError, UnicodeError) as exc:
                st.error(f'{exc} 현재 계획은 유지했습니다.')


def render_research_inputs(draft):
    evidence_caption('감축 대상은 충청남도 전체 Industry 배출 묶음입니다. 결과 지역을 바꿔도 감축 대상은 이동하지 않습니다.')
    if draft['reference_mode'] == 'planned':
        st.number_input('기준 계획 감축률 (%)', 0., 30., step=1., key='pw_rate_reference')
        evidence_caption('기준과 대안의 감축률은 모두 원모형 재고 대비 누적 비율입니다.')
    st.number_input('A안 감축률 (%)', 0., 30., step=1., key='pw_rate_A')
    if st.session_state.pw_b_enabled:
        st.number_input('B안 감축률 (%)', 0., 30., step=1., key='pw_rate_B')
    evidence_caption('지원 범위 0~30% · 권장 감축률은 제공하지 않습니다. 0%는 추가 감축 없음입니다.')
    with st.expander('감축률 입력 예시'):
        st.write('기준 10%, A안 20%는 원모형 재고에서 각각 10%, 20%를 줄인 두 상태를 비교합니다. 기준에서 추가로 20%를 줄인다는 뜻이 아닙니다.')


def render_copy_controls(draft):
    if draft['workflow'] != 'research':
        from .planning_keys import editor_key
        selected = st.session_state.get(editor_key('rp_package'), PACKAGES['A'])
        labels = ('A', 'B', 'reference') if draft['reference_mode'] == 'planned' else ('A', 'B')
        for column, plan in zip(st.columns(len(labels)), labels):
            label = '기준 계획' if plan == 'reference' else plan + '안'
            count = len(st.session_state[PACKAGES[plan]])
            column.button(f'{label} · 정책 {count}개', key=f'pw_select_{plan}', width='stretch',
                          type='primary' if selected == PACKAGES[plan] else 'secondary',
                          disabled=bool(st.session_state.get('regional_editing') or st.session_state.get('_regional_pending_edit')),
                          on_click=state.activate_plan, args=(plan,))
        label = '기준 계획' if selected == PACKAGES['reference'] else ('B안' if selected == PACKAGES['B'] else 'A안')
        evidence_caption(f'{label} 작성 중 · 안을 고른 뒤 정책을 추가하세요.' if not (st.session_state.get('regional_editing') or st.session_state.get('_regional_pending_edit'))
                   else '정책 수정 중 · 수정 저장 또는 취소 후 다른 안을 선택할 수 있습니다.')
        with st.popover('복사·비교 대상 관리'):
            has_b = bool(st.session_state[PACKAGES['B']])
            st.button('A안으로 B안 교체' if has_b else 'A안을 복사해 B안 만들기', key='pw_copy_b',
                    on_click=state.copy_plan, args=('A', 'B'), width='stretch',
                    help='등록된 A안 정책을 복사하고 B안 편집으로 이동합니다. 기존 B안 정책과 작성 중 입력은 교체됩니다. 직접 입력한 비용은 유지되므로 세부 설정에서 확인하세요.')
            _render_copy_controls(draft, include_copy_b=False)
    else:
        with st.expander('다른 안과 비교하기 · B안 및 기준 관리', expanded=False):
            _render_copy_controls(draft)


def _render_copy_controls(draft, *, include_copy_b=True):
    st.toggle('B안도 함께 비교', key='pw_b_enabled',
              help='켜면 A/B를 함께 구성하고 계산합니다. 꺼도 등록한 B안은 보존됩니다.')
    evidence_caption('A/B는 각각 독립적인 전체 계획입니다. 위 A안·B안 버튼으로 작성할 대안을 고르세요.' if not include_copy_b else
               'A/B는 각각 독립적인 전체 계획입니다. B안을 켜면 두 안의 감축률을 입력할 수 있습니다.')
    a, b = st.columns(2) if include_copy_b else (st.container(), None)
    with a:
        has_a = bool(st.session_state.get('pw_rate_A', 0)) if draft['workflow'] == 'research' else bool(st.session_state.regional_policies)
        if has_a:
            with st.expander('기준으로 A안 다시 만들기'):
                evidence_caption('A안의 현재 입력이 기준 계획의 복사본으로 바뀝니다.')
                st.button('A안을 기준으로 교체', on_click=state.copy_plan, args=('reference', 'A'), key='pw_copy_reference')
        else:
            st.button('기준에서 A안 만들기', on_click=state.copy_plan, args=('reference', 'A'), width='stretch', key='pw_copy_reference')
    if not include_copy_b:
        return
    with b:
        if st.session_state.pw_b_enabled:
            with st.expander('B안 관리'):
                evidence_caption('복사하면 현재 B안이 A안의 복사본으로 바뀝니다.')
                st.button('A안으로 B안 교체', on_click=state.copy_plan, args=('A', 'B'), key='pw_copy_b')
                st.button('B안 비교에서 제외', key='pw_hide_b', on_click=lambda: st.session_state.update(pw_b_enabled=False))
        else:
            st.button('A안 복사해 B안 만들기', on_click=state.copy_plan, args=('A', 'B'), width='stretch', key='pw_copy_b')


def _render_policy_records(key, names, *, disabled=False):
    package = PACKAGES[key]
    for index, spec in enumerate(st.session_state[package]):
        st.write(f'**{index + 1}. {policy_description(spec, names)}**')
        from clicomap.planning.policy_goals import is_goal
        basis = ('목표 달성 가정 · 시행 규모 미확인' if is_goal(spec) else
                 f'세부 가정 · 대상 {spec.get("eligible_fraction", 1):.0%} · 실현율 {spec.get("efficiency", 1):.0%}')
        if spec.get('input_basis') == 'policy_action_v1':
            basis = '정책 실행량 입력 · 배출량 자동 산정'
        from clicomap.scenarios.industrial_shutdown import is_shutdown
        if is_shutdown(spec):
            basis = f'입력 배출자료 기반 · {spec["shutdown_baseline_year"]}년 · 전면중단 가정'
        evidence_caption(f'{spec["start_date"]} ~ {spec["end_date"]} · {basis} · {", ".join(spec.get("pollutants") or SPECIES_LABELS)}')
        if spec.get('effect_mode', 'persistent') == 'persistent':
            evidence_caption('도입 기간 · 도입 종료 후에도 효과 유지')
        elif spec.get('active_dates') is not None:
            dates = spec['active_dates']
            evidence_caption(f'선택 시행 {len(dates)}일 · ' + ', '.join(d[5:] for d in dates[:8]) + (' 외' if len(dates) > 8 else ''))
        else:
            evidence_caption('운영 기간의 매일 시행')
        if spec.get('pollutants') is None:
            st.warning('이전 파일에 적용 물질이 지정되지 않아 모든 물질 감축으로 가정합니다. 수정에서 실제 대상 물질을 선택해 주세요.')
        a, b, c = st.columns(3) if key in ('A', 'B') else (*st.columns(2), None)
        a.button('수정', key=f'edit_{package}_{index}', on_click=editor.queue_edit, args=(package, index), width='stretch', disabled=disabled)
        b.button('삭제', key=f'delete_{package}_{index}', on_click=editor.remove_policy, args=(package, index), width='stretch', disabled=disabled)
        if c is not None:
            from .policy_packages import copy_policy
            target = 'B' if key == 'A' else 'A'
            c.button(f'{target}안에 복사', key=f'copy_{package}_{index}', on_click=copy_policy,
                args=(key, index, target), width='stretch', disabled=disabled or bool(st.session_state.get('regional_editing')),
                help='정책 한 개를 추가합니다. 같은 정책이나 중복 대상은 추가하지 않습니다. 대상 안의 기존 정책은 유지됩니다.')
        st.divider()


def render_plans(draft, names, calculation=None, *, compact=False):
    keys = ['A', 'B']
    if not compact:
        st.markdown('#### 정책 묶음 구성')
    problem = st.session_state.pop('policy_package_error', None)
    if problem:
        st.warning(problem)
    from .planning_keys import editor_key
    selected = st.session_state.get(editor_key('rp_package'), PACKAGES['A'])
    columns = [st.container() for _ in keys] if compact else st.columns(len(keys))
    for col, key in zip(columns, keys):
        records = st.session_state[PACKAGES[key]]
        enabled = key == 'A' or st.session_state.pw_b_enabled
        panel = col.container(border=True)
        with panel:
            st.markdown(f'**{key}안 · 등록 정책 {len(records)}개**')
            if not enabled:
                evidence_caption('비교 제외 · 등록한 정책은 보존됩니다. «비교 대상 관리»에서 B안을 켜거나 B안 작성 버튼을 누르세요.')
            elif calculation is None:
                evidence_caption('미계산 · 등록한 정책으로 비교를 시작하세요.')
            elif records != calculation['input']['plans'][key]:
                evidence_caption('정책 변경 · 다시 계산 필요')
            else:
                evidence_caption('마지막 계산과 등록 정책 동일 · 지역·기간 등 공통 조건도 확인하세요.')
            if not records:
                evidence_caption('등록된 정책이 없습니다. 정책 입력에서 추가하세요.')
                if key == 'B':
                    evidence_caption('B안을 누르고 정책을 골라 바로 저장하세요. A안 복사는 선택사항입니다. 빈 B안은 추가 조치 없음입니다.')
            else:
                _render_policy_records(key, names, disabled=not enabled)
            from .policy_packages import start_policy
            st.button(f'{key}안에 새 대책 작성', key=f'pw_new_{key}', on_click=start_policy, args=(key,),
                width='stretch', disabled=bool(st.session_state.get('regional_editing')),
                help='정책 입력을 초기화합니다. 등록된 정책은 유지됩니다.')
    if draft['reference_mode'] == 'planned':
        records = st.session_state[PACKAGES['reference']]
        with st.expander(f'기준 계획 · 등록 정책 {len(records)}개'):
            if records:
                _render_policy_records('reference', names)
            else:
                evidence_caption('추가 조치 없음 · 기준 재고의 과거 정책은 유지합니다.')
    if draft['reference_mode'] == 'planned':
        evidence_caption('A/B는 독립적인 전체 계획입니다. 기준 변경이 A/B에 자동 적용되지는 않습니다. 유지할 조치는 기준에서 다시 복사하거나 해당 안에서 수정하세요.')
    from .policy_packages import render_schedule
    render_schedule(draft, names, expanded=False if compact else None)
    if not compact:
        evidence_caption('서로 다른 부문의 정책을 함께 구성할 수 있습니다. 같은 대상의 실행량·전체 부문 목표가 겹치면 등록을 막습니다. 복합 농도 효과는 별도 검증이 필요합니다.')


ASSUMPTION_FIELDS = ('activity', 'factor', 'background', 'max_km', 'decay_km')


def reset_calculation_defaults():
    defaults = new_draft('emissions', st.session_state.pw_region, st.session_state.pw_base_year)
    for field in ASSUMPTION_FIELDS:
        st.session_state[f'pw_{field}'] = defaults[field]


def render_emission_settings(draft, capss, *, include_pollutant=False):
    with st.expander('배출 계산', expanded=False):
        evidence_caption('현재 계산 엔진의 기본 설정을 채워 두었습니다. 수정한 값과 불러온 계획의 값은 그대로 유지합니다.')
        evidence_caption('활동량·배출계수 0%는 재고 유지 가정입니다. 정책별 실증 효과나 학습된 미래 전망은 아닙니다.')
        st.selectbox('배출재고 기준연도', sorted(map(int, capss.year.unique()), reverse=True), key='pw_base_year')
        if include_pollutant:
            species = [p for p, column in POLLUTANTS.items() if column in capss]
            if st.session_state.pw_pollutant not in species:
                st.session_state.pw_pollutant = species[0]
            st.selectbox('비교할 배출물질', species, format_func=SPECIES_LABELS.get, key='pw_pollutant')
        st.number_input('공통 활동량 연 증감률 (%)', -30., 30., key='pw_activity')
        st.number_input('공통 잔여 배출계수 연 증감률 (%)', -30., 30., key='pw_factor')
        st.text_input('공통 외부 조건 이름', key='pw_background')
        st.slider('영향 최대 거리 (km)', 10., 500., key='pw_max_km')
        st.slider('거리 감쇠 길이 (km)', 10., 200., key='pw_decay_km')
        evidence_caption('거리 설정은 주변 영향지표에 사용합니다. 지역 자체의 배출 감축량을 바꾸는 계수는 아닙니다.')
        defaults = new_draft('emissions', st.session_state.pw_region, st.session_state.pw_base_year)
        changed = [field for field in ASSUMPTION_FIELDS if st.session_state[f'pw_{field}'] != defaults[field]]
        evidence_caption(f'계산 가정 {len(changed)}개 수정됨' if changed else '계산 가정은 모두 기본값입니다.')
        st.button('계산 가정만 기본값으로 복원', key='pw_reset_defaults', on_click=reset_calculation_defaults,
                   disabled=not changed, help='위의 증감률·외부 조건 이름·거리만 복원합니다. 지역·기간·물질·등록 정책은 유지합니다.')
        if draft['sensitivity'] is not None:
            evidence_caption('이전 파일의 수동 농도계수는 입력 기록에 보존했습니다. 이 화면은 검증되지 않은 수동 농도를 보고 결과로 제공하지 않습니다.')


def render_project_period(draft, capss):
    from datetime import date
    valid = True
    base = st.session_state.pw_base_year
    years = list(range(base + 1, base + 6))
    if st.session_state.pw_year not in years:
        st.session_state.pw_year = years[0]
    a, b = st.columns(2)
    if draft['project_kind'] == 'long_term':
        a.selectbox('평가 시작연도', years, key='pw_year')
        if st.session_state.pw_end_year not in range(st.session_state.pw_year, base + 6):
            st.session_state.pw_end_year = st.session_state.pw_year
        b.selectbox('평가 종료연도', list(range(st.session_state.pw_year, base + 6)), key='pw_end_year')
    else:
        from .schedule_picker import date_range, choose_duration
        from datetime import timedelta
        first = st.session_state.get('pw_start_date') or date.fromisoformat(st.session_state.pw_start)
        for col, days in zip(st.columns(3), (7, 14, 30)):
            col.button(f'{days}일 평가', key=f'pw_period_{days}', on_click=choose_duration,
                args=('pw_period_range', 'pw_start_date', 'pw_end_date', days, first), width='stretch',
                disabled=(first + timedelta(days=days-1)).year > base + 5)
        start, end = date_range('평가기간 · 달력에서 시작일과 종료일 선택', 'pw_period_range', 'pw_start_date', 'pw_end_date',
            start=date.fromisoformat(st.session_state.pw_start), end=date.fromisoformat(st.session_state.pw_end),
            help='시작 날짜와 종료 날짜를 순서대로 클릭하세요. 기간 버튼으로 7·14·30일을 빠르게 맞출 수 있습니다.')
        if start is None or end is None:
            st.error('평가 시작일과 종료일을 모두 입력해 주세요. 저장된 계획은 유지됩니다.')
            valid = False
        elif start > end or (end - start).days >= 30:
            st.error('평가 종료일은 시작일 이후, 전체 기간은 최대 30일로 선택해 주세요.')
            valid = False
        elif not base < start.year <= end.year <= base + 5:
            st.error(f'평가기간은 {base + 1}~{base + 5}년 안에서 선택해 주세요.')
            valid = False
        if valid:
            st.session_state.pw_start, st.session_state.pw_end = str(start), str(end)
            st.session_state.pw_year = start.year
            evidence_caption(f'비상 대응 평가기간 · {start:%Y.%m.%d}~{end:%Y.%m.%d} · {(end - start).days + 1}일')
        else:
            evidence_caption('아래 입력과 이전 결과는 마지막 유효 기간을 유지합니다. 날짜를 고치면 계산·저장을 계속할 수 있습니다.')
    evidence_caption(f'{SPECIES_LABELS[st.session_state.pw_pollutant]} 배출 비교 · CAPSS {st.session_state.pw_base_year}년 자료')
    return valid
