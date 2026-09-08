"""
ClicoMap — 시·군·구 PM2.5 변화 시뮬레이터 v2 prototype

가이드 IA §4 와이어프레임 전체 구현:
- Section A: 헤더 (모드 토글 + 기준선)
- Section B: 메인 뷰 (좌:지도, 우:시군구 패널)
- Section C: 시나리오 입력 (프리셋 + 슬라이더)
- Section D: BAU vs 시나리오 비교 (ΔPM2.5 + SHAP + 메타가중치)
- Section E: 모델 비교 정밀 패널 [학술 기여 핵심]
- Footer: 한계 명시 + 학술 기여 + Reference

관측은 새 실측 패널을 우선 사용. BAU는 Mock이며 자동으로 실모델이 되지 않음.
Scenario는 regional_policy 경로의 가정 기반 배출·공간확산 엔진을 사용.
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
    theme,
)
from scenarios.simulate import simulate, simulate_timeseries


# ─── Streamlit 페이지 설정 ────────
st.set_page_config(
    page_title="ClicoMap — PM2.5 변화 시뮬레이터",
    page_icon="🌫️",
    layout="wide",
    initial_sidebar_state="collapsed",
)

# 전역 CSS — 레이아웃 + 라이트/다크 테마 (theme.py에서 일괄 관리)
theme.inject_css()


def main() -> None:
    # 지도 클릭 후 다음 rerun에서 대상 selectbox가 생성되기 전에 값을 반영한다.
    pending_target = st.session_state.pop("_pending_scenario_target", None)
    if pending_target:
        st.session_state["scenario_target_sgg"] = pending_target
        st.session_state["selected_sgg"] = pending_target

    # Section A — 헤더
    mode = header.render(default_mode=st.session_state.get("view_mode", "Historical"))

    if mode == "Scenario":
        from dashboard.regional_policy import render as render_regional_policy
        render_regional_policy()
        return

    scenario_target_sgg = None
    # Legacy Scenario implementation retained with existing user edits; the new
    # Scenario route returns above and never consumes these mock coefficients.
    if mode == "Scenario":
        scenario_target_sgg = scenario_panel.render_status_bar()
        if scenario_target_sgg:
            # 목록 선택도 즉시 지도·오른쪽 패널의 선택 상태로 동기화한다.
            st.session_state["selected_sgg"] = scenario_target_sgg

    scenario_deltas = st.session_state.get("scenario_deltas", {})
    scenario_target_df = None
    scenario_ts_df = None

    if (
        mode == "Scenario"
        and scenario_target_sgg
        and any(v != 0 for v in scenario_deltas.values())
    ):
        scenario_target_df = simulate(
            scenario_deltas, target_year=2030, target_sgg=scenario_target_sgg
        )
        scenario_ts_df = simulate_timeseries(
            scenario_deltas, target_sgg=scenario_target_sgg
        )

    if mode == "Scenario":
        st.markdown('<hr style="margin:0.2rem 0;border-color:#eee">', unsafe_allow_html=True)

    # Historical / BAU / Scenario 모두 동일 레이아웃: [지도 | 시군구 패널]
    col_map, col_panel = st.columns([1.4, 1])

    with col_map:
        map_layer.render(
            mode=mode,
            scenario_delta_df=scenario_target_df if mode == "Scenario" else None,
            height=420,
        )
        selected_sgg = st.session_state.get("selected_sgg")

    with col_panel:
        sgg_panel.render(
            sgg_code=selected_sgg,
            mode=mode,
            scenario_df=scenario_ts_df if mode == "Scenario" else None,
        )
        if mode == "Scenario":
            comparison_panel.render_policy_outcome(scenario_ts_df, scenario_target_sgg)

    # Scenario 모드: 요약 카드 + SHAP + 메타가중치
    if mode == "Scenario":
        st.markdown('<hr style="margin:0.2rem 0;border-color:#eee">', unsafe_allow_html=True)
        if scenario_ts_df is not None:
            comparison_panel.render_scenario_summary(
                scenario_df=scenario_ts_df,
                selected_sgg=selected_sgg,
                target_sgg=scenario_target_sgg,
            )
            comparison_panel.render_sensitivity(
                scenario_deltas,
                selected_sgg,
                target_sgg=scenario_target_sgg,
            )
            col_shap, col_meta = st.columns([1.5, 1])
            with col_shap:
                comparison_panel.render_shap(selected_sgg)
            with col_meta:
                comparison_panel.render_meta_weights(selected_sgg)

    # 방법론은 핵심 정책 흐름을 방해하지 않도록 접이식 상세 영역으로 이동.
    st.markdown('<hr style="margin:0.2rem 0;border-color:#eee">', unsafe_allow_html=True)
    with st.expander("모델 품질 · 방법론 · 한계 명시", expanded=False):
        model_comparison_panel.render()
        footer_limitations.render()


if __name__ == "__main__":
    main()
