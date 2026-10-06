"""ClicoMap — 정책 비교, 관측 자료와 시연용 예시 전망의 독립된 사용자 흐름."""

import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import streamlit as st

from clicomap.dashboard import header, theme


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
    mode = header.render(default_mode=st.session_state.get("view_mode", "Scenario"))

    if mode == "Scenario":
        from clicomap.dashboard.planning_workspace import render as render_regional_policy
        render_regional_policy()
        return

    if mode == "EmissionForecast":
        from clicomap.dashboard.emission_forecast import render as render_emission_forecast
        render_emission_forecast()
        return

    from clicomap.dashboard.data_explorer import render as render_data_explorer
    render_data_explorer(mode)


if __name__ == "__main__":
    main()
