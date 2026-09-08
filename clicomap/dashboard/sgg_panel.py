"""
Section B-Right — 시군구 상세 패널
- 시군구명 + 데이터 시점
- 시계열 차트: Historical (2015~) + BAU (2025~2030) [+ 시나리오]
- 기준선: WHO (5) + 한국 (15) 점선
- 변수 현황 카드 (11개 변수)
"""

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from dashboard import theme
from mock.beta_coefficients import VARIABLE_META
from utils.data_loader import (
    load_bau_prediction,
    load_pm25_historical,
    load_thresholds,
    load_variable_values,
)


def _render_overview(mode: str, scenario_df: pd.DataFrame | None) -> None:
    """모드별 기본 평균 요약 패널."""
    hist = load_pm25_historical()
    thresholds = load_thresholds()["pm25_thresholds"]

    if mode == "Historical":
        selected_year = st.session_state.get("historical_year", int(hist["year"].max()))
        avg = round(float(hist[hist["year"] == selected_year]["pm25"].mean()), 1)
        label = f"{selected_year}년 전국 평균 PM2.5"
        description = "관측 데이터를 기반으로 한 전국 평균입니다."
    elif mode == "BAU":
        bau = load_bau_prediction()
        selected_year = st.session_state.get("bau_year", int(bau["year"].max()))
        avg = round(float(bau[bau["year"] == selected_year]["pm25_bau"].mean()), 1)
        label = f"{selected_year}년 기준 전망 전국 평균 PM2.5"
        description = "시연용 mock 전망의 전국 단순평균이며 검증된 예측이 아닙니다."
    else:
        if scenario_df is not None and not scenario_df.empty:
            avg = round(float(scenario_df["pm25_scenario"].mean()), 1)
            label = "시나리오 전국 평균 PM2.5"
            description = "입력하신 시나리오 결과의 전국 평균입니다."
        else:
            avg = None
            label = "시나리오: 정책을 저장하면 평균이 갱신됩니다."
            description = "정책 시나리오를 설계해 보세요."

    if avg is not None:
        p = theme.palette()
        st.markdown(
            f"""
            <div style='border:1px solid {p["border"]}; border-radius:10px; padding:14px 16px; background:{p["surface"]};'>
                <div style='font-size:12px;color:{p["text_muted"]};margin-bottom:6px;'>{description}</div>
                <div style='font-size:18px;font-weight:700;color:{p["text"]};margin-bottom:4px;'>{label}</div>
                <div style='font-size:32px;font-weight:800;color:{p["accent"]};'>{avg:.1f} μg/m³</div>
                <div style='font-size:11px;color:{p["text_faint"]};margin-top:8px;'>WHO {thresholds['who_annual']} · 한국 기준 {thresholds['korea_annual']} μg/m³</div>
            </div>
            """,
            unsafe_allow_html=True,
        )
    else:
        st.info(f"{label}\n\n{description}")


def render(
    sgg_code: str,
    mode: str = "Historical",
    scenario_df: pd.DataFrame | None = None,
) -> None:
    """
    시군구 상세 패널.
    
    Args:
        sgg_code: 선택된 시군구 코드
        mode: 현재 모드 (시계열에 BAU 표시 여부 등)
        scenario_df: Scenario 모드일 때 시나리오 시계열 (옵션)
    """
    if not sgg_code:
        _render_overview(mode, scenario_df)
        st.info("지도에서 시군구를 클릭하면 상세 정보가 표시됩니다.")
        return
    
    hist = load_pm25_historical()
    sgg_data = hist[hist["sgg_code"] == sgg_code]
    if sgg_data.empty:
        st.error(f"시군구 코드 {sgg_code} 데이터 없음")
        return
    
    sgg_name = sgg_data["sgg_name"].iloc[0]
    sido = sgg_data["sido"].iloc[0]
    p = theme.palette()

    # ─── 타이틀 ────────
    st.markdown(
        f'<div style="font-size:15px;font-weight:700;color:{p["text"]};line-height:1.2;">{sgg_name}</div>'
        f'<div style="font-size:11px;color:{p["text_faint"]};line-height:1.2;">{sido} · 관측 {int(sgg_data.year.min())}–{int(sgg_data.year.max())}</div>',
        unsafe_allow_html=True,
    )
    
    # ─── 시계열 차트 ────────
    _render_timeseries(sgg_code, mode, scenario_df)
    
    st.markdown("**참고 변수 현황** — 실측·추정·mock 혼합, 새 정책모델 입력과 별개", unsafe_allow_html=False)
    _render_variable_cards(sgg_code)


