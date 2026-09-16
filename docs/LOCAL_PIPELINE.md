# 로컬 데이터·정책 시나리오 실행 가이드

## 설치와 명령

프로젝트 루트에서 실행한다. 이번 작업 환경에는 `.venv-policy`가 준비되어 있다. 새 환경에서는 Python 3.12 이상과 아래 설치 과정이 필요하다.

동일한 패키지 버전으로 재현하려면 설치 명령의 파일명을 `requirements-policy.lock.txt`로 바꾼다. 이는 Windows/Python 3.12.14에서 테스트한 버전 스냅샷이며 다른 플랫폼에서의 재현까지 검증했다는 의미는 아니다.

```powershell
python -m venv .venv-policy
.\.venv-policy\Scripts\python.exe -m pip install -r requirements-policy.txt
.\.venv-policy\Scripts\python.exe -m clicomap.pipeline capss
.\.venv-policy\Scripts\python.exe -m clicomap.pipeline spatial
.\.venv-policy\Scripts\python.exe -m clicomap.pipeline station-reference "airkorea/2024/2024년 12월.xlsx"
.\.venv-policy\Scripts\python.exe -m clicomap.pipeline pm --workers 2
.\.venv-policy\Scripts\python.exe -m clicomap.pipeline ee-boundaries
.\.venv-policy\Scripts\python.exe -m clicomap.pipeline audit
.\.venv-policy\Scripts\python.exe -m clicomap.pipeline catalog
.\.venv-policy\Scripts\python.exe -m streamlit run clicomap/app.py
```

`pm`은 `airkorea/2018`~`airkorea/2025`의 96개 월별 XLSX를 읽는다. `--start-year`, `--end-year`로 기간을 제한할 수 있다. 파일 해시·처리 규칙이 같은 월은 캐시를 재사용한다. 원본·기존 hybrid parquet는 덮어쓰지 않으며, 새 산출물은 `clicomap/data/processed/`에 저장된다. 실패한 파일이 있으면 오류 목록을 남기고 통합 패널을 교체하지 않는다.

## 품질 규칙과 산출물

| 산출물 | 계약 |
|---|---|
| `pm25_sgg_daily.parquet` | 키 `sgg_code,date`, KST, 도시대기만 사용. 측정소별 하루 18시간 이상 유효할 때 평균 후 시군구 내 측정소 동일가중. 미관측 지역·일은 NaN |
| `pm_partitions/*_stations.parquet` | 측정소·날짜별 유효시간과 일평균. 원본 XLSX는 시간별 계보로 보존 |
| `pm_partitions/*.json`, `pm_quality.json` | 원본 SHA256·행수·미매핑·연별 관측 커버리지. 실제 다운로드 시각을 알 수 없으면 `retrieved_at`은 비워 둠 |
| `capss_sector_yearly.parquet` | 시군구·연도·배출부문. 원본 kg/yr를 t/yr로 변환. 빈 셀은 결측 유지, 바다 총량은 원래 지역명으로 보존 |
| `spatial_edges.parquet` | 250개 시군구 62,250개 방향쌍. EPSG:5179 중심점 거리·인접성 및 WGS84 방위각 |
| `weather_sgg_daily.parquet` | KST 기상. ERA5 또는 ASOS 중 선택한 자료. 출처·원본·보간 여부 기록 |
| `policy_registry.parquet` | 실제 집행량·단위·기간·근거 URL. 코드·중복·범위 검사. `verified`는 사용자의 근거 확인 표시이며 인과 검증을 뜻하지 않음 |
| `model_panel.parquet` | 실측 PM + 같은 날짜 기상 left join. 결측을 채우지 않고 학습 가능 행을 명시 |
| `readiness.json` | 확보 여부와 다음 필요한 입력. 계수 검증 완료 여부와 구분 |
| `policy_pipeline.duckdb` | 새 Parquet 파일에 연결한 별도 SQL 뷰. 기존 `DB/`의 연단위 스키마는 유지 |

경계의 `sgg_name`은 일부 도 이름을 “충청/전라/경상”으로 축약한다. 매핑은 `sido_name + sgg_short_name`으로 수행하고 띄어쓰기 차이를 정규화한다. 군위는 저장소 경계 코드로 통일한다. 도시 전체를 한 일반구에 배분하거나, 불확실한 과거 `sgg_alias.yaml` 매핑을 자동 적용하지 않는다.

