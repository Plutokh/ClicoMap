"""
Section B-Left — 지도

Plotly choropleth_mapbox 사용.
- Historical 모드: 연도별 PM2.5
- BAU 모드: 미래 BAU 예측
- Scenario 모드: ΔPM2.5 (BAU 대비) - 발산형 색상

연도 슬라이더 + 색상 범례 + 시군구 클릭 이벤트.
"""

import json
from collections.abc import Mapping

import pandas as pd
import plotly.express as px
import streamlit as st

from dashboard import theme
from utils.data_loader import load_bau_prediction, load_pm25_historical, load_sgg_geojson


# 한국 지도 중심
KOREA_CENTER = {"lat": 36.3, "lon": 127.8}
KOREA_ZOOM = 5.6


@st.cache_data(ttl=24 * 3600)
def _geojson_for_plotly() -> dict:
    """Plotly choropleth용 GeoJSON dict (캐시)."""
    gdf = load_sgg_geojson()
    # Plotly는 featureidkey로 properties 접근
    return json.loads(gdf.to_json())


def _selected_sgg_from_event(event: object) -> str | None:
    """Streamlit Plotly selection event에서 가장 최근 시군구 코드를 읽는다."""
    if not isinstance(event, Mapping):
        return None

    selection = event.get("selection", {})
    if not isinstance(selection, Mapping):
        return None

    points = selection.get("points", [])
    if not isinstance(points, (list, tuple)):
        return None

    for point in reversed(points):
        if not isinstance(point, Mapping):
            continue
        location = point.get("location")
        if location:
            return str(location)

        # MapLibre 이벤트가 location을 비우는 버전에서도 custom_data로 복구한다.
        customdata = point.get("customdata")
        if isinstance(customdata, (list, tuple)) and customdata and customdata[0]:
            return str(customdata[0])
    return None


def _persist_map_selection(widget_key: str, mode: str) -> None:
    """선택 콜백에서 상세 패널·시나리오 대상지를 먼저 동기화한다."""
    selected_sgg = _selected_sgg_from_event(st.session_state.get(widget_key))
    if not selected_sgg:
        return

    st.session_state["selected_sgg"] = selected_sgg
    if mode == "Scenario":
        # 콜백은 다음 script run 전에 실행되므로 selectbox 키를 안전하게 갱신할 수 있다.
        st.session_state["scenario_target_sgg"] = selected_sgg

    # Plotly selection state를 새 위젯으로 교체한다. 같은 key에 누적된 선택값 때문에
    # 두 번째 지역 클릭이 무시되는 문제를 방지한다.
    st.session_state["_map_selection_version"] = (
        int(st.session_state.get("_map_selection_version", 0)) + 1
    )


