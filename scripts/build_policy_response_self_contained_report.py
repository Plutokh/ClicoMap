"""Executed notebook and current self-contained policy response pilot report."""
import contextlib,io,json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
sys.stdout.reconfigure(encoding='utf-8')
OUT=ROOT/'clicomap/data/processed/lassocmaq_pilot_v2'
codes=[
    "from pathlib import Path\nimport json, sys\nimport pandas as pd\nROOT = Path.cwd()\nif not (ROOT/'clicomap').is_dir(): ROOT = ROOT.parent\nassert (ROOT/'examples/lassocmaq_pilot_v1.json').exists(), 'Run from project root or docs directory'\nsys.path.insert(0,str(ROOT))\nfrom scripts.build_lassocmaq_geography import build as build_geography\nfrom scripts.build_lassocmaq_response_curve import build as build_curve\nfrom clicomap.scenarios.response_curve import RegionalResponseCurve",
    "geography = build_geography()",
    "bundle = build_curve()",
    "comparison = RegionalResponseCurve(bundle).compare(.1,.3)\nprint(pd.DataFrame(comparison['results'])[['receptor_name','delta_ug_m3','difference_exceeds_design_guard']].to_string(index=False))\nassert all(r['delta_ug_m3']==0 for r in RegionalResponseCurve(bundle).compare(.15,.15)['results'])\nprint('Identical plans: exactly zero; production and causal validation remain disabled.')",
]
cells=[dict(cell_type='markdown',metadata={},source=['# 외부 연락 없는 국내 반응 모델 구축\n','공개 지도 좌표 복원 → 면적 가중 → 기준/6개 감축 → 3개 보류 시나리오 검수 → 같은 기준의 대안 비교.\n','외부 연락 없음. 실제 정책 인과효과 또는 원 CMAQ 독립 검증이 아닌 공개 축약모형 일치도 검수다.'])]
env={}
for i,code in enumerate(codes,1):
    captured=io.StringIO()
    with contextlib.redirect_stdout(captured):exec(compile(code,f'cell_{i}','exec'),env)
    cells.append(dict(cell_type='code',metadata={},execution_count=i,source=code.splitlines(keepends=True),
        outputs=[dict(output_type='stream',name='stdout',text=captured.getvalue().splitlines(keepends=True))]))
    print(captured.getvalue())
