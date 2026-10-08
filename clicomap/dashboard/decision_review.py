"""Optional declared decision conditions and snapshot-only result panels."""
from copy import deepcopy
import streamlit as st

from clicomap.planning.decision_review import defaults
from clicomap.reporting.decision_review import review_html, review_csv


def render_inputs(draft):
    if draft.get('project_kind') not in ('long_term', 'short_term'):
        return
    with st.expander('예산·운영 제약과 비금전 효과', expanded=False):
        st.session_state.setdefault('pw_review_enabled', 'decision_review' in draft)
        if not st.checkbox('판단 조건 함께 검토', key='pw_review_enabled'):
            draft.pop('decision_review', None)
            st.session_state.pop('pw_decision_review', None)
            return
        config = deepcopy(draft.get('decision_review', defaults()))
        st.caption('사용자가 바꾸는 조건: 공공 지출 한도 · 최소 감축량 · 운행제한 예정일 · A/B 최소 구별 차이. 법령을 자동 조회하지 않습니다.')
        for field, label, step in [('budget_million_krw', '평가기간 추가 공공 지출 한도 (백만원)', 1.),
            ('minimum_reduction_tonnes', f'최소 {draft["pollutant"]} 감축 목표 (t)', .1),
            ('decision_difference_tonnes', 'A/B 최소 구별 차이 (t)', .1)]:
            key = 'pw_review_' + field
            st.session_state.setdefault(key, float(config[field]) if config[field] is not None else None)
            config[field] = st.number_input(label, min_value=0., max_value=1e12, step=step,
                key=key, placeholder='조건 미설정', help='최소 구별 차이는 사용자 판단 기준입니다. 모델의 검증 오차가 아닙니다.' if field == 'decision_difference_tonnes' else None)
        st.session_state.setdefault('pw_review_days', config['max_restriction_days'])
        config['max_restriction_days'] = st.number_input('운행제한 예정일 상한 (일)', min_value=0, max_value=36600,
            step=1, key='pw_review_days', placeholder='조건 미설정')
        st.caption('예정일은 선택 지역의 등록한 운행제한 날짜를 중복 없이 셉니다. 실제 준수 일수와 다릅니다.')
        st.caption('예산 비교에는 할인 전 공공 지출이 필요합니다. 구매가격 차액·사회적 비용을 공공예산으로 간주하지 않습니다. '
                   '아래 미입력은 명시적인 재정 지출 방식의 비용만 자동 사용하며, 없으면 판단 보류합니다.')
        for plan, column in zip(('A', 'B') if draft['b_enabled'] else ('A',), st.columns(2 if draft['b_enabled'] else 1)):
            key = f'pw_review_outlay_{plan}'
            st.session_state.setdefault(key, float(config['budget_outlay'][plan]) if config['budget_outlay'][plan] is not None else None)
            config['budget_outlay'][plan] = column.number_input(f'{plan}안 추가 공공 지출 · 기간 합계 (백만원)',
                min_value=0., max_value=1e12, step=1., key=key, placeholder='미입력')
        for field, label in [('constraint_source', '판단 조건·예산 지출의 근거와 적용 범위'),
                             ('nonmonetary_source', '비금전 효과 메모의 근거')]:
            key = 'pw_review_' + field
            st.session_state.setdefault(key, config[field])
            config[field] = st.text_area(label, key=key, max_chars=4000)
        for plan in ('A', 'B') if draft['b_enabled'] else ('A',):
            key = f'pw_review_note_{plan}'
            st.session_state.setdefault(key, config['nonmonetary'][plan])
            config['nonmonetary'][plan] = st.text_area(f'{plan}안 돈으로 환산하지 않은 효과 · 사용자 기록',
                key=key, max_chars=4000, placeholder='예: 이동 불편, 소음, 취약계층 부담. 확인된 사실과 예상·우려를 구분해 적으세요.')
        draft['decision_review'] = config
        st.session_state['pw_decision_review'] = deepcopy(config)


def render_results(calculation, stale):
    if 'decision_review_result' not in calculation:
        return
    with st.expander('예산·운영 제약 충족 여부와 비금전 결과', expanded=False):
        if stale:
            st.warning('이전 계산의 판단 조건입니다. 현재 입력으로 다시 계산하세요.')
        st.html(review_html(calculation))
        st.download_button('판단 조건 검토 CSV 저장', review_csv(calculation),
            'clicomap-decision-review.csv', 'text/csv', key='pw_review_csv', disabled=stale)
