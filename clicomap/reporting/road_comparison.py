"""Snapshot-only, escaped road comparison report and sensitivity CSV."""
from html import escape
import pandas as pd

PREFERRED = {'A': 'A안 감축량 큼', 'B': 'B안 감축량 큼', 'tie': '동률'}
CASES = {'low': '낮음', 'base': '기준', 'high': '높음'}


def break_even_text(analysis):
    value = analysis['break_even']
    fixed = f'A안 준수율 {value["fixed_a_compliance"]:.1%} 고정'
    if value['status'] == 'crossing':
        return f'{fixed} · B안 준수율 {value["b_compliance"]:.2%}에서 기간 NOx 감축량 동률'
    if value['status'] == 'all_tied':
        return f'{fixed} · B안 준수율 0~100% 전 범위에서 동률'
    return f'{fixed} · B안 준수율 0~100% 안에 동률 전환점 없음'


def sensitivity_csv(calculation):
    analysis = calculation['road_analysis']
    frame = pd.DataFrame(analysis['cases'])
    for key in ('region', 'sector', 'pollutant', 'start', 'end', 'interpretation'):
        frame[key] = analysis[key]
    frame['activity_profile_source'] = analysis['profile']['source']
    frame['input_hash'] = calculation['input_hash']
    frame['road_analysis_hash'] = calculation['road_analysis_hash']
    return frame.to_csv(index=False).encode('utf-8-sig')


def _chart_svg(analysis):
    rows = analysis['chart']
    values = [r['reduction_tonnes'] for r in rows]
    low, high = min(0., *values), max(0., *values)
    span = high - low or 1.
    def point(row):
        return f'{60 + 560 * row["b_compliance"]:.2f},{200 - 150 * (row["reduction_tonnes"] - low) / span:.2f}'
    curves = ''.join(f'<polyline fill="none" stroke="{color}" stroke-width="3" points="'
        + ' '.join(point(r) for r in rows if r['plan'] == plan) + '"/>'
        for plan, color in (('A', '#2563eb'), ('B', '#d97706')))
    return ('<svg role="img" aria-label="B안 준수율에 따른 A/B 기간 NOx 감축량" viewBox="0 0 660 250" style="width:100%;max-width:660px">'
        '<path d="M60 35V200H620" fill="none" stroke="#64748b"/>'
        f'<text x="8" y="48" font-size="12">{high:.3g} t</text><text x="8" y="204" font-size="12">{low:.3g} t</text>'
        '<text x="60" y="222" font-size="12">0%</text><text x="585" y="222" font-size="12">100%</text>'
        '<text x="235" y="244" font-size="12">B안 준수율 (A안 기준 고정)</text>'
        '<text x="410" y="20" fill="#2563eb" font-size="13">A안</text><text x="465" y="20" fill="#d97706" font-size="13">B안</text>'
        + curves + '</svg>')


def road_html(calculation):
    analysis = calculation.get('road_analysis')
    if analysis is None:
        return ''
    rows = ''.join(f'<tr><th>{CASES[r["case"]]}</th><td>{r["a_compliance"]:.1%}</td><td>{r["b_compliance"]:.1%}</td>'
        f'<td>{r["a_reduction_tonnes"]:.6g}</td><td>{r["b_reduction_tonnes"]:.6g}</td><td>{PREFERRED[r["preferred"]]}</td></tr>' for r in analysis['cases'])
    profile = analysis['profile']
    allocation = '균등 배분' if profile['mode'] == 'uniform' else (
        f'평일 {profile["weekday"]:g} · 주말 {profile["weekend"]:g} · 공휴일 {profile["holiday"]:g}; '
        + '월별 상대 활동량: ' + ', '.join(f'{v:g}' for v in profile['months']))
    holidays = ', '.join(profile['holidays']) or '입력 없음'
    checks = ' · '.join(f'{r["year"]}년 가중치 합 {r["annual_weight_sum"]:.10g}' for r in analysis['annual_checks'])
    return (f'<section><h2>도로이동 NOx A/B 분석</h2><p>{escape(analysis["region"])} · {escape(analysis["start"])} ~ {escape(analysis["end"])} · 도로이동 부문만 포함</p>'
        f'<p>활동 패턴: {escape(allocation)}<br>공휴일: {escape(holidays)}<br>근거·가정: {escape(profile["source"])}<br>{escape(checks)}</p>'
        '<p>전체 연도에서 정규화합니다. 부분 기간만 재정규화하지 않습니다. 공휴일 입력은 정책 시행일을 자동 제외하지 않습니다.</p>'
        '<table><tr><th>가정</th><th>A 준수율</th><th>B 준수율</th><th>A 감축량 (t)</th><th>B 감축량 (t)</th><th>감축량 비교</th></tr>'
        + rows + '</table>' + _chart_svg(analysis)
        + f'<p>{escape(break_even_text(analysis))}</p>'
        + ('<p>가정 범위에서 순위가 바뀝니다. 조건을 확인한 뒤 대안을 선택하세요.</p>' if analysis['ranking_changes'] else '<p>입력한 세 가정에서 A/B 순위 역전은 없습니다.</p>')
        + '<p>감축량은 기준 − 대안이며 음수는 기준보다 배출 증가입니다. 입력 가정의 민감도이며 확률·예측 신뢰구간 또는 실제 정책효과 검증이 아닙니다.</p></section>')
