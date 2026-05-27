# Expected Sign 사후 충전 프로토콜

> **목적**: variable_catalog 의 `expected_sign` 컬럼을 학술적으로 정직하게 채우기.
> **시점**: PanelOLS / Stacking 등 모델이 학습된 직후, 검증 가설 평가 전.
> **결정 배경**: 사용자 선택 — 초기 NULL → 학습 후 채우기.

---

## 왜 NULL 로 비워뒀나

`variable_catalog.expected_sign` 컬럼은 PRD v2 KPI 평가에 사용된다:

> 변수 β 신뢰성: 4개 P0 정책변수 중 3개 이상 p < 0.05, **부호 선행연구 일치**

이 KPI 를 학술적으로 정직하게 평가하려면, `expected_sign` 값이 **모델 학습 결과를 본 뒤** 결정되어서는 안 된다. 그러면 학습된 β 부호를 베껴쓰고 "선행연구 부호와 일치!"라고 주장할 수 있기 때문이다 (확증편향).

따라서 두 가지 함정을 모두 피해야 한다:

| 함정 | 결과 |
|---|---|
| 초기 적재 시 expected_sign 미리 박기 | 학습된 β가 자동으로 "일치"하는 자기충족적 검증 |
| 학습 결과 본 후 expected_sign 베껴쓰기 | 학습 결과를 그대로 옮긴 사후 합리화 |

이 프로토콜은 **세 번째 길**을 제시한다:

> 학습 결과를 알기 전에 선행연구 근거를 정리하고, 학습 결과를 본 후 그 근거와 비교한다.

---

## 절차 (3 단계)

### 1단계 — 모델 학습 직후, β 부호 보기 전에 진행

다음 작업을 **β 부호를 보기 전에** 진행한다:

```python
# 1. 변수 목록만 추출 (학습 결과 X)
import duckdb
con = duckdb.connect("clicomap.duckdb")
vars_to_review = con.execute("""
    SELECT var_id, var_name, notes
    FROM variable_catalog
    WHERE expected_sign IS NULL
      AND var_id != 'TGT'
    ORDER BY category, var_id
""").df()
print(vars_to_review.to_string())
```

각 변수에 대해 **DATA.md 와 선행연구 (reference 문헌 11종)** 만 보고 다음 표를 작성한다.
**panel_coefficients 테이블, 모델 결과 출력 등은 보지 않는다.**

```markdown
| var_id | 예상 부호 | 근거 (논문·정책 문서) | 확신도 (1-5) |
|---|---|---|---|
| M1   | -       | PBLH ↓ 일수록 정체로 PM 농축 (대기과학 표준)         | 5 |
| C1   | +       | NOx → NO3- 2차 생성, 충청 NH3 30%↓ 사례         | 5 |
| P1   | +       | 장경수·여준호 (2020): 인구밀도 1%↑ → PM2.5 0.214%↑ | 4 |
| ...  | ...     | ...                                          | ... |
```

확신도가 낮은 변수(1-2)는 NULL 유지하고 "정당화 불가"로 기록.

### 2단계 — 작성한 표를 DB 에 INSERT

```python
# expected_sign 갱신 (학습 결과 보지 않은 상태)
updates = [
    ('M1', '-',     'PBLH ↓ → 정체 → PM 농축 (대기과학 표준)'),
    ('C1', '+',     'NOx → NO3- 2차 생성. 충청 NH3 30%↓ → PM 1.2µg/m³↓ 선례'),
    ('P1', '+',     '장경수·여준호 (2020, 환경정책): 인구밀도 1%↑ → PM2.5 0.214%↑'),
    # ...
]

for var_id, sign, reference in updates:
    con.execute("""
        UPDATE variable_catalog
        SET expected_sign = ?, reference_doi = ?
        WHERE var_id = ?
    """, [sign, reference, var_id])
```

이 시점에 다음을 **타임스탬프와 함께 Git 커밋**한다:
- expected_sign·reference_doi 값
- 1단계에서 작성한 검토 표
- Git commit hash (시점 증명용)

### 3단계 — 그 후 비로소 β 부호 검증

