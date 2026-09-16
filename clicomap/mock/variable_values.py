"""
시군구별 변수값 + PM2.5 historical + BAU 예측 Mock 생성기

설계 원칙:
1. 시도별 평균적 특성을 반영 (서울·인천·경기 = 높은 PM, 강원·제주 = 낮은 PM)
2. 도시 vs 농촌 시군구 구분 (시: 도시형, 군: 농촌형)
3. 시계열 추세 (2015~2024 점진적 감소, 정책 효과 반영)
4. 시군구 간 cross-section 변동성 + 연도 간 time-series 변동성 모두 보존

⚠️ 모든 값은 Mock. 실데이터 확보 시 pm25_sgg_2015_2024.parquet에 적재하여 교체.
"""

from pathlib import Path

import numpy as np
import pandas as pd

from .sgg_list import SGG_LIST, get_sgg_df
from .beta_coefficients import VARIABLE_META

# 재현성을 위한 seed
RNG = np.random.default_rng(42)

_CAPSS_PARQUET = Path(__file__).parent.parent / "data" / "capss" / "emissions_sgg_2023.parquet"
_ACTIVITY_PARQUET = Path(__file__).parent.parent / "data" / "activity" / "activity_sgg.parquet"


def _overlay_activity(data: pd.DataFrame) -> pd.DataFrame:
    """활동변수(인구밀도·산림·산단)를 실측 스냅샷으로 교체. parquet 없으면 Mock 유지.

    ⚠️ 단년 스냅샷이라 패널 회귀용 아님 — 공간분포(local_factor)만 실측화.
    차량·도로·건설은 시도 단위뿐이라 미반영(Mock 유지).
    """
    if not _ACTIVITY_PARQUET.exists():
        return data
    act = pd.read_parquet(_ACTIVITY_PARQUET).set_index("sgg_code")
    for col in ["pop_density", "forest_area", "industrial_area"]:
        if col not in act.columns:
            continue
        mapped = data["sgg_code"].map(act[col])
        data[col] = mapped.fillna(data[col])  # 만일의 미매칭은 Mock
    return data


def _overlay_capss_emissions(data: pd.DataFrame) -> pd.DataFrame:
    """배출 4종(NOx·SOx·NH3·VOC)을 CAPSS 2023 실측으로 교체. parquet 없으면 Mock 유지."""
    if not _CAPSS_PARQUET.exists():
        return data
    capss = pd.read_parquet(_CAPSS_PARQUET).set_index("sgg_code")
    for col in ["nox_emission", "sox_emission", "nh3_emission", "voc_emission"]:
        if col not in capss.columns:
            continue  # 구버전 parquet 호환
        mapped = data["sgg_code"].map(capss[col])  # data 인덱스에 정렬
        data[col] = mapped.fillna(data[col])        # 미매칭 시군구는 Mock 값 유지
    return data


# 시도별 PM2.5 baseline (2024년 기준, μg/m³)
# 출처: 환경부 대기환경연보 추세를 참고한 Mock 추정치
SIDO_PM25_BASELINE_2024 = {
    "서울": 20.5, "부산": 17.8, "대구": 20.2, "인천": 21.5,
    "광주": 18.0, "대전": 19.5, "울산": 17.5, "세종": 21.0,
    "경기": 22.0, "강원": 17.0, "충북": 23.0, "충남": 22.5,
    "전북": 21.0, "전남": 18.5, "경북": 19.0, "경남": 18.0, "제주": 13.5,
}

# 도시 vs 농촌 구분 — 시군구명 끝 글자 기준 (~시 = 도시, ~군 = 농촌)
def is_urban(sgg_name: str) -> bool:
    """도시 시군구 판정. '시', '구'로 끝나면 도시, '군'이면 농촌."""
    last_char = sgg_name.strip()[-1]
    return last_char in ("시", "구")