def render(mode: str, scenario_delta_df: pd.DataFrame | None = None, height: int = 420) -> None:
    """
    지도 렌더링.
    
    Args:
        mode: "Historical" | "BAU" | "Scenario"
        scenario_delta_df: Scenario 모드에서 사용. [sgg_code, delta_pm25]
    
    지도 선택은 Plotly 콜백에서 session_state로 즉시 저장한다.
    """
    geojson = _geojson_for_plotly()

    # 모드별 데이터·색상 설정
    if mode == "Historical":
        df = load_pm25_historical()
        years = sorted(df["year"].unique())
        # 슬라이더
        selected_year = st.slider(
            "관측 연도",
            min_value=int(min(years)),
            max_value=int(max(years)),
            value=int(max(years)),
            step=1,
            key="historical_year",
        )
        plot_df = df[df["year"] == selected_year].copy()
        value_col = "pm25"
        color_scale = "YlOrRd"
        range_color = (5, 40)
        title_suffix = f"관측 {selected_year}"
        
    elif mode == "BAU":
        df = load_bau_prediction()
        years = sorted(df["year"].unique())
        selected_year = st.slider(
            "전망 연도",
            min_value=int(min(years)),
            max_value=int(max(years)),
            value=int(max(years)),
            step=1,
            key="bau_year",
        )
        plot_df = df[df["year"] == selected_year].copy()
        plot_df.rename(columns={"pm25_bau": "pm25"}, inplace=True)
        value_col = "pm25"
        color_scale = "YlOrRd"
        range_color = (5, 40)
        title_suffix = f"기준 전망 {selected_year}"
        
    else:  # Scenario
        if scenario_delta_df is None or scenario_delta_df.empty:
            # 슬라이더 조절 전: BAU 예측 지도를 기본으로 표시
            df = load_bau_prediction()
            target_year = df["year"].max()
            plot_df = df[df["year"] == target_year].copy()
            plot_df.rename(columns={"pm25_bau": "pm25"}, inplace=True)
            value_col = "pm25"
            color_scale = "YlOrRd"
            range_color = (5, 40)
            title_suffix = f"기준 전망 {target_year} · 정책을 만들면 ΔPM2.5로 전환"
        else:
            plot_df = scenario_delta_df.copy()
            value_col = "delta_pm25"
            color_scale = "RdBu_r"  # 음수=파랑(개선), 양수=빨강(악화)
            # 발산 스케일 자동 대칭화 — 로버스트 분위수(97%) 사용.
            # 실측 활동분포가 편중되어 일부 공업 시군구 ΔPM이 극단적으로 크므로,
            # raw max를 쓰면 이상치가 전체 색을 지배(나머지 백색화). 분위수로 클램프.
            abs_max = plot_df[value_col].abs().quantile(0.97)
            if not abs_max or abs_max <= 0:
                abs_max = max(abs(plot_df[value_col].min()), abs(plot_df[value_col].max()), 1.0)
            range_color = (-abs_max, abs_max)
            title_suffix = "정책 시나리오 ΔPM2.5"

    # ─── Plotly 지도 ────────
    # Plotly 6+ choropleth_map (MapLibre 기반, mapbox 토큰 불필요)
    p = theme.palette()
    fig = px.choropleth_map(
        plot_df,
        geojson=geojson,
        locations="sgg_code",
        featureidkey="properties.sgg_code",
        color=value_col,
        color_continuous_scale=color_scale,
        range_color=range_color,
        map_style=p["map_style"],  # 라이트=voyager / 다크=darkmatter
        center=KOREA_CENTER,
        zoom=KOREA_ZOOM,
        opacity=0.85,
        hover_name="sgg_name",
        custom_data=["sgg_code"],
        hover_data={
            "sgg_code": False,
            value_col: ":.2f",
        },
        labels={value_col: "μg/m³"},
    )

    fig.update_layout(
        margin={"r": 0, "t": 0, "l": 0, "b": 0},
        height=height,
        coloraxis_colorbar=dict(
            title=dict(text="μg/m³", font=dict(size=11, color=p["text"])),
            thickness=12,
            len=0.6,
            x=0.02,
            y=0.5,
            tickfont=dict(size=10, color=p["text"]),
        ),
        paper_bgcolor="rgba(0,0,0,0)",
        # 클릭이 selection 이벤트로 등록되도록 강제
        clickmode="event+select",
    )

    # ─── 출력 + 클릭 캡처 ────────
    # 선택 후 새 key를 사용해 Plotly가 이전 선택을 누적하지 않게 한다. 그렇지 않으면
    # 첫 클릭 뒤 두 번째 시군구 클릭이 selection event를 보내지 않는 경우가 있다.
    selection_version = int(st.session_state.get("_map_selection_version", 0))
    map_widget_key = f"main_map_{selection_version}"
    st.plotly_chart(
        fig,
        width="stretch",
        on_select=lambda: _persist_map_selection(map_widget_key, mode),
        selection_mode=("points",),
        key=map_widget_key,
    )

    # ─── 선택 지역 텍스트 표시 ────────
    current_sel = st.session_state.get("selected_sgg")
    sel_label = None
    if current_sel is not None:
        row = plot_df[plot_df["sgg_code"] == current_sel]
        if not row.empty:
            sel_label = str(row["sgg_name"].iloc[0])
            if "sido" in row.columns:
                sido = str(row["sido"].iloc[0])
                if not sel_label.startswith(sido):
                    sel_label = f"{sido} {sel_label}"

    if sel_label:
        st.markdown(
            f"<div style='font-size:12px;color:{p['text']};'>📍 선택한 지역: "
            f"<b>{sel_label}</b></div>",
            unsafe_allow_html=True,
        )
        st.caption(f"{title_suffix} · 250개 시군구 · 다른 지역을 클릭해 변경")
    else:
        st.caption(f"{title_suffix} · 250개 시군구 · 지도를 클릭해 지역을 선택하세요")
