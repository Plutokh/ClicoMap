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
    "voc_emission":       0.30,   # VOC → 2차 유기에어로졸(SOA) (Mock, robust 확인됨)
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
        "unit": "만대",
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
    "voc_emission": {
        "label": "VOC 배출량",
        "unit": "톤/연",
        "category": "대기화학",
        "direction": "↑ → PM ↑ (SOA)",
        "source": "CAPSS 2023",
        "priority": "P1",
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
    # 배출관리 — 방지시설·연료전환에 의한 배출 직접 감축 레버 (활동량 불변)
    # ⚠️ 직접 β 없음. EMISSION_VARS에 % 감축으로 작용 → β_emission 경유 PM 영향.
    "emission_control": {
        "label": "배출관리(방지시설·연료전환)",
        "unit": "%",
        "category": "정책",
        "direction": "↓ → 배출↓ → PM↓",
        "source": "대기총량제·굴뚝TMS·K-ETS",
        "priority": "P0",
        "slider_range": (-50, 20),
        "slider_default": 0,
    },
}


# 변수별 상세 설명 — 슬라이더 ? 툴팁·파생 배출 카드용 (prose)
# 특히 "배출 연동 여부"를 명시해 construction·road의 1차/2차 구분을 설명한다.
VARIABLE_DESC = {
    "pop_density": (
        "지역 인구 밀집도(명/km²). 인구가 늘면 난방·취사·생활 활동과 소규모 연소·교통 "
        "수요가 함께 늘어 PM2.5가 오릅니다. 본 모델에서는 인구 증가가 NOx·NH3 배출과도 "
        "약하게 연동됩니다(난방 연소·생활 배출). 출처: 행정안전부 + KOSIS."
    ),
    "vehicle_count": (
        "지역 등록 차량 수(만대). 차량은 연소 과정에서 NOx를 배출하고, 이 NOx가 대기 중에서 "
        "질산염 PM2.5로 2차 생성됩니다. 따라서 차량을 늘리면 NOx 배출이 강하게 연동되어"
        "(아래 '파생 배출' 참고) PM이 오릅니다. 출처: KOSIS."
    ),
    "industrial_area": (
        "산업단지 면적·활동도(%). 제조업 연소·생산공정에서 SOx·NOx를 배출하며"
        "(CAPSS 03·04 부문), 이들이 황산염·질산염 PM2.5로 2차 생성됩니다. 산단을 늘리면 "
        "SOx·NOx 배출이 함께 늘어 PM 상승 효과가 가장 큽니다. 출처: 한국산업단지공단."
    ),
    "construction_area": (
        "건설 공사 착공 규모(천 m²). 두 경로로 PM2.5에 작용합니다 — ① 굴착·파쇄의 흙먼지가 "
        "PM을 '직접(1차)' 배출(CAPSS 12 비산먼지), ② 공사장 디젤 장비가 NOx를 배출"
        "(CAPSS 비도로이동 건설장비 0.91억, 차량의 약 40%)해 2차 생성에 기여. ②를 결합계수로 "
        "반영했습니다. 단 비도로이동 최대원인 선박(56.7%)은 활동변수 부재로 미반영. "
        "출처: 국토교통부 세움터 + CAPSS 2023."
    ),
    "road_area": (
        "도로 인프라 면적(km²). PM 기여는 주로 도로에 쌓인 먼지가 차량 통행으로 다시 날리는 "
        "'재비산먼지'(1차 직접 배출, CAPSS 12)입니다. 차량 연소에서 나오는 NOx는 '차량' 변수가 "
        "이미 계산하므로, 이중계산을 막기 위해 도로 면적에는 NOx 연동을 두지 않았습니다. "
        "출처: KOSIS."
    ),
    "forest_area": (
        "산림·녹지 피복(%). 식생이 미세먼지를 흡착·침강시켜 PM2.5를 낮추는 흡수원 역할을 "
        "합니다(음의 효과). 배출원이 아니므로 NOx 등 전구체와의 연동은 없습니다. 출처: 산림청."
    ),
    "emission_control": (
        "배출 저감 정책의 강도(%). 방지시설(탈질·탈황·집진)이나 연료전환(경유→전기 등)으로 "
        "활동량(공장·차량 수)은 그대로 두고 '단위 활동당 배출'만 줄입니다. 음(−)일수록 "
        "NOx·SOx·NH3 전구체를 직접 감축하며, 그 효과가 아래 '파생 배출'과 PM에 반영됩니다. "
        "근거: 대기총량제·굴뚝 TMS·배출권거래제(K-ETS)."
    ),
    "nox_emission": (
        "질소산화물. 차량·연소에서 배출되어 대기 중 질산염 PM2.5로 2차 생성됩니다. "
        "직접 조절하지 않고 활동(차량·산단·인구)과 배출관리에서 자동 산정됩니다."
    ),
    "sox_emission": (
        "황산화물. 주로 산업 연소에서 배출되어 황산염 PM2.5로 2차 생성됩니다. "
        "산단 활동·배출관리에서 자동 산정됩니다."
    ),
    "nh3_emission": (
        "암모니아. 농축산·비료에서 배출되어 질산암모늄·황산암모늄 PM2.5로 2차 생성됩니다. "
        "배출관리에서만 자동 산정됩니다(농업 활동변수 부재로 활동 연동 없음)."
    ),
    "voc_emission": (
        "휘발성유기화합물. 대기 중에서 2차 유기에어로졸(SOA)로 전환되어 PM2.5를 생성합니다. "
        "차량·산단 활동과 배출관리에서 자동 산정되나, 최대 배출원인 유기용제 사용은 본 모델에 "
        "활동변수가 없어 부분만 반영됩니다(한계). CAPSS 2023 실측."
    ),
    "wind_speed": (
        "풍속(m/s). 바람이 강하면 정체된 대기가 환기되어 PM이 희석·확산됩니다(음의 효과). "
        "정책으로 바꿀 수 없는 기상 통제 변수로, 데모용입니다."
    ),
    "pblh": (
        "혼합고=대기경계층 높이(m). 높을수록 오염물질이 더 큰 부피로 희석되어 PM이 "
        "낮아집니다(음의 효과). 기상 통제 변수로 데모용입니다."
    ),
}


