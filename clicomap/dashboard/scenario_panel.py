"""
Section C — 시나리오 정책 입력 (모달 기반)

UX 흐름:
1. Scenario 모드 진입 → 상단에 상태바(현재 시나리오 + "정책 변경" 버튼)
2. 버튼 클릭 → @st.dialog 모달에서 슬라이더·프리셋 편집 (draft 상태로)
3. Save → draft를 scenario_deltas에 commit → 지도 ΔPM2.5 갱신
4. Cancel → draft 폐기, 기존 시나리오 유지
"""

import streamlit as st

from mock.beta_coefficients import (
    VARIABLE_META,
    VARIABLE_DESC,
    ACTIVITY_VARS,
    EMISSION_VARS,
    CONTROL_VARS,
    ABATEMENT_VAR,
    LEVER_VARS,
    derive_emission_deltas,
)
from scenarios.presets import PRESETS

EN_LABELS = {
    "pop_density": "Population",
    "vehicle_count": "Vehicles",
    "industrial_area": "Industry",
    "construction_area": "Construction",
    "road_area": "Roads",
    "forest_area": "Forest",
    "emission_control": "Emission control",
    "nox_emission": "NOx",
    "sox_emission": "SOx",
    "nh3_emission": "NH3",
    "voc_emission": "VOC",
    "wind_speed": "Wind speed",
    "pblh": "PBLH",
}

PRESET_EN = {
    "신도시": "New City Development",
    "산단 확장": "Industrial Zone Expansion",
    "녹지 확충": "Green Space Expansion",
    "친환경 교통": "Eco-Friendly Transit",
    "대기개선 종합": "Comprehensive Air Quality",
}

# 슬라이더 대상: 정책 레버(활동 6 + 배출관리 1) + 통제(데모). 배출 3종은 파생 표시.
_SLIDER_GROUPS = [
    (
        "Policy levers",
        LEVER_VARS,
        "Emissions (NOx/SOx/NH3) are auto-derived from these levers — see below.",
    ),
    (
        "Meteorological control",
        CONTROL_VARS,
        "For demonstration only — not policy inputs.",
    ),
]


def _ensure_initialized() -> None:
    if "scenario_deltas" not in st.session_state:
        st.session_state.scenario_deltas = {var: 0.0 for var in VARIABLE_META.keys()}


def render_status_bar() -> None:
    """Scenario 모드 상단에 상태 + 'Edit policy' 버튼."""
    _ensure_initialized()
    deltas = st.session_state.scenario_deltas
    active_preset = st.session_state.get("active_preset")
    has_active = any(v != 0 for v in deltas.values())

    col_status, col_reset, col_edit = st.columns([4, 1, 1.2])

    with col_status:
        if has_active:
            if active_preset:
                label = PRESET_EN.get(active_preset, active_preset)
                badge = (
                    '<div style="display:inline-block;padding:6px 12px;border-radius:6px;'
                    'background:#e6f3ff;border:1px solid #2c5aa0;color:#1a4080;'
                    f'font-size:13px;font-weight:600;">▶ Active scenario: {label}</div>'
                )
            else:
                n_changed = sum(1 for v in deltas.values() if v != 0)
                badge = (
                    '<div style="display:inline-block;padding:6px 12px;border-radius:6px;'
                    'background:#e6f3ff;border:1px solid #2c5aa0;color:#1a4080;'
                    f'font-size:13px;font-weight:600;">▶ Custom scenario: {n_changed} variables changed</div>'
                )
        else:
            badge = (
                '<div style="display:inline-block;padding:6px 12px;border-radius:6px;'
                'background:#f5f5f5;border:1px solid #ddd;color:#666;font-size:13px;">'
                'No scenario applied — map shows BAU forecast</div>'
            )
        st.markdown(badge, unsafe_allow_html=True)

    with col_reset:
        if has_active:
            if st.button("Reset to BAU", use_container_width=True, key="status_reset_btn"):
                st.session_state.scenario_deltas = {var: 0.0 for var in VARIABLE_META.keys()}
                st.session_state["active_preset"] = None
                st.rerun()

    with col_edit:
        if st.button("✎ Edit policy", use_container_width=True, type="primary", key="status_edit_btn"):
            _init_draft()
            _open_policy_dialog()


def _init_draft() -> None:
    """현재 scenario_deltas를 dialog용 draft 상태로 복사."""
    st.session_state["_draft_deltas"] = dict(st.session_state.scenario_deltas)
    st.session_state["_draft_active_preset"] = st.session_state.get("active_preset")
    # 이전 슬라이더 키 제거(다음 렌더에서 draft 값으로 재초기화)
    for var in VARIABLE_META.keys():
        key = f"draft_slider_{var}"
        if key in st.session_state:
            del st.session_state[key]


