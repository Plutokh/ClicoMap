"""Shared navigation; each workspace owns its selected-year summary and provenance."""
from .evidence_notes import caption as evidence_caption

import streamlit as st

from clicomap.dashboard import theme



MODE_LABELS = {
    "Assistant": "질문으로 분석",
    "Historical": "관측 자료",
    "Scenario": "정책 비교",
    "EmissionForecast": "배출량 연구",
}

# 라벨을 한국어로 변경한 뒤에도 기존 브라우저 세션의 radio 값을 안전하게 복구한다.
_LEGACY_MODE_VALUES = {
    "관측": "Historical",
    "BAU": "Historical",
    "기준 전망": "Historical",
    "전망": "Historical",
    "정책 시나리오": "Scenario",
    "시나리오": "Scenario",
}


def _open_emission_research():
    st.session_state['view_mode'] = 'EmissionForecast'


def _open_assistant():
    st.session_state['view_mode'] = 'Assistant'
    st.session_state.pop('_import_workspace_open', None)


def render(default_mode: str = "Historical", *, compact: bool = False) -> str:
    with st.container(key='app_navigation'):
        return _render_content(default_mode, compact=compact)


def _render_content(default_mode: str = "Historical", *, compact: bool = False) -> str:
    """
    Render header. Returns selected mode string.

    Returns:
        "Historical" | "Scenario" | "EmissionForecast"
    """
    if default_mode not in MODE_LABELS:
        default_mode = _LEGACY_MODE_VALUES.get(default_mode, "Historical")
        # 위젯이 생성되기 전에만 상태를 보정할 수 있다.
        st.session_state["view_mode"] = default_mode

    p = theme.palette()

    # Header row
    if compact:
        col_title, col_theme = st.columns([5, 1], vertical_alignment='center')
    else:
        col_title, col_mode, col_theme = st.columns([2, 3.5, 1.1], vertical_alignment='center')

    with col_title:
        st.markdown(
            '<div class="app-brand"><span class="app-mark" aria-hidden="true"></span><div>'
            f'<div class="app-wordmark" style="font-size:23px;font-weight:750;color:{p["text"]};letter-spacing:-.04em;">ClicoMap</div>'
            f'<div class="app-tagline" style="font-size:12px;color:{p["text_muted"]};">대기환경 정책 검토</div></div></div>',
            unsafe_allow_html=True,
        )

    mode = default_mode
    if not compact:
        with col_mode:
            options = ['Assistant', 'Scenario', 'Historical']
            if default_mode == 'EmissionForecast':
                options.append('EmissionForecast')
            mode = st.radio(
                "보기 방식",
                options=options,
                format_func=lambda mode: MODE_LABELS[mode],
                horizontal=True,
                label_visibility="collapsed",
                index=options.index(default_mode),
                key="view_mode",
            )
            with st.popover('연구 도구'):
                evidence_caption('모델 개발·검증을 위한 별도 작업입니다. 정책 비교의 계산 조건에는 자동 적용되지 않습니다.')
                st.button('월 배출량 연구 열기', key='open_emission_research', on_click=_open_emission_research)

    with col_theme:
        if compact:
            with st.popover('도구',width='stretch'):
                theme.render_toggle()
                if mode != 'Assistant':
                    st.button('대화로 돌아가기', key='open_assistant', on_click=_open_assistant)
                if mode != 'EmissionForecast':
                    evidence_caption('별도 연구 기능입니다. 정책 계산에 자동 적용되지 않습니다.')
                    st.button('월 배출량 연구 열기', key='open_emission_research', on_click=_open_emission_research)
        else:
            theme.render_toggle()

    st.markdown(
        f'<hr style="margin:0.2rem 0;border-color:{p["border_soft"]}">',
        unsafe_allow_html=True,
    )

    return mode
