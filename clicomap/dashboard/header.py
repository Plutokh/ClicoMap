"""Shared navigation; each workspace owns its selected-year summary and provenance."""

import streamlit as st

from clicomap.dashboard import theme



MODE_LABELS = {
    "Historical": "관측 자료",
    "BAU": "예시 전망",
    "Scenario": "정책 비교",
    "EmissionForecast": "배출량 연구",
}

# 라벨을 한국어로 변경한 뒤에도 기존 브라우저 세션의 radio 값을 안전하게 복구한다.
_LEGACY_MODE_VALUES = {
    "관측": "Historical",
    "기준 전망": "BAU",
    "전망": "BAU",
    "정책 시나리오": "Scenario",
    "시나리오": "Scenario",
}


def render(default_mode: str = "Historical") -> str:
    """
    Render header. Returns selected mode string.

    Returns:
        "Historical" | "BAU" | "Scenario" | "EmissionForecast"
    """
    if default_mode not in MODE_LABELS:
        default_mode = _LEGACY_MODE_VALUES.get(default_mode, "Historical")
        # 위젯이 생성되기 전에만 상태를 보정할 수 있다.
        st.session_state["view_mode"] = default_mode

    p = theme.palette()

    # Header row
    col_title, col_mode, col_theme = st.columns([2, 3.5, 1.1], vertical_alignment='center')

    with col_title:
        st.markdown(
            f'<div style="font-size:23px;font-weight:750;color:{p["text"]};letter-spacing:-.04em;">ClicoMap<span style="color:{p["accent"]};">.</span></div>'
            f'<div style="font-size:12px;color:{p["text_muted"]};">지역 정책을 비교하는 대기질 지도</div>',
            unsafe_allow_html=True,
        )

    with col_mode:
        mode = st.radio(
            "보기 방식",
            options=["Scenario", "Historical", "BAU", "EmissionForecast"],
            format_func=lambda mode: MODE_LABELS[mode],
            horizontal=True,
            label_visibility="collapsed",
            index=["Scenario", "Historical", "BAU", "EmissionForecast"].index(default_mode),
            key="view_mode",
        )

    with col_theme:
        theme.render_toggle()

    st.markdown(
        f'<hr style="margin:0.2rem 0;border-color:{p["border_soft"]}">',
        unsafe_allow_html=True,
    )

    return mode
