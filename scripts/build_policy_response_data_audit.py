"""Execute an inspectable notebook, then write the acquisition decision report."""
import contextlib, io, json, sys
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
sys.stdout.reconfigure(encoding='utf-8')
OUT=ROOT/'clicomap/data/processed/lassocmaq_pilot_v1'
OUT.mkdir(parents=True,exist_ok=True)
namespace={'ROOT':ROOT}
sources=[
    "import json, hashlib\nimport pandas as pd\nfrom scripts.audit_lassocmaq_pilot import audit\nfrom scripts.extract_kosae_2017_response_reference import main as extract_reference",
    "receipts = [json.loads(p.read_text(encoding='utf-8')) for p in (ROOT/'clicomap/data/raw/policy_response_sources_v1').glob('*.source.json')]\nfor r in receipts:\n    if r.get('downloaded'):\n        assert hashlib.sha256((ROOT/r['local_file']).read_bytes()).hexdigest() == r['sha256']\nprint('Source receipts:', len(receipts), 'downloaded:', sum(r.get('downloaded', False) for r in receipts))",
    "extract_reference()\nlegacy = pd.read_csv(ROOT/'clicomap/data/processed/policy_response_sources_v1/kosae_2017_table5_reference.csv')\nassert len(legacy)==75 and not legacy.duplicated(['species','source_class','period']).any()\nassert not legacy['operational_use'].any()\nprint('Literature cells:',len(legacy),'operational use: false')",
    "result = audit()",
    "design = json.loads((ROOT/'examples/policy_response_mvp_v1.json').read_text(encoding='utf-8'))\nassert design['source_region_id'] is None\nassert not any(design['deployment'][k] for k in ['response_data_acquired','response_fitted','response_validated','causal_effect_validated'])\nprint('Original municipality/NOx/annual deployment remains disabled.')",
]
cells=[dict(cell_type='markdown',metadata={},source=[
    '# 국내 정책 반응 자료 확보·검수\n',
    '충남 Industry 기준/10%의 공개 축약모형 출력 검수. 원 CMAQ 검증이나 실제 정책효과 정확도를 측정하는 노트북이 아니다.\n',
    '프로젝트 루트에서 실행하며 계산 코드는 scripts/audit_lassocmaq_pilot.py에서 확인할 수 있다.'])]
for i,source in enumerate(sources,1):
    stream=io.StringIO()
    with contextlib.redirect_stdout(stream):exec(compile(source,f'cell_{i}','exec'),namespace)
    cells.append(dict(cell_type='code',metadata={},source=source.splitlines(keepends=True),execution_count=i,
        outputs=[dict(output_type='stream',name='stdout',text=stream.getvalue().splitlines(keepends=True))]))
    print(stream.getvalue())