for i,c in enumerate(cells):c['id']=f'self-contained-response-{i}'
nb=dict(nbformat=4,nbformat_minor=5,metadata=dict(kernelspec=dict(display_name='Python 3',language='python',name='python3')),cells=cells)
(ROOT/'docs/POLICY_RESPONSE_SELF_CONTAINED_2026-09-13.ipynb').write_text(json.dumps(nb,ensure_ascii=False,indent=2),encoding='utf-8')
b=env['bundle'];v=b['validation'];geo=env['geography']
table=__import__('pandas').read_csv(OUT/'province_response_all_rates.csv',dtype={'sido_code':str})
cn=table[table.sido_code=='44'].sort_values('reduction')
rate_rows='\n'.join(f"| {r.reduction*100:g}% | {r.delta_ug_m3:.6f} | {'구성' if r.scenario_role=='construction' else '보류 검수'} |" for r in cn.itertuples())
regional=table[table.reduction==.1].sort_values('delta_ug_m3')
regional_rows='\n'.join(f'| {r.sido_name} | {r.delta_ug_m3:.6f} |' for r in regional.itertuples())
validation_rows='\n'.join(f"| {x['reduction']*100:g}% | {x['mae_ug_m3']:.6f} | {x['p90_abs_error_ug_m3']:.6f} | {x['max_abs_error_ug_m3']:.6f} |" for x in v['per_scenario'])
example=next(r for r in env['comparison']['results'] if r['receptor_id']=='44')
report=f'''# 외부 연락 없이 구축한 충남 산업 감축 반응 시범

2026-09-13 · 공개 자료 수집·지역 복원·지역별 계수 구성·보류 시나리오 검수 완료

## 현재 사용할 수 있는 것

**충남 Industry 배출 묶음을0~30% 줄일 때17개 시도의 PM2.5 변화를 계산하는 로컬 연구용 반응곡선을 만들었다.** 누구에게도 이메일·메시지·자료 요청을 보내지 않았다. 이전에 빠져 있던 격자 대응 정보는 공개 지도 응답에서 직접 복원했다. 계산 시 외부 서버 접속이나 모델 재학습은 필요 없다.

이 시범의 입력은 **충남 도 전체·공개 모형 Industry 부문·여러 배출물질을 함께 비례 조정하는 감축률**이다. NOx만 저감하는 장치의 효율, 개별 공장·시군구 조치, 또는 현재 CAPSS 배출량(t/년)을 바로 넣는 도구가 아니다. 기존의 시군구·제조업 연소·NOx 단독·완전한 연평균 설계와 별도 버전으로 관리한다.

기간은 공개 모형의 **대표4개월 조건 평균**이다. [원 연구](https://eartharxiv.org/repository/view/12418/)는2015 배출재고·2017 기상·1/4/7/10월을 설명한다. 현재 웹 모델의 별도 버전 ID와 시간축 날짜는 제공되지 않아, 수집 날짜와 원본 해시로 모형 스냅샷을 고정했다. 미래 날씨 예보나2026년 연평균 정책효과로 전용하지 않는다. 해당 연구는 사전 공개 논문이다.

## 자체 해결한 내용

1. [공개 도구](http://220.70.0.234:8080/)가 지도에 전달하는5,494개 격자 경계·격자 ID·지역 표기를 저장했다. 공개 Shiny 프로토콜로 요청한 새 세션이며 인증·비공개 경로·외부 연락을 사용하지 않았다.
2. 격자 ID `1_1`~`82_67`과 기존 RDS 배열 순서를 확인했다. 기준의5,494개 지도 농도 표기가 원본 평균과 모두0.05µg/m³ 반올림 범위에서 일치했다. 추가5개 시나리오도 각각 좌표·ID와 원본 수치를 대조했다. 지도 표시의 반올림값이 아니라 **원본 RDS의 정밀 수치**로 계수를 계산했다.
3. 프로젝트의250개 시군구 경계를17개 시도로 합치고, EPSG:5179에서 격자와 교차한 면적을 가중치로 사용했다. 지도에 붙은 지역 이름만으로 경계 격자 전체를 한 지역에 배정하지 않았다.
4. 기준0%, 구성10/20/30%, 보류5/15/25%의 **총7개 원본 출력**을 확보했다. 총{v['total_value_count']:,}개 PM2.5 값이며 결측·음수는0개다. 감축 파일마다119입력 중 충남 Industry 한 셀만 달라짐을 검수했다.
5. 감축률 구간마다 선형 보간하며, 기준/A/B 비교는 `G(대안)-G(기준)`으로 계산한다. 반응을 단순히 순감축률에 곱하거나 음수·양수 부호를 임의 보정하지 않는다.

경계가 격자 안에 들어오는 면적은 시도별 최소 **{geo['min_province_coverage']*100:.6f}%**다. 경북 동쪽 도서의 작은 미포함 면적은 coverage 표에 기록하고 포함 면적으로 정규화했다. 집계는 프로젝트 경계에 대한 면적 평균이며 인구 평균이나 측정소 평균이 아니다.

## 충남에서 계산된 반응

동일한 공개 모형의 배출 기준 대비 변화이며 음수는 농도 감소다.

| 충남 Industry 감축률 | 충남 평균 PM2.5 변화(µg/m³) | 역할 |
| --- | --- | --- |
{rate_rows}

예를 들어 기준 계획이10% 감축이고 대안이30% 감축이면, 추가 변화는 **{example['delta_ug_m3']:.6f}µg/m³**다. 기준 배출의0→20% 효과로 대신하지 않는다. 구간별1%p당 반응계수51개는 `segment_coefficients.csv`에 보존했다. 이 계수의 단위는 **Industry 묶음 감축률1%p당µg/m³**이며 NOx1톤당 계수가 아니다.

## 충남10% 감축의 수용 지역별 변화

| 결과를 보는 지역 | PM2.5 변화(µg/m³) |
| --- | --- |
{regional_rows}

## 보류 시나리오 검수

곡선 구성에 사용하지 않은5/15/25% 전체 시나리오를 공개 모형 출력과 비교했다.17개 시도×3개 감축률=51개 비교다.

| 보류 감축률 | MAE(µg/m³) | 절대오차P90 | 최대 절대오차 |
| --- | --- | --- | --- |
{validation_rows}

사전 공학 목표 MAE≤0.1, P90≤0.25와 충남 보류 오차≤0.25의 통과 여부는 **{v['interpolation_targets_passed']}**다. 이는 **우리 보간곡선이 동일 공개 축약모형을 얼마나 잘 재현하는지**만 평가한다. 작은 보간 오차를 실제 대기·정책 효과의 정확도나95% 신뢰구간으로 설명하지 않는다. 원 CMAQ 실험과 관측에 대한 독립 검증은 수행하지 않았다.

의사결정 구별 기준0.5µg/m³ 이상인 보류 대안 간 비교는 **{v['material_rank_case_count']}건**이다.0건이면 순위 정확도를100%로 보고하지 않고 ‘평가 대상 없음’으로 남긴다. 결과API는 각 대안 차이가 사전 기준을 넘는지 함께 반환한다. 이 기준은 설계상의 차이 구별 목표이지 실제 효과가 존재하지 않는다는 통계 검정이 아니다.

## 로컬 실행과 결과 계약

```powershell
.venv-policy\\Scripts\\python.exe scripts/compare_policy_response_pilot.py --reference-percent 10 --alternative-percent 30
```

결과는17개 지역의 농도 변화, 동일한 재고 기준의 기준/대안 효과, 보류 검수 오차, 적용 조건을 JSON으로 반환한다.0~30% 밖의 입력, 다른 배출지역·부문·물질·기간은 거부한다. 동일 계획은 정확히0이고, 기준/대안을 바꾸면 부호가 반대다. 기존 운영모형과 UI에 자동 탑재하지 않았으며 `production_enabled=false`, `causal_effect_validated=false`다.

주요 파일:

- `clicomap/data/processed/lassocmaq_pilot_v2/response_bundle.json`: 로컬 반응곡선·조건·원본 해시
- `province_response_all_rates.csv`, `segment_coefficients.csv`: 지역별 반응값과 구간계수
- `source_grid.geojson`, `province_grid_weights.csv`, `province_coverage.csv`: 좌표·가중치·누락 면적
- `heldout_validation.csv`, `curve_validation.json`:51개 보류 비교와 검수 결과
- `clicomap/scenarios/response_curve.py`: 범위를 제한한 기준/대안 비교 코드
- [실행 노트북](POLICY_RESPONSE_SELF_CONTAINED_2026-09-13.ipynb): 복원·구성·검수·비교 재현

## 다음 우선순위

**이제 자료 요청이나 추가 미세 보정보다, 이 제한된 모델을 연구용 사용자 흐름에 연결한다.** ‘충남 산업부문 전체의 배출 묶음 감축 가정’이라는 입력, 결과를 보는 지역 선택, 기준/A/B와 근거 설명·저장을 먼저 완성한다. 숫자가 작거나 대안 차이가 설계 기준보다 작을 때의 설명도 포함한다.

물질별 톤당 변환·개별 사업장·시군구 배출 개입·완전한 연평균·원 CMAQ 검증은 공개 근거 또는 자체 CTM 계산 경로가 갖춰질 때 확장한다. 외부 연락은 향후 계획에서도 제외한다. 공개 모형 의존을 완전히 없애려면 자체 CTM 실험이 필요하지만, 현재 저장한 반응곡선의 일상 계산은 이미 오프라인이다.
'''
(ROOT/'docs/POLICY_RESPONSE_SELF_CONTAINED_2026-09-13.md').write_text(report,encoding='utf-8')
config={k:b[k] for k in ['bundle_id','status','source_region_id','source_sector','pollutant_mode','period','construction_reductions','external_contact_policy','production_enabled','conditions']}
config.update(bundle_path=str((OUT/'response_bundle.json').relative_to(ROOT)),
    heldout_reductions=[.05,.15,.25],geography_recovered=True,regional_curve_fitted=True,
    interpolation_checked=v['interpolation_targets_passed'],raw_ctm_validated=False,causal_effect_validated=False)
