"""Blank collection contracts; no fabricated observations and no automatic import."""
from io import BytesIO, StringIO
import csv
import zipfile


SCHEMAS = {
    'fleet.csv': ['sgg_code', 'inventory_year', 'vehicle_type', 'fuel', 'model_year', 'vehicle_count', 'count_unit', 'registration_or_operating_area', 'source_url', 'published_at', 'retrieved_at', 'raw_sha256', 'missing_reason'],
    'activity.csv': ['sgg_code', 'year', 'vehicle_type', 'fuel', 'model_year', 'daily_km_per_vehicle', 'speed_kmh', 'spatial_proxy', 'source_url', 'published_at', 'retrieved_at', 'raw_sha256', 'missing_reason'],
    'traffic.csv': ['sgg_code', 'station_id', 'date_kst', 'hour_kst', 'vehicle_type', 'fuel', 'vehicle_count', 'speed_kmh', 'valid_observation_hours', 'expected_observation_hours', 'road_length_km', 'source_url', 'published_at', 'retrieved_at', 'raw_sha256', 'missing_reason'],
    'nox_factors.csv': ['method_version', 'inventory_year', 'vehicle_type', 'fuel', 'model_year', 'speed_min_kmh', 'speed_max_kmh', 'nox_g_per_km', 'deterioration_multiplier', 'nox_control_fraction', 'hot_cold_scope', 'source_url', 'source_page', 'published_at', 'retrieved_at', 'raw_sha256', 'missing_reason'],
    'participation.csv': ['policy_id', 'sgg_code', 'date_kst', 'target_group', 'eligible_vehicle_count', 'compliant_vehicle_count', 'excluded_vehicle_count', 'driving_reduction_fraction', 'measurement_method', 'source_url', 'published_at', 'retrieved_at', 'raw_sha256', 'missing_reason'],
    'public_costs.csv': ['policy_id', 'sgg_code', 'price_year', 'cost_component', 'amount_million_krw', 'included_scope', 'cost_basis', 'assumption_or_observation', 'source_url', 'published_at', 'retrieved_at', 'raw_sha256', 'missing_reason'],
}

COLLECTION_README = '''# 한 지역·한 차량군 자료 수집 양식

이 묶음은 열 이름만 있는 빈 CSV 양식입니다. 관측값·예시 수치·검증된 정책 계수가 없습니다.
파일을 채워도 현재 앱이 자동으로 가져오거나 모델을 업데이트하지 않습니다. 연결 전 범위와 품질 검토가 필요합니다.

먼저 대상 시군구 코드, 차량군, 재고 기준연도, 평가기간을 정하세요. 첫 범위는 한 시군구·한 차량군입니다.
모든 자료에 원본 출처, 발행 시점, 확보 시점, 원본 SHA-256, 결측 사유를 보관하세요.
계/합계 행과 세부 행을 함께 더하지 마세요. 결측은 빈칸과 missing_reason으로 기록하고 실제 0과 구분하세요.

fleet.csv: 차량 수는 대. model_year는 연식이며 집계 연도와 다릅니다. 등록 지역과 운행 지역을 구분하세요.
activity.csv: daily_km_per_vehicle는 km/대/일, speed_kmh는 km/h. 시도 평균을 쓸 경우 spatial_proxy에 표시하세요.
traffic.csv: date_kst는 YYYY-MM-DD, hour_kst는 0~23. 관측 시간 수와 기대 시간 수를 함께 적으세요. 지점·차량군의 대표성을 확인해야 연간 패턴에 연결할 수 있습니다.
nox_factors.csv: NOx g/km, 열화 배율, NOx 제거 비율(0~1), 속도 적용 범위. CO·PM 저감률을 NOx로 대신 쓰지 마세요. 방법 버전·적용 재고연도·열간/냉간 범위를 기록하세요.
participation.csv: 제외 차량·대상 차량·준수 차량의 분모 정의를 기록하세요. driving_reduction_fraction은 실제 주행 감소 비율(0~1)이며 단속 적발률과 같지 않습니다.
public_costs.csv: 금액은 백만원. cost_component는 setup/per_day/per_compliance_day 또는 세부 집행 항목. cost_basis는 초기/일당/준수율 100% 일당 등의 기준입니다. 민간 부담·편익은 추가 공공 예산에 섞지 마세요.

추천 수집 순서: 공공 집행 비용과 참여 실적 → 같은 기간의 지점별 교통량 → 같은 재고연도의 차량·주행거리·NOx 계수.
현재 공통 가정 화면의 배율은 사용자 가정입니다. 새 자료에서 적용 가능한 범위를 확인한 뒤 근거와 함께 입력하세요. 세 조건의 충족 횟수를 확률로 바꾸지 마세요.

이미 별도 확보·점검한 참고 자료: 서울 2026-08 차량 차종/연료/용도 집계, TS 2023/2024 시도 차종/연료 주행거리, CAPSS 산정편람 VII.
이 자료들은 현재 후보 계산의 대상 차량군 실증 계수로 자동 연결되어 있지 않습니다. 연식·지역 운행량·기준연도 공백을 보완해야 합니다.

공개 자료 검토 출발점(2026-10-07 게시 안내 확인, 요구한 세부 범위 확보를 뜻하지 않음):
서울 교통자료 https://data.seoul.go.kr/dataList/27/literacyView.do
TS 차종·연료 주행거리 https://tmacs.kotsa.or.kr/web/TG/TG200/TG2200/Tg1700_02.jsp?mid=S3080
국가 배출 감축량 산정편람 II https://www.air.go.kr/article/view.do?articleId=469&boardId=8&menuId=49
TS는 2025년 전후 산출 방식이 달라 연속 시계열로 바로 합치지 마세요.

농도 효과 확장은 별도입니다: NOx만 바꾼 독립 CMAQ 기준/정책 쌍, 동일 기상·경계조건·공간·기간과 관측 검증이 필요합니다.
'''


def collection_bundle():
    output = BytesIO()
    with zipfile.ZipFile(output, 'w', compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr('README.md', COLLECTION_README.encode('utf-8'))
        for filename, columns in SCHEMAS.items():
            text = StringIO(newline='')
            csv.writer(text).writerow(columns)
            archive.writestr(filename, text.getvalue().encode('utf-8-sig'))
    return output.getvalue()
