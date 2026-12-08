# 데이터 준비

| 자료 | 관리 방식 |
| --- | --- |
| 기본 실행 자료 | 시군구 경계, 정책별 공개 근거 요약, 소규모 가공 자료와 테스트 예시는 저장소에서 버전 관리합니다. |
| 선택형 대용량 산출물 | 과거 PM₂.₅ 재현 원장, 재무·코호트 검증 기록과 Timestral 연구용 집계는 [데이터 등록표](../data/external_artifacts.json)의 버전과 SHA-256으로 관리합니다. |
| 원자료와 빌드 산출물 | 에어코리아·CAPSS·기상 원자료, 가공 패널과 학습 모델은 원기관에서 받거나 전용 자료 저장소 및 로컬 사본으로 관리합니다. |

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
