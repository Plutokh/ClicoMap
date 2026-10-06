"""Acquisition and inspectable outputs for the operating-data experiment."""
from __future__ import annotations

from html import escape
import pandas as pd

from .operations import read_operation_source, operating_months, reconcile_annual
from .operation_models import evaluate_operations, operation_decisions
from .sources import resolve_source


def run_operations(registry, bodies, root, cache, protocol, *, offline, refresh):
    tables, sources, frames, receipts, failures = {}, [], {}, [], []
    for spec in registry['operation_datasets']:
        body, receipt = resolve_source(spec, root, cache, offline=offline, refresh=refresh)
        receipts.append(receipt)
        if receipt['remote_status'] not in ('not_requested', 'unchanged'):
            failures.append(spec['id']+': remote change or refresh failure; pinned snapshot only')
        if body is None:
            failures.append(spec['id']+': source unavailable')
            continue
        try:
            frame = read_operation_source(body, spec)
        except (ValueError, KeyError, UnicodeError) as exc:
            receipt.update(status='schema_or_measurement_rejected', error=str(exc))
            failures.append(spec['id']+': operation source rejected')
            continue
        tables['operation_source_'+spec['id']] = frame
        if spec['adapter'] != 'catalog':
            if spec['adapter'] in frames: raise ValueError('Duplicate operation adapter')
            frames[spec['adapter']] = frame
        sources.append(dict(id=spec['id'], rows=len(frame), role=spec['role'], source_page=spec['source_page'],
            sha256=spec['sha256'], mapped_rows=int(frame.mapping_status.eq('explicit_reported_unit_match').sum())
                if 'mapping_status' in frame else 0))
    summary = dict(enabled=True, protocol=protocol, sources=sources, source_rows=sum(s['rows'] for s in sources),
        annual_unit_years=0, eligible_annual_unit_years=0, decisions=[], auto_promote=False, policy_effect_validated=False)
    if 'west' not in bodies or set(frames) != {'fuel', 'performance', 'utilization'}:
        failures.append('Operation experiment missing a required source')
        return summary, tables, receipts, failures
    spec = next(s for s in registry['datasets'] if s['id'] == 'west')
    monthly = operating_months(bodies['west'], spec)
    audit = reconcile_annual(frames['performance'], frames['fuel'], frames['utilization'], monthly, protocol)
    predictions, excluded, scores, by_load = evaluate_operations(monthly, audit, protocol)
    summary.update(annual_unit_years=len(audit), eligible_annual_unit_years=int(audit.feature_eligible.sum()),
        annual_year_counts={str(y): {'audited': len(x), 'eligible': int(x.feature_eligible.sum())}
            for y, x in audit.groupby('year')},
        exclusion_counts={str(k): int(v) for k, v in excluded.reason.value_counts().items()} if not excluded.empty else {},
        paired_months=int(predictions.model.eq('operation_uniform').sum()/2) if not predictions.empty else 0,
        decisions=operation_decisions(scores))
    if predictions.empty: failures.append('No eligible operating model comparisons')
    tables.update(operation_annual_audit=audit, operation_predictions=predictions,
        operation_exclusions=excluded, operation_scores=scores, operation_load_scores=by_load)
    return summary, tables, receipts, failures


