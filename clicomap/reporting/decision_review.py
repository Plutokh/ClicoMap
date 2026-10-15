"""Saved constraints and nonmonetary outcomes, without an invented composite score."""
from html import escape
import csv
from io import StringIO

STATUS = {'pass': '입력 조건 충족', 'fail': '입력 조건 미충족', 'unknown': '판단 자료 필요', 'not_set': '조건 미설정'}
CHECKS = {'budget': '추가 공공 지출 (백만원)', 'minimum_reduction': '기간 배출 감축량 (t)', 'restriction_days': '운행제한 예정일 (일)'}
BASIS = {'declared_public_outlay': '직접 입력', 'fiscal_cost_assumptions': '재정 비용 자료', 'unavailable': '지출 자료 없음'}
STYLE = ('<style>.cm-review table{border-collapse:collapse;width:100%;margin:12px 0}'
    '.cm-review td,.cm-review th{border:1px solid #b5c6ce;padding:9px;text-align:left;vertical-align:top;overflow-wrap:anywhere}'
    '.cm-review th{background:rgba(110,150,160,.12)}.cm-review p{line-height:1.6}'
    '.cm-review .cm-table-scroll{overflow-x:auto}</style>')


def cell(value):
    return '미산출' if value is None else escape(f'{value:,.6g}' if type(value) is float else str(value))


def review_html(calculation):
    result = calculation.get('decision_review_result')
    if result is None:
        return ''
    config = result['config']
    rows = ''.join(f'<tr><th>{r["plan"]}</th><td>{cell(r["reduction_tonnes"])}</td>'
        f'<td>{cell(r["avoided_cases"])}</td><td>{cell(r["budget_outlay_million_krw"])}</td>'
        f'<td>{cell(r["restriction_days"])}</td><td>{STATUS[r["status"]]}</td></tr>' for r in result['plans'])
    bases = ' · '.join(f'{r["plan"]}안: {BASIS[r["budget_basis"]]}' for r in result['plans'])
    detail = ''.join(f'<tr><td>{r["plan"]}</td><td>{CHECKS[c["constraint"]]}</td><td>{cell(c["actual"])}</td>'
        f'<td>{cell(c["limit"])}</td><td>{STATUS[c["status"]]}</td></tr>' for r in result['plans'] for c in r['checks'] if c['status'] != 'not_set')
    notes = ''.join(f'<p><strong>{r["plan"]}안 비금전 효과 · 사용자 기록:</strong> {cell(r["nonmonetary"])}</p>'
                  for r in result['plans'] if r['nonmonetary'].strip())
    threshold = ''
    if config['decision_difference_tonnes'] is not None:
        label = {'unknown': '차이 미산출', 'within_threshold': '입력한 최소 구별 차이 이하',
                 'above_threshold': '입력한 최소 구별 차이 초과'}[result['distinction']]
        threshold = f'<p>B − A 감축량: {cell(result["difference_b_minus_a_tonnes"])} t · 최소 구별 차이 {cell(config["decision_difference_tonnes"])} t · {label}</p>'
    return (STYLE + '<section class="cm-review"><h2>예산·운영 제약과 비금전 결과</h2><p>예산은 평가기간 전체의 기준 대비 추가 공공 지출(할인 전)입니다. '
        '절감액·건강편익을 차감하지 않습니다. 입력 조건의 점검이며 법적 적합성 판정은 아닙니다.</p>'
        '<div class="cm-table-scroll"><table><tr><th>안</th><th>배출 감축 (t)</th><th>건강 회피건수</th><th>추가 공공 지출 (백만원)</th><th>운행제한 예정일</th><th>점검 결과</th></tr>'
        + rows + '</table></div><p>건강 건수는 연결된 평가 인구·건강 결과의 기준 가정 합계입니다. 단기 연간 건강효과는 미산출입니다.</p>'
        + f'<p>예산 지출의 산정 방식 · {bases}</p>'
        + ('<div class="cm-table-scroll"><table><tr><th>안</th><th>조건</th><th>산출·입력값</th><th>한도·목표</th><th>상태</th></tr>' + detail + '</table></div>' if detail else '')
        + threshold + '<p>최소 구별 차이는 사용자 판단 기준이며 모델 오차·신뢰구간 또는 검증된 우열이 아닙니다.</p>'
        + notes + f'<p>조건 근거: {cell(config["constraint_source"])}<br>비금전 효과 근거: {cell(config["nonmonetary_source"])}</p>'
        + '<p>비금전 효과를 0원으로 간주하거나 금전 항목과 합산하지 않습니다.</p></section>')


def review_csv(calculation):
    result = calculation['decision_review_result']
    rows = [dict(plan=r['plan'], **c, budget_basis=r['budget_basis'], pollutant=result['pollutant'],
        region=result['region'], start=result['period'][0], end=result['period'][1],
        avoided_cases=r['avoided_cases'], plan_status=r['status'],
        difference_b_minus_a_tonnes=result['difference_b_minus_a_tonnes'],
        decision_difference_tonnes=result['config']['decision_difference_tonnes'], distinction=result['distinction'],
        nonmonetary=r['nonmonetary'], constraint_source=result['config']['constraint_source'],
        nonmonetary_source=result['config']['nonmonetary_source'],
        input_hash=calculation['input_hash'], decision_review_hash=calculation['decision_review_hash'])
        for r in result['plans'] for c in r['checks']]
    output = StringIO(newline='')
    writer = csv.DictWriter(output, fieldnames=list(rows[0]))
    writer.writeheader()
    for row in rows:
        writer.writerow({k: "'" + v if isinstance(v, str) and v.startswith(('=', '+', '-', '@', '\t', '\r')) else v
                         for k, v in row.items()})
    return output.getvalue().encode('utf-8-sig')