def _clear_draft() -> None:
    for key in list(st.session_state.keys()):
        if (
            key.startswith("draft_slider_")
            or key in ("_draft_deltas", "_draft_active_preset", "_dialog_pending_updates")
        ):
            del st.session_state[key]


def _apply_pending_to_dialog() -> None:
    """슬라이더가 렌더되기 전에 pending 값을 슬라이더 키에 주입."""
    pending = st.session_state.pop("_dialog_pending_updates", None)
    if pending:
        for var, val in pending.items():
            st.session_state[f"draft_slider_{var}"] = float(val)
            st.session_state["_draft_deltas"][var] = float(val)


@st.dialog("Edit policy scenario", width="large")
def _open_policy_dialog() -> None:
    if "_draft_deltas" not in st.session_state:
        _init_draft()

    _apply_pending_to_dialog()

    st.caption("Adjust sliders or pick a preset. Click **Save** to apply to the map.")

    _render_dialog_sliders()
    _render_derived_emissions()

    st.markdown(
        '<hr style="margin:1rem 0 0.6rem;border:none;border-top:1px solid #eee;">',
        unsafe_allow_html=True,
    )

    st.markdown("**Preset scenarios**")
    preset_cols = st.columns(len(PRESETS))
    for col, (name, preset) in zip(preset_cols, PRESETS.items()):
        active = st.session_state.get("_draft_active_preset") == name
        with col:
            if st.button(
                PRESET_EN.get(name, name),
                key=f"dialog_preset_{name}",
                use_container_width=True,
                type="primary" if active else "secondary",
            ):
                new_vals = {var: float(delta) for var, delta in preset["deltas"].items()}
                st.session_state["_dialog_pending_updates"] = new_vals
                st.session_state["_draft_active_preset"] = name
                st.rerun()

    st.markdown(
        '<hr style="margin:0.8rem 0;border:none;border-top:2px solid #ccc;">',
        unsafe_allow_html=True,
    )

    btn_reset, _spacer, btn_cancel, btn_save = st.columns([1, 2, 1, 1])
    with btn_reset:
        if st.button("Reset", use_container_width=True, key="dialog_reset_btn"):
            reset_vals = {var: 0.0 for var in VARIABLE_META.keys()}
            st.session_state["_dialog_pending_updates"] = reset_vals
            st.session_state["_draft_active_preset"] = None
            st.rerun()
    with btn_cancel:
        if st.button("Cancel", use_container_width=True, key="dialog_cancel_btn"):
            _clear_draft()
            st.rerun()
    with btn_save:
        if st.button("Save", use_container_width=True, type="primary", key="dialog_save_btn"):
            st.session_state.scenario_deltas = dict(st.session_state["_draft_deltas"])
            st.session_state["active_preset"] = st.session_state.get("_draft_active_preset")
            _clear_draft()
            st.rerun()


def _render_dialog_sliders() -> None:
    tabs = st.tabs([g[0] for g in _SLIDER_GROUPS])
    for tab, (_, var_list, note) in zip(tabs, _SLIDER_GROUPS):
        with tab:
            if note:
                st.caption(note)
            cols = st.columns(len(var_list))
            for col, var in zip(cols, var_list):
                meta = VARIABLE_META[var]
                s_min, s_max = meta["slider_range"]
                cur = st.session_state["_draft_deltas"].get(var, 0.0)
                with col:
                    val = st.slider(
                        EN_LABELS.get(var, meta["label"]),
                        min_value=float(s_min),
                        max_value=float(s_max),
                        value=float(cur),
                        step=1.0,
                        format="%+d%%",
                        key=f"draft_slider_{var}",
                        help=VARIABLE_DESC.get(
                            var, f"{meta['direction']} · {meta['source']}"
                        ),
                    )
                    st.session_state["_draft_deltas"][var] = val


def _render_derived_emissions() -> None:
    """활동·배출관리 레버에서 자동 산정된 배출 변화 — 읽기전용 (PM 직접합산 X)."""
    draft = st.session_state["_draft_deltas"]
    act = {v: draft.get(v, 0.0) for v in ACTIVITY_VARS}
    derived = derive_emission_deltas(act, abatement_pct=draft.get(ABATEMENT_VAR, 0.0))
    st.caption(
        "🔗 Derived emissions — auto-estimated from activity + emission-control levers "
        "(coupling structure from CAPSS 2023; magnitude assumed). Not separately adjustable in v2."
    )
    cols = st.columns(len(EMISSION_VARS))
    for col, e in zip(cols, EMISSION_VARS):
        col.metric(EN_LABELS.get(e, e), f"{derived[e]:+.1f}%", help=VARIABLE_DESC.get(e))