def _render_timeseries(
    sgg_code: str,
    mode: str,
    scenario_df: pd.DataFrame | None,
) -> None:
    """PM2.5 시계열 차트."""
    hist = load_pm25_historical()
    bau = load_bau_prediction()
    thresholds = load_thresholds()["pm25_thresholds"]
    
    hist_sgg = hist[hist["sgg_code"] == sgg_code]
    bau_sgg = bau[bau["sgg_code"] == sgg_code]
    
    fig = go.Figure()
    
    # Historical 라인
    fig.add_trace(go.Scatter(
        x=hist_sgg["year"],
        y=hist_sgg["pm25"],
        mode="lines+markers",
        name="관측",
        line=dict(color="#1a5a78", width=2.5),
        marker=dict(size=6),
        hovertemplate="%{x}년: %{y:.1f} μg/m³<extra></extra>",
    ))
    
    # BAU 예측 (BAU 또는 Scenario 모드에서 표시)
    if mode in ("BAU", "Scenario"):
        # 신뢰구간 (음영)
        fig.add_trace(go.Scatter(
            x=list(bau_sgg["year"]) + list(bau_sgg["year"])[::-1],
            y=list(bau_sgg["pm25_upper"]) + list(bau_sgg["pm25_lower"])[::-1],
            fill="toself",
            fillcolor="rgba(180, 180, 180, 0.25)",
            line=dict(color="rgba(0,0,0,0)"),
            name="mock 시연 범위 (검증된 신뢰구간 아님)",
            showlegend=True,
            hoverinfo="skip",
        ))
        # BAU 라인
        fig.add_trace(go.Scatter(
            x=bau_sgg["year"],
            y=bau_sgg["pm25_bau"],
            mode="lines+markers",
            name="기준 전망 (mock)",
            line=dict(color="#6db8cc", width=2.5, dash="dash"),
            marker=dict(size=6, symbol="diamond"),
            hovertemplate="%{x}년 기준 전망: %{y:.1f} μg/m³<extra></extra>",
        ))
    
    # 시나리오 라인 (Scenario 모드)
    if mode == "Scenario" and scenario_df is not None and not scenario_df.empty:
        scen_sgg = scenario_df[scenario_df["sgg_code"] == sgg_code]
        if not scen_sgg.empty:
            fig.add_trace(go.Scatter(
                x=scen_sgg["year"],
                y=scen_sgg["pm25_scenario"],
                mode="lines+markers",
                name="시나리오",
                line=dict(color="#1a7a9a", width=2.5),
                marker=dict(size=6, symbol="star"),
                hovertemplate="%{x}년 시나리오: %{y:.1f} μg/m³<extra></extra>",
            ))
    
    # 기준선
    fig.add_hline(
        y=thresholds["korea_annual"],
        line=dict(color="#888", width=1, dash="dot"),
        annotation_text=f"한국 기준 {thresholds['korea_annual']}",
        annotation_position="right",
        annotation_font_size=10,
    )
    fig.add_hline(
        y=thresholds["who_annual"],
        line=dict(color="#1f77b4", width=1, dash="dash"),
        annotation_text=f"WHO {thresholds['who_annual']}",
        annotation_position="right",
        annotation_font_size=10,
    )
    
    fig.update_layout(
        height=200,
        margin=dict(l=10, r=60, t=10, b=10),
        xaxis_title="",
        yaxis_title="PM2.5 (μg/m³)",
        yaxis=dict(range=[0, 45], zeroline=False),
        xaxis=dict(dtick=2),
        legend=dict(
            orientation="h",
            yanchor="bottom",
            y=1.02,
            xanchor="right",
            x=1,
            font=dict(size=10),
        ),
        hovermode="x unified",
    )

    theme.style_fig(fig)
    st.plotly_chart(fig, width="stretch", key=f"ts_{sgg_code}_{mode}")


def _render_variable_cards(sgg_code: str) -> None:
    """변수 현황 카드 (통합 그리드 테이블)."""
    var_df = load_variable_values()
    sgg_row = var_df[var_df["sgg_code"] == sgg_code]
    if sgg_row.empty:
        st.warning("변수 데이터 없음")
        return
    sgg_row = sgg_row.iloc[0]
    p = theme.palette()

    # 11개 변수를 3행으로 표시
    vars_row1 = ["pop_density", "vehicle_count", "nox_emission", "sox_emission", "nh3_emission"]
    vars_row2 = ["forest_area", "industrial_area", "construction_area", "wind_speed", "pblh"]
    vars_row3 = ["road_area"]

    # HTML 테이블 생성
    table_html = f'<table style="width:100%; border-collapse:collapse; border:1px solid {p["border"]};">'

    for row_vars in [vars_row1, vars_row2, vars_row3]:
        table_html += '<tr>'
        for var in row_vars:
            meta = VARIABLE_META[var]
            val = sgg_row[var]
            # 값 포매팅
            if val >= 1000:
                val_str = f"{val:,.0f}"
            elif val >= 10:
                val_str = f"{val:.1f}"
            else:
                val_str = f"{val:.2f}"

            table_html += f"""<td style='border: 1px solid {p["border"]}; padding: 16px 12px; text-align: center; background: {p["surface_alt"]}; width: 20%;'>
                <div style='font-size: 11px; color: {p["text_muted"]}; line-height: 1.3; margin-bottom: 4px;'>{meta['label']}</div>
                <div style='font-size: 10px; color: {p["text_faint"]}; line-height: 1.2; margin-bottom: 6px;'>({meta['unit']})</div>
                <div style='font-size: 16px; font-weight: 700; color: {p["text"]};'>{val_str}</div>
            </td>"""

        # 마지막 행에 빈 셀 추가 (row_vars 길이가 5가 아닐 때)
        if len(row_vars) < 5:
            for _ in range(5 - len(row_vars)):
                table_html += f'<td style="border: 1px solid {p["border"]}; background: {p["surface"]};"></td>'

        table_html += '</tr>'

    table_html += '</table>'
    
    st.markdown(table_html, unsafe_allow_html=True)
