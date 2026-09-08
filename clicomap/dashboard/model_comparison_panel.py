"""
Section E — 모델 비교 정밀 패널 [학술 기여 핵심]

가이드 §학술적 기여 2번 검증 가설을 시각화하는 본체:
- 5개 모델 RMSE/MAE/R² 비교표
- VIF 다중공선성
- 검증 1·2·3 결과
- 메타가중치 시군구 분포 (검증 2)
- 시군구별 best 모델 분포 (검증 3)
"""

import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from dashboard import theme
from utils.data_loader import (
    load_meta_weights,
    load_model_metrics,
    load_validation_results,
    load_vif_results,
)


def _color_low_good(val: float) -> str:
    """낮을수록 좋은 지표(RMSE, MAE): 값이 클수록 붉은 배경."""
    try:
        intensity = min(max((val - 1.0) / 4.0, 0), 1)
        r = int(255)
        g = int(255 - 120 * intensity)
        b = int(255 - 120 * intensity)
        return f"background-color: rgb({r},{g},{b})"
    except Exception:
        return ""


def _color_high_good(val: float) -> str:
    """높을수록 좋은 지표(R²): 값이 클수록 초록 배경."""
    try:
        intensity = min(max((val - 0.5) / 0.5, 0), 1)
        r = int(255 - 100 * intensity)
        g = int(255)
        b = int(255 - 100 * intensity)
        return f"background-color: rgb({r},{g},{b})"
    except Exception:
        return ""


def render_compact() -> None:
    """모델 비교 컴팩트 — 메트릭 테이블 + RMSE 바 차트만 표시."""
    metrics = load_model_metrics()

    col_table, col_chart = st.columns([1.3, 1])

    with col_table:
        st.markdown("##### Model comparison ⚠️ Mock")
        st.dataframe(
            metrics.style.format({
                "RMSE": "{:.2f}",
                "MAE": "{:.2f}",
                "R²": "{:.2f}",
            }).map(_color_low_good, subset=["RMSE", "MAE"])
             .map(_color_high_good, subset=["R²"]),
            width="stretch",
            hide_index=True,
            height=175,
        )

    with col_chart:
        colors = ["#888" if m != "Stacking 앙상블" else "#d62728"
                  for m in metrics["model"]]
        fig = go.Figure()
        fig.add_trace(go.Bar(
            x=metrics["model"],
            y=metrics["RMSE"],
            marker=dict(color=colors),
            text=[f"{v:.2f}" for v in metrics["RMSE"]],
            textposition="outside",
        ))
        fig.update_layout(
            height=155,
            margin=dict(l=10, r=10, t=5, b=40),
            xaxis=dict(tickangle=-20, gridcolor="#eee", tickfont=dict(size=9)),
            yaxis=dict(title="RMSE", gridcolor="#eee", title_font=dict(size=10)),
            showlegend=False,
        )
        theme.style_fig(fig)
        st.plotly_chart(fig, width="stretch", key="rmse_compact")


