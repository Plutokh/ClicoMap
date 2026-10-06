# 현재 모델의 실사례 적용 진단

2026-09-24. 앱의 모델·기본계수·원본을 수정하지 않고 기존 호출 경로를 실행했다.
검증 대상 모델 코드 기준은 `2930045`, 개별 입력·코드 해시는 `source_lineage.json`에 기록한다.

| 파일 | 범위와 해석 |
|---|---|
| `namjeju_annual_scenarios.csv` | 2개 기준연도 × 2개 물질 × 2개 활동량 조건 × 5개 대상 비중 = 40행. 독립 사례 40건이 아님 |
| `namjeju_monthly_scenarios.csv` | 2014 조치 이정표 3개와 2015의 월별 결과 96행. 실제 가동일 미확인 |
| `outcome_fitted_shares_NOT_VALIDATION.csv` | 결과를 맞추려면 필요한 역산 대상 비중. 검증·교정계수로 사용 금지 |
| `temporal_allocation_diagnostic.csv` | 실제 2015 연간 총량을 미리 준 시간 배분 진단. 예측 성능이 아님 |
| `overlap_stress.json` | 실제 재고에 가상의 대책 2개를 넣은 중첩 실험. 두 정책이 실제 시행됐다는 뜻이 아님 |
| `coal17_schedule_replay.csv` | 논문의 추정 연간 재고를 2017년 6월 일정에 넣은 배출 계산. 관측 감축량과 PM2.5 계산은 미확보/null |
| `case_eligibility.csv` | 기존 23사례 + 남제주 1건의 현재 농도곡선 지원 범위 판정. 거부는 정확도 오차가 아님 |
| `curve_interpolation_replay.csv` | 17수용지역 × 3보류 감축률. 동일 공개 축약모형과의 보간 일치, 실사례 정확도가 아님 |
| `forecast_2025_diagnostics.csv` | 내부 농도 연구모형의 재사용 2025 자료 진단. 계절·급등·고농도 집단은 서로 겹침 |
| `forecast_saved_examples_replay.csv` | 기존에 선택된 과거 7개 입력에 저장모형 재실행. 대표표본이나 독립 검증 아님 |
| `experiment_design.json` | 가정, 실제/가상 입력 구분, 누출 방지 및 해석 계약 |
| `source_lineage.json`, `manifest.json` | 입력·모델 코드 및 출력 CSV/JSON 해시 |
| `replay.ipynb`, `model_case_comparison.png` | 실행 결과를 보존한 검토 노트북과 비교 그림 |

## 실행

```powershell
.venv-policy/Scripts/python.exe scripts/research/audit_model_real_cases.py
.venv-policy/Scripts/python.exe -m pytest tests/test_model_case_audit.py -q
```

로컬에 기존 정책사례 자료집, 남제주 재현 자료, 연구 반응곡선과 2025년 동결 농도모형·입력·예측 파일이 필요하다.
입력 파일 위치는 `source_lineage.json`에 있다. 원본과 모델 파일은 Git 제외 상태로 별도 보존한다.
새 환경에서 원본 없이 숫자를 만들어 대신하지 않는다. 실행에는 pandas/numpy와 기존 모델 의존성이 필요하며,
노트북 그림에는 matplotlib가 추가로 필요하다. 실행은 네트워크·API·재학습을 사용하지 않는다.

## 중요한 경계

연구 어댑터는 발전소 배출만 격리해 지역형 계산기의 질량 식에 넣는다. `isolated_source_cohort`는 실제 시군구가 아니다.
기존 엔진의 CAPSS 라벨을 출처로 전용하지 않았으며, 공간 전파와 농도 효과는 계산하지 않는다.
2015년 실제 발전량으로 보정한 결과는 사후 조건부 재현이다. 관측 결과를 보고 계수를 맞춘 뒤 정확도로 보고하지 않는다.
해외 계수는 국내 기본값으로 넣지 않았다. `approved_for_model=false`를 유지한다.
