"""
Section C — 시나리오 정책 입력 (모달 기반)

UX 흐름:
1. Scenario 모드 진입 → 상단에 상태바(현재 시나리오 + "정책 변경" 버튼)
2. 버튼 클릭 → @st.dialog 모달에서 슬라이더·프리셋 편집 (draft 상태로)
3. Save → draft를 scenario_deltas에 commit → 지도 ΔPM2.5 갱신
4. Cancel → draft 폐기, 기존 시나리오 유지
"""

import streamlit as st

from dashboard import theme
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
from utils.data_loader import load_pm25_historical

POLICY_LABELS = {
    "pop_density": "인구·생활 활동 (개발 가정)",
    "vehicle_count": "친환경 교통 전환",
    "industrial_area": "산업 활동·면적",
    "construction_area": "건설 활동 (개발 가정)",
    "road_area": "도로·재비산 (개발 가정)",
    "forest_area": "도시숲·녹지 확충",
    "emission_control": "배출 저감 강도",
    "nox_emission": "NOx",
    "sox_emission": "SOx",
    "nh3_emission": "NH3",
    "voc_emission": "VOC",
    "wind_speed": "Wind speed",
    "pblh": "PBLH",
}

# 슬라이더 대상: 정책·지역 변화 6개 + 배출관리 1개. 배출 4종은 파생 표시.
_SLIDER_GROUPS = [
    (
        "정책·지역 변화",
        LEVER_VARS,
        "교통·산업·녹지·배출저감은 정책 레버입니다. 인구·건설·도로는 개발 가정으로만 사용합니다.",
    ),
    (
        "기상 가정 (고급)",
        CONTROL_VARS,
        "정책으로 바꿀 수 없는 기상 통제값입니다. 시연·민감도 확인용으로만 사용하세요.",
    ),
]


def _ensure_initialized() -> None:
    if "scenario_deltas" not in st.session_state:
        st.session_state.scenario_deltas = {var: 0.0 for var in VARIABLE_META.keys()}


def _target_options() -> dict[str, str]:
    """대상 시군구 선택 UI에 쓸 코드 → 표시명 매핑."""
    hist = load_pm25_historical()
    latest = hist[hist["year"] == hist["year"].max()]
    latest = latest.drop_duplicates("sgg_code").sort_values(["sido", "sgg_name"])
    return {
        str(row.sgg_code): (
            str(row.sgg_name)
            if str(row.sgg_name).startswith(str(row.sido))
            else f"{row.sido} {row.sgg_name}"
        )
        for row in latest.itertuples()
    }


def target_label(sgg_code: str | None) -> str:
    """시군구 코드를 사람이 읽는 대상 지역명으로 변환."""
    if not sgg_code:
        return "대상 지역 미선택"
    return _target_options().get(str(sgg_code), str(sgg_code))


def render_status_bar() -> str | None:
    """Scenario 모드 상단에 대상 지역 선택·상태·정책 편집을 렌더링한다."""
    _ensure_initialized()
    targets = _target_options()
    if "scenario_target_sgg" not in st.session_state:
        st.session_state["scenario_target_sgg"] = None

    p = theme.palette()
    col_status, col_target, col_reset, col_edit = st.columns([2.8, 2.3, 0.9, 1.25])
    with col_target:
        target_sgg = st.selectbox(
            "1. 정책 대상 시군구",
            options=[None, *targets.keys()],
            format_func=lambda code: "지도에서 선택하거나 검색" if code is None else targets[code],
            key="scenario_target_sgg",
            placeholder="지역을 검색하거나 목록에서 선택",
        )

    deltas = st.session_state.scenario_deltas
    active_preset = st.session_state.get("active_preset")
    has_active = any(v != 0 for v in deltas.values())

    with col_status:
        on_style = (
            f'background:{p["badge_bg"]};border:1px solid {p["badge_border"]};'
            f'color:{p["badge_text"]};'
        )
        if not target_sgg:
            badge = (
                '<div style="display:inline-block;padding:6px 12px;border-radius:6px;'
                f'background:{p["badge_off_bg"]};border:1px solid {p["badge_off_border"]};'
                f'color:{p["badge_off_text"]};font-size:13px;">'
                '① 지도 또는 목록에서 정책 대상 지역을 선택하세요</div>'
            )
        elif has_active:
            if active_preset:
                badge = (
                    '<div style="display:inline-block;padding:6px 12px;border-radius:6px;'
                    f'{on_style}'
                    f'font-size:13px;font-weight:600;">③ 적용 중: {active_preset} · {target_label(target_sgg)}</div>'
                )
            else:
                n_changed = sum(1 for v in deltas.values() if v != 0)
                badge = (
                    '<div style="display:inline-block;padding:6px 12px;border-radius:6px;'
                    f'{on_style}'
                    f'font-size:13px;font-weight:600;">③ 맞춤 정책 적용 · {n_changed}개 항목 · {target_label(target_sgg)}</div>'
                )
        else:
            badge = (
                '<div style="display:inline-block;padding:6px 12px;border-radius:6px;'
                f'background:{p["badge_off_bg"]};border:1px solid {p["badge_off_border"]};'
                f'color:{p["badge_off_text"]};font-size:13px;">'
                '② 대상 지역을 고른 뒤 정책 만들기를 시작하세요</div>'
            )
        st.markdown(badge, unsafe_allow_html=True)

    with col_reset:
        if has_active:
            if st.button("기준 전망으로 초기화", use_container_width=True, key="status_reset_btn"):
                st.session_state.scenario_deltas = {var: 0.0 for var in VARIABLE_META.keys()}
                st.session_state["active_preset"] = None
                st.rerun()

    with col_edit:
        if st.button(
            "② 정책 만들기",
            use_container_width=True,
            type="primary",
            key="status_edit_btn",
            disabled=not target_sgg,
        ):
            _init_draft()
            _open_policy_dialog()

    return target_sgg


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


