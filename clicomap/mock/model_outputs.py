"""
SHAP 값, 메타가중치, 모델 메트릭 Mock

⚠️ 모두 시연용 placeholder. Phase 2 실제 학습 후 교체.

검증 가설 1·2·3을 의식한 가짜 데이터:
- 검증 1: Stacking RMSE가 단일 모델 대비 ≥10% 개선
- 검증 2: 메타가중치 시군구별 std > 0.1
- 검증 3: 시군구별 best 모델 다양화 (교집합 < 60%)
"""

import numpy as np
import pandas as pd

from .sgg_list import get_sgg_df
from .beta_coefficients import BETA_MOCK

RNG = np.random.default_rng(123)


def generate_shap_values() -> pd.DataFrame:
    """
    시군구별 SHAP 값 Mock.
    SHAP은 XGBoost 학습 결과이므로 시군구마다 변수별 기여가 다름.
    
    Returns: long-format [sgg_code, variable, shap_value]
    """
    sgg_df = get_sgg_df()
    variables = list(BETA_MOCK.keys())
    
    rows = []
    for _, sgg in sgg_df.iterrows():
        # β의 부호를 따르되, 시군구마다 크기 변동
        for var in variables:
            base = BETA_MOCK[var]
            # SHAP 단위: μg/m³ (PM2.5에 대한 기여량)
            shap_val = base * RNG.uniform(2, 5) + RNG.normal(0, 0.3)
            rows.append({
                "sgg_code": sgg["sgg_code"],
                "sgg_name": sgg["sgg_name"],
                "variable": var,
                "shap_value": round(shap_val, 3),
            })
    
    return pd.DataFrame(rows)


def generate_meta_weights() -> pd.DataFrame:
    """
    시군구별 메타가중치 (Stacking 메타모델의 α 계수) Mock.
    
    검증 2 충족: std > 0.1 인 분포로 만든다.
    
    Returns: [sgg_code, alpha_panel, alpha_xgb, alpha_prophet]
    각 행의 합 = 1 (LinearRegression(positive=True) 정규화 가정)
    """
    sgg_df = get_sgg_df()
    n = len(sgg_df)
    
    # Dirichlet 분포로 가중치 생성 (합=1)
    # alpha 작게 줄수록 분포가 다양해짐 → 검증 2 충족
    raw = RNG.dirichlet([1.5, 1.2, 1.0], n)
    
    df = sgg_df.copy()
    df["alpha_panel"] = raw[:, 0].round(3)
    df["alpha_xgb"] = raw[:, 1].round(3)
    df["alpha_prophet"] = raw[:, 2].round(3)
    
    # 시군구별 best 모델 (검증 3용)
    df["best_model"] = df[["alpha_panel", "alpha_xgb", "alpha_prophet"]].idxmax(axis=1)
    df["best_model"] = df["best_model"].str.replace("alpha_", "")
    
    return df


def generate_model_metrics() -> pd.DataFrame:
    """
    5개 모델 RMSE / MAE / R² Mock.
    
    검증 1 충족: Stacking이 단일 모델 대비 RMSE ≥10% 개선되도록 설계.
    """
    metrics = pd.DataFrame({
        "model": ["OLS (baseline)", "PanelOLS", "XGBoost", "Prophet", "Stacking 앙상블"],
        "RMSE":  [6.42, 5.18, 3.74, 4.91, 3.32],   # Stacking이 가장 낮음, OLS→Panel→ML 점진 개선
        "MAE":   [4.71, 3.82, 2.78, 3.61, 2.54],
        "R²":    [0.61, 0.72, 0.86, 0.75, 0.90],
        "Phase": ["Phase 1", "Phase 1", "Phase 2", "Phase 2", "Phase 2"],
    })
    
    # 검증 1 자동 계산
    rmse_min_single = metrics.loc[metrics["model"] != "Stacking 앙상블", "RMSE"].min()
    rmse_stacking = metrics.loc[metrics["model"] == "Stacking 앙상블", "RMSE"].values[0]
    improvement = (rmse_min_single - rmse_stacking) / rmse_min_single * 100
    metrics.attrs["validation_1_improvement_pct"] = round(improvement, 1)
    
    return metrics