2025년 원본 일부는 전남광주·인천의 변경된 행정 명칭을 사용한다. `station-reference`는 2024년 12월 원본에서 명칭으로 해석 가능한 관측소의 코드·도로명 주소를 추출한다. **코드와 주소가 모두 동일할 때만** 미매핑을 보완하며 `station_reference_used`와 월별 보고서의 근거 해시를 남긴다. 같은 코드라도 주소가 달라졌으면 자동 연결하지 않는다. 기준 파일은 사용하는 고정 경계에 맞는 자료여야 한다.

2023년 이후 원본에는 같은 배경 측정소가 교외대기·국가배경농도 망에 중복 등장한다. 도시대기 분석에서는 해당 망을 제외하며, **도시대기 내부의 중복 측정소·시각은 여전히 오류**로 처리한다. PM 시간은 01~24시를 원본에 적힌 날짜로 묶는다.

## 기상 자료 연결

2026-09-12 현재 CDS로 2018~2025 전체 수집·변환·적재를 완료했다. 다시 받을 필요 없이 아래 **통합 CSV 하나**를 사용한다. [실자료 결과·오차 진단](ERA5_BASELINE_RESULTS_2026-09-12.md)을 함께 확인한다. 새 환경에서의 대안 EE 경계 ZIP은 `clicomap/data/earth_engine/clicomap_sgg.zip`이며 [Earth Engine 안내](../scripts/earth_engine/README.md)를 따른다. CSV 시간대는 반드시 `Asia/Seoul`이어야 하며 UTC 일평균을 날짜만 바꿔 쓸 수 없다.

```powershell
.\.venv-policy\Scripts\python.exe -m clicomap.pipeline weather clicomap/data/processed/era5_daily_csv/era5_sgg_daily_kst_2018-01_2025-12.csv
```

여러 CSV를 명령 뒤에 나열한다. 파일 목록 전체가 하나의 새 기상 패널이 되므로, 이후 추가 월 적재 시 기존 월 파일도 함께 넘긴다. 중복 키, 알 수 없는 코드, 잘못된 시간대는 거부한다. 유효시간 부족·물리적 범위 밖 값은 학습에서 제외한다.

통합 CSV와 그 안에 포함된 월별 CSV를 함께 넘기지 않는다. `weather_quality.json`에는 입력 해시·범위·유효 행이, `panel_quality.json`에는 PM·기상별 제외 행과 연도/지역/지역×연도 커버리지가 저장된다. PM 결측·비유한 값, 품질 불량 기상은 학습에서 제외하며 0으로 채우지 않는다.