def generate_variable_values() -> pd.DataFrame:
    """
    시군구별 11개 변수의 현재값 (2024년 기준) 생성.
    Returns: DataFrame [sgg_code, sgg_name, sido, var1, var2, ...]
    """
    sgg_df = get_sgg_df()
    n = len(sgg_df)
    
    data = sgg_df.copy()
    
    # 도시·농촌 플래그
    urban_mask = sgg_df["sgg_name"].apply(is_urban).values
    
    # 1. 인구밀도 (명/km²) - 도시 높음, 농촌 낮음
    pop_base = np.where(urban_mask, 8000.0, 200.0)
    pop_density = np.clip(pop_base + RNG.normal(0, pop_base * 0.4, n), 50, None)
    # 서울 강남구 같은 곳은 더 높이기
    seoul_mask_arr = (sgg_df["sido"] == "서울").values
    pop_density[seoul_mask_arr] *= 2.5
    data["pop_density"] = pop_density
    
    # 2. 차량 등록대수 (만대) - 인구에 비례
    vehicle = np.clip(pop_density * 0.0008 + RNG.normal(0, 0.5, n), 0.5, None)
    data["vehicle_count"] = vehicle
    
    # 3. 산업단지 면적 (시군구 면적 대비 %) - 일부 시군구만 큼
    industrial_base = np.where(urban_mask, RNG.uniform(0, 25, n), RNG.uniform(0, 8, n))
    data["industrial_area"] = industrial_base
    # 울산·여수·당진 등 특정 지역 산단 집중
    industrial_hotspots = ["울산", "전남", "충남", "경남"]
    hotspot_mask = sgg_df["sido"].isin(industrial_hotspots) & urban_mask
    data.loc[hotspot_mask, "industrial_area"] *= 1.8
    
    # 4. 건설 착공면적 (천 m²) - 수도권·신도시 높음
    construction_base = np.where(urban_mask, RNG.uniform(50, 250, n), RNG.uniform(5, 50, n))
    data["construction_area"] = construction_base
    metropolitan = sgg_df["sido"].isin(["서울", "경기", "인천"])
    data.loc[metropolitan, "construction_area"] *= 1.5
    
    # 5. 도로 면적 (km²) - 도시 높음
    data["road_area"] = np.where(urban_mask, RNG.uniform(3, 15, n), RNG.uniform(0.5, 4, n))
    
    # 6. 산림 면적 (%) - 농촌(군) 높음, 도시 낮음
    data["forest_area"] = np.where(urban_mask, RNG.uniform(5, 35, n), RNG.uniform(50, 85, n))
    # 강원·경북 산악지역 더 높이기
    mountain = sgg_df["sido"].isin(["강원", "경북", "충북"])
    data.loc[mountain & ~urban_mask, "forest_area"] = (
        data.loc[mountain & ~urban_mask, "forest_area"].values + RNG.uniform(0, 10, sum(mountain & ~urban_mask))
    ).clip(max=90)
    
    # 7-9. NOx, SOx, NH3 배출량 (톤/연)
    # NOx: 차량·산단과 양의 상관
    data["nox_emission"] = np.clip(
        vehicle * 30 + 
        data["industrial_area"].values * 50 + 
        RNG.normal(0, 200, n),
        50, None
    )
    
    # SOx: 산단과 강한 양의 상관
    data["sox_emission"] = np.clip(
        data["industrial_area"].values * 80 + 
        RNG.normal(0, 100, n),
        20, None
    )
    
    # NH3: 농촌(축산) 높음
    nh3_base = np.where(urban_mask, RNG.uniform(50, 300, n), RNG.uniform(500, 2000, n))
    # 충남·전남·경북·전북 축산 강세
    livestock = sgg_df["sido"].isin(["충남", "전남", "경북", "전북"]) & ~urban_mask
    nh3_base[livestock] *= 1.8
    data["nh3_emission"] = nh3_base

    # VOC 배출량 (Mock fallback) — 차량·산단 기반. CAPSS 있으면 실측으로 교체됨
    data["voc_emission"] = np.clip(
        vehicle * 8 + data["industrial_area"].values * 60 + RNG.normal(0, 150, n),
        30, None,
    )
    
    # 10. 풍속 (m/s) - 해안 높음, 내륙 낮음
    coastal = sgg_df["sido"].isin(["부산", "인천", "울산", "전남", "제주", "강원"])
    data["wind_speed"] = np.where(coastal, RNG.uniform(2.5, 4.5, n), RNG.uniform(1.5, 3.0, n))
    
    # 11. 혼합고 PBLH (m) - 변동 작음
    data["pblh"] = RNG.uniform(700, 1000, n)

    # 배출 4종(NOx·SOx·NH3·VOC) → CAPSS 2023 실측으로 교체 (있으면)
    data = _overlay_capss_emissions(data)
    # 활동 3종(인구밀도·산림·산단) → 실측 스냅샷으로 교체 (있으면)
    data = _overlay_activity(data)

    return data


