"""
Section D — BAU vs 시나리오 비교
- ΔPM2.5 카드 (전국 평균 + 선택 시군구)
- SHAP 변수 기여도 막대 차트 (선택 시군구)
- 메타가중치 표시 (선택 시군구)

⚠️ SHAP·메타가중치는 학습된 모델 결과이므로 시나리오 입력과는 별개로
   BAU 화면(또는 모델 진단)에 표시함 (정직성).
"""

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from dashboard import theme
from mock.beta_coefficients import VARIABLE_META
from utils.data_loader import load_meta_weights, load_shap_values

_EN_LABELS = {
    "pop_density": "인구·생활 활동",
    "vehicle_count": "친환경 교통",
    "industrial_area": "산업 활동",
    "construction_area": "건설 활동",
    "road_area": "도로·재비산",
    "forest_area": "도시숲·녹지",
    "nox_emission": "NOx",
    "sox_emission": "SOx",
    "nh3_emission": "NH3",
    "voc_emission": "VOC",
    "wind_speed": "풍속",
    "pblh": "PBLH",
}


def render_policy_outcome(scenario_df: pd.DataFrame | None, target_sgg: str | None) -> None:
    """지도 옆에서 바로 읽는 대상지 중심 결과 카드."""
    if scenario_df is None or scenario_df.empty or not target_sgg:
        return

    target_year = scenario_df["year"].max()
    target_df = scenario_df[scenario_df["year"] == target_year]
    target_row = target_df[target_df["sgg_code"] == target_sgg]
    if target_row.empty:
        return

    row = target_row.iloc[0]
    spillover = target_df[target_df.get("impact_scope", "") == "spillover"]
    neighbour_avg = spillover["delta_pm25"].mean() if not spillover.empty else 0.0
    color = "#d62728" if row["delta_pm25"] > 0 else "#2ca02c"
    arrow = "▲" if row["delta_pm25"] > 0 else "▼"
    p = theme.palette()
    st.markdown(
        f"""
        <div style='margin:8px 0;border:1px solid {p["border"]};border-left:4px solid {color};
                    border-radius:8px;padding:10px 12px;background:{p["surface"]};'>
            <div style='font-size:11px;color:{p["text_muted"]};'>정책 결과 · {target_year}년 · 대상지 직접효과</div>
            <div style='font-size:21px;font-weight:700;color:{color};margin-top:2px;'>
                {arrow} {row["delta_pm25"]:+.2f} μg/m³
            </div>
            <div style='font-size:11px;color:{p["text_muted"]};margin-top:3px;'>
                {row["sgg_name"]} · 주변 파급 평균 {neighbour_avg:+.2f} μg/m³ ·
                Phase 1 거리 기반 추정 (Mock)
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_scenario_summary(
    scenario_df: pd.DataFrame,
    selected_sgg: str | None,
    target_sgg: str | None = None,
) -> None:
    """
    Section D 핵심: ΔPM2.5 요약.
    
    Args:
        scenario_df: simulate_timeseries 결과
        selected_sgg: 선택된 시군구 코드 (옵션)
    """
    if scenario_df is None or scenario_df.empty:
        st.info("Adjust sliders above to see scenario results.")
        return
    
    # 2030년 기준 ΔPM2.5
    target_year = scenario_df["year"].max()
    target_df = scenario_df[scenario_df["year"] == target_year]
    delta_avg = target_df["delta_pm25"].mean()
    
    # ─── 대상지·주변·전국 카드 ────────
    p = theme.palette()
    cols = st.columns([1, 1, 2])

    with cols[0]:
        # 대상 시군구 직접효과
        target_row = target_df[target_df["sgg_code"] == target_sgg] if target_sgg else pd.DataFrame()
        if not target_row.empty:
            row = target_row.iloc[0]
            color = "#d62728" if row["delta_pm25"] > 0 else "#2ca02c"
            st.metric(
                f"대상지 직접효과 ({row['sgg_name']}, {target_year})",
                f"{row['delta_pm25']:+.2f} μg/m³",
                help="대상 시군구에 입력한 정책 변화량의 직접효과입니다.",
            )
        else:
            st.info("대상 시군구를 선택하면 직접효과가 표시됩니다.")

    with cols[1]:
        # 주변 파급효과
        spillover = target_df[target_df.get("impact_scope", "") == "spillover"]
        spillover_avg = spillover["delta_pm25"].mean() if not spillover.empty else 0.0
        st.metric(
            f"주변 파급 평균 ({len(spillover)}개 시군구)",
            f"{spillover_avg:+.2f} μg/m³",
            help="Phase 1 mock의 거리 기반 공간 가중치로 계산한 주변 지역 평균입니다.",
        )

    with cols[2]:
        # 전국 평균 ΔPM2.5
        color = "#d62728" if delta_avg > 0 else "#2ca02c"
        arrow = "▲" if delta_avg > 0 else "▼"
        sign = "+" if delta_avg > 0 else ""
        st.markdown(
            f"""
            <div style='border:1px solid {p["border"]};border-radius:8px;padding:14px;background:{p["surface"]};'>
                <div style='font-size:11px;color:{p["text_muted"]};'>전국 평균 ΔPM2.5 ({target_year})</div>
                <div style='font-size:28px;font-weight:700;color:{color};margin-top:4px;'>
                    {arrow} {sign}{delta_avg:.2f}
                </div>
                <div style='font-size:11px;color:{p["text_faint"]};'>μg/m³ · BAU 대비</div>
            </div>
            """,
            unsafe_allow_html=True,
        )

    with st.expander("공간 파급 분포", expanded=False):
        # 분포 히스토그램
        fig = go.Figure()
        fig.add_trace(go.Histogram(
            x=target_df["delta_pm25"],
            nbinsx=30,
            marker=dict(
                color=target_df["delta_pm25"],
                colorscale="RdBu_r",
                cmid=0,
                line=dict(color="white", width=0.5),
            ),
            hovertemplate="ΔPM2.5: %{x:.2f}<br>시군구 수: %{y}<extra></extra>",
        ))
        fig.add_vline(x=0, line=dict(color="#888", dash="dash", width=1))
        fig.update_layout(
            height=180,
            margin=dict(l=10, r=10, t=10, b=10),
            xaxis_title=f"ΔPM2.5 분포 (250개 시군구, {target_year})",
            yaxis_title="",
            xaxis_title_font_size=10,
            showlegend=False,
            bargap=0.05,
        )
        theme.style_fig(fig)
        st.plotly_chart(fig, width="stretch", key="delta_hist")


def render_sensitivity(
    delta_pct: dict | None,
    selected_sgg: str | None = None,
    target_sgg: str | None = None,
) -> None:
    """결합계수(활동→배출, Mock) 가정에 대한 ΔPM2.5 민감도 — 결론 강건성 표시.

    결합계수를 ±50%(×0.5/×1.0/×1.5) 흔들어 ΔPM 밴드를 보여준다.
    Mock 가정에 결론이 얼마나 의존하는지 정직하게 노출 (결과 타당성 검증).
    """
    if not delta_pct or all(v == 0 for v in delta_pct.values()):
        return
    from scenarios.simulate import simulate_sensitivity

    sens = simulate_sensitivity(
        delta_pct, selected_sgg=selected_sgg, target_sgg=target_sgg
    )
    d = dict(zip(sens["scale"], sens["delta_mean"]))
    lo, mid, hi = d[0.5], d[1.0], d[1.5]
    band_lo, band_hi = min(lo, mid, hi), max(lo, mid, hi)
    band = band_hi - band_lo

    st.markdown("**결합 가정 민감도** — 결합계수 절대크기(가정) ±50%, 구조는 CAPSS 2023 실측")
    cols = st.columns(4)
    cols[0].metric("×0.5 약결합", f"{lo:+.2f}")
    cols[1].metric("×1.0 기준", f"{mid:+.2f}")
    cols[2].metric("×1.5 강결합", f"{hi:+.2f}")
    cols[3].metric("밴드폭", f"{band:.2f}", help="×0.5~×1.5 ΔPM2.5 범위 (전국 평균, μg/m³)")

    if band < 1e-6:
        verdict = "🟢 결합 무관 — 배출관리·녹지 단독 시나리오라 결합 가정의 영향 없음"
    elif band_lo < 0 < band_hi:
        verdict = "🔴 부호 반전 — 결합 가정에 따라 개선/악화 결론이 뒤집힘 (결과 신뢰 주의)"
    else:
        rel = band / (abs(mid) + 1e-9) * 100
        verdict = f"🟡 방향은 robust · 밴드폭 {band:.2f} μg/m³ (기준 대비 ±{rel/2:.0f}%)"
    st.caption(
        f"{verdict} · 전국 평균 ΔPM2.5 기준. 결합 구조·비중은 CAPSS 2023 실측이나 "
        f"절대크기(탄력성)는 가정 → 결론이 이 가정에 얼마나 민감한지 표시. "
        f"Phase 2에서 활동변수 실측 확보 시 탄력성 직접 추정."
    )


def render_shap(selected_sgg: str | None) -> None:
    """
    SHAP 변수 기여도 막대 차트.
    
    ⚠️ SHAP은 학습된 모델 결과 — 시나리오 슬라이더와 무관하게 BAU 기준 표시.
    """
    if not selected_sgg:
        st.info("Select a region on the map to see SHAP contributions.")
        return
    
    shap_df = load_shap_values()
    sgg_shap = shap_df[shap_df["sgg_code"] == selected_sgg].copy()
    if sgg_shap.empty:
        st.warning("SHAP 데이터 없음")
        return
    
    sgg_name = sgg_shap["sgg_name"].iloc[0]
    sgg_shap["label"] = sgg_shap["variable"].map(
        lambda v: _EN_LABELS.get(v, VARIABLE_META.get(v, {}).get("label", v))
    )
    sgg_shap = sgg_shap.sort_values("shap_value")
    
    # 색상: 양수=빨강, 음수=파랑
    colors = ["#d62728" if v > 0 else "#1f77b4" for v in sgg_shap["shap_value"]]
    
    fig = go.Figure()
    fig.add_trace(go.Bar(
        y=sgg_shap["label"],
        x=sgg_shap["shap_value"],
        orientation="h",
        marker=dict(color=colors),
        hovertemplate="%{y}: %{x:.3f} μg/m³<extra></extra>",
        text=[f"{v:.2f}" for v in sgg_shap["shap_value"]],
        textposition="outside",
    ))
    fig.add_vline(x=0, line=dict(color="#888", width=1))
    fig.update_layout(
        height=280,
        margin=dict(l=10, r=10, t=10, b=10),
        xaxis_title="SHAP 값 (μg/m³)",
        xaxis=dict(zeroline=False),
        showlegend=False,
    )

    theme.style_fig(fig)
    st.markdown(f"**변수별 기여도 (BAU 기준)** — {sgg_name}")
    st.plotly_chart(fig, width="stretch", key=f"shap_{selected_sgg}")
    st.caption(
        "빨강은 PM2.5를 높인 변수, 파랑은 낮춘 변수입니다. Mock XGBoost의 BAU 기준 설명값이며, "
        "정책 입력 레이어에서는 배출을 파생값으로 취급합니다."
    )


def render_meta_weights(selected_sgg: str | None) -> None:
    """선택 시군구의 메타가중치 (Stacking α 계수)."""
    meta_df = load_meta_weights()
    
    if selected_sgg:
        sgg_row = meta_df[meta_df["sgg_code"] == selected_sgg]
        if sgg_row.empty:
            return
        sgg_row = sgg_row.iloc[0]
        sgg_name = sgg_row["sgg_name"]
        
        st.markdown(f"**{sgg_name} — Stacking 메타 가중치**")
        
        weights = {
            "Panel": sgg_row["alpha_panel"],
            "XGBoost": sgg_row["alpha_xgb"],
            "Prophet": sgg_row["alpha_prophet"],
        }
        
        fig = go.Figure()
        fig.add_trace(go.Bar(
            x=list(weights.keys()),
            y=list(weights.values()),
            marker=dict(color=["#1a5a78", "#d62728", "#2ca02c"]),
            text=[f"{v:.3f}" for v in weights.values()],
            textposition="outside",
        ))
        fig.update_layout(
            height=160,
            margin=dict(l=10, r=10, t=20, b=10),
            yaxis=dict(range=[0, 1.0], title="α (정규화 합=1)"),
            showlegend=False,
        )
        theme.style_fig(fig)
        st.plotly_chart(fig, width="stretch", key=f"meta_{selected_sgg}")
        st.caption(f"{sgg_name}의 최적 모델: **{sgg_row['best_model']}**")
    else:
        st.markdown("**Stacking 메타 가중치**")
        st.info("지도에서 시군구를 선택하면 앙상블 가중치가 표시됩니다.")
