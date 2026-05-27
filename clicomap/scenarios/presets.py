"""
정책 시나리오 프리셋 5종

각 프리셋은 변수별 % 변화량을 정의한다.
사용자가 프리셋 버튼을 누르면 슬라이더가 해당 값으로 채워진다.

⚠️ 프리셋 값은 시연용 가정. 실제 정책 효과는 reference 문헌 + 정책 보고서로 정당화 필요.
"""

# 변수명: 가이드 §변수 매트릭스의 영문 키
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
            "nox_emission": 20,       # 차량 증가 영향
            "sox_emission": 0,
            "nh3_emission": 0,
            "wind_speed": 0,
            "pblh": 0,
        },
        "icon": "🏗️",
    },
    "산단 확장": {
        "label": "산업단지 확장",
        "description": "산업생산 증가, NOx·SOx 배출 증가",
        "deltas": {
            "pop_density": 5,
            "vehicle_count": 10,
            "industrial_area": 50,    # +50% (대규모 산단)
            "construction_area": 20,
            "nox_emission": 40,
            "sox_emission": 45,
            "forest_area": -5,
            "nh3_emission": 0,
            "road_area": 5,
            "wind_speed": 0,
            "pblh": 0,
        },
        "icon": "🏭",
    },
    "녹지 확충": {
        "label": "녹지·산림 확충",
        "description": "도시숲 조성, 녹지피복률 확대",
        "deltas": {
            "forest_area": 30,        # +30% (대규모 도시숲)
            "pop_density": 0,
            "vehicle_count": 0,
            "industrial_area": 0,
            "construction_area": 0,
            "road_area": 0,
            "nox_emission": 0,
            "sox_emission": 0,
            "nh3_emission": 0,
            "wind_speed": 0,
            "pblh": 0,
        },
        "icon": "🌳",
    },
    "친환경 교통": {
        "label": "친환경 교통",
        "description": "전기차 전환, 차량 2부제, 대중교통 강화",
        "deltas": {
            "vehicle_count": -15,     # -15% (대중교통 전환·운행 감축)
            "nox_emission": -30,      # 전기차 전환 효과
            "road_area": -5,
            "pop_density": 0,
            "industrial_area": 0,
            "construction_area": 0,
            "forest_area": 0,
            "sox_emission": 0,
            "nh3_emission": 0,
            "wind_speed": 0,
            "pblh": 0,
        },
        "icon": "🚌",
    },
    "대기개선 종합": {
        "label": "대기개선 종합",
        "description": "산업·교통·농축산 다부문 감축",
        "deltas": {
            "nox_emission": -25,
            "sox_emission": -30,
            "nh3_emission": -20,
            "vehicle_count": -10,
            "industrial_area": -5,
            "forest_area": 10,
            "pop_density": 0,
            "construction_area": -10,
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
