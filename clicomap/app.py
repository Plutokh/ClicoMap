"""ClicoMap — 저감대책의 효과와 판단 근거를 비교하는 정책 검토 도구."""

import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import streamlit as st

from clicomap.dashboard import header, theme


# ─── Streamlit 페이지 설정 ────────
st.set_page_config(
    page_title="ClicoMap — 저감대책 효과·근거 비교",
    page_icon="🌫️",
    layout="wide",
    initial_sidebar_state="collapsed",
)

# 전역 CSS — 레이아웃 + 라이트/다크 테마 (theme.py에서 일괄 관리)
theme.inject_css()


def main() -> None:
    if st.session_state.get('planning_pending_import'):
        st.session_state['view_mode'] = 'Scenario'
        st.session_state['_import_workspace_open'] = True
    mode = st.session_state.get('view_mode', 'Assistant')
    if mode != 'EmissionForecast' and not (mode == 'Scenario' and st.session_state.get('_import_workspace_open')):
        mode = 'Assistant'
    st.session_state['view_mode'] = mode
    header.render(default_mode=mode, compact=True)

    if mode == "Assistant":
        from clicomap.dashboard.conversation_workspace import render as render_assistant
        render_assistant()
        return

    if mode == "Scenario":
        from clicomap.dashboard.planning_workspace import render as render_regional_policy
        render_regional_policy()
        return

    if mode == "EmissionForecast":
        from clicomap.dashboard.emission_forecast import render as render_emission_forecast
        render_emission_forecast()
        return

if __name__ == "__main__":
    main()
