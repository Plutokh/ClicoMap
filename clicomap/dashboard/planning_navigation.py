"""Presentation-only guidance for the selected planning journey."""
from .evidence_notes import caption as evidence_caption
import streamlit as st


MODES = {
    'long_term': '장기 투자 계획 · 연 단위',
    'short_term': '단기 비상 대응 · 일·주 단위',
    'research': '연구용 · 농도 반응 탐색',
    'emissions': '기존 배출 계획 · 호환',
}

STEPS = ('① 지역·기간 선택', '② 정책·실행 비율 입력', '③ 효과·근거 비교')


def go_to_step(mode, index):
    st.session_state['planning_step_' + mode] = STEPS[index]


def render_steps(mode):
    from .planning_layout import inject_step_style
    inject_step_style()
    return st.tabs(list(STEPS), default=STEPS[0], key='planning_step_' + mode,
                   on_change='rerun')

JOURNEYS = {
    'long_term': {
        'title': '장기 투자 계획',
        'goal': '전기차 전환과 사업장 저감시설의 감축 목표를 비교하고 중장기 투자 대안을 검토합니다.',
        'timeline': '연 단위 · 배출재고 다음 해부터 5개 연도 이내 · 연도별·누적 배출 감축량 비교',
        'context': '1. 투자 지역·평가연도와 현황',
        'policies': '2. A/B 투자 대안 구성',
        'results': '3. 연도별·누적 결과 비교',
        'policy_help': '정책과 실행 비율로 A안을 만드세요. B안에 복사해 규모를 바꾸면 비용과 편익을 비교할 수 있습니다.',
        'empty': '투자 대안을 등록한 뒤 연도별·누적 배출 감축량을 비교하세요. 빈 대안은 추가 투자 없음으로 계산합니다.',
    },
    'short_term': {
        'title': '단기 비상 대응',
        'goal': '고농도 상황에 대응할 차량 2부제와 사업장 일시 가동제한의 시행안을 검토합니다.',
        'timeline': '일·주 단위 · 최대 30일 · 일별·기간 총배출 감축량 비교',
        'context': '1. 대응 지역·기간과 현황',
        'policies': '2. A/B 대응 대안 구성',
        'results': '3. 시행일별·기간 결과 비교',
        'policy_help': '감축 목표로 검토를 시작하거나, 사업장 배출자료가 있으면 «가동중단 자료로 산정»을 선택하세요. A안을 B안에 복사해 규모·기간·비용을 비교할 수 있습니다.',
        'empty': '대응 대안을 등록한 뒤 시행일별·기간 배출 감축량을 비교하세요. 빈 대안은 추가 조치 없음으로 계산합니다.',
    },
    'research': {
        'title': '연구용 농도 반응 탐색',
        'goal': '공개 축약모형의 고정 조건에서 충남 Industry 배출 감축률에 따른 농도 반응을 탐색합니다.',
        'timeline': '대표 4개월 평균 · 충남 배출 묶음 0~30% · 17개 시도 결과',
        'context': '1. 결과 지역과 연구 조건',
        'policies': '2. 연구용 A/B 감축률 구성',
        'results': '3. 모형의 농도 반응 비교',
        'policy_help': '같은 원모형 재고를 기준으로 감축률을 비교합니다.',
        'empty': '기준과 A/B 감축률을 입력한 뒤 모형의 농도 반응을 비교하세요.',
    },
    'emissions': {
        'title': '기존 배출 계획',
        'goal': '저장한 기존 계획의 입력과 비교 방식을 유지하며 대안을 검토합니다.',
        'timeline': '연평균 또는 직접 선택한 기간 · 최대 366일 · 평균 배출률 비교',
        'context': '1. 내 지역·평가기간과 비교 기준',
        'policies': '2. A/B 대안 구성',
        'results': '3. 평균 배출률 비교',
        'policy_help': '기존 정책의 기간·대상·규모를 확인해 대안을 구성하세요.',
        'empty': '기준과 대안을 구성한 뒤 같은 기간의 평균 배출률을 비교하세요.',
    },
}


def journey(mode):
    return JOURNEYS[mode]


def _open_legacy():
    st.session_state['pw_mode'] = 'emissions'


def render_compatibility_tools(mode, available):
    if not available:
        return
    with st.popover('구버전 계획'):
        evidence_caption('이관할 수 없는 기간·정책도 원래 방식으로 검토할 수 있습니다. 새 작업은 장기·단기 계획에서 시작하세요.')
        st.button('보관된 기존 계획 열기', key='pw_open_legacy', on_click=_open_legacy,
                  disabled=mode == 'emissions')
    if mode == 'emissions':
        evidence_caption('불러온 구버전 계획을 원래 기간·계산 방식으로 검토 중입니다. 원문과 이전 계산은 저장 파일에 보존됩니다.')


def render_mode_guide(mode):
    st.markdown('''<style>
    .st-key-pw_mode [role="radiogroup"] {gap: .6rem; flex-wrap: wrap;}
    .st-key-pw_mode [data-testid="stRadioOption"] {
        border: 1px solid #879da566; border-radius: 10px; padding: .7rem 1rem;
        transition: background .15s; min-height: 46px;
    }
    .st-key-pw_mode [data-testid="stRadioOption"][data-selected="true"] {
        background: #167f9920; border-color: #167f99; box-shadow: inset 0 -3px #167f99;
    }
    .st-key-pw_mode [data-testid="stRadioOption"]:focus-within {outline: 2px solid #167f99; outline-offset: 2px;}
    </style>''', unsafe_allow_html=True)
    guide = journey(mode)
    if mode not in ('long_term', 'short_term'):
        st.markdown('**① 지역·기간 선택 → ② 정책·실행 비율 입력 → ③ 효과·근거 비교**')
    if mode == 'research':
        evidence_caption(guide['timeline'] + ' · 고정 조건의 연구 모형이며 미래 농도 예보가 아닙니다.')
    else:
        evidence_caption(guide['timeline'] + ' · PM2.5 농도 예측과는 다릅니다.')


def render_pending_recovery(draft, pending):
    if not pending and not st.session_state.get('regional_editing'):
        return
    project = draft.get('project_kind') in ('long_term', 'short_term')
    location = '② 정책·실행 비율 입력에서' if project else '위 편집기에서'
    if st.session_state.get('regional_editing'):
        st.info(f'수정 중인 정책이 있습니다. {location} 수정 저장 또는 «수정 취소»를 선택하면 계산을 계속할 수 있습니다.')
    else:
        from . import planning_state as state
        st.info(f'아직 등록하지 않은 정책 입력이 있습니다. {location} 계획에 추가하거나 입력을 비운 뒤 계산하세요.')
        st.button('저장 전 입력 비우기', key='pw_clear_pending', on_click=state.reset_editor,
                  args=(draft['region'],), help='등록한 A/B 정책은 유지하고 현재 편집기의 입력만 비웁니다.')
    if project:
        st.button('② 정책 입력으로 돌아가기', key='pw_return_to_editor',
                  on_click=go_to_step, args=(draft['project_kind'], 1))
