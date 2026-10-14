"""Optional evidence import and readable assessment results in the planning flow."""
from .evidence_notes import caption as evidence_caption
from copy import deepcopy
import streamlit as st

from clicomap.planning.documents import dumps
from clicomap.planning.impact import model_request, template_for
from clicomap.planning.impact_contract import empty_assessment, parse_assessment
from clicomap.reporting.impact import impact_html
from .planning_guidance import money_label
from clicomap.planning.ev_subsidies import GAP_FIELD, COMPARISON_NOTE


def render_inputs(draft, calculation):
    with st.expander('농도·인구·건강·편익 평가 자료', expanded=False):
        project = draft.get('project_kind') in ('long_term', 'short_term')
        enabled = st.checkbox('통합평가 사용', value='assessment' in draft, key='pw_impact_enabled')
        if not enabled:
            if 'assessment' in draft:
                st.session_state['pw_impact_last'] = deepcopy(draft['assessment'])
            draft.pop('assessment', None)
            st.session_state.pop('pw_assessment', None)
            return
        if project:
            from .representative_inputs import impact_inputs, defaults
            existing = draft.get('assessment', st.session_state.get('pw_impact_last'))
            method = st.radio('평가자료 입력 방식', ['representative', 'external'],
                index=0 if existing is None or 'representative' in existing else 1,
                format_func=lambda v: '대표값 자동 적용 · 예비평가' if v == 'representative' else '외부 평가자료 JSON 사용',
                horizontal=True, key='pw_impact_method')
            if method == 'representative':
                if existing and 'representative' not in existing:
                    st.session_state['pw_impact_external'] = deepcopy(existing)
                p = (existing or {}).get('representative', st.session_state.get('pw_impact_reference', defaults()))
                pending_population = st.session_state.pop('pw_population_pending', None)
                if pending_population:
                    p = pending_population
                    st.session_state['pw_rep_population'] = float(p['population'])
                    st.session_state['pw_rep_reference_pm25'] = float(p['reference_pm25'])
                draft['assessment'] = {**empty_assessment(), 'representative': impact_inputs(p, draft['region'])}
                st.session_state['pw_impact_reference'] = deepcopy(draft['assessment']['representative'])
                st.session_state['pw_assessment'] = deepcopy(draft['assessment'])
                return
            if existing and 'representative' in existing:
                draft['assessment'] = deepcopy(st.session_state.get('pw_impact_external', empty_assessment()))
            elif existing:
                draft['assessment'] = deepcopy(existing)
        draft.setdefault('assessment', empty_assessment())
        evidence_caption('자료가 없는 단계는 필요한 자료를 표시합니다. 계수나 인구를 임의로 채우지 않습니다.')
        st.markdown('1. 대책을 등록하고 계산합니다.\n2. 농도모형 입력을 내려받아 같은 조건의 모형 결과를 준비합니다.\n3. 인구·역학·가치평가 자료를 JSON으로 불러오고 다시 계산합니다.')
        if draft['workflow'] == 'research':
            st.info('연구용 농도는 기존 곡선을 사용합니다. 인구 노출까지 연결할 수 있으며 대표 4개월에 연간 건강 함수를 적용하지 않습니다.')
        if calculation:
            st.download_button('농도모형 입력 내려받기', dumps(model_request(calculation)), 'clicomap-model-request.json',
                               'application/json', key='pw_impact_request')
            st.download_button('평가자료 양식 내려받기', dumps(template_for(calculation)), 'clicomap-impact-template.json',
                               'application/json', key='pw_impact_template')
            evidence_caption('내려받는 입력은 마지막 계산 기록입니다. 정책·기간·자료가 바뀌면 먼저 재계산하고 새 입력으로 모형을 실행하세요.')
        uploaded = st.file_uploader('평가자료 JSON', type=['json'], key='pw_impact_upload')
        if st.button('평가자료 적용', key='pw_impact_apply', disabled=uploaded is None):
            try:
                draft['assessment'] = parse_assessment(uploaded.getvalue())
                st.success('자료를 등록했습니다. 다시 계산하면 현재 계획과의 일치 여부를 확인합니다.')
            except ValueError as exc:
                st.error(str(exc))
        if st.button('평가자료 비우기', key='pw_impact_clear'):
            draft['assessment'] = empty_assessment()
        if draft['assessment']['response'] is not None and st.button('농도 반응만 비우기', key='pw_impact_clear_response'):
            draft['assessment']['response'] = None
            st.info('인구·건강·가치 자료는 유지했습니다. 재계산 후 새 농도모형 입력을 내려받으세요.')
        st.session_state['pw_assessment'] = draft['assessment']
        st.session_state['pw_impact_external'] = deepcopy(draft['assessment'])
        available = [label for key, label in [('response', '농도'), ('population', '인구'), ('health', '건강'), ('valuation', '가치평가')]
                     if draft['assessment'][key] is not None]
        evidence_caption('등록 자료: ' + (', '.join(available) if available else '없음'))
        evidence_caption('자료 계약·완성 예시는 docs/POLICY_IMPACT_FRAMEWORK.md와 examples/impact_demo.py에서 확인할 수 있습니다.')


