"""Small source-and-schedule form; no efficiency slider or borrowed case rate."""
from .evidence_notes import caption as evidence_caption
from datetime import date
import streamlit as st

from clicomap.planning.industrial_shutdown import make_shutdown, check_inventory
from clicomap.scenarios.regional import PolicyScenario
from clicomap.scenarios.industrial_shutdown import CONDITION, SOURCE_URL
from .planning_keys import editor_key
from .planning_state import reset_editor
from .policy_presentation import PLAN_LABELS, SPECIES_LABELS
from .schedule_picker import date_range


def render(codes, names, base_year, start, end, capss, save):
    editing = st.session_state.get('regional_editing')
    packages = ['regional_policies']
    if st.session_state.get('pw_b_enabled'):
        packages.append('regional_policies_b')
    if st.session_state.get('pw_reference_mode') == 'planned':
        packages.append('regional_reference_policies')
    with st.expander('등록 위치 변경', expanded=False):
        package = st.selectbox('편집할 계획', packages, format_func=PLAN_LABELS.get, key=editor_key('rp_package'))
    region, pollutant, source_year = st.session_state.pw_region, st.session_state.pw_pollutant, base_year
    if editing:
        original = st.session_state[editing[0]][editing[1]]
        region, pollutant = original['targets'][0], original['pollutants'][0]
        source_year = original['shutdown_baseline_year']
        evidence_caption('수정 중인 대책은 등록 당시 지역·물질·자료 연도를 유지합니다.')
    context = (region, pollutant, source_year)
    key = editor_key('rp_shutdown_context')
    previous = st.session_state.get(key)
    if not editing and previous is not None and tuple(previous) != context:
        st.session_state[editor_key('rp_shutdown_amount')] = 0.
        st.session_state[editor_key('rp_shutdown_source')] = ''
        st.info('지역·물질·자료 연도가 바뀌어 새 대책의 배출자료 입력을 비웠습니다. 저장된 계획은 유지됩니다.')
    st.session_state[key] = context
    st.markdown('**사업장 연소설비 전면 가동중단**')
    evidence_caption(f'{names.get(region, region)} · {SPECIES_LABELS[pollutant]} · {source_year}년 배출자료')
    if pollutant not in ('NOx', 'SOx'):
        st.info('첫 산정은 연소설비 NOx·SOx를 지원합니다. 위의 비교할 배출물질을 바꿔 주세요. 총먼지를 PM2.5로 대신 입력할 수 없습니다.')
        return bool(editing or st.session_state.get(editor_key('rp_shutdown_amount'), 0)
                    or st.session_state.get(editor_key('rp_shutdown_source'), ''))
    st.write('중단할 설비에서 평상시에 발생하는 배출량을 입력하세요. 사업장 수나 도시 전체 감축률은 필요하지 않습니다.')
    amount = st.number_input('대상 설비의 연간 배출량 (t/년)', min_value=0., step=1.,
                              key=editor_key('rp_shutdown_amount'))
    source = st.text_input('배출자료 출처·대상 설비', max_chars=1000, key=editor_key('rp_shutdown_source'),
                          placeholder=f'예: {source_year}년 배출실적 집계 / ○○사업장 보일러 1·2호기 / NOx')
    begin, finish = date_range('중단 운영 기간', editor_key('rp_shutdown_range'),
        editor_key('rp_shutdown_start'), editor_key('rp_shutdown_end'),
        start=date.fromisoformat(start), end=date.fromisoformat(end))
    begin, finish = str(begin), str(finish)
    evidence_caption('선택 기간의 매일 24시간, 해당 연소설비가 완전히 중단되는 경우입니다. 입력 배출량은 해당 설비·물질·연도에 한정하세요.')
    with st.expander('산정 근거와 적용 조건'):
        st.write('계산식: 대상 연간 배출량 × 중단일수 ÷ 평가연도 일수. 연간 변화 가정이 있으면 함께 반영합니다.')
        st.write(CONDITION)
        st.write('배출자료는 사용자가 확인한 값입니다. 출처 입력만으로 공식 검증된 자료가 되지는 않습니다. '
                 'TMS 측정·배출실적 등에서 같은 단위와 범위를 확인하세요. 가동시간·생산량 감소율을 배출 감축률로 대체하지 않습니다.')
        st.markdown(f'[국내 노후 석탄발전 가동중단 연구, §2.2]({SOURCE_URL}): 대상 배출원을 특정해 배출을 제거한 모의실험을 참고했습니다. '
                    '논문의 농도 감소율을 일반 사업장의 계수로 사용하지 않습니다.')
    record = make_shutdown(region, begin, finish, pollutant, amount, source_year, source)
    ready, problem = amount > 0 and bool(source.strip()), ''
    if ready:
        try:
            if source_year != base_year:
                raise ValueError('배출 기준연도가 바뀌었습니다. 같은 연도의 자료로 새 대책을 작성하세요.')
            if date.fromisoformat(begin) > date.fromisoformat(finish):
                raise ValueError('중단 종료일은 시작일 이후여야 합니다.')
            if begin < start or finish > end:
                raise ValueError('중단 기간을 위에서 선택한 평가기간 안으로 맞춰 주세요.')
            check_inventory(record, capss, base_year)
        except ValueError as exc:
            ready, problem = False, str(exc)
    if problem:
        st.warning(problem)
    pending = bool(editing or amount > 0 or source.strip())
    if st.button('가동중단 수정 저장' if editing else '계획에 가동중단 추가', type='primary', width='stretch',
                 key=editor_key('rp_submit'), disabled=not ready):
        try:
            save(PolicyScenario(**record), package, codes, base_year, 'short_term')
        except ValueError as exc:
            st.error(str(exc))
    if editing and st.button('수정 취소', key=editor_key('rp_cancel'), width='stretch'):
        st.session_state['_regional_pending_edit'] = editing
        st.session_state['_regional_cancel_edit'] = True
        st.session_state.pop('regional_editing', None)
        st.rerun()
    if not editing:
        st.button('새 정책 입력 초기화', on_click=reset_editor, args=(st.session_state.pw_region,),
                  key=editor_key('rp_reset'), width='stretch')
    if pending:
        evidence_caption('대책을 계획에 추가하거나 수정 저장한 뒤 결과를 계산하세요.')
    return pending