ASOS는 [기상청 시간자료](https://data.kma.go.kr/data/grnd/selectAsosRltmList.do?pgmNo=36)의 기온·습도·현지기압·풍속·풍향·강수와 QC, 관측소 좌표가 필요하다. 지점정보를 [좌표 양식](../examples/asos_stations.template.csv)에 넣는다.

```powershell
.\.venv-policy\Scripts\python.exe -m clicomap.pipeline asos --stations asos_stations.csv asos_hourly_2024.csv
.\.venv-policy\Scripts\python.exe -m clicomap.pipeline asos --stations asos_stations.csv --daily-rain asos_daily_2024.csv asos_hourly_2024.csv
```

ASOS는 150km 이내 최근접 3개 지점을 거리 역제곱 가중하며 `is_interpolated=True`로 표시한다. 풍향은 도(degree) 단위이며 U/V로 변환해 평균한다. PBLH는 비워 두고 기준선에서 제외한다. 강수 빈칸은 0으로 추정하지 않는다. 겨울철 시간강수의 누락 때문에 일누적이 불완전하면 공식 일강수 자료 보완이 필요하다. ASOS 원본의 월 경계 00시를 잃지 않도록 전 기간 파일을 함께 넘긴다. 지점 이전 이력은 별도 메타데이터 검토가 필요하다.

공식 일강수 보완 CSV는 `지점,일시,일강수량(mm)` 열과 `YYYY-MM-DD` 날짜가 필요하다. 명시된 0은 무강수로 받아들이지만 빈칸은 미확인으로 남긴다. 실제 다운로드 파일 수령 전이며 자동 테스트로 계산과 결측 처리만 검증했다. 풍향 단위 참고: [기상청 설명](https://bd.kma.go.kr/contest/faq_view.do).

## 정책 자료와 학습

[정책 CSV 양식](../examples/policy_registry.template.csv)에 실제 실적을 채운다. `policy_type`은 `ev_transition`/`industrial_control`만 허용한다. 전기차 단위는 `vehicles`, 사업장은 `tonnes_per_year` 또는 `percent_reduction`이다. 사업장 식별자·물질·근거 파일도 함께 기록한다. 자격 확인 없이 공고 예산을 실제 감축으로 적지 않는다.

사업장 행은 `facility_id,pollutant`도 필수다. 굴뚝 먼지 `dust`를 `PM2.5`로 바꾸어 적지 않는다. 실적 0인 행은 보존하되 정책 진단의 처리집단에서 제외한다.

```powershell
.\.venv-policy\Scripts\python.exe -m clicomap.pipeline policies policy_registry.csv
.\.venv-policy\Scripts\python.exe -m clicomap.pipeline panel
.\.venv-policy\Scripts\python.exe -m clicomap.pipeline train --test-year 2025
.\.venv-policy\Scripts\python.exe -m clicomap.pipeline diagnose-policy --policy-type ev_transition
```

기준선은 시군구 고정효과 + 기상 + 연간 주기·추세·주말 선형회귀다. 표준화와 시군구 절편은 학습 데이터에서만 구하고, 보류 연도·보류 지역에서 RMSE/MAE와 시군구·월 계절평균 기준모델을 비교한다. 실제 기상을 사용한 보류연도 검증은 **기상 조건부 사후 예측**이며 미래 기상 예보 성능이 아니다. 모델·검증 보고서·예측은 `clicomap/data/models/baseline/`에 저장된다. 현재 CAPSS·차량·국외 유입을 합친 완성형 예측모델은 후속 단계다.

`train`은 기상 없는 지역/달력 모형·전일 지속성의 같은 행 비교, 직전 2개 연도의 순차 보류, 수도권과 중심점 30km 완충 지역을 제외한 검증도 실행한다. `validation_by_group.json`은 시군구·계절·월·학습 90분위 이상 고농도·관측 희소 집단의 결과다. 예측 파일의 음수·개별 기상 범위 이탈·미학습 지역 플래그는 별도 저장하며 원시 점수에서 제외하지 않는다. 모델 JSON을 다시 사용할 때는 `ForecastBaseline.from_artifact(...)`와 `predict_diagnostics(...)`를 사용한다. 기본 `predict(...)`도 결측/무한대 입력을 거부하고 음수/기상 범위 이탈을 경고한다. 플래그 통과는 서비스 정확도 승인과 다르다.

실제 산출물 독립 재검사(학습/관측 파일 변경 없음):

```powershell
.\.venv-policy\Scripts\python.exe scripts/check_era5_baseline.py --check-raw-event --output clicomap/data/models/baseline/independent_check.json
```

저장 모델 재로딩·직접 RMSE/MAE 계산·출처 해시, 계절 대표일 공간 가중치, 산불 기간의 큰 오차 사례 원본 집계를 확인한다. `--check-raw-event`는 이 프로젝트의 2025-03-26 안동 원본이 있을 때 사용한다. JSON을 다시 저장하려는 경우에만 `--output`을 지정한다. 검사 통과와 모델 운영 승인은 별개다.

정책 진단은 공통 시행월 한 집단만 지원하며, 월별 유효일 20일 이상, 실제 실적 근거가 있는 자료에서 두 방향 고정효과 이벤트 스터디·사전기간 위약 시점·비처리 지역 위약 대상 진단을 저장한다. 시행월이 여러 개면 오류를 내어 부적절한 통합 TWFE를 막는다. 파급을 받은 비교군, 정책 선택 편의, 연속 강도 효과는 추가 연구 설계가 필요하므로 결과는 자동으로 검증 완료로 승격되지 않는다.

## 시나리오 사용과 해석

앱의 “시나리오”에서 정책 종류·복수 시군구·기간·감축률·적용 배출 비중·실현율을 설정한다. CAPSS 도로이동 부문을 전기차 후보 배출로, 에너지산업/제조업 연소/생산공정을 사업장 후보 배출로 사용한다. **사업장 후보 부문 합계는 TMS 대상 사업장의 실제 배출량이 아니다.** 적용 비중을 근거로 설정해야 하며, 전기차도 비배기·발전소 간접 배출효과까지 제거하지 않는다.

가중치는 `W[배출 지역, 수용 지역]`, 파급 계산은 `W.T @ Δ배출`이다. 자기 가중치는 0이고 주변 가중치 합은 1(고립 지역 0)이다. 풍향·풍속이 없으면 거리·인접성으로 대체한다. 이 정규화는 거리 영향지표의 정의이며 대기 질량보존·화학반응 모델이 아니다.

감응계수 미입력 시 PM 변화는 빈칸이다. 감응계수를 가정하면 직접/파급/합계 ΔPM과 낮음·기준·높음 가정 범위를 표시한다. 이 범위는 통계적 신뢰구간이 아니다. 원격 기상·정책 실적을 확보해도 자동으로 `assumption_only` 상태가 바뀌지는 않는다.

2026-09-09부터 [지역형 IAM 비교](IAM_POLICY_ADAPTATION.md)를 사용한다. 기준/정책 경로에 독립적인 전체 정책 패키지를 넣으며, 유지할 정책은 양쪽에 같은 내용으로 등록한다. 기준연도 이전/당해 연도에 가동된 정책은 이미 재고에 포함될 수 있어 새 감축 입력을 거부한다. 평가일은 CAPSS 다음 연도부터 5년 이내로 설정한다.

전기차/저감시설 유지형과 사업장 임시 가동제한을 구분하고, 가동 지연·확대 기간·영향 물질을 지정한다. 같은 패키지의 동일 정책은 중복으로 거부하고 다른 중첩 조치는 남은 배출에 곱하는 가정이다. 공통 활동·잔여 배출계수 연 증감률은 사용자가 명시한 외생 가정이다.

'기간별 변화' 탭에서 '기간별 변화 계산하기'를 켜면 최대 366일의 날짜별 기상으로 재계산하고 평가일의 월별 평균을 저장한다. 결측 바람은 해당 날짜에 거리 대체로 표시한다. 일부 월만 선택하면 부분기간 평균이다. 배출량은 연간 상당률(t/년)이며 기간 질량(t)은 365/366일 균등 배분 가정이다. 외부 동아시아 조건은 양쪽에 공유하는 미추정 메타데이터이며 국외 기여량이나 경계장을 계산한 것은 아니다. 최신 화면 사용법은 [UI 안내](UI_GUIDE.md)를 참고한다.

## 검증

```powershell
.\.venv-policy\Scripts\python.exe -m pytest -q
node --check scripts/earth_engine/export_era5_sgg_daily.js
```

단위·결측·중복·풍향 방향·범위·정책 시점·학습 누출과 Streamlit 정책 추가 흐름을 검사한다. 계산 검증용 합성 자료는 테스트 안에만 존재하며 실제 학습 패널이나 UI에 적재하지 않는다.

참고: [ERA5 변수·시간 누적 정의](https://developers.google.com/earth-engine/datasets/catalog/ECMWF_ERA5_HOURLY), [EE 업로드 형식](https://developers.google.com/earth-engine/guides/table_upload), [회귀의 이원 클러스터 공분산](https://www.statsmodels.org/stable/generated/statsmodels.stats.sandwich_covariance.cov_cluster_2groups.html).

## 추가 비선형 모델 검증 (2026-09-13)

기존 OLS와 표준 패널은 보존하며, 새 데이터는 `clicomap/data/processed/model_improvement/`, 선택 모델은 `clicomap/data/models/improvement_v4/`에 둔다. 2025 RMSE 5.286, 첫 2026년 1~2월 RMSE 6.292이지만 극단 산불·권역 전이·새 계절 검증은 부족하다. 정책/운영 승인은 하지 않았다.

`python scripts/check_improved_model.py`는 새 학습 없이 저장 모델·예측·해시·오차를 재계산한다. 개발/새 보류 평가를 다시 실행하는 것과 구별한다. 보류평가 접근 표시를 지워 독립성을 초기화하면 안 된다. 수집·재현 명령과 상세 기준은 [추가 데이터와 모델 개선 보고서](MODEL_IMPROVEMENT_2026-09-13.md)를 참고한다.

## GFAS 전 기간 수집·검수 완료 (2026-09-13 15:21 KST)

UTC 2018-01-01~2025-12-03의 96개월 원본과 지역 배출량 723,500행, D+2 지역·주변·광역·풍상 특징 730,500행을 생성·검수했다. 원자료 범위 밖 7,000행만 결측이며, `model_gfas.require_ready()`와 전 행 면적 재계산·96개 공간 표본·전 지구 원본 대조를 통과했다. [최종 검수와 산출물](GFAS_COLLECTION_VERIFICATION_2026-09-13.md)을 참고한다.

최종 특징은 `clicomap/data/processed/gfas_v12/features_v1/gfas_historic_lagged.parquet`, 자료 완료 상태는 `clicomap/data/processed/gfas_v12/audit_v2/completion_status.json`이다. 이후 지역·공간 후보 비교 학습도 완료했다. 지역 후보가 개발 기준에서 선택됐지만 2025 전체·산불 예측은 v4와 동일해 기본 v4를 유지한다. 연구 모델·상세 비교·재현 검사는 `clicomap/data/models/improvement_gfas_v1/`에 보존했다. [비교 결과](GFAS_MODEL_COMPARISON_2026-09-13.md), [고정 절차](GFAS_MODEL_NEXT_STEP_2026-09-13.md)를 참고한다. 전체 테스트 115개 통과 이력에 이어 모델 관련 19개 재검사도 통과했다.

```powershell
# 저장된 비교·예측 재현 검사. 학습이나 2026 정답 접근 없음
.\.venv-policy\Scripts\python.exe scripts/check_gfas_model.py
```

## 예측구간 모델과 정답 없는 추론 (2026-09-13 후속)

`prediction_intervals_v1`은 2018~2023 점모형 학습·2024 구간 보정·2025 진단을 마친 별도 연구 모델이다. 명목 90%/95% 구간의 전체 포함률은 88.97%/94.62%, 고농도 포함률은 65.19%/74.89%다. 기본 v4·UI를 대체하지 않으며 실제 기상예보 성능으로 해석하지 않는다. [전체 결과·특징 계약·우선순위](PREDICTION_MODEL_2026-09-13.md)를 확인한다.

```powershell
# 이미 생성된 55개 특징을 입력. 정답 pm25·training_eligible은 필요 없음
.\.venv-policy\Scripts\python.exe -m clicomap.pipeline.prediction_intervals `
  --bundle clicomap/data/models/prediction_intervals_v1 `
  --features clicomap/data/models/prediction_intervals_v1/example_features_2025_03_26.parquet `
  --output clicomap/data/models/prediction_intervals_v1/my_predictions.csv

# 모델·보정·예측·전체/고농도/산불 포함률의 별도 산술 검사
.\.venv-policy\Scripts\python.exe scripts/check_prediction_intervals.py
```

기존 출력 파일은 덮어쓰지 않는다. 입력은 고정 모델과 같은 과거 PM/기상/시간대/화점 특징을 가진 CSV 또는 Parquet다. 원자료를 위 명령에 직접 넣지 않는다. 필수 기상 결측 행은 빈 예측과 `unavailable_weather` 상태로 남고, 과거 특징 결측은 개수를 기록한다. 날짜는 보정 종료일 2024-12-31 이후여야 한다.

`python -m clicomap.pipeline.model_intervals`는 실제 학습 명령이며 **이미 완료한 기본 실험 폴더는 재실행을 거부**한다. 필요할 때만 `--output-dir clicomap/data/models/명시적_새버전`으로 새 실험을 만든다. 기존 모델에 재학습 후 이전 보정값을 붙이면 안 된다. 새 모델에는 새 시간 분할과 보정이 필요하다.
