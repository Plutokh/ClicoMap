"""Presentation-only guidance for the selected planning journey."""
import streamlit as st


MODES = {
    'long_term': '장기 투자 계획 · 연 단위',
    'short_term': '단기 비상 대응 · 일·주 단위',
    'research': '연구용 · 농도 반응 탐색',
    'emissions': '기존 배출 계획 · 호환',
}

JOURNEYS = {
    'long_term': {
        'title': '장기 투자 계획',
        'goal': '전기차 전환과 사업장 저감시설의 감축 목표를 비교하고 중장기 투자 대안을 검토합니다.',
        'timeline': '연 단위 · 배출재고 다음 해부터 5개 연도 이내 · 연도별·누적 배출 감축량 비교',
        'context': '1. 투자 지역·평가연도와 현황',
        'policies': '2. A/B 투자 대안 구성',
        'results': '3. 연도별·누적 결과 비교',
        'policy_help': '먼저 감축 목표로 A안을 만드세요. B안에 복사해 목표와 비용을 바꾸면 투자 대안을 비교할 수 있습니다. 시행 자료가 있으면 세부 산정을 선택하세요.',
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
    with st.container(border=True, key='planning_journey'):
        st.subheader(guide['title'])
        st.write(guide['goal'])
        st.caption(guide['timeline'])
        st.markdown('**진행 순서** · 지역·기간과 현황 → A/B 대안 구성 → 결과 비교 → 저장·공유')
        if mode == 'research':
            st.caption('실무 투자·비상 대응은 장기 또는 단기 화면에서 검토하세요. 연구 결과는 실제 정책효과 검증이나 미래 농도 예보가 아닙니다.')
        else:
            st.caption('배출 감축량은 농도 예측값이 아닙니다. 관측 농도와 정책의 배출 변화는 구분해 확인하세요.')


def render_pending_recovery(draft, pending):
    if not pending and not st.session_state.get('regional_editing'):
        return
    if st.session_state.get('regional_editing'):
        st.info('수정 중인 정책이 있습니다. 위 편집기에서 수정 저장 또는 «수정 취소»를 선택하면 계산을 계속할 수 있습니다.')
    else:
        from . import planning_state as state
        st.info('아직 등록하지 않은 정책 입력이 있습니다. 위 편집기에서 계획에 추가하거나 입력을 비운 뒤 계산하세요.')
        st.button('저장 전 입력 비우기', key='pw_clear_pending', on_click=state.reset_editor,
                  args=(draft['region'],), help='등록한 A/B 정책은 유지하고 현재 편집기의 입력만 비웁니다.')