# 카테고리별 변수 그룹 (UI 토글용)
VAR_GROUPS = {
    "정책": ["pop_density", "vehicle_count", "industrial_area",
            "construction_area", "road_area", "forest_area"],
    "대기화학": ["nox_emission", "sox_emission", "nh3_emission"],
    "통제": ["wind_speed", "pblh"],
}


# ─── 변수의 구조적 역할 — 상보성(입력 결합) 모델의 핵심 ──────────────
# activity : 사용자가 직접 조절하는 정책 레버 (활동량)
# emission : 활동·배출관리에서 파생되는 매개변수 (Phase 1 직접 슬라이더 없음)
# control  : 기상 통제 변수 (데모용)
# abatement: 배출 직접 감축 레버 (활동량 불변, 배출만 감축)
VARIABLE_ROLE = {
    "pop_density": "activity", "vehicle_count": "activity",
    "industrial_area": "activity", "construction_area": "activity",
    "road_area": "activity", "forest_area": "activity",
    "nox_emission": "emission", "sox_emission": "emission",
    "nh3_emission": "emission", "voc_emission": "emission",
    "wind_speed": "control", "pblh": "control",
    "emission_control": "abatement",
}
ACTIVITY_VARS = [v for v, r in VARIABLE_ROLE.items() if r == "activity"]
EMISSION_VARS = [v for v, r in VARIABLE_ROLE.items() if r == "emission"]
CONTROL_VARS  = [v for v, r in VARIABLE_ROLE.items() if r == "control"]
ABATEMENT_VAR = "emission_control"
LEVER_VARS = ACTIVITY_VARS + [ABATEMENT_VAR]   # UI 슬라이더 대상 (활동 6 + 배출관리 1)


