"""Plain-language local results alongside machine-readable audit tables."""
from html import escape

import pandas as pd

from .accuracy_report import accuracy_sections
from .operation_suite import operation_sections


NAMES = {'annual_uniform': '현재 연간 균등배분', 'previous_year_month': '전년도 같은 달',
         'recent_three_months': '직전 3개월 배출률', 'forecast_activity_intensity': '과거 발전량·배출원단위',
         'observed_activity_intensity': '실제 발전량을 안 뒤의 사후 재현'}


def render_report(summary: dict, tables: dict) -> tuple[str, str]:
    c = summary['counts']
    lines = ['# 실사례 자동 검증 결과', '',
        f"실행 상태: **{summary['status']}** · 실행 {summary['run_id']}", '',
        '이 보고서는 월별 배출량 기준모델을 검증합니다. 정책으로 회피된 배출량이나 PM2.5 농도의 인과효과 검증은 아닙니다.', '',
        f"- 정책 근거: {c['policy_cases']}건 / 종속성 묶음 {c['dependency_groups']}개. 묶음 간 독립성을 입증한 수치는 아닙니다.",
        f"- 원자료: {c['datasets']}개 데이터셋, {c['plants']}개 사업장, {c['reported_units']}개 보고호기, 물질별 월 측정 셀 {c['measurement_cells']:,}개.",
        f"- 기준모델 비교: {c['benchmark_folds']}개 호기·물질·연도 시험. 같은 호기의 반복 연도는 독립 정책 사례가 아닙니다.",
        f"- 최종 시험: {c['holdout_folds']}개 시험 / 이전 연도 개발 시험 {c['development_folds']}개.",
        f"- 현재 전면중단 엔진 산식 재현: {c['engine_replays']}건. 실측 정책 효과 사례 수에 포함하지 않습니다.",
        '- 검증 완료된 인과효과·자동 승인된 정책 계수: **0건**.', '',
        '## 마지막 연도 시험 결과', '',
        '후보는 이전 연도 자료에서만 선택했습니다. MAE는 월별 절대오차의 평균이며 사업장별로 같은 가중치를 적용합니다. '
        '비교는 물질·자료제공자·자료 조건별로 분리합니다. 개선율은 정확도 백분율이 아닙니다.', '',
        '| 자료 / 조건 / 물질 | 과거 자료로 선택한 후보 | 현재 방식 MAE(t/월) | 후보 MAE(t/월) | 오차 감소 |',
        '| --- | --- | ---: | ---: | ---: |']
    for d in summary['decisions']:
        def num(k):
            return '—' if d.get(k) is None else f"{d[k]:.3f}"
        conditions = '배출량' if d['cohort'] == 'emissions_only' else '발전량 대응'
        lines.append(f"| {d['dataset_id']} / {conditions} / {d['pollutant']} | "
            f"{NAMES[d['selected_on_development']]} | {num('uniform_holdout_mae_t')} | "
            f"{num('holdout_mae_t')} | {num('improvement_pct')}% |")
    if not summary['decisions']:
        lines.append('| 자료 부족 | — | — | — | — |')
    lines += ['', '## 발전량 자료의 역할: 사후 재현', '']
    for d in summary.get('activity_diagnostics', []):
        lines.append(f"- {d['dataset_id']} {d['pollutant']} / 사업장 {d['plant_count']}곳: 같은 표본의 균등배분 MAE "
            f"{d['paired_uniform_mae_t']:.3f} → 실제 발전량을 알고 계산한 MAE {d['observed_generation_mae_t']:.3f} t/월.")
    lines += ['실제 시험기간 발전량을 사용한 조건부 재현입니다. 사전에 발전량을 예측한 정확도나 정책의 순효과로 해석할 수 없습니다.']
    lines += ['', '## 해석 범위', '',
        '- 각 해 1월 1일에 그해 12개월을 예측하는 과거 재현입니다. 다음 달 관측으로 그해 예측을 갱신하지 않습니다.',
        '- 마지막 완결 연도는 제공자 전체에 공통 적용합니다. 이번 시험 연도: '
        + ', '.join(f'{k} {v}년' for k, v in summary['holdout_years'].items()) + '.',
        '- 과거 발전량을 이용한 예측과 실제 시험기간 발전량을 이용한 사후 재현을 분리합니다. 사후 재현은 후보 선택에 쓰지 않습니다.',
        '- 원본은 현재 확보한 과거자료 판본입니다. 당시 발표 지연·자료 개정까지 재현한 실시간 예측 검증은 아닙니다.',
        '- 주 검증은 12개월 모두 해석 가능한 양수 보고값이 있는 연도입니다. 결측·미측정·원인 미확인 0은 별도 집계합니다. 정지·저부하 상황까지 성능이 검증된 것은 아닙니다.',
        '- 발전량이 설비용량×월 가동가능시간을 넘는 값은 임의 보정 없이 발전량 기반 검증에서 제외합니다.',
        '- 총먼지는 PM2.5로 바꾸지 않습니다. 월자료를 일자료로 복제하여 일별 정확도를 계산하지 않습니다.',
        '- 사업장 간 외삽, 기상·급전·정비 통제, 대체 발전 및 재가동 배출은 추가 검증이 필요합니다.',
        '- 결과가 좋아도 앱 정책 계수나 기본 모델을 자동 교체하지 않습니다. 입력자료 점검과 예측 오차 개선은 인과효과 입증과 다릅니다.', '',
        '## 자동 점검에서 보류한 항목', '']
    for receipt in summary['source_receipts']:
        lines.append(f"- {receipt['source_id']}: {receipt['status']} / 원격 확인 {receipt['remote_status']}")
    for item in summary['screened_sources']:
        lines.append(f"- [{item['id']}]({item['source_page']}): {item['note']}")
    lines += ['', '## 정책 사례별 부족한 근거', '',
              '| 사례 | 기간 | 자료 연결 | 검증에 필요한 근거 |', '| --- | --- | --- | --- |']
    for row in tables['case_eligibility'].to_dict('records'):
        clean = lambda text: str(text).replace('|', '/').replace('\n', ' ')
        lines.append(f"| {clean(row['name'])} | {clean(row['period'])} | {'일부 연결' if row['matched_series'] else '미연결'} | {clean(row['gaps'])} |")
    lines += ['', '## 재현 자료', '',
        '`predictions.csv`: 월별 관측·예측·오차와 원본 행 번호. `fold_metrics.csv`: 연도별 MAE·편향·총량오차. '
        '`coverage.csv`: 결측·0·발전량 대응 범위. `exclusions.csv`: 제외한 모든 호기·연도와 사유. '
        '`case_eligibility.csv`: 정책별 출처와 부족한 근거. `engine_replay.csv`: 현재 엔진의 질량 산식 대조. '
        '`manifest.json`: 입력·코드·결과 해시와 실행환경.', '',
        '새 자료를 반영할 때는 출처·단위·식별자·시행일을 검토해 registry를 갱신한 뒤 재실행합니다. '
        '원격 파일이 바뀌면 별도 원본으로 보관하고 검토 전에는 학습·검증 입력으로 채택하지 않습니다.', '']
    accuracy_md, accuracy_html = accuracy_sections(summary, tables)
    operation_md, operation_html = operation_sections(summary, tables)
    markdown = '\n'.join(lines) + '\n' + accuracy_md + '\n' + operation_md
    # No external scripts/CDNs; all source strings are HTML-escaped.
    title = 'ClicoMap 실사례 자동 검증'
    html = '<!doctype html><html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>' + title + '</title>'
    html += '<style>body{font:16px/1.65 system-ui;margin:40px auto;max-width:1200px;padding:0 24px;color:#183047;background:#f7f9fb}h1{font-size:30px;margin-bottom:8px}h2{font-size:21px}pre{white-space:pre-wrap;overflow-wrap:anywhere;background:#f3f6f8;padding:22px;border-radius:12px}table{border-collapse:collapse;width:100%;font-size:13px}td,th{padding:9px;border-bottom:1px solid #d8e1e8;text-align:left}th{background:#edf3f7}section{overflow:auto;margin:24px 0;padding:24px;background:white;border:1px solid #dde5eb;border-radius:12px}.cards{display:flex;gap:16px;flex-wrap:wrap}.card{background:white;border:1px solid #dde5eb;padding:18px;flex:1;min-width:160px;border-radius:10px}.card strong{display:block;font-size:28px;color:#075b6c}.note{color:#536577}.callout{border-left:4px solid #217c82;padding:16px 24px;background:#eaf6f4}details{margin:24px 0}summary{cursor:pointer;font-weight:bold}a{color:#086379}</style></head><body>'
    html += '<p class="note">ClicoMap · 연구 검증</p><h1>' + title + '</h1>'
    html += '<p class="note">월별 배출량 예측의 오차를 비교하고, 정책 효과 검증에 부족한 근거를 확인합니다.</p>'
    html += '<div class="cards">'
    for number, label in [(c['policy_cases'], '정책 근거 사례'), (c['plants'], '자료에 포함된 사업장'),
                          (c['benchmark_folds'], '호기·물질·연도 시험'), (c['holdout_folds'], '마지막 연도 시험')]:
        html += '<div class="card"><strong>' + str(number) + '</strong>' + label + '</div>'
    html += '</div><section class="callout"><h2>현재 기본 산정식 유지 · 정책 계수 자동 승인 0건</h2>'
    html += '<p>배출량 예측 오차와 정책으로 회피된 배출량은 별도로 검증해야 합니다. 이 결과는 앱의 계수를 자동 변경하지 않습니다.</p>'
    html += '<p>실행 상태: ' + escape(summary['status']) + '</p>'
    if summary['failures']:
        html += '<p>' + escape('; '.join(summary['failures'])) + '</p>'
    html += '</section>' + operation_html + accuracy_html + '<section><h2>마지막 연도에서 후보가 더 정확했나요?</h2>'
    decision_rows = []
    for d in summary['decisions']:
        status = {'no_holdout_improvement': '개선 없음', 'improvement_limited_to_one_plant': '개선 범위가 1곳에 한정',
                  'candidate_needs_external_validation': '별도 사례에서 추가 검증 필요', 'no_final_holdout': '최종 시험 자료 부족'}[d['status']]
        decision_rows.append({'자료': d['dataset_id'], '조건': '배출량' if d['cohort'] == 'emissions_only' else '발전량 대응',
            '물질': d['pollutant'], '선택 후보': NAMES[d['selected_on_development']],
            '기본식 MAE(t/월)': d.get('uniform_holdout_mae_t'), '후보 MAE(t/월)': d.get('holdout_mae_t'),
            '시험 사업장 수': d.get('holdout_plant_count'), '판정': status})
    if decision_rows:
        html += pd.DataFrame(decision_rows).to_html(index=False, escape=True, border=0, float_format=lambda x: f'{x:.3f}')
    else:
        html += '<p>비교 가능한 자료가 부족합니다.</p>'
    html += '<p class="note">후보는 이전 연도에서 선택했습니다. MAE가 작을수록 월별 오차가 작습니다. 사업장별로 같은 가중치를 적용했습니다.</p></section>'
    if summary.get('activity_diagnostics'):
        html += '<section><h2>실제 발전량을 알고 재현하면 어떻게 달라지나요?</h2>'
        for d in summary['activity_diagnostics']:
            html += (f"<p>{escape(d['dataset_id'])} {escape(d['pollutant'])} · 사업장 {d['plant_count']}곳: "
                     f"같은 표본의 MAE {d['paired_uniform_mae_t']:.3f} → {d['observed_generation_mae_t']:.3f} t/월</p>")
        html += '<p class="note">시험기간의 실제 발전량을 이용한 사후 재현입니다. 미래 발전량 예측 정확도와 정책 효과를 입증한 수치는 아닙니다.</p></section>'
    html += '<section><h2>정책 효과를 판단하려면 무엇이 더 필요한가요?</h2><p>대상 설비와 조치일을 연결한 일별 배출량·발전량, 정비·급전 이력, 비교 가능한 미시행 조건이 필요합니다. 월별 자료와 원인 미확인 0으로 수일간의 감축 효과를 확정하지 않습니다.</p><p>원본이 변경되면 별도로 보관하고 검토가 끝난 판본으로만 검증합니다. 현재 자료는 정지 상황을 제외한 양수 보고값 중심이므로 모든 가동 조건을 대표하지 않습니다.</p></section>'
    html += '<details><summary>검증 설계와 한계 자세히 보기</summary><pre>' + escape(markdown) + '</pre></details>'
    for name in ['scores', 'coverage', 'case_eligibility']:
        html += '<details><summary>' + escape(name) + '</summary><section>' + tables[name].to_html(index=False, escape=True, border=0) + '</section></details>'
    html += '<p class="note">실행 ' + escape(summary['run_id']) + ' · <a href="report.md">본문 Markdown</a> · <a href="summary.json">결과 JSON</a> · <a href="manifest.json">원본·코드·산출물 해시</a></p>'
    return markdown, html + '</body></html>'
