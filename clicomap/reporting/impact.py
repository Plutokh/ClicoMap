"""Snapshot-only impact tables shared by screen and standalone reports."""
import csv
from html import escape
from io import StringIO

STATUS = {'calculated': '산출', 'missing': '자료 필요', 'unsupported': '적용 범위 밖'}


def _cell(value):
    if value is None:
        return '미산출'
    return escape(f'{value:,.6g}' if type(value) is float else str(value))


def _table(rows, columns):
    if not rows:
        return ''
    headings = ''.join(f'<th>{escape(label)}</th>' for _, label in columns)
    body = ''.join('<tr>' + ''.join(f'<td>{_cell(row.get(key))}</td>' for key, _ in columns) + '</tr>' for row in rows)
    return f'<div style="overflow-x:auto"><table><thead><tr>{headings}</tr></thead><tbody>{body}</tbody></table></div>'


def impact_html(calculation):
    impact = calculation.get('impact')
    if impact is None:
        return ''
    representative = 'representative' in calculation['input']['assessment']
    stages = [dict(row, status=STATUS[row['status']]) for row in impact['stages']]
    parts = ['<section><h2>정책 통합평가</h2><p>배출 → 농도 → 인구 노출 → 건강 → 편익·비용</p>',
             _table(stages, [('label', '단계'), ('status', '상태'), ('reason', '적용 범위·다음 자료')])]
    if representative:
        from clicomap.planning.representative import NOTICE
        parts.insert(1, '<p><strong>' + escape(NOTICE) + '</strong></p>')
    columns = [('case', '가정 조합'), ('plan', '대안'), ('period', '기간')]
    if impact['concentration']:
        parts.extend(['<h3>PM2.5 농도 변화</h3>', _table(impact['concentration'], columns +
                      [('region', '지역'), ('reference_pm25', '기준 (µg/m³)'), ('delta_pm25', '변화 (µg/m³)')])])
    if impact['exposure_totals']:
        parts.extend(['<h3>인구 노출</h3><p>전체(__all__)는 입력한 연령집단의 합계입니다. 음수는 노출 감소입니다.</p>',
                      _table(impact['exposure_totals'], columns + [('group', '집단'), ('population', '인구'),
                       ('population_weighted_delta_pm25', '인구가중 농도 변화 (µg/m³)'), ('person_ug_m3', '인구×농도 변화 (명·µg/m³)')])])
    if impact['health_totals']:
        parts.extend(['<h3>건강효과</h3><p>양수는 회피 건수, 음수는 추가 피해입니다. 연간 정상상태·발현 지연 미반영 가정입니다.</p>',
                      _table(impact['health_totals'], columns + [('endpoint', '건강 결과'), ('avoided_cases', '회피 건수')])])
    if impact['welfare']:
        from clicomap.planning.ev_subsidies import GAP_FIELD, COMPARISON_NOTE
        fiscal = any(GAP_FIELD in r for r in impact['welfare'])
        note = COMPARISON_NOTE if fiscal else '편익/비용(B/C)은 건강편익과 비건강 절감액의 합계를 총비용으로 나눕니다. 총비용 0은 미산출입니다.'
        final_columns = ([(GAP_FIELD, '편익 − 선택 비용 (참고)')] if fiscal else
                         [('net_benefit_pv_million_krw', '순편익'), ('benefit_cost_ratio', 'B/C')])
        parts.extend(['<h3>평가 범위 내 편익·비용</h3><p>단위: 백만원 현재가치. ' + note + '</p>',
                      _table(impact['welfare'], [('case', '가정 조합'), ('plan', '대안'), ('price_year', '가격연도'),
                       ('health_benefit_pv_million_krw', '건강편익'), ('savings_pv_million_krw', '절감액'),
                       ('gross_cost_pv_million_krw', '선택 비용' if fiscal else '총비용')] + final_columns)])
    if impact['sensitivity']:
        ranking = {'not_assessed': 'A/B 순위 안정성 미평가', 'not_robust': '가정에 따라 순위가 바뀌거나 동률이 있습니다.',
                   'A_higher_in_all_cases': '제공한 모든 가정 조합에서 A안 순편익이 큽니다.',
                   'B_higher_in_all_cases': '제공한 모든 가정 조합에서 B안 순편익이 큽니다.'}[impact['ranking']]
        parts.extend(['<h3>가정에 따른 범위</h3><p>' + ranking + ' 신뢰구간·실제 정책 우열 검증이 아닙니다.</p>',
                      _table(impact['sensitivity'], [('metric', '지표'), ('plan', '대안'), ('period', '기간'),
                       ('group', '집단'), ('minimum', '최솟값'), ('maximum', '최댓값'), ('case_count', '가정 수')])])
    parts.append('<ul>' + ''.join(f'<li>{escape(s)}</li>' for s in impact['limitations']) + '</ul>')
    from clicomap.planning.representative import resolve_assessment
    config = resolve_assessment(calculation)
    for key, label in [('response', '농도'), ('population', '인구'), ('health', '역학'), ('valuation', '가치평가')]:
        if config[key]:
            parts.append(f'<p>{label} 출처: {_cell(config[key]["source"])}</p>')
    if config['response']:
        parts.append(f'<p>농도 검증 범위: {_cell(config["response"]["validation_note"])}</p>')
        parts.append(f'<p>모형 적용 범위: {_cell(config["response"]["scope_note"])}</p>')
    if config['population']:
        parts.append(f'<p>공간 가정: {_cell(config["population"]["spatial_assumption"])}</p>')
    if config['health']:
        parts.append(f'<p>기저 발생률 출처: {_cell(config["health"]["baseline_source"])}</p>')
    if config['valuation']:
        parts.append(f'<p>비용 범위: {_cell(config["valuation"]["cost_scope_note"])}</p>')
    parts.append(f'<p>농도모형 입력 기록: {_cell(impact["request_hash"])}</p></section>')
    return ''.join(parts)


def impact_csv(calculation):
    output = StringIO(newline='')
    records = [dict(section=section, **row) for section in
               ('stages', 'concentration', 'exposure', 'exposure_totals', 'health', 'health_totals', 'welfare', 'sensitivity')
               for row in calculation.get('impact', {}).get(section, [])]
    for row in records:
        row.update(request_hash=calculation['impact']['request_hash'], impact_hash=calculation['impact_hash'],
                   concentration_unit='ug_m3', money_unit='million_KRW_present_value',
                   concentration_sign='alternative_minus_reference',
                   effect_status='conditional_not_causally_validated', uncertainty='scenario_range_not_confidence_interval')
        if 'representative' in calculation['input']['assessment']:
            from clicomap.planning.representative import NOTICE
            row['assessment_basis'] = NOTICE
    keys = list(dict.fromkeys(k for row in records for k in row)) or ['section']
    writer = csv.DictWriter(output, fieldnames=keys)
    writer.writeheader()
    for row in records:
        # Imported labels are data, not spreadsheet formulas.
        writer.writerow({k: ("'" + v if isinstance(v, str) and v.startswith(('=', '+', '-', '@', '\t', '\r')) else v)
                         for k, v in row.items()})
    return output.getvalue().encode('utf-8-sig')
