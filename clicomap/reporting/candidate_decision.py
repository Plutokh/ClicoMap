"""Portable explanation of a saved search; no live data access or recalculation."""
from html import escape
import math

from clicomap.planning.candidate_decision import CASE_NAMES
from clicomap.planning.documents import dumps


def pair_cases(result, a_id, b_id):
    spec = result['decision']['cases']
    if not spec:
        return []
    lookup = {(r['candidate_id'], r['case']): r for r in spec['rows']}
    rows = []
    for key, name in CASE_NAMES.items():
        a, b = lookup[(a_id, key)], lookup[(b_id, key)]
        difference = b['reduction_tonnes'] - a['reduction_tonnes']
        preferred = '동률' if math.isclose(difference, 0., abs_tol=1e-10) else 'B' if difference > 0 else 'A'
        rows.append(dict(condition=name, a_id=a_id, b_id=b_id, a_reduction=a['reduction_tonnes'],
            b_reduction=b['reduction_tonnes'], difference_b_minus_a=difference, reduction_preferred=preferred,
            a_cost=a['budget_outlay'], b_cost=b['budget_outlay'], a_status=a['status'], b_status=b['status']))
    return rows


def decision_brief(result, a_id=None, b_id=None):
    decision = result['decision']
    labels = {'candidate_id': '후보', 'active_dates': '시행일', 'scheduled_days': '제한일', 'compliance': '예상 준수율',
        'reduction_tonnes': '기준 대비 NOx 감축 (t)', 'budget_outlay': '추가 공공 지출 (백만원)', 'status': '조건 판정',
        'condition': '공통 가정', 'a_id': 'A 후보', 'b_id': 'B 후보', 'a_reduction': 'A 감축 (t)', 'b_reduction': 'B 감축 (t)',
        'difference_b_minus_a': 'B−A 감축 (t)', 'reduction_preferred': '감축량 우위', 'a_cost': 'A 지출 (백만원)', 'b_cost': 'B 지출 (백만원)',
        'a_status': 'A 조건', 'b_status': 'B 조건', 'item': '계산 재료', 'kind': '근거 구분', 'value': '사용 값·범위', 'source': '출처·가정', 'limit': '해석 한계',
        'passed_cases': '조건 충족 횟수 (3개 중)', 'unknown_cases': '자료 부족 조건수', 'all_cases_pass': '세 조건 모두 충족',
        'minimum_reduction_tonnes': '세 조건 중 최소 감축 (t)', 'maximum_budget_outlay': '세 조건 중 최대 지출 (백만원)'}
    states = {'pass': '충족', 'fail': '미충족', 'unknown': '자료 부족', 'not_set': '미설정'}
    def shown(value):
        if value is None:
            return '미입력'
        if isinstance(value, str):
            return states.get(value, value)
        if isinstance(value, bool):
            return '예' if value else '아니오'
        return str(value)
    def table(rows):
        if not rows:
            return '<p>해당 기록 없음</p>'
        keys = list(rows[0])
        return '<table><thead><tr>' + ''.join('<th>' + escape(labels.get(k, str(k))) + '</th>' for k in keys) + '</tr></thead><tbody>' + ''.join(
            '<tr>' + ''.join('<td>' + escape(shown(r[k])) + '</td>' for k in keys) + '</tr>' for r in rows) + '</tbody></table>'
    selected = [r for r in result['candidates'] if r['candidate_id'] in (a_id, b_id)]
    pair = pair_cases(result, a_id, b_id) if a_id and b_id else []
    scope = result['context']['scope']
    body = f"<h1>정책 후보 선택 근거</h1><p>{escape(scope['region'])} · {escape(scope['start'])}~{escape(scope['end'])} · 도로이동 NOx</p>"
    body += '<p>선언한 시행 가능일·날짜 선택 순서·준수율 후보 안의 조건부 계산입니다. 독립 정책 효과 검증과 전체 정책의 최적해를 의미하지 않습니다.</p>'
    config = result['input']
    body += '<h2>선택 가능한 조건</h2>' + table([{'예산 한도 (백만원)': config['budget_million_krw'], '최대 제한일': config['max_restriction_days'],
        '최소 감축 목표 (t)': config['minimum_reduction_tonnes'], '대상 차량군': config['template']['target_group'], '조건·비용 근거': config['source']}])
    body += '<h2>선택한 A/B 후보</h2><p>A: ' + escape(str(a_id or '미선택')) + ' / B: ' + escape(str(b_id or '미선택')) + '</p>'
    body += table([{k: r[k] for k in ('candidate_id', 'active_dates', 'scheduled_days', 'compliance', 'reduction_tonnes', 'budget_outlay', 'status')} for r in selected])
    body += '<h2>공통 가정별 A/B</h2><p>배출량은 t, 공공 지출은 백만원입니다. 감축량 우위와 비용·조건 충족 여부를 별도로 비교합니다. 조건 충족 횟수는 확률이나 예측 구간이 아닙니다.</p>' + table(pair)
    if decision['cases']:
        body += '<p>범위 근거: ' + escape(decision['cases']['input']['source']) + '</p>' + table(decision['cases']['summaries'])
    body += '<h2>조건 충족을 막는 요인과 완화 대안</h2><pre>' + escape(dumps({k: decision[k] for k in ('failure_counts', 'unknown_budget_count', 'missing_cost_fields', 'relaxations')})) + '</pre>'
    body += '<h2>계산 재료와 한계</h2>' + table(decision['evidence'])
    body += '<details><summary>저장된 입력·활동량 보존·자료 식별 기록</summary><pre>' + escape(dumps(dict(input=result['input'], context=result['context'], annual_weights=decision['annual_weights'], evaluation_weight_sum=decision['evaluation_weight_sum'], versions=result['versions'],
        source_hash=result['source_hash'], result_hash=result['result_hash']))) + '</pre></details>'
    return '<!doctype html><html lang="ko"><meta charset="utf-8"><title>정책 후보 선택 근거</title><style>body{font:16px sans-serif;max-width:1100px;margin:32px auto;padding:0 20px;color:#203040}table{width:100%;border-collapse:collapse}th,td{border:1px solid #ccd5de;padding:8px;vertical-align:top;overflow-wrap:anywhere}pre{white-space:pre-wrap;overflow-wrap:anywhere;background:#f3f6f9;padding:16px}h2{margin-top:32px}</style><body>' + body + '</body></html>'
