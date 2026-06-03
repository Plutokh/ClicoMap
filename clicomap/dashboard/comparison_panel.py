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

from mock.beta_coefficients import VARIABLE_META
from utils.data_loader import load_meta_weights, load_shap_values

_EN_LABELS = {
    "pop_density": "Population",
    "vehicle_count": "Vehicles",
    "industrial_area": "Industrial area",
    "construction_area": "Construction",
    "road_area": "Road area",
    "forest_area": "Forest area",
    "nox_emission": "NOx",
    "sox_emission": "SOx",
    "nh3_emission": "NH3",
    "voc_emission": "VOC",
    "wind_speed": "Wind speed",
    "pblh": "PBLH",
}


def render_scenario_summary(scenario_df: pd.DataFrame, selected_sgg: str | None) -> None:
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
    
    # ─── ΔPM2.5 카드 ────────
    cols = st.columns([1, 1, 2])
    
    with cols[0]:
        # 전국 평균 ΔPM2.5
        color = "#d62728" if delta_avg > 0 else "#2ca02c"
        arrow = "▲" if delta_avg > 0 else "▼"
        sign = "+" if delta_avg > 0 else ""
        st.markdown(
            f"""
            <div style='border:1px solid #e8e8e8;border-radius:8px;padding:14px;background:white;'>
                <div style='font-size:11px;color:#666;'>전국 평균 ΔPM2.5 ({target_year})</div>
                <div style='font-size:28px;font-weight:700;color:{color};margin-top:4px;'>
                    {arrow} {sign}{delta_avg:.2f}
                </div>
                <div style='font-size:11px;color:#999;'>μg/m³ · BAU 대비</div>
            </div>
            """,
            unsafe_allow_html=True,
        )
    
    with cols[1]:
        # 선택 시군구 ΔPM2.5
        if selected_sgg:
            sgg_row = target_df[target_df["sgg_code"] == selected_sgg]
            if not sgg_row.empty:
                delta_sgg = sgg_row["delta_pm25"].iloc[0]
                bau_val = sgg_row["pm25_bau"].iloc[0]
                scen_val = sgg_row["pm25_scenario"].iloc[0]
                sgg_name = sgg_row["sgg_name"].iloc[0]
                color = "#d62728" if delta_sgg > 0 else "#2ca02c"
                st.markdown(
                    f"""
                    <div style='border:1px solid #e8e8e8;border-radius:8px;padding:14px;background:white;'>
                        <div style='font-size:11px;color:#666;'>{sgg_name} ({target_year})</div>
                        <div style='font-size:18px;color:#888;margin-top:2px;'>
                            {bau_val:.1f} → <span style='color:{color};font-weight:600;'>{scen_val:.1f}</span>
                        </div>
                        <div style='font-size:11px;color:{color};margin-top:2px;'>
                            Δ = {'+' if delta_sgg > 0 else ''}{delta_sgg:.2f} μg/m³
                        </div>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )
            else:
                st.info("시군구 데이터 없음")
        else:
            st.markdown(
                """
                <div style='border:1px dashed #ddd;border-radius:8px;padding:14px;
                            background:#fafafa;color:#999;text-align:center;'>
                    지도에서 시군구를 클릭하면<br>상세 ΔPM2.5가 표시됩니다.
                </div>
                """,
                unsafe_allow_html=True,
            )
    
    with cols[2]:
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
            height=130,
            margin=dict(l=10, r=10, t=10, b=10),
            xaxis_title=f"ΔPM2.5 분포 (250개 시군구, {target_year})",
            yaxis_title="",
            xaxis_title_font_size=10,
            plot_bgcolor="white",
            showlegend=False,
            bargap=0.05,
        )
        st.plotly_chart(fig, width="stretch", key="delta_hist")


def render_sensitivity(delta_pct: dict | None, selected_sgg: str | None = None) -> None:
    """결합계수(활동→배출, Mock) 가정에 대한 ΔPM2.5 민감도 — 결론 강건성 표시.

    결합계수를 ±50%(×0.5/×1.0/×1.5) 흔들어 ΔPM 밴드를 보여준다.
    Mock 가정에 결론이 얼마나 의존하는지 정직하게 노출 (결과 타당성 검증).
    """
    if not delta_pct or all(v == 0 for v in delta_pct.values()):
        return
    from scenarios.simulate import simulate_sensitivity

    sens = simulate_sensitivity(delta_pct, selected_sgg=selected_sgg)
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
        xaxis_title="SHAP value (μg/m³)",
        plot_bgcolor="white",
        xaxis=dict(gridcolor="#eee", zeroline=False),
        yaxis=dict(gridcolor="#eee"),
        showlegend=False,
    )

    st.markdown(f"**Why? Variable contributions** — {sgg_name}")
    st.plotly_chart(fig, width="stretch", key=f"shap_{selected_sgg}")
    st.caption(
        "Positive (red) = increases PM2.5 · Negative (blue) = decreases PM2.5 · Based on mock XGBoost model · "
        "SHAP attributes emissions as model features; the scenario *input* layer treats them as derived (reduced form)."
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
        
        st.markdown(f"**{sgg_name} — Stacking meta-weights**")
        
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
            yaxis=dict(range=[0, 1.0], gridcolor="#eee", title="α (정규화 합=1)"),
            xaxis=dict(gridcolor="#eee"),
            plot_bgcolor="white",
            showlegend=False,
        )
        st.plotly_chart(fig, width="stretch", key=f"meta_{selected_sgg}")
        st.caption(f"Best model for {sgg_name}: **{sgg_row['best_model']}**")
    else:
        st.markdown("**Stacking meta-weights**")
        st.info("Select a region on the map to see ensemble weights.")