def render_results(calculation, *, stale=False):
    if 'impact' not in calculation:
        return
    with st.expander('건강·편익 산정 근거', expanded=False):
        if stale:
            st.warning('이전 계산의 통합평가 결과입니다. 현재 입력을 반영하려면 다시 계산하세요.')
        representative = calculation['input'].get('assessment', {}).get('representative')
        if representative:
            from clicomap.planning.representative import NOTICE
            evidence_caption(NOTICE)
            result = calculation['impact']
            fiscal = any(GAP_FIELD in r for r in result['welfare'])
            plans = ('A', 'B') if calculation['input']['b_enabled'] else ('A',)
            for column, plan in zip(st.columns(len(plans)), plans):
                with column, st.container(border=True):
                    st.markdown(f'**{plan}안 예비평가**')
                    values = [r['delta_pm25'] for r in result['concentration'] if r['plan'] == plan]
                    change = ('미산출' if not values else f'{min(values):+.4f}' if abs(max(values)-min(values)) < 1e-9
                              else f'{min(values):+.4f} ~ {max(values):+.4f}')
                    st.metric('PM2.5 변화 (µg/m³)', change, help='음수는 감소입니다. 연도별 값이 다르면 최솟값과 최댓값을 표시합니다. 신뢰구간은 아닙니다.')
                    welfare = next((r for r in result['welfare'] if r['plan'] == plan and r['case'] == 'central'), None)
                    if calculation['input']['project_kind'] == 'long_term':
                        st.metric('건강편익', money_label(welfare['health_benefit_pv_million_krw']) if welfare else '미산출')
                        st.metric('편익 − 선택 비용 (참고)' if fiscal else '순편익',
                            money_label(welfare[GAP_FIELD if fiscal else 'net_benefit_pv_million_krw']) if welfare else '미산출')
            evidence_caption(f'평가 인구: 65세 이상 {representative["population"]:,.0f}명 · '
                       '장기 건강편익은 뇌졸중 사망 한 항목의 평가기간 합계 현재가치입니다.')
            evidence_caption(COMPARISON_NOTE if fiscal else '순편익 = 건강편익 + 절감액 − 비용. 순편익이 음수이면 이번 평가에 포함한 편익보다 비용이 큽니다. 포함하지 않은 건강·사회적 효과는 이 금액에 반영되지 않습니다.')
            if calculation['input']['project_kind'] == 'short_term':
                evidence_caption('단기는 농도·인구 노출·직접 비용을 계산합니다. 연간 건강편익은 적용하지 않습니다.')
            for stage in result['stages']:
                if stage['status'] == 'missing' and calculation['input']['project_kind'] == 'long_term':
                    st.info(stage['reason'])
            with st.expander('계산 세부내역 · 출처와 적용 범위', expanded=False):
                _html(impact_html(calculation))
        else:
            _html(impact_html(calculation))



def _html(body):
    st.html('<style>.cm-evaluation table{width:100%;border-collapse:collapse;font-size:14px}'
            '.cm-evaluation th,.cm-evaluation td{padding:8px 10px;text-align:left;border-bottom:1px solid #cbd5da;overflow-wrap:anywhere}'
            '.cm-evaluation th{background:#f2f6f7;color:#18333d}.cm-evaluation h3{margin-top:24px}'
            '</style><div class="cm-evaluation">' + body + '</div>')