def operation_sections(summary: dict, tables: dict) -> tuple[str, str]:
    s = summary.get('operation_evaluation')
    if not s: return '', ''
    lines = ['## 공개 운전자료와 배출 모델 보완', '',
        f"신규 원자료 {len(s['sources'])}종, {s['source_rows']:,}행. 태안 연간 호기·연도 {s['annual_unit_years']}개 중 {s['eligible_annual_unit_years']}개가 발전량·용량·역일이용률·연료 대응 검사를 통과했습니다.", '',
        '이는 물리적 굴뚝 연결이나 연료 통계의 완전성을 독립 검증한 수치가 아닙니다. 누락 월, 연간/월 합계 불일치와 기간 미확인 값은 입력에서 제외합니다.', '',
        '- 사전 예측: 월초 기준 3개월 지연된 과거 배출·발전량만 사용. 직전 24개월 중 적격 월이 12개 이상이어야 합니다. 미래 발전량을 쓰지 않습니다.',
        '- 조건부 사후 재현: 같은 후보에 해당 월의 실제 발전량을 입력. 실제 발전량을 예측한 성능이나 정책 감축 효과가 아닙니다.',
        '- 연료·효율: 검사를 통과한 가장 최근 연간 자료를 사용. 다음 해 7월부터 이용 가능하다는 가정이며, 연말로부터 최대 36개월만 사용합니다. 실제 과거 공개일은 미검증입니다.',
        '- 비교 후보: 균등 배출률, 고정 원단위, 부하 구간별 원단위, 부하만 사용하는 부스팅 나무, 동일한 나무에 과거 연료·효율을 추가한 모델. XGBoost 논문의 정확한 재현은 아닙니다.',
        '- 나무 모델은 동일 학습 표본과 고정 설정을 사용하며, 현재 부하·계절·호기·용량으로 로그 원단위를 학습합니다. 단순 원단위와 부하 구간식은 해당 호기의 가용 이력을 사용합니다.',
        '- 2020~2023년으로 후보를 선택하고 이미 본 2024년을 재사용 시험. 최종 결과로 후보를 다시 고르지 않습니다. 태안 외 사업장 일반화는 미검증입니다.',
        '- 월평균 부하 1% 미만, 원인 불명 0·누락 배출은 오차 계산에서 제외하며 사유를 남깁니다. 월평균 저부하는 순간 저부하/시동/정지와 같지 않습니다.',
        '- 남동발전의 설계 제거효율, 정비 경제성 자료와 단위 미확인 일일 발전량은 보관만 하며 정책 계수나 배출 정답으로 사용하지 않습니다.', '',
        '| 구분 | 물질 | 개발자료 선택 | 기준 MAE(t/월) | 선택 MAE(t/월) | 기준 WAPE(%) | 선택 WAPE(%) | 시험 월·호기 수 |',
        '| --- | --- | --- | ---: | ---: | ---: | ---: | ---: |']
    for d in s['decisions']:
        label = '사전 예측' if d['mode'] == 'past_activity_forecast' else '조건부 사후 재현'
        numbers = ['—' if d.get(k) is None else f'{d[k]:.3f}' for k in
                   ['baseline_mae_t', 'candidate_mae_t', 'baseline_wape_pct', 'candidate_wape_pct']]
        lines.append(f"| {label} | {d['pollutant']} | {d['selected_on_development']} | " + ' | '.join(numbers) + f" | {d.get('month_count', 0)} |")
    lines += ['', '범위가 다른 앞의 기존 시험과 수치를 직접 비교하지 않습니다. 개선 여부는 이 실험 안의 같은 표본으로 판단합니다. '
        '앱 기본 계수 자동 승인은 0건입니다. `operation_annual_audit.csv`에 연도별 제외 사유, '
        '`operation_predictions.csv`에 입력 시점·연료 기준연도·예측, `operation_scores.csv`에 모든 후보, '
        '`operation_load_scores.csv`에 월평균 부하별 오차를 보존합니다.', '']
    markdown = '\n'.join(lines)
    html = '<section><h2>공개 운전자료 수집과 모델 비교</h2><pre>'+escape(markdown)+'</pre>'
    scores = tables.get('operation_scores', pd.DataFrame())
    if not scores.empty:
        cols = ['mode', 'pollutant', 'model', 'month_count', 'unit_count', 'macro_plant_mae_t', 'wape_pct', 'within_20pct_rate']
        html += '<details><summary>2024년의 모든 후보 오차</summary>'+scores[scores.phase.eq('retrospective_test')][cols].to_html(index=False, escape=True, border=0, float_format=lambda n: f'{n:.3f}')+'</details>'
    return markdown, html+'</section>'
