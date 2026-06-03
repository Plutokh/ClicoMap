"""
변수 시뮬레이션 엔진

가이드 §모델링 구조의 핵심 공식:
    B(시나리오) = BAU(앙상블) + Σ(Δ변수_k × β_k_panel)
    ΔPM2.5 = B(시나리오) - BAU

⚠️ Phase 1 단계에서는 β와 BAU 모두 Mock. 실제 학습 결과 확보 시 자동 교체.
"""

import numpy as np
import pandas as pd

from mock.beta_coefficients import (
    BETA_MOCK,
    ACTIVITY_VARS,
    CONTROL_VARS,
    EMISSION_VARS,
    ABATEMENT_VAR,
    reduced_beta,
    derive_emission_deltas,
)
from utils.data_loader import load_bau_prediction, load_variable_values


def _pm_betas(coupling_scale: float = 1.0) -> dict[str, float]:
    """PM 합산용 β: 축약 활동 β + 통제 β. 배출 β는 제외(활동 β에 흡수됨)."""
    rb = reduced_beta(coupling_scale)
    return {**rb, **{c: BETA_MOCK[c] for c in CONTROL_VARS}}


def _apply_deltas(
    delta_pct: dict[str, float],
    delta_df: pd.DataFrame,
    coupling_scale: float = 1.0,
) -> pd.Series:
    """축약형 ΔPM2.5 계산.

    경로(1) 활동(축약β)+통제 직접 합산 — 배출은 여기 없음
    경로(2) 배출관리 → 배출 → PM (β_emission 경유, 배출 고유 공간분포 복원)
    두 경로의 배출 원인이 서로소라 이중계산 없음.

    coupling_scale: 결합계수 배율(민감도 분석). 경로(1)만 영향, 경로(2)는 불변.
    """
    SCALE = 10.0  # Mock scaling — Phase 2에서 실제 β로 교체 시 제거
    delta_pm25 = pd.Series(0.0, index=delta_df.index)

    # 경로(1): 활동(축약 β) + 통제
    for var, beta in _pm_betas(coupling_scale).items():
        if delta_pct.get(var, 0) == 0:
            continue
        local_factor = delta_df[var] / delta_df[var].mean()
        delta_pm25 += (delta_pct[var] / 100.0) * beta * SCALE * local_factor

    # 경로(2): 배출관리 → 전구체 직접 감축 (결합계수와 무관)
    abatement = delta_pct.get(ABATEMENT_VAR, 0.0)
    if abatement != 0:
        for e in EMISSION_VARS:
            local_factor = delta_df[e] / delta_df[e].mean()
            delta_pm25 += (abatement / 100.0) * BETA_MOCK[e] * SCALE * local_factor

    return delta_pm25


def simulate(
    delta_pct: dict[str, float],
    target_year: int = 2030,
    coupling_scale: float = 1.0,
) -> pd.DataFrame:
    """
    변수 변화량 입력 → 시군구별 시나리오 PM2.5 산출.

    Args:
        delta_pct: 변수별 % 변화량. e.g. {"pop_density": 30, "forest_area": -10, ...}
        target_year: 시뮬레이션 시점 (BAU 예측 연도)
        coupling_scale: 결합계수 배율 (민감도 분석용, 1.0=기준)

    Returns:
        DataFrame [sgg_code, sgg_name, sido, pm25_bau, pm25_scenario, delta_pm25]
    """
    # BAU 예측 가져오기 — 앱 차트와 동일한 출처를 사용해야 기준선이 일치한다.
    bau = load_bau_prediction()
    bau_target = bau[bau["year"] == target_year].copy()
    
    # 현재 변수값 — 캐시된 단일 출처. rerun마다 값이 바뀌면 지도 figure가 불안정해져
    # 지역 클릭 선택이 리셋되므로, 결정적인 load_variable_values()를 사용한다.
    var_values = load_variable_values()
    
    # 시군구별 ΔPM2.5 계산 (축약형) — 모든 변수 % 단위 가정
    delta_df = bau_target[["sgg_code"]].merge(
        var_values[["sgg_code"] + list(BETA_MOCK.keys())],
        on="sgg_code",
        how="left",
    )
    delta_pm25 = _apply_deltas(delta_pct, delta_df, coupling_scale)

    bau_target["pm25_scenario"] = bau_target["pm25_bau"] + delta_pm25.values
    bau_target["delta_pm25"] = delta_pm25.values

    bau_target.rename(columns={"pm25_bau": "pm25_bau_val"}, inplace=True)

    result = bau_target[["sgg_code", "sgg_name", "sido", "year",
                         "pm25_bau_val", "pm25_scenario", "delta_pm25",
                         "pm25_lower", "pm25_upper"]]
    # 파생 배출(표시 전용) — PM에는 더하지 않음
    result.attrs["derived_emissions"] = derive_emission_deltas(
        {v: delta_pct.get(v, 0.0) for v in ACTIVITY_VARS},
        abatement_pct=delta_pct.get(ABATEMENT_VAR, 0.0),
    )
    return result


def simulate_timeseries(delta_pct: dict[str, float]) -> pd.DataFrame:
    """
    BAU 예측 전체 기간 (2025~2030) 시나리오 시계열 생성.
    
    Returns: DataFrame [sgg_code, year, pm25_bau, pm25_scenario, delta_pm25]
    """
    bau = load_bau_prediction()

    var_values = load_variable_values()
    delta_df = bau[["sgg_code"]].merge(
        var_values[["sgg_code"] + list(BETA_MOCK.keys())],
        on="sgg_code",
        how="left",
    )
    delta_pm25 = _apply_deltas(delta_pct, delta_df)

    bau["pm25_scenario"] = bau["pm25_bau"] + delta_pm25.values
    bau["delta_pm25"] = delta_pm25.values
    bau["scenario_lower"] = bau["pm25_lower"] + delta_pm25.values
    bau["scenario_upper"] = bau["pm25_upper"] + delta_pm25.values
    
    return bau


def empty_delta() -> dict[str, float]:
    """모든 변수가 0인 default Δ dict (회귀 변수 + 배출관리 레버)."""
    return {var: 0.0 for var in list(BETA_MOCK.keys()) + [ABATEMENT_VAR]}


def simulate_sensitivity(
    delta_pct: dict[str, float],
    target_year: int = 2030,
    scales: tuple[float, ...] = (0.5, 1.0, 1.5),
    selected_sgg: str | None = None,
) -> pd.DataFrame:
    """결합계수(활동→배출 가정)를 ±배율했을 때 ΔPM2.5가 어떻게 변하는지 — 가정 민감도.

    ⚠️ 결합계수 구조는 CAPSS 실측이나 절대크기는 가정 → 결론 민감도를 정직하게 표시.
    배출관리·녹지 단독 시나리오는 결합과 무관 → 밴드 폭 0 (민감하지 않음).

    Returns: DataFrame [scale, delta_mean, delta_sgg(opt)] — scale별 전국 평균 ΔPM
    """
    rows = []
    for s in scales:
        r = simulate(delta_pct, target_year=target_year, coupling_scale=s)
        row = {"scale": s, "delta_mean": float(r["delta_pm25"].mean())}
        if selected_sgg:
            sgg = r[r["sgg_code"] == selected_sgg]
            row["delta_sgg"] = float(sgg["delta_pm25"].iloc[0]) if not sgg.empty else None
        rows.append(row)
    return pd.DataFrame(rows)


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
