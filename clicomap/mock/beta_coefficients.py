"""
⚠️ Mock β 계수 — 시연용 placeholder

본 모듈의 모든 계수는 시연용 가짜값이다. 실제 PanelOLS 학습 후 교체된다.
부호와 대략적 크기는 가이드 reference 문헌에서 차용했다.

출처:
- 인구밀도: 장경수·여준호 (2020) 인구밀도 1%↑ → PM 0.214%↑
- NH3 감축: 충청도 NH3 시나리오 (2021) 30%↓ → PM 1.2µg/m³↓ (3.6%)
- 산림녹지: 음의 효과, 크기는 추정
- 산단·건설·차량: 양의 효과, 부호는 가이드 §변수 매트릭스 방향성

⚠️ 절대 이 값을 실제 결과로 해석하지 말 것. Phase 1 학습 완료 후 교체 예정.
"""

# 패널 회귀 β 계수 (Mock)
# 해석: pm25 = baseline + Σ(β_k × normalized_var_k)
# 모든 변수는 표준화된 단위(z-score 또는 % 변화)로 들어온다고 가정
BETA_MOCK = {
    # 정책 통제 변수 (P1-P6)
    "pop_density":        0.32,   # 인구밀도 ↑ → PM ↑ (장경수·여준호 0.214 차용·확대)
    "vehicle_count":      0.28,   # 차량 등록대수 ↑ → PM ↑
    "industrial_area":    0.45,   # 산업단지 ↑ → PM ↑
    "construction_area":  0.22,   # 건설 착공면적 ↑ → PM ↑ (비산먼지)
    "road_area":          0.18,   # 도로 면적 ↑ → PM ↑
    "forest_area":       -0.35,   # 산림 ↑ → PM ↓
    # 2차 생성 전구체 (C1-C3)
    "nox_emission":       0.52,   # NOx → 질산염 PM
    "sox_emission":       0.38,   # SOx → 황산염 PM
    "nh3_emission":       0.41,   # NH3 → 황산암모늄·질산암모늄 (충청 30%↓ → 3.6%↓ 차용)
    # 기상 통제 변수 (M1-M2, 음의 부호 — 환기 효과)
    "wind_speed":        -0.42,   # 풍속 ↑ → 정체 해소 → PM ↓
    "pblh":              -0.38,   # 혼합고 ↑ → 희석 → PM ↓
}

# 절편 (Mock) — 시군구 평균 PM2.5 출발점
INTERCEPT_MOCK = 22.5  # μg/m³


# 변수 메타데이터 — UI 슬라이더·툴팁용
VARIABLE_META = {
    "pop_density": {
        "label": "인구밀도",
        "unit": "명/km²",
        "category": "정책",
        "direction": "↑ → PM ↑",
        "source": "행정안전부 + KOSIS",
        "priority": "P0",
        "slider_range": (-50, 50),  # % 변화
        "slider_default": 0,
    },
    "vehicle_count": {
        "label": "차량 등록대수",
        "unit": "대",
        "category": "정책",
        "direction": "↑ → PM ↑",
        "source": "KOSIS",
        "priority": "P0",
        "slider_range": (-50, 50),
        "slider_default": 0,
    },
    "industrial_area": {
        "label": "산업단지 면적",
        "unit": "%",
        "category": "정책",
        "direction": "↑ → PM ↑",
        "source": "한국산업단지공단",
        "priority": "P0",
        "slider_range": (-50, 100),
        "slider_default": 0,
    },
    "construction_area": {
        "label": "건설 착공면적",
        "unit": "천 m²",
        "category": "정책",
        "direction": "↑ → PM ↑",
        "source": "국토교통부 세움터",
        "priority": "P0",
        "slider_range": (-100, 100),
        "slider_default": 0,
    },
    "road_area": {
        "label": "도로 면적",
        "unit": "km²",
        "category": "정책",
        "direction": "↑ → PM ↑",
        "source": "KOSIS",
        "priority": "P1",
        "slider_range": (-30, 30),
        "slider_default": 0,
    },
    "forest_area": {
        "label": "산림·녹지 면적",
        "unit": "%",
        "category": "정책",
        "direction": "↑ → PM ↓",
        "source": "산림청",
        "priority": "P0",
        "slider_range": (-30, 50),
        "slider_default": 0,
    },
    "nox_emission": {
        "label": "NOx 배출량",
        "unit": "톤/연",
        "category": "대기화학",
        "direction": "↑ → PM ↑",
        "source": "CAPSS",
        "priority": "P0",
        "slider_range": (-50, 50),
        "slider_default": 0,
    },
    "sox_emission": {
        "label": "SOx 배출량",
        "unit": "톤/연",
        "category": "대기화학",
        "direction": "↑ → PM ↑",
        "source": "CAPSS",
        "priority": "P0",
        "slider_range": (-50, 50),
        "slider_default": 0,
    },
    "nh3_emission": {
        "label": "NH3 배출량",
        "unit": "톤/연",
        "category": "대기화학",
        "direction": "↑ → PM ↑",
        "source": "CAPSS",
        "priority": "P0",
        "slider_range": (-50, 50),
        "slider_default": 0,
    },
    "wind_speed": {
        "label": "풍속",
        "unit": "m/s",
        "category": "통제",
        "direction": "↑ → PM ↓",
        "source": "KMA ASOS",
        "priority": "통제",
        "slider_range": (-30, 30),
        "slider_default": 0,
    },
    "pblh": {
        "label": "혼합고 (PBLH)",
        "unit": "m",
        "category": "통제",
        "direction": "↑ → PM ↓",
        "source": "ERA5",
        "priority": "통제",
        "slider_range": (-30, 30),
        "slider_default": 0,
    },
}


# 카테고리별 변수 그룹 (UI 토글용)
VAR_GROUPS = {
    "정책": ["pop_density", "vehicle_count", "industrial_area",
            "construction_area", "road_area", "forest_area"],
    "대기화학": ["nox_emission", "sox_emission", "nh3_emission"],
    "통제": ["wind_speed", "pblh"],
}


def get_simulation_vars() -> list[str]:
    """시나리오 입력 가능한 변수 (통제 변수는 사용자 입력 불가)."""
    return VAR_GROUPS["정책"] + VAR_GROUPS["대기화학"]


def get_all_vars() -> list[str]:
    """전체 변수 리스트."""
    return list(BETA_MOCK.keys())
