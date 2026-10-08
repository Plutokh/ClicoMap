"""Escaped compound evidence tables and portable snapshot-only CSV exports."""
from html import escape
import json
import pandas as pd

VARIABLE_LABELS = {'participation': '참여·시행강도', 'compliance': '차량 준수율', 'efficiency': '사업장 효율', 'activity': '배출 활동량', 'cost': '집행 단가'}
POLICY_LABELS = {'vehicle': '차량 운행제한', 'industry': '사업장 임시 제한', 'shared': '공통 운영'}
CASE_LABELS = {'low': '낮음', 'base': '기준', 'high': '높음'}
PREFERRED = {'A': 'A안', 'B': 'B안', 'tie': '동률', 'incomplete': '판단 보류'}


def evidence_frame(analysis):
    rows = []
    for r in analysis['policy_evidence']:
        p = r['policy']
        rows.append({'안': r['plan'], '정책': POLICY_LABELS[r['key']], '배출 재고 (t/년)': r['inventory_tpy'],
            '시행 예정일': r['scheduled_days'], 'NOx 감축 (t)': r['reduction_tonnes'],
            '참여·가동 감소 (%)': p['reduction_pct'], '대상 비중': p.get('eligible_fraction', 1.),
            '제외 비중': p.get('excluded_fraction', 0.), '준수율': p.get('compliance_fraction', 1.),
            '효율': p.get('efficiency', 1.), '활동 감소': p.get('activity_reduction_fraction', 1.),
            '시간대 활동 비중': p.get('time_activity_fraction', 1.), '운영 시작시': p.get('daily_start_hour', 0),
            '운영 종료시': p.get('daily_end_hour', 24), '배출 부문': ' · '.join(r['source_sectors']),
            '시행일': ', '.join(r['scheduled_dates']), '정책 근거': r['assumption_note'] or '별도 근거 미입력',
            '계산식': r['formula_note']})
    return pd.DataFrame(rows)


def costs_frame(analysis):
    return pd.DataFrame([{'안': r['plan'], '항목': POLICY_LABELS[r['key']], '고정비 (백만원)': r['fixed'],
        '일 운영비 (백만원/일)': r['daily'], '예정 운영일': r['days'], '변동비 합계 (백만원)': r['variable'],
        '합계 (백만원)': r['total'], '상태': '입력 완료' if r['complete'] else '미입력 포함', '근거': r['source'] or '미입력'}
        for r in analysis['cost_evidence']])


def cases_frame(analysis):
    return pd.DataFrame([{'가정': CASE_LABELS[case['case']], '안': plan,
        'NOx 감축 (t)': r['reduction_tonnes'], '공공 집행비 (백만원)': r['cost_million_krw'],
        '감축 1t당 집행비 (백만원/t)': r['cost_per_tonne'], '감축량 큰 안': PREFERRED[case['preferred_reduction']],
        't당 비용 작은 안': PREFERRED[case['preferred_cost_effectiveness']],
        **{VARIABLE_LABELS[v] + ' 배율': f for v, f in case['assumptions'].items()}}
        for case in analysis['cases'] for plan, r in case['plans'].items()])


def threshold_text(row):
    label = VARIABLE_LABELS[row['variable']]
    metric = '감축량' if row['metric'] == 'reduction_tonnes' else '감축 1t당 비용'
    prefix = f'{label} {row["range"][0]:g}~{row["range"][1]:g}배 · {metric}: '
    if row['status'] == 'incomplete':
        return prefix + '비용 미입력 또는 감축량 0으로 임계점 미산출'
    if row['status'] == 'all_tied':
        return prefix + '유효 범위에서 동률'
    if row['status'] == 'no_crossing':
        return prefix + '입력 범위 안에 동률 임계점 없음'
    values = ', '.join(f'{v:.4g}배' for v in row['values'])
    intervals = ', '.join(f'{a:.4g}~{b:.4g}배' for a, b in row.get('equality_intervals', []))
    points = ' · '.join(filter(None, [values, '동률 구간 ' + intervals if intervals else '']))
    return prefix + points + (' · 순위 역전 있음' if row.get('ranking_reverses') else ' · 동률은 있으나 순위 역전 없음')


def export_csv(calculation, kind):
    a = calculation['compound_analysis']
    if kind == 'evidence':
        frame = evidence_frame(a)
        frame['날짜별 질량 산정 근거'] = [json.dumps(r['daily'], ensure_ascii=False) for r in a['policy_evidence']]
    elif kind == 'costs':
        frame = costs_frame(a)
    elif kind == 'sensitivity':
        frame = cases_frame(a)
        frame['적용값·상한 포화'] = [json.dumps(case['applied'], ensure_ascii=False) for case in a['cases'] for _ in ('A', 'B')]
        frame['단일 변수 곡선'] = json.dumps(a['chart'], ensure_ascii=False)
        frame['동률·역전 임계점'] = json.dumps(a['break_even'], ensure_ascii=False)
    else:
        raise ValueError('지원하지 않는 복합 비교 내보내기입니다.')
    for label, value in [('시군구', a['region']), ('물질', a['pollutant']), ('평가 시작', a['start']),
                         ('평가 종료', a['end']), ('가격연도', a['price_year']), ('입력 해시', calculation['input_hash']),
                         ('분석 해시', calculation['compound_analysis_hash'])]:
        frame[label] = value
    frame['CAPSS 기준연도'] = calculation['input']['base_year']
    frame['자료·모델 버전'] = json.dumps(calculation['versions'], ensure_ascii=False)
    frame['민감도 근거'] = calculation['input']['compound_comparison']['source']
    frame['해석'] = a['interpretation']
    return frame.to_csv(index=False).encode('utf-8-sig')


def compound_html(calculation):
    a = calculation.get('compound_analysis')
    if a is None:
        return ''
    tables = [('정책별 감축 근거', evidence_frame(a)), ('공공 집행비 근거', costs_frame(a)), ('같은 가정의 A/B 비교', cases_frame(a))]
    body = ''.join('<h3>' + title + '</h3><div style="overflow-x:auto">' + frame.to_html(index=False, escape=True, na_rep='미입력 / 미산출') + '</div>' for title, frame in tables)
    return ('<section><h2>차량＋사업장 복합 NOx 비교</h2>'
        f'<p>{escape(a["region"])} · {escape(a["start"])}~{escape(a["end"])} · {a["price_year"]}년 가격 · 단기 할인 미적용</p>'
        f'<p>민감도 범위 근거: {escape(calculation["input"]["compound_comparison"]["source"])}</p>' + body
        + '<h3>동률 임계점과 순위 역전</h3><ul>' + ''.join('<li>' + escape(threshold_text(r)) + '</li>' for r in a['break_even']) + '</ul>'
        + '<h3>계산 범위·가정</h3><ul>' + ''.join('<li>' + escape(c) + '</li>' for c in a['conditions']) + '</ul></section>')
