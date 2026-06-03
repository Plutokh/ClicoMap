"""
Section B-Left — 지도

Plotly choropleth_mapbox 사용.
- Historical 모드: 연도별 PM2.5
- BAU 모드: 미래 BAU 예측
- Scenario 모드: ΔPM2.5 (BAU 대비) - 발산형 색상

연도 슬라이더 + 색상 범례 + 시군구 클릭 이벤트.
"""

import json

import pandas as pd
import plotly.express as px
import streamlit as st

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


def render(mode: str, scenario_delta_df: pd.DataFrame | None = None, height: int = 420) -> str | None:
    """
    지도 렌더링.
    
    Args:
        mode: "Historical" | "BAU" | "Scenario"
        scenario_delta_df: Scenario 모드에서 사용. [sgg_code, delta_pm25]
    
    Returns:
        선택된 시군구 코드 (없으면 None)
    """
    geojson = _geojson_for_plotly()
    
    # 모드별 데이터·색상 설정
    if mode == "Historical":
        df = load_pm25_historical()
        years = sorted(df["year"].unique())
        # 슬라이더
        selected_year = st.slider(
            "Year",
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
        title_suffix = f"Historical {selected_year}"
        
    elif mode == "BAU":
        df = load_bau_prediction()
        years = sorted(df["year"].unique())
        selected_year = st.slider(
            "Forecast year",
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
        title_suffix = f"BAU forecast {selected_year}"
        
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
            title_suffix = f"BAU {target_year} 기준 · 아래 슬라이더 조절 시 ΔPM2.5로 전환"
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
            title_suffix = "Scenario ΔPM2.5"
    
    # ─── Plotly 지도 ────────
    # Plotly 6+ choropleth_map (MapLibre 기반, mapbox 토큰 불필요)
    fig = px.choropleth_map(
        plot_df,
        geojson=geojson,
        locations="sgg_code",
        featureidkey="properties.sgg_code",
        color=value_col,
        color_continuous_scale=color_scale,
        range_color=range_color,
        map_style="carto-voyager",
        center=KOREA_CENTER,
        zoom=KOREA_ZOOM,
        opacity=0.85,
        hover_name="sgg_name",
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
            title=dict(text="μg/m³", font=dict(size=11)),
            thickness=12,
            len=0.6,
            x=0.02,
            y=0.5,
            tickfont=dict(size=10),
        ),
        paper_bgcolor="white",
        # 클릭이 selection 이벤트로 등록되도록 강제
        clickmode="event+select",
    )

    # ─── 출력 + 클릭 캡처 ────────
    # key를 고정(모드 무관)해서 모드 전환 시 선택 상태가 초기화되지 않도록 함
    selected_points = st.plotly_chart(
        fig,
        width="stretch",
        on_select="rerun",
        selection_mode="points",
        key="main_map",
    )

    # 클릭된 시군구 코드 반환
    # Plotly는 선택 상태를 누적해서 들고 있기 때문에, "마지막에 본 선택 set"과
    # 비교해서 새로 추가된 지역만 새 클릭으로 간주한다. 이걸 안 하면 re-render마다
    # 누적된 옛 점이 다시 "현재 선택"으로 반환돼 지역 전환이 안 되는 버그가 생긴다.
    selected_sgg = None
    if selected_points and selected_points.get("selection"):
        points = selected_points["selection"].get("points", [])
        current_locs = tuple(p.get("location") for p in points if p.get("location"))
        last_locs = st.session_state.get("_map_last_locs", ())

        if current_locs != last_locs:
            new_set = set(current_locs) - set(last_locs)
            if new_set:
                # 가장 최근에 추가된 지역(점 리스트 끝에서부터 탐색)
                for loc in reversed(current_locs):
                    if loc in new_set:
                        selected_sgg = loc
                        break
            st.session_state["_map_last_locs"] = current_locs

    st.caption(f"{title_suffix} · 250 counties · click to select")

    return selected_sgg
