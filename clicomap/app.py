"""
ClicoMap — 시·군·구 PM2.5 변화 시뮬레이터 v2 prototype

가이드 IA §4 와이어프레임 전체 구현:
- Section A: 헤더 (모드 토글 + 기준선)
- Section B: 메인 뷰 (좌:지도, 우:시군구 패널)
- Section C: 시나리오 입력 (프리셋 + 슬라이더)
- Section D: BAU vs 시나리오 비교 (ΔPM2.5 + SHAP + 메타가중치)
- Section E: 모델 비교 정밀 패널 [학술 기여 핵심]
- Footer: 한계 명시 + 학술 기여 + Reference

⚠️ Prototype — 모든 모델 결과는 Mock. 실데이터·실모델 확보 시 자동 교체.
"""

import streamlit as st

from dashboard import (
    comparison_panel,
    footer_limitations,
    header,
    map_layer,
    model_comparison_panel,
    scenario_panel,
    sgg_panel,
)
from scenarios.simulate import simulate, simulate_timeseries


# ─── Streamlit 페이지 설정 ────────
st.set_page_config(
    page_title="ClicoMap — PM2.5 변화 시뮬레이터",
    page_icon="🌫️",
    layout="wide",
    initial_sidebar_state="collapsed",
)

# 전역 CSS - 스크롤 없는 단일 화면 레이아웃
st.markdown(
    """
    <style>
        .main .block-container {
            padding-top: 0.4rem;
            padding-bottom: 0.4rem;
            max-width: 1600px;
        }
        h1, h2, h3, h4, h5 {
            color: #1a1a1a;
            letter-spacing: -0.01em;
            margin-top: 0.15rem !important;
            margin-bottom: 0.15rem !important;
        }
        hr { margin: 0.2rem 0 !important; border-color: #eee; }
        .stSlider { padding-top: 0.1rem; padding-bottom: 0 !important; }
        .stButton > button {
            border-radius: 6px;
            font-size: 12px;
            padding: 3px 8px;
        }
        .stTabs [data-baseweb="tab-list"] { gap: 2px; }
        .stTabs [data-baseweb="tab"] { font-size: 12px; padding: 4px 8px; }
        .element-container { margin-bottom: 0.05rem !important; }
        [data-testid="stMarkdownContainer"] p { margin-bottom: 0.05rem; }
        .stAlert { padding: 0.25rem 0.75rem !important; margin-bottom: 0.15rem !important; }
        [data-testid="stInfo"] { padding: 0.25rem 0.75rem !important; }
        [data-testid="column"] {
            padding-left: 0.3rem !important;
            padding-right: 0.3rem !important;
        }
        .stCaptionContainer { margin-top: 0 !important; margin-bottom: 0 !important; }
    </style>
    """,
    unsafe_allow_html=True,
)


def main() -> None:
    # Section A — 헤더
    mode = header.render(default_mode=st.session_state.get("view_mode", "Historical"))

    scenario_deltas = st.session_state.get("scenario_deltas", {})
    scenario_target_df = None
    scenario_ts_df = None

    if mode == "Scenario" and any(v != 0 for v in scenario_deltas.values()):
        scenario_target_df = simulate(scenario_deltas, target_year=2030)
        scenario_ts_df = simulate_timeseries(scenario_deltas)

    # Scenario 모드일 때만 상단에 정책 상태바 + Edit 버튼 노출
    if mode == "Scenario":
        scenario_panel.render_status_bar()
        st.markdown('<hr style="margin:0.2rem 0;border-color:#eee">', unsafe_allow_html=True)

    # Historical / BAU / Scenario 모두 동일 레이아웃: [지도 | 시군구 패널]
    col_map, col_panel = st.columns([1.4, 1])

    with col_map:
        clicked_sgg = map_layer.render(
            mode=mode,
            scenario_delta_df=scenario_target_df if mode == "Scenario" else None,
            height=420,
        )
        if clicked_sgg:
            st.session_state["selected_sgg"] = clicked_sgg
        selected_sgg = st.session_state.get("selected_sgg")

    with col_panel:
        sgg_panel.render(
            sgg_code=selected_sgg,
            mode=mode,
            scenario_df=scenario_ts_df if mode == "Scenario" else None,
        )

    # Scenario 모드: 요약 카드 + SHAP + 메타가중치
    if mode == "Scenario":
        st.markdown('<hr style="margin:0.2rem 0;border-color:#eee">', unsafe_allow_html=True)
        if scenario_ts_df is not None:
            comparison_panel.render_scenario_summary(
                scenario_df=scenario_ts_df, selected_sgg=selected_sgg
            )
            comparison_panel.render_sensitivity(scenario_deltas, selected_sgg)
        col_shap, col_meta = st.columns([1.5, 1])
        with col_shap:
            comparison_panel.render_shap(selected_sgg)
        with col_meta:
            comparison_panel.render_meta_weights(selected_sgg)

    # 하단: 모델 비교 (컴팩트)
    st.markdown('<hr style="margin:0.2rem 0;border-color:#eee">', unsafe_allow_html=True)
    model_comparison_panel.render_compact()

    with st.expander("상세 모델 검증 · 한계 명시 · References"):
        model_comparison_panel.render()
        footer_limitations.render()


if __name__ == "__main__":
    main()