# 결합 계수 — 활동 1%↑ → 배출 N%↑ (탄력성)
# 구조·상대비중: CAPSS 2023 시군구 배출통계 섹터 조성으로 재근거 (utils/build_capss.py).
# ⚠️ 절대 크기(탄력성 base)는 여전히 가정 — 활동변수가 Mock이라 진짜 탄력성은 Phase 2.
#    민감도 분석(simulate_sensitivity)이 이 가정의 영향을 정량화한다.
# 근거 (CAPSS 2023 전국 합):
#   - 산단(제조업연소+생산공정): NOx 1.68억 : SOx 0.84억 ≈ 2.01:1 → NOx 우위로 교정
#   - 차량(도로이동): NOx 2.28억 ≫ SOx 0.03억 → NOx만 (SOx 무시)
#   - 인구(비산업/주거연소): NOx 0.80억 → 소폭
#   - road(비산먼지 CAPSS 12): NOx/SOx/NH3 전부 0 → 1차 직접배출, 연동 없음 ✓검증
#         (도로 위 차량 NOx는 vehicle_count가 계산 → 이중계산 방지)
#   - construction: 비산먼지(1차 PM, 직접 β) + 비도로이동 건설장비 NOx(0.91억) 연동 추가.
#         건설장비 NOx ≈ 차량 NOx(2.28억)의 40% → 차량 coupling 0.80×0.40 ≈ 0.32.
#         ⚠️ 비도로이동 최대 조각은 선박(56.7%, 1.54억)인데 항만·해운 활동변수 부재 → 미반영 격차.
#   - NH3: 농업이 84% 지배 → 본 모델에 농업 활동변수 없음 → 활동 연동 없음(배출관리로만)
#   - VOC: SOA 전구체. 산단 VOC/NOx≈0.91, 차량 VOC/NOx≈0.12로 산정 → 산단 0.73, 차량 0.09.
#         단 최대 배출원 유기용제(5.3억)는 활동변수 부재 → 부분만 반영(NH3-농업과 동일 공백)
COUPLING = {
    "industrial_area":   {"nox_emission": 0.80, "sox_emission": 0.40, "voc_emission": 0.73},
    "vehicle_count":     {"nox_emission": 0.80, "voc_emission": 0.09},
    "construction_area": {"nox_emission": 0.32},                        # 비도로이동 건설장비
    "pop_density":       {"nox_emission": 0.15},                        # 비산업 연소
    "road_area": {}, "forest_area": {},
}


def reduced_beta(coupling_scale: float = 1.0) -> dict[str, float]:
    """축약형 β — 활동 β가 배출 경로(활동→배출→PM)까지 흡수한 총효과.

    β_reduced[a] = β_direct[a] + coupling_scale × Σ_e ( coupling[a→e] × β[e] )
    이 값을 PM 합산에 쓰면 배출이 정확히 1회만 반영 → 이중계산 차단.

    coupling_scale: 결합계수(활동→배출 탄력성) 일괄 배율. 민감도 분석용
        (1.0=기준, 0.5/1.5=Mock 가정 ±50%). 직접 β·통제·배출관리 경로는 불변.
    """
    rb = {}
    for a in ACTIVITY_VARS:
        total = BETA_MOCK[a]
        for e, ratio in COUPLING.get(a, {}).items():
            total += coupling_scale * ratio * BETA_MOCK[e]
        rb[a] = total
    return rb


def derive_emission_deltas(
    delta_activity: dict[str, float],
    abatement_pct: float = 0.0,
) -> dict[str, float]:
    """활동 Δ(%) + 배출관리 Δ(%) → 파생 배출 Δ(%). 표시·진단 전용 (PM 직접합산 X).

    Δ배출[e] = Σ_a ( Δa × coupling[a→e] )   [활동 유발]
             + abatement_pct                [배출관리 유발, 전구체 균일 적용]
    """
    out = {e: 0.0 for e in EMISSION_VARS}
    for a, d in delta_activity.items():
        for e, ratio in COUPLING.get(a, {}).items():
            out[e] += d * ratio
    for e in EMISSION_VARS:
        out[e] += abatement_pct
    return out


def get_simulation_vars() -> list[str]:
    """시나리오 입력 가능한 레버 (활동 + 배출관리). 통제·배출은 직접 입력 불가."""
    return LEVER_VARS


def get_all_vars() -> list[str]:
    """전체 회귀 변수 리스트 (배출관리 레버 제외)."""
    return list(BETA_MOCK.keys())
