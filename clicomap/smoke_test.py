"""
Streamlit context 없이 컴포넌트의 데이터 의존 로직을 검증하는 smoke test.

각 모듈에서 데이터 로딩 + 그래프 객체 생성까지 시도하여
런타임 에러를 사전에 잡는다.
"""

import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import traceback

# Windows 콘솔(cp949)에서도 ✓·한글 출력이 깨지지 않도록 UTF-8로 강제
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")


def test_data_layer():
    """데이터 로딩 모듈 검증."""
    print("[1] Data layer...")
    from clicomap.mock.variable_values import (
        generate_pm25_historical,
        generate_bau_prediction,
        generate_variable_values,
    )
    from clicomap.mock.model_outputs import (
        generate_shap_values,
        generate_meta_weights,
        generate_model_metrics,
        get_validation_results,
        get_vif_results,
    )
    
    hist = generate_pm25_historical()
    assert len(hist) == 250 * 10, f"hist size: {len(hist)}"
    
    bau = generate_bau_prediction()
    assert len(bau) == 250 * 6, f"bau size: {len(bau)}"
    
    var = generate_variable_values()
    assert len(var) == 250
    
    shap = generate_shap_values()
    assert len(shap) == 250 * 12
    
    meta = generate_meta_weights()
    assert len(meta) == 250
    
    metrics = generate_model_metrics()
    assert len(metrics) == 5
    
    val = get_validation_results()
    assert all(k in val for k in ["hypothesis_1", "hypothesis_2", "hypothesis_3"])
    
    vif = get_vif_results()
    assert len(vif) == 12
    
    print("  ✓ All data loads correctly")


def test_simulation():
    """시뮬레이션 엔진 검증."""
    print("[2] Simulation engine...")
    from clicomap.scenarios.presets import PRESETS
    from clicomap.scenarios.simulate import simulate, simulate_timeseries
    
    for name in PRESETS:
        delta = PRESETS[name]["deltas"]
        target = simulate(delta, target_year=2030)
        assert len(target) == 250
        assert "delta_pm25" in target.columns
        
        ts = simulate_timeseries(delta)
        assert len(ts) == 250 * 6
        assert "pm25_scenario" in ts.columns

    # 대상 시군구 정책은 직접효과와 거리 기반 주변 파급효과로 분리되어야 한다.
    sample_delta = PRESETS["친환경 교통"]["deltas"]
    target_sgg = str(target.iloc[0]["sgg_code"])
    targeted = simulate(sample_delta, target_year=2030, target_sgg=target_sgg)
    assert targeted.loc[targeted["sgg_code"] == target_sgg, "impact_scope"].iloc[0] == "direct"
    assert "spillover" in set(targeted["impact_scope"])

    targeted_ts = simulate_timeseries(sample_delta, target_sgg=target_sgg)
    assert set(targeted_ts["impact_scope"]) >= {"direct", "spillover"}
    
    print(f"  ✓ All {len(PRESETS)} presets + targeted spillover work")


def test_geojson():
    """GeoJSON 로딩 + 매칭 검증."""
    print("[3] GeoJSON match...")
    import geopandas as gpd
    from clicomap.mock.sgg_list import get_sgg_df
    
    gdf = gpd.read_file(Path(__file__).parent / "data/static/sgg.geojson")
    mock_df = get_sgg_df()
    
    geo_set = set(gdf["sgg_code"])
    mock_set = set(mock_df["sgg_code"])
    
    common = geo_set & mock_set
    assert len(common) == 250, f"common: {len(common)}, geo: {len(geo_set)}, mock: {len(mock_set)}"
    
    print(f"  ✓ All 250 sgg codes match between GeoJSON and Mock")


def test_map_selection_event():
    """Plotly 지도 클릭 이벤트에서 시군구 코드 추출 검증."""
    print("[4] Map selection event...")
    from clicomap.dashboard.map_layer import _selected_sgg_from_event

    assert _selected_sgg_from_event(
        {"selection": {"points": [{"location": "43750"}]}}
    ) == "43750"
    # 일부 MapLibre 이벤트는 location 대신 customdata만 전달한다.
    assert _selected_sgg_from_event(
        {"selection": {"points": [{"customdata": ["47130"]}]}}
    ) == "47130"
    assert _selected_sgg_from_event({"selection": {"points": []}}) is None
    print("  ✓ Location and custom-data map selections resolve")


def test_plotly_figures():
    """Plotly 차트 객체 생성 검증 (st.plotly_chart는 호출 안 함)."""
    print("[5] Plotly figure generation...")
    
    import json
    import plotly.express as px
    import plotly.graph_objects as go
    
    from clicomap.mock.variable_values import generate_pm25_historical
    
    hist = generate_pm25_historical()
    plot_df = hist[hist["year"] == 2024]
    
    with open(Path(__file__).parent / "data/static/sgg.geojson", encoding="utf-8") as f:
        geojson = json.load(f)
    
    fig = px.choropleth_map(
        plot_df,
        geojson=geojson,
        locations="sgg_code",
        featureidkey="properties.sgg_code",
        color="pm25",
        color_continuous_scale="YlOrRd",
        map_style="white-bg",
        center={"lat": 36.3, "lon": 127.8},
        zoom=5.6,
        opacity=0.85,
    )
    
    # 그래프가 만들어지면 to_json까지 통과해야 렌더링 가능
    json_str = fig.to_json()
    assert len(json_str) > 0
    
    print(f"  ✓ Choropleth map figure builds ({len(json_str):,} bytes)")


def test_threshold_yaml():
    """thresholds.yaml 파싱."""
    print("[6] Config YAML...")
    import yaml
    from pathlib import Path
    
    with open(Path(__file__).parent / "config" / "thresholds.yaml", encoding="utf-8") as f:
        cfg = yaml.safe_load(f)
    
    assert cfg["pm25_thresholds"]["who_annual"] == 5.0
    assert cfg["pm25_thresholds"]["korea_annual"] == 15.0
    print("  ✓ Config parses")


if __name__ == "__main__":
    try:
        test_data_layer()
        test_simulation()
        test_geojson()
        test_map_selection_event()
        test_plotly_figures()
        test_threshold_yaml()
        print("\n✅ All smoke tests passed!")
    except Exception:
        traceback.print_exc()
        sys.exit(1)