```sql
SELECT
    v.var_id,
    v.var_name,
    v.expected_sign,
    pc.beta,
    SIGN(pc.beta) AS actual_sign,
    pc.p_value,
    CASE
        WHEN v.expected_sign IS NULL THEN 'no_hypothesis'
        WHEN v.expected_sign = 'complex' THEN 'complex'
        WHEN v.expected_sign = '+' AND pc.beta > 0 THEN 'match'
        WHEN v.expected_sign = '-' AND pc.beta < 0 THEN 'match'
        ELSE 'mismatch'
    END AS hypothesis_status
FROM variable_catalog v
JOIN panel_coefficients pc ON v.var_id = pc.var_id
WHERE pc.model_id = 'panel_ols_v1_<날짜>'
ORDER BY v.category, v.var_id;
```

**KPI 평가**:
> P0 정책변수 중 hypothesis_status = 'match' 이고 p_value < 0.05 인 변수의 개수가 3 이상인가?

`mismatch` 가 나오면 그것 자체가 **학술적으로 흥미로운 발견**이다. 발표 시 정직하게 보고하고 해석을 시도한다. 예: "선행연구는 +로 예상했으나 우리 데이터에서 -로 추정된 이유는 ..."

---

## 정직성 보장 장치

이 프로토콜이 정직하게 운영되었음을 증명하기 위해 다음을 **Git 이력으로 추적**한다:

1. **expected_sign 채우는 커밋과 모델 학습 커밋의 시간 순서**
   - `git log --all --oneline --date=iso` 으로 시간순 확인 가능
   - 모델 학습 → 1단계 검토표 작성 → 2단계 UPDATE → 3단계 검증 순서가 명확해야 함
2. **1단계 검토표는 별도 파일로 보존** (`docs/expected_sign_review_<date>.md`)
3. **모델 학습 결과 출력은 1단계 검토 끝나기 전에 보지 않은 것을 자기 선언**
   - Pull Request 설명에 명시
   - 부정직했을 경우 학술적 가치 자체가 무너지므로 자기 신뢰 시스템

---

## TODO 체크리스트 (학습 시점이 오면 사용)

- [ ] PanelOLS 학습 완료, panel_coefficients 테이블 적재됨
- [ ] **이 시점에 panel_coefficients 조회하지 않음 (확증편향 차단)**
- [ ] 1단계: variable_catalog 에서 var_id·var_name·notes 만 추출
- [ ] 1단계: 선행연구 검토 표 작성 → `docs/expected_sign_review_<YYYYMMDD>.md` 저장
- [ ] 2단계: UPDATE 쿼리 실행 → expected_sign·reference_doi 채움
- [ ] Git 커밋: 검토 표 + UPDATE 쿼리 (panel_coefficients 결과는 포함 X)
- [ ] 3단계: 비로소 panel_coefficients 와 JOIN 해서 hypothesis_status 평가
- [ ] KPI 보고: match/mismatch/no_hypothesis 개수, P0 P-value 통과율
- [ ] 발표 자료: mismatch 케이스 정직 보고 + 학술적 해석

---

## 변수별 1단계 검토 예시 (참고용 — 실제 작성 시 별도 파일)

> ⚠️ 아래는 **예시일 뿐**. 실제 검토는 모델 학습 후 별도 진행.
> 절대 이 표를 그대로 expected_sign 에 박지 말 것 (그러면 NULL 정책 의미 없음).

```markdown
| var_id | 검토 일자  | 예상 부호 | 근거                                            | 확신도 | 비고             |
|--------|------------|-----------|-------------------------------------------------|--------|------------------|
| M1     | 2026-XX-XX | -         | PBLH ↓ → 혼합층 축소 → PM 농축 (대기과학 표준)  | 5      | -                |
| M2     | 2026-XX-XX | NULL      | 풍속은 정체 해소(-) vs LRTT 동반(+) 양방향      | 2      | complex 로 표기  |
| M3     | 2026-XX-XX | -         | 강수 → wet deposition (표준 메커니즘)           | 5      | -                |
| C1     | 2026-XX-XX | +         | NOx → NO3- 2차 생성. 충청 NH3 사례 등           | 4      | -                |
| P1     | 2026-XX-XX | +         | 장경수·여준호 (2020)                            | 4      | 한국 패널분석 선례 |
| P6     | 2026-XX-XX | -         | 녹지피복 ↑ → PM ↓ (다수 연구 일치)              | 3      | 효과 크기 불확실 |
```