notebook=dict(nbformat=4,nbformat_minor=5,metadata=dict(kernelspec=dict(display_name='Python 3',language='python',name='python3')),cells=cells)
for i,c in enumerate(cells):c['id']=f'policy-response-audit-{i}'
(ROOT/'docs/POLICY_RESPONSE_DATA_AUDIT_2026-09-13.ipynb').write_text(json.dumps(notebook,ensure_ascii=False,indent=2),encoding='utf-8')
r=namespace['result']
report=f'''# 국내 감축 실험자료 확보·검수 — 1차 수집 이력

> 후속 갱신: 사용자 지시로 외부 연락·자료 요청 경로를 사용하지 않는다. 공개 지도에서 격자를 자체 복원한 후속 결과는 `POLICY_RESPONSE_SELF_CONTAINED_2026-09-13.md`와 `lassocmaq_pilot_v2`를 따른다. 아래 누락 판정은1차 수집 당시의 이력이다.

2026-09-13 · 공개 자료 접근 및 실제 출력 다운로드 완료 · 지역별 운영계수 확정은 보류

## 결론

**국내 연구의 실제 수치 자료를 확보했다. 다만 원래 설계한 시군구·제조업 연소·NOx 단독·완전한 연평균 모델의 지역과 계수를 확정할 수준은 아니다.**

이번에 찾은 [LassoCMAQ 공개 도구](http://220.70.0.234:8080/)에서 기준과 **충청남도 Industry 10% 감축**을 직접 실행하고 RDS 출력 두 개를 저장했다. 이는 국내 CMAQ 실험으로 학습한 축약모형의 출력이며, 원 CMAQ 실험 파일 또는 실제 정책 개입의 관측효과가 아니다. [연구 원문](https://eartharxiv.org/repository/view/12418/)

첫 **자료 검토용 시범 배출지역은 충청남도**, 조절 대상은 서버의 Industry 부문으로 기록했다. 효과가 큰 지역을 사후 선택한 것이 아니며, 이 선택은 최종 제품 지원지역 확정과 다르다. 기존 시군구·NOx 설계와 별도의 광역·복합물질 후보로 관리한다.

## 실제 확보한 것

| 자료 | 실제 확보 내용 | 사용할 수 있는 범위 |
| --- | --- | --- |
| LassoCMAQ 기준 RDS | 5,494격자 ×24시간 ×123일; 16,218,288값 | 4개월 조건의 기준 모형 수치 |
| 충남 Industry 10% RDS | 같은 형태의 16,218,288값 | 같은 공개 축약모형의 기준 대비 반응 |
| 실행 입력 CSV | 17지역 ×7부문=119입력; 충남 Industry 1→0.9만 변경 | 실행된 시나리오 확인 |
| 2017 수도권 논문 Table 5 | 5물질 ×3오염원 ×5기간=75개 공표 셀 | 문헌 참조·부호 검수; 현대 지역계수로 전용 불가 |
| 연구 자료 접근 원장 | 원문·저장소·공개 서버 응답, 시각, SHA256 | 재현 가능한 출처 감사 |

저장 위치: `clicomap/data/raw/lassocmaq_pilot_v1/`, `clicomap/data/raw/policy_response_sources_v1/`.
파생 결과: `clicomap/data/processed/lassocmaq_pilot_v1/grid_response_r00_r10.csv`와 `audit.json`.

## 수치 검수 결과와 해석

두 RDS 모두 결측·비유한값·음의 PM2.5가 없으며 shape, 원본 해시, 시나리오 119입력을 검수했다. 출력값과 파일 해시가 서로 달라 기준파일을 감축결과로 중복 저장한 경우가 아니다. 기준 전체 격자 평균은 **{r['shape_checks'][0]['all_grid_time_mean_ug_m3']:.6f}µg/m³**로, 웹 화면의 반올림 표시 12.2와 일치한다.

충남 Industry 10% 감축 시 **전체 출력 격자 평균 변화는 {r['all_grid_mean_delta_ug_m3']:.6f}µg/m³**, 격자별 평균 변화는 {r['grid_delta_min_ug_m3']:.6f}~{r['grid_delta_max_ug_m3']:.6f}µg/m³다. 감소 {r['grid_count_decrease']:,}격자, 증가 {r['grid_count_increase']:,}격자, 수치적으로 동일 {r['grid_count_unchanged']:,}격자다(동일 판정 ±1e-10).

**이 전체 격자 평균을 ‘충남 평균’이나 ‘전국 육지 평균’으로 사용하면 안 된다.** 수용지역 마스크 없이 출력 전 영역을 같은 비중으로 평균한 진단값이다. 해역·국외 포함 여부도 좌표 대조 전에는 확정하지 않는다. 격자별 최소~최대는 공간적 반응 범위이며 95% 신뢰구간이 아니다.

CSV의 secant 열은 각 격자의 `ΔC/10`으로, 이번 **0→10% 감축의 1%p당 평균 변화량**이다. 감축률에 따른 국소 미분계수, 임의 구간의 보간 모델, NOx 1톤당 계수로 사용하지 않는다. ΔC 부호는 대안-기준이며 음수는 농도 감소다.

## 운영계수 확정을 막는 구체적인 누락

1. **수용지역 대응표:** RDS에는 `o3=null`, `pm=숫자 배열`만 있으며 격자 좌표·행정구역·면적 가중치가 없다. 배열 순서를 추측해 충남 평균을 만들지 않는다.
2. **입력 물질·부문 대응:** 서버 입력은 Industry 부문 배출 묶음이다. 제조업 연소 NOx 단독, 개별 사업장 또는 굴뚝 저감과 동등하지 않다. 원 배출량·물질별 조절 규칙 없이는 t/년→µg/m³ 계수를 만들지 않는다.
3. **시간·버전 명세:** 논문은 2015 배출재고, 2017 기상, 1·4·7·10월 123일을 명시한다. RDS에 날짜·시간대·모형 버전은 없다. 웹 배포가 논문과 동일한지 확인하고, 4개월 평균을 완전한 연평균으로 표시하지 않는다.
4. **독립 검증:** 원 CMAQ 보류 실험과 5/15/25% 검증을 확보하지 못했다. 공개 축약모형을 반복 실행한 결과를 원 CMAQ 또는 실제 정책효과의 독립 검증이라고 부르지 않는다.
5. **이용 조건:** 논문 CC BY와 서버 출력의 제품 탑재·재배포 허용 조건은 별개다. 로컬 검토용으로 보존하고 공개 서비스 배포 전 확인한다.

따라서 0/10/20/30% 구성·5/15/25% 검증 계획 중 **기준과10%만 확보**했다. 좌표와 부문 정의가 없는 상태에서 나머지 큰 파일을 먼저 늘리기보다 이 두 누락을 먼저 해결한다. 초기 설계 파일과 운영 검증 플래그는 그대로 유지하며, `production_enabled=false`다.

## 다른 국내 자료를 바로 대신 쓰지 않은 이유

| 연구·경로 | 이번 확인 | 판단 |
| --- | --- | --- |
| [CMAQNet](https://github.com/EH-RnC/cmaqnet) / [논문](https://www.nature.com/articles/s41598-025-22388-2) | 공개 코드는 있지만 학습자료·사전학습 모델은 저장소에 없다고 명시; 논문은 별도 요청 경로 안내 | 코드 확보를 반응계수 확보로 간주하지 않음 |
| [2017 수도권 연구](https://www.jekosae.or.kr/_PR/view/?aidx=11433&bidx=860) | 수도권 묶음·점/선/면 오염원, 2013재고·2014 대표4개월; Table5 추출 | 감축 민감도에서 환산한30% 참조값. 충남 산업 NOx 계수로 전용 불가 |
| [2021 배출부문 연구](https://jekosae.or.kr/_PR/view/?aidx=28172&bidx=2537) | 전국 부문별 제거 실험 | 전국 zero-out 기여도를 한 지자체 소폭 감축 반응으로 배분하지 않음 |
| [2026 CMAQ-ML](https://jekosae.or.kr/_PR/view/?aidx=49829&bidx=4474) | 방법·논문 확보 | 지역별 원 감축 번들·가중치 확보로 계산하지 않음 |
| [KORUS-AQ 모델 목록](https://www-air.larc.nasa.gov/cgi-bin/ArcView/korusaq?MODEL=1) / [WRF-Chem 연구](https://online.ucpress.edu/elementa/article/11/1/00096/196273/WRF-Chem-quantification-of-transport-events-and) | 공개 모델 목록 확인. 출판사 HTML 직접 수집403, 브라우징 본문의 데이터 접근 문구 확인 | 관측 비교용 표면 예측 파일 존재만으로 기준/감축 쌍을 확보했다고 보지 않음 |

## 다음 실행 순서

1. 사용자 지시로 [자료 요청 초안](POLICY_RESPONSE_DATA_REQUEST_DRAFT.md)은 사용 중단했다. 공개 지도 응답과 프로젝트 경계를 이용한 자체 복원으로 진행한다. 누구에게도 연락하지 않는다.
2. 자료가 맞으면 **충남 도 단위·Industry 묶음·대표4개월 시범**으로 별도 계약을 확정하고 지역 평균을 계산한다. 원래 시군구·NOx·연평균 범위는 별도 과제로 남긴다.
3. 그 뒤20/30% 구성과5/15/25% 보류 결과, 가능하면 원 CMAQ 비교표를 확보해 반응곡선을 검수한다. 실제 정책 인과효과 검증은 별도 표시한다.
4. 확인된 범위만 사용자 흐름의 지역 선택·기준/A/B·가정 설명·보고에 연결한다. 기존 농도 예측기의 미세 오차 보정은 후순위로 유지한다.

재현: `python -m pip install -r requirements-policy-response.txt` 후 프로젝트 루트에서 `python scripts/build_policy_response_data_audit.py`.
실행된 [검수 노트북](POLICY_RESPONSE_DATA_AUDIT_2026-09-13.ipynb)에 원본 해시·입력·결측·범위·변화량 계산을 보존했다. 온라인 재실행에는 새 브라우저 세션의 다운로드 링크가 필요하며, 저장된 결과의 오프라인 검수는 그대로 재현 가능하다.
'''
(ROOT/'docs/POLICY_RESPONSE_DATA_AUDIT_2026-09-13.md').write_text(report,encoding='utf-8')
pilot_path=ROOT/'examples/lassocmaq_pilot_v1.json'
pilot=json.loads(pilot_path.read_text(encoding='utf-8'))
pilot.update(status=r['status'],acquired_reductions=[0,0.1],
    remaining_acquisition_condition='grid coordinates/order and sector/species mapping must be resolved first',
    regional_coefficients_confirmed=False,grid_secant_available=True)
