# 데이터 준비

| 자료 | 관리 방식 |
| --- | --- |
| 기본 실행 자료 | 시군구 경계, 정책별 공개 근거 요약, 소규모 가공 자료와 테스트 예시는 저장소에서 버전 관리합니다. |
| 선택형 대용량 산출물 | 과거 PM₂.₅ 재현 원장, 재무·코호트 검증 기록과 Timestral 연구용 집계는 [데이터 등록표](../data/external_artifacts.json)의 버전과 SHA-256으로 관리합니다. |
| 원자료와 빌드 산출물 | 에어코리아·CAPSS·기상 원자료, 가공 패널과 학습 모델은 원기관에서 받거나 전용 자료 저장소 및 로컬 사본으로 관리합니다. |

## 주요 입력의 출처와 이용 조건

표의 기간은 ClicoMap에서 아래 용도로 연결한 판본입니다. 이용 조건은 2026년 12월 8일 확인한 원기관 표시를 기준으로 하며, 새 판본이나 가공본을 외부에 배포할 때 해당 항목의 조건을 확인합니다.

| 자료와 적용 범위 | 프로젝트에서 사용하는 값 | 출처 및 이용 조건 |
| --- | --- | --- |
| 에어코리아 확정 측정자료 · 서울 사례 2018년 1월 13~18일 | 측정소별 시간 PM₂.₅를 유효 관측 18시간 이상인 날짜만 일평균으로 집계합니다. | 공공데이터포털 확정 측정자료 항목은 공공누리 제3유형(출처표시·변경금지)으로 표시합니다. 원자료 내려받기와 가공본의 외부 재배포는 해당 판본의 조건을 확인합니다. [확정 자료 조회](https://www.airkorea.or.kr/web/last_amb_hour_data) · [이용허락 표시](https://www.data.go.kr/data/15122830/fileData.do) |
| CAPSS 배출량 · 2020년 교정본과 2023년 통합 원장 | 시군구·부문별 연간 배출량의 보고값 소계를 t/년으로 환산합니다. 누락과 미배분 항목도 보존합니다. | 정보센터가 권리를 전부 보유한 자료는 출처를 밝혀 이용합니다. 별도 권리 표시가 있는 첨부에는 해당 조건을 적용합니다. [2020년 출처와 교정](CAPSS_INPUT_CORRECTION_2026-10-27.md) · [2023년 입력 기록](../data/integrated_inventory/2026-10-27/manifest.json) · [정보센터 저작권 정책](https://capss.air.go.kr/contents/view.do?contentsId=24&menuId=76) |
| Copernicus CDS ERA5 · 2019년 12월~2025년 1월 중 확보한 14개월의 기상 배경 | 0.25° 재분석 격자를 시군구 면적으로 가중하고, KST 기준으로 풍속·기온·강수 등을 집계합니다. | 데이터셋은 CC-BY로 표시합니다. 배포 시 데이터셋 인용·출처와 가공 사실을 표시합니다. [집계 방법과 실제 확보 월](WEATHER_CLOCK_2026-10-26.md) · [CDS 데이터셋 및 이용 조건](https://cds.climate.copernicus.eu/datasets/reanalysis-era5-single-levels?tab=download) |
| SGIS 행정구역 경계 · 2025년 6월 30일 기준 지도 | 2차 배포 TopoJSON을 프로젝트 시군구 코드와 연결하고 지도 표시용으로 단순화합니다. | 공공데이터포털 공식 항목은 이용허락 제한 없음으로 표시합니다. 프로젝트는 공식 제공처와 실제 사용한 2차 파일을 함께 기록합니다. 2차 파일의 별도 권리 표시는 개별 확인이 필요합니다. [공식 항목](https://www.data.go.kr/data/15129688/fileData.do) · [경계 변환과 원본 SHA-256](../scripts/research/prepare_display_boundaries.py) · [SGIS 저작권 정책](https://sgis.mods.go.kr/jsp/member/copyright.jsp) |
| 한국환경연구원 서울 차량 2부제 모의 · 2018년 1월 13~18일 | 보고서 표 2-54·2-57의 수치로 기준 모의와 모의 변화량을 구성합니다. 차량 운행·배출 감소율 50%는 모의에 사용한 가정입니다. | 원문 PDF의 별도 재배포 조건은 확인되지 않았습니다. 검증 안내에는 표 번호와 출처, 공통 지역 집계 방법을 표시합니다. [연구 보고서](https://www.kei.re.kr/elibList.es?act=view&c_id=721890&elibName=researchreport&mid=a10101050000) · [공식 조치 기록](https://www.korea.kr/briefing/policyBriefingView.do?newsId=156248427) · [검증 범위](MODEL_VERIFICATION.md#2-서울-차량-2부제--모의와-실제-관측-대조) |

README의 VOC 사용량·함유량·공기배출분율은 재현 가능한 예시 입력입니다. 실제 사업보고서 PDF는 해당 문서의 권리와 공개 범위를 확인한 경우에만 예시로 공유합니다. [VOC 예시와 대입식](MODEL_VERIFICATION.md)

## 선택형 산출물 복원

저장소 루트에서 실행합니다. 기본 대화나 VOC 데모에는 선택형 산출물 설치가 필요하지 않습니다. 과거 PM₂.₅ 보완·v4 재현이나 연구 검증을 실행할 때 해당 자료를 준비합니다.

```text
python scripts/fetch_external_data.py --list
python scripts/fetch_external_data.py --group historical-replay
python scripts/fetch_external_data.py --group research-audits
python scripts/fetch_external_data.py --check
```

스크립트는 이전 배포 커밋이 로컬 Git에 있으면 해당 내용을 읽습니다. 얕은 체크아웃에서 그 커밋이 없으면 등록된 GitHub 원본에 접근합니다. 접근 권한이 필요한 저장소에서는 인증된 Git으로 기존 이력을 가져온 뒤 실행합니다. `--offline`을 붙이면 Git 이력만 사용합니다. 받은 파일은 크기와 SHA-256을 검증한 뒤 등록표의 상대 경로에 저장합니다. 파일이 이미 있고 검증을 통과하면 그대로 사용합니다. 내용이 다른 파일은 덮어쓰지 않으므로 로컬 사본을 별도로 보관한 뒤 복원합니다.

이전 배포본의 데이터는 버전 재현을 위해 Git 이력에 남아 있습니다. 최신 코드와 기본 자료만 받을 때는 `git clone --depth 1 https://github.com/Plutokh/ClicoMap.git`을 사용합니다. 전체 검증을 실행할 때는 선택형 산출물과 검사에서 사용하는 원자료를 준비합니다.

## 원자료와 가공 자료 연결

공유 디스크나 로컬 데이터 폴더를 이용할 때 데이터 로더가 지원하는 입력 루트는 `CLICOMAP_DATA_ROOT`, 출력 루트는 `CLICOMAP_OUTPUT_ROOT`로 지정합니다. 입력 루트는 기본 `clicomap/data` 아래와 같은 폴더 구조를 사용하며 출력 루트는 입력 루트 밖에 둡니다. 아래 예시의 경로는 저장소 루트에서 해석됩니다.

```powershell
$env:CLICOMAP_DATA_ROOT = 'local-data'
$env:CLICOMAP_OUTPUT_ROOT = 'tmp/local-output'
```

[원자료 수집·가공](LOCAL_PIPELINE.md) · [새 환경 설정](GITHUB_HANDOFF.md)

새 대형 산출물은 먼저 원기관 URL이나 별도 보관 위치, 자료 버전, 상대 경로, 크기와 SHA-256을 기록합니다. 검증에 필요한 작은 근거표는 저장소에 두고, 원본이나 대형 산출물을 필요할 때 가져오도록 관리합니다.
