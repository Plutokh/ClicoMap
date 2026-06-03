"""
정책 시나리오 프리셋 5종

각 프리셋은 '정책 레버'(활동 변수 + 배출관리) 변화량만 정의한다.
배출(NOx·SOx·NH3)은 레버에서 자동 파생되므로 프리셋이 직접 지정하지 않는다 (축약형).
사용자가 프리셋 버튼을 누르면 슬라이더가 해당 값으로 채워진다.

⚠️ 프리셋 값은 시연용 가정. 실제 정책 효과는 reference 문헌 + 정책 보고서로 정당화 필요.
"""

# 변수명: 가이드 §변수 매트릭스의 영문 키
# emission_control: 방지시설·연료전환에 의한 배출 직접 감축(%) — 활동량 불변
PRESETS = {
    "신도시": {
        "label": "신도시 개발",
        "description": "인구 유입·건설 활성화·차량 증가",
        "deltas": {
            "pop_density": 30,        # +30% (대규모 입주)
            "vehicle_count": 35,      # +35%
            "construction_area": 80,  # +80% (착공 폭증)
            "road_area": 15,          # +15%
            "forest_area": -10,       # -10% (개발로 일부 산림 감소)
            "industrial_area": 0,
            "emission_control": 0,    # 배출관리 정책 없음 → NOx 자동 연동 ↑
            "wind_speed": 0,
            "pblh": 0,
        },
        "icon": "🏗️",
    },
    "산단 확장": {
        "label": "산업단지 확장",
        "description": "산단 활동 증가 → NOx·SOx 자동 연동 ↑ (규제 부재 역시나리오)",
        "deltas": {
            "pop_density": 5,
            "vehicle_count": 10,
            "industrial_area": 50,    # +50% (대규모 산단)
            "construction_area": 20,
            "forest_area": -5,
            "road_area": 5,
            "emission_control": 0,    # 방지시설 미적용 → 배출 연동 그대로
            "wind_speed": 0,
            "pblh": 0,
        },
        "icon": "🏭",
    },
    "녹지 확충": {
        "label": "녹지·산림 확충",
        "description": "도시숲 조성, 녹지피복률 확대 (배출 연동 없음, 단독)",
        "deltas": {
            "forest_area": 30,        # +30% (대규모 도시숲)
            "pop_density": 0,
            "vehicle_count": 0,
            "industrial_area": 0,
            "construction_area": 0,
            "road_area": 0,
            "emission_control": 0,
            "wind_speed": 0,
            "pblh": 0,
        },
        "icon": "🌳",
    },
    "친환경 교통": {
        "label": "친환경 교통",
        "description": "전기차 전환(연료전환)·대중교통 강화",
        "deltas": {
            "vehicle_count": -15,     # -15% (대중교통 전환·운행 감축)
            "emission_control": -30,  # 전기차=연료전환 → 전구체 직접 감축
            "road_area": -5,
            "pop_density": 0,
            "industrial_area": 0,
            "construction_area": 0,
            "forest_area": 0,
            "wind_speed": 0,
            "pblh": 0,
        },
        "icon": "🚌",
    },
    "대기개선 종합": {
        "label": "대기개선 종합",
        "description": "사업장 배출허용총량 할당 + 다부문 활동 감축",
        "deltas": {
            "emission_control": -28,  # 대기총량제 배출허용총량 → 전구체 직접 감축
            "vehicle_count": -10,
            "industrial_area": -5,
            "construction_area": -10,
            "forest_area": 10,
            "pop_density": 0,
            "road_area": 0,
            "wind_speed": 0,
            "pblh": 0,
        },
        "icon": "🌬️",
    },
}


def get_preset_names() -> list[str]:
    """프리셋 이름 리스트."""
    return list(PRESETS.keys())


def get_preset(name: str) -> dict:
    """프리셋 변수 변화량 반환."""
    return PRESETS[name]["deltas"]
