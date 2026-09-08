"""
Section A — Header
- National avg PM2.5 (Historical: parquet annual avg / BAU: forecast / realtime: API)
- WHO / Korea baseline display
- Mode toggle: Historical | BAU | Scenario
- Data status (inline badge)
"""

import streamlit as st

from dashboard import theme
from utils.data_loader import (
    get_data_status,
    load_bau_prediction,
    load_pm25_historical,
    load_thresholds,
)


MODE_LABELS = {
    "Historical": "관측",
    "BAU": "전망",
    "Scenario": "시나리오",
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
        "Historical" | "BAU" | "Scenario"
    """
    if default_mode not in MODE_LABELS:
        default_mode = _LEGACY_MODE_VALUES.get(default_mode, "Historical")
        # 위젯이 생성되기 전에만 상태를 보정할 수 있다.
        st.session_state["view_mode"] = default_mode

    thresholds = load_thresholds()["pm25_thresholds"]
    status = get_data_status()
    p = theme.palette()

    # Header row
    col_logo, col_title, col_thresholds, col_mode, col_theme = st.columns(
        [0.5, 1.8, 3.3, 2.6, 1.45]
    )

    with col_logo:
        st.markdown(
            f'<div style="width:30px;height:30px;border-radius:50%;border:2.5px solid {p["text"]};'
            'display:flex;align-items:center;justify-content:center;margin-top:4px;">'
            f'<span style="font-size:11px;font-weight:800;color:{p["text"]};letter-spacing:-0.05em;">C</span>'
            '</div>',
            unsafe_allow_html=True,
        )

    with col_title:
        st.markdown(
            f'<div style="font-size:17px;font-weight:700;color:{p["text"]};line-height:1.2;margin-top:4px;">ClicoMap</div>'
            f'<div style="font-size:10px;color:{p["text_faint"]};">시군구 PM2.5 정책 시뮬레이터</div>',
            unsafe_allow_html=True,
        )

    with col_thresholds:
        st.markdown(
            _avg_pm25_html(default_mode, thresholds, status),
            unsafe_allow_html=True,
        )

    with col_mode:
        mode = st.radio(
            "보기 방식",
            options=["Historical", "BAU", "Scenario"],
            format_func=lambda mode: MODE_LABELS[mode],
            horizontal=True,
            label_visibility="collapsed",
            index=["Historical", "BAU", "Scenario"].index(default_mode),
            key="view_mode",
        )

    with col_theme:
        theme.render_toggle()

    st.markdown(
        f'<hr style="margin:0.2rem 0;border-color:{p["border_soft"]}">',
        unsafe_allow_html=True,
    )

    if mode == 'BAU':
        st.caption('전망은 아직 mock 모델입니다. 실제 관측 자료 적재 여부와 별개입니다.')
    elif mode == 'Historical' and status['historical_real']:
        st.caption('AirKorea 도시대기 실측 일별 자료의 연평균 · 연간 유효일 75% 미만은 결측 · 전국값은 관측 가능한 시군구의 단순평균')
    elif mode == 'Historical' and status.get('historical_mixed'):
        st.caption('관측 화면에 실측과 보정 mock 자료가 혼합되어 있습니다.')
    elif not status["historical_real"]:
        st.markdown(
            f'<div style="font-size:10px;color:{p["text_faint"]};margin-top:-4px;margin-bottom:4px;">'
            'Prototype — all model results are mock data</div>',
            unsafe_allow_html=True,
        )

    return mode


def _avg_pm25_html(mode: str, thresholds: dict, status: dict) -> str:
    """Mode-specific national avg PM2.5 display HTML."""
    who = thresholds["who_annual"]
    korea = thresholds["korea_annual"]
    p = theme.palette()

    if mode == "Historical":
        df = load_pm25_historical()
        latest_year = int(df["year"].max())
        avg = round(float(df[df["year"] == latest_year]["pm25"].mean()), 1)
        headline = f"전국 평균 PM2.5: <b>{avg}</b> μg/m³"
    elif mode == "BAU":
        df = load_bau_prediction()
        avg = round(float(df[df["year"] == 2030]["pm25_bau"].mean()), 1)
        headline = f"2030 기준 전망: <b>{avg}</b> μg/m³"
    else:
        headline = "지역 정책: 배출변화 · 공간확산 가정"

    return f"""
    <div style='padding:2px 0;'>
        <div style='font-size:18px;font-weight:700;color:{p["text"]};line-height:1.3;'>{headline}</div>
        <div style='font-size:10px;color:{p["text_faint"]};margin-top:2px;'>
            <span style='border-bottom:1.5px dashed {p["accent"]};'>WHO {who} μg/m³</span>
            &nbsp;&nbsp;
            <span style='border-bottom:1.5px dotted {p["text_faint"]};'>한국 기준 {korea} μg/m³</span>
        </div>
    </div>
    """


def _pm25_color(val: float) -> str:
    """Color by PM2.5 value (WHO standard)."""
    if val <= 5:
        return "#2ca02c"
    elif val <= 15:
        return "#1f77b4"
    elif val <= 25:
        return "#ff7f0e"
    else:
        return "#d62728"
