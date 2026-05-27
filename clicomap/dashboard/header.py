"""
Section A — Header
- National avg PM2.5 (Historical: parquet annual avg / BAU: forecast / realtime: API)
- WHO / Korea baseline display
- Mode toggle: Historical | BAU | Scenario
- Data status (inline badge)
"""

import streamlit as st

from utils.data_loader import (
    get_data_status,
    load_bau_prediction,
    load_pm25_historical,
    load_thresholds,
)


def render(default_mode: str = "Historical") -> str:
    """
    Render header. Returns selected mode string.

    Returns:
        "Historical" | "BAU" | "Scenario"
    """
    thresholds = load_thresholds()["pm25_thresholds"]
    status = get_data_status()

    # Header row
    col_logo, col_title, col_thresholds, col_mode = st.columns([0.5, 2, 3.5, 2.5])

    with col_logo:
        st.markdown(
            '<div style="width:30px;height:30px;border-radius:50%;border:2.5px solid #1a1a1a;'
            'display:flex;align-items:center;justify-content:center;margin-top:4px;">'
            '<span style="font-size:11px;font-weight:800;color:#1a1a1a;letter-spacing:-0.05em;">C</span>'
            '</div>',
            unsafe_allow_html=True,
        )

    with col_title:
        st.markdown(
            '<div style="font-size:17px;font-weight:700;color:#1a1a1a;line-height:1.2;margin-top:4px;">ClicoMap</div>'
            '<div style="font-size:10px;color:#aaa;">SGG PM2.5 Simulator</div>',
            unsafe_allow_html=True,
        )

    with col_thresholds:
        st.markdown(
            _avg_pm25_html(default_mode, thresholds, status),
            unsafe_allow_html=True,
        )

    with col_mode:
        mode = st.radio(
            "View mode",
            options=["Historical", "BAU", "Scenario"],
            horizontal=True,
            label_visibility="collapsed",
            index=["Historical", "BAU", "Scenario"].index(default_mode),
            key="view_mode",
        )

    st.markdown('<hr style="margin:0.2rem 0;border-color:#eee">', unsafe_allow_html=True)

    if not status["historical_real"]:
        st.markdown(
            '<div style="font-size:10px;color:#aaa;margin-top:-4px;margin-bottom:4px;">'
            'Prototype — all model results are mock data</div>',
            unsafe_allow_html=True,
        )

    return mode


def _avg_pm25_html(mode: str, thresholds: dict, status: dict) -> str:
    """Mode-specific national avg PM2.5 display HTML."""
    who = thresholds["who_annual"]
    korea = thresholds["korea_annual"]

    if mode == "Historical":
        df = load_pm25_historical()
        latest_year = int(df["year"].max())
        avg = round(float(df[df["year"] == latest_year]["pm25"].mean()), 1)
        headline = f"National avg PM2.5: <b>{avg}</b> μg/m³"
    elif mode == "BAU":
        df = load_bau_prediction()
        avg = round(float(df[df["year"] == 2030]["pm25_bau"].mean()), 1)
        headline = f"BAU forecast for 2030: <b>{avg}</b> μg/m³"
    else:
        headline = "Scenario comparison: BAU vs your input"

    return f"""
    <div style='padding:2px 0;'>
        <div style='font-size:18px;font-weight:700;color:#1a1a1a;line-height:1.3;'>{headline}</div>
        <div style='font-size:10px;color:#999;margin-top:2px;'>
            <span style='border-bottom:1.5px dashed #1f77b4;'>WHO {who} μg/m³</span>
            &nbsp;&nbsp;
            <span style='border-bottom:1.5px dotted #999;'>Korea standard {korea} μg/m³</span>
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