(ROOT/'examples/lassocmaq_pilot_v2.json').write_text(json.dumps(config,ensure_ascii=False,indent=2),encoding='utf-8')
receipt=dict(schemaVersion=1,items=[dict(id='local-policy-response',title='충남 산업 감축 반응 · 자체 복원과 검수',queries=[dict(
    id='regional-curve',source=dict(label='공개 LassoCMAQ 7개 원본 + 공개 지도 좌표 + 프로젝트 행정경계',
        files=[dict(label='province_response_all_rates.csv; 17시도 ×7감축률'),dict(label='heldout_validation.csv; 51개 보류 비교')],
        links=[dict(label='원 연구',url='https://eartharxiv.org/repository/view/12418/')],
        caveats=['대표4개월·Industry 배출 묶음; NOx 단독·톤당·미래 연평균 효과 아님','같은 공개 축약모형에 대한 보간 검수. 실제 정책효과 신뢰구간 아님']),
    columns=['감축률','충남 PM2.5 변화(µg/m³)','용도'],preview=dict(kind='aggregate',note='면적 가중 평균; 공개 모형 조건'),
    rows=[{'감축률':f'{r.reduction*100:g}%','충남 PM2.5 변화(µg/m³)':round(r.delta_ug_m3,6),'용도':r.scenario_role} for r in cn.itertuples()])])])
(OUT/'sources_receipt.json').write_text(json.dumps(receipt,ensure_ascii=False,indent=2),encoding='utf-8')