@st.dialog("정책 시나리오 설계", width="large")
def _open_policy_dialog() -> None:
    if "_draft_deltas" not in st.session_state:
        _init_draft()

    _apply_pending_to_dialog()
    p = theme.palette()

    target = target_label(st.session_state.get("scenario_target_sgg"))
    st.caption(
        f"대상 지역: **{target}** · 프리셋을 고르거나 값을 조절한 뒤 **저장**하면 "
        "대상지 직접효과와 주변 파급효과가 지도에 표시됩니다."
    )

    _render_dialog_sliders()
    _render_derived_emissions()

    st.markdown(
        f'<hr style="margin:1rem 0 0.6rem;border:none;border-top:1px solid {p["border_soft"]};">',
        unsafe_allow_html=True,
    )

    st.markdown("**빠른 정책 프리셋**")
    preset_cols = st.columns(len(PRESETS))
    for col, (name, preset) in zip(preset_cols, PRESETS.items()):
        active = st.session_state.get("_draft_active_preset") == name
        with col:
            if st.button(
                name,
                key=f"dialog_preset_{name}",
                use_container_width=True,
                type="primary" if active else "secondary",
                help=preset["description"],
            ):
                # 프리셋 전환 시 이전 프리셋의 값이 남지 않도록 전체 값을 초기화한다.
                new_vals = {var: 0.0 for var in VARIABLE_META}
                new_vals.update({var: float(delta) for var, delta in preset["deltas"].items()})
                st.session_state["_dialog_pending_updates"] = new_vals
                st.session_state["_draft_active_preset"] = name
                # st.dialog은 위젯 상호작용 시 dialog fragment만 자동 rerun한다.
                # 여기서 전체 st.rerun()을 호출하면 모달이 닫혀 프리셋을 저장할 수 없었다.
                st.rerun(scope="fragment")

    st.markdown(
        f'<hr style="margin:0.8rem 0;border:none;border-top:2px solid {p["border"]};">',
        unsafe_allow_html=True,
    )

    btn_reset, _spacer, btn_cancel, btn_save = st.columns([1, 2, 1, 1])
    with btn_reset:
        if st.button("초기화", use_container_width=True, key="dialog_reset_btn"):
            reset_vals = {var: 0.0 for var in VARIABLE_META.keys()}
            st.session_state["_dialog_pending_updates"] = reset_vals
            st.session_state["_draft_active_preset"] = None
            # 프리셋과 같은 이유로 dialog fragment의 자동 rerun을 사용한다.
            st.rerun(scope="fragment")
    with btn_cancel:
        if st.button("취소", use_container_width=True, key="dialog_cancel_btn"):
            _clear_draft()
            st.rerun()
    with btn_save:
        if st.button("저장", use_container_width=True, type="primary", key="dialog_save_btn"):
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
            # 7개 레버를 한 줄에 나열하지 않아 노트북 폭에서도 레이블·범위를 읽을 수 있게 한다.
            cols = st.columns(min(3, len(var_list)))
            for i, var in enumerate(var_list):
                meta = VARIABLE_META[var]
                s_min, s_max = meta["slider_range"]
                cur = st.session_state["_draft_deltas"].get(var, 0.0)
                with cols[i % len(cols)]:
                    val = st.slider(
                        POLICY_LABELS.get(var, meta["label"]),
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
        col.metric(POLICY_LABELS.get(e, e), f"{derived[e]:+.1f}%", help=VARIABLE_DESC.get(e))