def render() -> None:
    """Section E 전체 렌더링."""
    st.markdown("##### 5개 모델 성능 비교 (학술 기여 검증용) ⚠️ Mock metrics")
    
    metrics = load_model_metrics()
    
    # ─── 5개 모델 비교표 ────────
    col_table, col_chart = st.columns([1.3, 1])
    
    with col_table:
        st.dataframe(
            metrics.style.format({
                "RMSE": "{:.2f}",
                "MAE": "{:.2f}",
                "R²": "{:.2f}",
            }).map(_color_low_good, subset=["RMSE", "MAE"])
             .map(_color_high_good, subset=["R²"]),
            width="stretch",
            hide_index=True,
            height=215,
        )
    
    with col_chart:
        # RMSE bar chart (Stacking 강조)
        colors = ["#888" if m != "Stacking 앙상블" else "#d62728" 
                  for m in metrics["model"]]
        fig = go.Figure()
        fig.add_trace(go.Bar(
            x=metrics["model"],
            y=metrics["RMSE"],
            marker=dict(color=colors),
            text=[f"{v:.2f}" for v in metrics["RMSE"]],
            textposition="outside",
        ))
        fig.update_layout(
            height=200,
            margin=dict(l=10, r=10, t=10, b=50),
            xaxis=dict(tickangle=-20, gridcolor="#eee"),
            yaxis=dict(title="RMSE (μg/m³)", gridcolor="#eee"),
            showlegend=False,
        )
        theme.style_fig(fig)
        st.plotly_chart(fig, width="stretch", key="rmse_compare")
    
    # ─── 검증 가설 1·2·3 결과 ────────
    st.markdown("##### 검증 가설 결과 (Phase 3 평가)")
    
    val = load_validation_results()
    
    p = theme.palette()
    cols = st.columns(3)
    for col, (key, h) in zip(cols, val.items()):
        pass_label = "✅ PASS" if h["pass"] else "❌ FAIL"
        pass_color = "#2ca02c" if h["pass"] else "#d62728"
        with col:
            st.markdown(
                f"""
                <div style='border:1px solid {p["border"]};border-radius:8px;padding:12px;background:{p["surface"]};'>
                    <div style='font-size:11px;color:{p["text_faint"]};'>{key.replace('_', ' ').upper()}</div>
                    <div style='font-size:14px;font-weight:600;color:{p["text"]};margin-top:2px;'>
                        {h['name']}
                    </div>
                    <div style='font-size:11px;color:{p["text_muted"]};margin-top:6px;'>
                        Target: {h['target']}
                    </div>
                    <div style='font-size:13px;color:{p["text"]};margin-top:4px;'>
                        Actual: <b>{h['actual']}</b>
                    </div>
                    <div style='font-size:13px;color:{pass_color};font-weight:600;margin-top:6px;'>
                        {pass_label}
                    </div>
                </div>
                """,
                unsafe_allow_html=True,
            )
    
    # ─── 메타가중치 분포 (검증 2) + best 모델 분포 (검증 3) ────────
    st.markdown("##### 메타가중치 시군구 분포 & best 모델 다양성")
    
    col_meta, col_best, col_vif = st.columns(3)
    
    meta_df = load_meta_weights()
    
    with col_meta:
        # 메타가중치 boxplot (검증 2)
        fig = go.Figure()
        for model_name, col, color in [
            ("Panel", "alpha_panel", "#1a5a78"),
            ("XGBoost", "alpha_xgb", "#d62728"),
            ("Prophet", "alpha_prophet", "#2ca02c"),
        ]:
            fig.add_trace(go.Box(
                y=meta_df[col],
                name=model_name,
                marker=dict(color=color),
                boxmean=True,
            ))
        fig.update_layout(
            height=260,
            margin=dict(l=10, r=10, t=30, b=10),
            yaxis=dict(title="α 가중치", gridcolor="#eee", range=[0, 1]),
            xaxis=dict(gridcolor="#eee"),
            title=dict(text="검증 2: 시군구별 가중치", font=dict(size=11)),
            showlegend=False,
        )
        theme.style_fig(fig)
        st.plotly_chart(fig, width="stretch", key="meta_box")
    
    with col_best:
        # best 모델 분포 (검증 3)
        best_counts = meta_df["best_model"].value_counts()
        fig = go.Figure()
        fig.add_trace(go.Bar(
            x=best_counts.index,
            y=best_counts.values,
            marker=dict(color=["#1a5a78", "#d62728", "#2ca02c"]),
            text=best_counts.values,
            textposition="outside",
        ))
        fig.update_layout(
            height=260,
            margin=dict(l=10, r=10, t=30, b=10),
            yaxis=dict(title="시군구 수", gridcolor="#eee"),
            xaxis=dict(gridcolor="#eee"),
            title=dict(text="검증 3: 시군구별 best 모델", font=dict(size=11)),
            showlegend=False,
        )
        theme.style_fig(fig)
        st.plotly_chart(fig, width="stretch", key="best_dist")
    
    with col_vif:
        # VIF
        vif_df = load_vif_results()
        from mock.beta_coefficients import VARIABLE_META
        vif_df["label"] = vif_df["variable"].map(
            lambda v: VARIABLE_META.get(v, {}).get("label", v)
        )
        vif_df = vif_df.sort_values("VIF", ascending=True)
        
        colors = ["#d62728" if v >= 5 else ("#ff7f0e" if v >= 3 else "#2ca02c") 
                  for v in vif_df["VIF"]]
        
        fig = go.Figure()
        fig.add_trace(go.Bar(
            y=vif_df["label"],
            x=vif_df["VIF"],
            orientation="h",
            marker=dict(color=colors),
            text=[f"{v:.1f}" for v in vif_df["VIF"]],
            textposition="outside",
        ))
        fig.add_vline(x=5, line=dict(color="#d62728", dash="dash", width=1))
        fig.add_vline(x=10, line=dict(color="#d62728", width=2))
        fig.update_layout(
            height=260,
            margin=dict(l=10, r=10, t=30, b=10),
            xaxis=dict(title="VIF (>10 위험)", gridcolor="#eee", range=[0, 12]),
            yaxis=dict(gridcolor="#eee", tickfont=dict(size=9)),
            title=dict(text="다중공선성 진단", font=dict(size=11)),
            showlegend=False,
        )
        theme.style_fig(fig)
        st.plotly_chart(fig, width="stretch", key="vif_chart")
