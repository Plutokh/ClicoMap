"""
변수 시뮬레이션 엔진

가이드 §모델링 구조의 핵심 공식:
    B(시나리오) = BAU(앙상블) + Σ(Δ변수_k × β_k_panel)
    ΔPM2.5 = B(시나리오) - BAU

⚠️ Phase 1 단계에서는 β와 BAU 모두 Mock. 실제 학습 결과 확보 시 자동 교체.
"""

import numpy as np
import pandas as pd

from mock.beta_coefficients import BETA_MOCK
from mock.variable_values import generate_bau_prediction, generate_variable_values


def simulate(
    delta_pct: dict[str, float],
    target_year: int = 2030,
) -> pd.DataFrame:
    """
    변수 변화량 입력 → 시군구별 시나리오 PM2.5 산출.
    
    Args:
        delta_pct: 변수별 % 변화량. e.g. {"pop_density": 30, "forest_area": -10, ...}
        target_year: 시뮬레이션 시점 (BAU 예측 연도)
    
    Returns:
        DataFrame [sgg_code, sgg_name, sido, pm25_bau, pm25_scenario, delta_pm25]
    """
    # BAU 예측 가져오기
    bau = generate_bau_prediction()
    bau_target = bau[bau["year"] == target_year].copy()
    
    # 현재 변수값
    var_values = generate_variable_values()
    
    # 시군구별 ΔPM2.5 계산
    # 모든 변수가 % 단위로 들어온다고 가정
    SCALE = 10.0  # Mock scaling — Phase 2에서 실제 β로 교체 시 제거
    delta_df = bau_target[["sgg_code"]].merge(
        var_values[["sgg_code"] + list(BETA_MOCK.keys())],
        on="sgg_code",
        how="left",
    )
    delta_pm25 = pd.Series(0.0, index=delta_df.index)
    for var, beta in BETA_MOCK.items():
        if delta_pct.get(var, 0) == 0:
            continue
        local_factor = delta_df[var] / delta_df[var].mean()
        delta_pm25 += (delta_pct[var] / 100.0) * beta * SCALE * local_factor
    
    bau_target["pm25_scenario"] = bau_target["pm25_bau"] + delta_pm25.values
    bau_target["delta_pm25"] = delta_pm25.values
    
    bau_target.rename(columns={"pm25_bau": "pm25_bau_val"}, inplace=True)
    
    return bau_target[["sgg_code", "sgg_name", "sido", "year",
                       "pm25_bau_val", "pm25_scenario", "delta_pm25",
                       "pm25_lower", "pm25_upper"]]


def simulate_timeseries(delta_pct: dict[str, float]) -> pd.DataFrame:
    """
    BAU 예측 전체 기간 (2025~2030) 시나리오 시계열 생성.
    
    Returns: DataFrame [sgg_code, year, pm25_bau, pm25_scenario, delta_pm25]
    """
    bau = generate_bau_prediction()
    
    var_values = generate_variable_values()
    delta_df = bau[["sgg_code"]].merge(
        var_values[["sgg_code"] + list(BETA_MOCK.keys())],
        on="sgg_code",
        how="left",
    )
    SCALE = 10.0
    delta_pm25 = pd.Series(0.0, index=delta_df.index)
    for var, beta in BETA_MOCK.items():
        if delta_pct.get(var, 0) == 0:
            continue
        local_factor = delta_df[var] / delta_df[var].mean()
        delta_pm25 += (delta_pct[var] / 100.0) * beta * SCALE * local_factor
    
    bau["pm25_scenario"] = bau["pm25_bau"] + delta_pm25.values
    bau["delta_pm25"] = delta_pm25.values
    bau["scenario_lower"] = bau["pm25_lower"] + delta_pm25.values
    bau["scenario_upper"] = bau["pm25_upper"] + delta_pm25.values
    
    return bau


def empty_delta() -> dict[str, float]:
    """모든 변수가 0인 default Δ dict."""
    return {var: 0.0 for var in BETA_MOCK.keys()}


if __name__ == "__main__":
    # 신도시 시나리오 테스트
    from scenarios.presets import get_preset
    
    delta = get_preset("신도시")
    print("=== 신도시 시나리오 입력 ===")
    print({k: v for k, v in delta.items() if v != 0})
    
    result = simulate(delta, target_year=2030)
    print("\n=== 2030 시군구별 결과 (샘플) ===")
    print(result.head(10))
    print(f"\nΔPM2.5: {result['delta_pm25'].iloc[0]:.3f} μg/m³")
    
    print("\n=== 녹지 확충 시나리오 ===")
    delta_green = get_preset("녹지 확충")
    result_green = simulate(delta_green, target_year=2030)
    print(f"ΔPM2.5: {result_green['delta_pm25'].iloc[0]:.3f} μg/m³")
    
    print("\n=== 대기개선 종합 시나리오 ===")
    delta_air = get_preset("대기개선 종합")
    result_air = simulate(delta_air, target_year=2030)
    print(f"ΔPM2.5: {result_air['delta_pm25'].iloc[0]:.3f} μg/m³")