def generate_pm25_historical(years: list[int] = None) -> pd.DataFrame:
    """
    시군구 × 연도 PM2.5 시계열 생성 (2015~2024).
    
    원리:
    1. 시도별 2024 baseline 적용
    2. 도시(+1.5 μg) / 농촌(-1.5 μg) 보정
    3. 시군구별 random effect 추가 (시군구 고정효과 흉내)
    4. 연도별 감소 추세 (2015→2024 약 -25%)
    5. 연간 노이즈 추가
    """
    if years is None:
        years = list(range(2015, 2025))
    
    sgg_df = get_sgg_df()
    n_sgg = len(sgg_df)
    
    # 시도별 baseline
    sgg_baseline = sgg_df["sido"].map(SIDO_PM25_BASELINE_2024).values
    
    # 도시·농촌 보정
    urban_mask = sgg_df["sgg_name"].apply(is_urban).values
    sgg_baseline = sgg_baseline + np.where(urban_mask, 1.5, -1.5)
    
    # 시군구별 random effect (고정효과 흉내, 재현성 확보)
    sgg_fixed = RNG.normal(0, 2.0, n_sgg)
    
    # 2024 시군구별 값
    pm25_2024 = np.clip(sgg_baseline + sgg_fixed, 8, 35)
    
    # 연도별 추세: 2015 (높음) → 2024 (현재)
    # 약 -25% (정책 효과)
    year_factors = {y: 1.30 - (y - 2015) * 0.025 for y in years}
    
    rows = []
    for i, sgg in sgg_df.iterrows():
        for y in years:
            # 연도별 추세 적용
            pm_y = pm25_2024[i] * year_factors[y]
            # 연간 노이즈
            pm_y += RNG.normal(0, 1.2)
            pm_y = max(pm_y, 5.0)
            
            rows.append({
                "sgg_code": sgg["sgg_code"],
                "sgg_name": sgg["sgg_name"],
                "sido": sgg["sido"],
                "year": y,
                "pm25": round(pm_y, 2),
            })
    
    return pd.DataFrame(rows)


def generate_bau_prediction(
    years: list[int] = None,
    baseline_2024: pd.DataFrame | None = None,
) -> pd.DataFrame:
    """
    BAU 예측 (2025~2030) Mock.
    연 -2%의 화면 시연 가정. 음영은 예시 범위이며 신뢰구간이 아님.

    Args:
        baseline_2024: Historical 2024 기준값을 직접 전달하면,
            BAU가 이미 생성된 historical 데이터와 일관되게 연결됩니다.
    """
    if years is None:
        years = list(range(2025, 2031))

    if baseline_2024 is None:
        baseline_2024 = generate_pm25_historical(years=[2024])
    else:
        baseline_2024 = baseline_2024[baseline_2024["year"] == 2024].copy()

    rows = []
    for _, row in baseline_2024.iterrows():
        pm_2024 = row["pm25"]
        # 추세 지속: 매년 -2% 감소
        for y in years:
            steps = y - 2024
            pm_y = pm_2024 * (0.98 ** steps)
            # Illustrative band, not an estimated prediction/confidence interval.
            ci_width = pm_y * 0.15 * (1 + (steps - 1) * 0.05)
            rows.append({
                "sgg_code": row["sgg_code"],
                "sgg_name": row["sgg_name"],
                "sido": row["sido"],
                "year": y,
                "pm25_bau": round(pm_y, 2),
                "pm25_lower": round(pm_y - ci_width, 2),
                "pm25_upper": round(pm_y + ci_width, 2),
                "baseline_year": 2024,
                "baseline_pm25": pm_2024,
                "baseline_status": row.get('value_status', '기준자료 있음' if pd.notna(pm_2024) else '기준자료 없음'),
                "data_source": 'illustrative_projection',
                "value_status": '시연용 예시' if pd.notna(pm_2024) else '2024년 기준값 부족 · 예시 미산출',
            })

    return pd.DataFrame(rows, columns=['sgg_code', 'sgg_name', 'sido', 'year', 'pm25_bau',
        'pm25_lower', 'pm25_upper', 'baseline_year', 'baseline_pm25', 'baseline_status', 'data_source', 'value_status'])


def get_combined_timeseries(sgg_code: str) -> pd.DataFrame:
    """
    특정 시군구의 historical + BAU 합친 시계열.
    UI 차트용.
    """
    hist = generate_pm25_historical()
    bau = generate_bau_prediction()
    
    hist_sgg = hist[hist["sgg_code"] == sgg_code].copy()
    hist_sgg["mode"] = "Historical"
    hist_sgg["pm25_lower"] = np.nan
    hist_sgg["pm25_upper"] = np.nan
    hist_sgg.rename(columns={"pm25": "value"}, inplace=True)
    
    bau_sgg = bau[bau["sgg_code"] == sgg_code].copy()
    bau_sgg["mode"] = "BAU"
    bau_sgg.rename(columns={"pm25_bau": "value"}, inplace=True)
    
    cols = ["sgg_code", "sgg_name", "sido", "year", "value", "mode", "pm25_lower", "pm25_upper"]
    return pd.concat([hist_sgg[cols], bau_sgg[cols]], ignore_index=True)


if __name__ == "__main__":
    print("=== 변수 현재값 (샘플) ===")
    vv = generate_variable_values()
    print(vv.head())
    print(f"\n전체 시군구: {len(vv)}")
    
    print("\n=== PM2.5 historical (샘플) ===")
    hist = generate_pm25_historical()
    print(hist.head())
    print(f"전체 row: {len(hist)}")
    
    print("\n=== BAU 예측 (샘플) ===")
    bau = generate_bau_prediction()
    print(bau.head())
    
    print("\n=== 시도별 2024년 평균 ===")
    print(hist[hist["year"] == 2024].groupby("sido")["pm25"].mean().round(2).sort_values(ascending=False))