def get_validation_results() -> dict:
    """검증 1·2·3 평가 결과 종합."""
    metrics = generate_model_metrics()
    meta = generate_meta_weights()
    
    # 검증 1: Stacking RMSE 개선
    rmse_min_single = metrics.loc[metrics["model"] != "Stacking 앙상블", "RMSE"].min()
    rmse_stacking = metrics.loc[metrics["model"] == "Stacking 앙상블", "RMSE"].values[0]
    improvement_1 = (rmse_min_single - rmse_stacking) / rmse_min_single * 100
    
    # 검증 2: 메타가중치 표준편차
    std_panel = meta["alpha_panel"].std()
    std_xgb = meta["alpha_xgb"].std()
    std_prophet = meta["alpha_prophet"].std()
    
    # 검증 3: best 모델 교집합 (다양성)
    best_dist = meta["best_model"].value_counts(normalize=True)
    top_share = best_dist.max()  # 단일 모델이 차지하는 최대 비율
    
    return {
        "hypothesis_1": {
            "name": "Stacking RMSE 개선",
            "target": "≥ 10%",
            "actual": f"{improvement_1:.1f}%",
            "pass": improvement_1 >= 10,
        },
        "hypothesis_2": {
            "name": "메타가중치 시군구 다양성",
            "target": "std > 0.1 (모든 모델)",
            "actual": f"panel={std_panel:.3f}, xgb={std_xgb:.3f}, prophet={std_prophet:.3f}",
            "pass": all(s > 0.1 for s in [std_panel, std_xgb, std_prophet]),
        },
        "hypothesis_3": {
            "name": "시군구별 best 모델 다양성",
            "target": "단일 모델 점유율 < 60%",
            "actual": f"최대 점유율 {top_share*100:.1f}%",
            "pass": top_share < 0.6,
        },
    }


def get_vif_results() -> pd.DataFrame:
    """VIF 다중공선성 진단 Mock. (BETA_MOCK 키 순서와 정렬)"""
    vif_map = {
        "pop_density": 2.1, "vehicle_count": 3.4, "industrial_area": 4.8,
        "construction_area": 2.3, "road_area": 5.2, "forest_area": 2.8,
        "nox_emission": 6.7, "sox_emission": 4.5, "nh3_emission": 3.1,
        "voc_emission": 3.6, "wind_speed": 1.8, "pblh": 2.4,
    }
    variables = list(BETA_MOCK.keys())
    vifs = [vif_map.get(v, 2.0) for v in variables]
    return pd.DataFrame({
        "variable": variables,
        "VIF": vifs,
        "status": ["주의" if x >= 6 else "OK" for x in vifs],
    })


if __name__ == "__main__":
    print("=== Model metrics ===")
    print(generate_model_metrics())
    print(f"\n검증 1 개선율: {generate_model_metrics().attrs['validation_1_improvement_pct']}%")
    
    print("\n=== 메타 가중치 분포 ===")
    meta = generate_meta_weights()
    print(meta[["alpha_panel", "alpha_xgb", "alpha_prophet"]].describe())
    print(f"\nbest_model 분포:\n{meta['best_model'].value_counts()}")
    
    print("\n=== 검증 결과 ===")
    for k, v in get_validation_results().items():
        print(f"{k}: {v['name']} - {v['actual']} ({'PASS' if v['pass'] else 'FAIL'})")
    
    print("\n=== SHAP 샘플 (서울 강남구) ===")
    shap = generate_shap_values()
    print(shap[shap["sgg_code"] == "11680"].sort_values("shap_value"))