pilot_path.write_text(json.dumps(pilot,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
receipt=dict(schemaVersion=1,items=[dict(id='domestic-policy-response',title='국내 정책 반응 자료 확보 결과',queries=[dict(
    id='response-audit',source=dict(label='LassoCMAQ 공개 출력 및 수도권 원문 표',
        files=[dict(label='audit.json; RDS 원본 2개 및 입력 119셀 검수'),dict(label='kosae_2017_table5_reference.csv; 75개 문헌 셀')],
        links=[dict(label='LassoCMAQ 연구 원문',url='https://eartharxiv.org/repository/view/12418/'),dict(label='수도권 반응 연구',url='https://www.jekosae.or.kr/_PR/view/?aidx=11433&bidx=860')],
        filters=['충남 Industry 0/10%; 대표4개월; 공개 축약모형 출력'],
        caveats=['격자 좌표·지역 대응표 미확보: 충남 평균으로 해석 불가','NOx 단독·톤당 계수·연평균·신뢰구간·실제 정책 인과효과 검증 아님']),
    columns=['검수 항목','확보','판정'],preview=dict(kind='aggregate',note='이번 수집·검수의 확보 수준. 운영계수 검증 완료를 의미하지 않음.'),
    rows=[{'검수 항목':'기준/10% 출력','확보':'각 16,218,288값','판정':'결측0; 해시·입력 확인'},
          {'검수 항목':'수도권 문헌표','확보':'75셀','판정':'참조 전용'},
          {'검수 항목':'지역별 운영계수','확보':'미확정','판정':'좌표·물질 대응·검증 필요'}])])])
(OUT/'sources_receipt.json').write_text(json.dumps(receipt,ensure_ascii=False,indent=2),encoding='utf-8')
