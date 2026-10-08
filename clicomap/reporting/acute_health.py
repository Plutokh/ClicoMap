"""Portable acute-health evidence, escaped and based only on saved results."""
from html import escape


def acute_html(calculation):
    result = calculation.get('acute_health_result')
    if not result:
        return ''
    rows = []
    for r in result['plans']:
        if r['status'] != 'complete':
            rows.append(f'<tr><th>{r["plan"]}안</th><td colspan="4">{escape(r["reason"])}</td></tr>')
            continue
        rows.append(f'<tr><th>{r["plan"]}안</th><td>{r["mean_pm25_reduction"]:.6g}</td>'
                    f'<td>{r["avoided_cases"]["central"]:.6g}</td><td>{r["benefit_million_krw"]["central"]:.6g}</td>'
                    f'<td>{r["benefit_million_krw"]["low"]:.6g}~{r["benefit_million_krw"]["high"]:.6g}</td></tr>')
    links = ' · '.join(f'<a href="{escape(u, quote=True)}">출처 {i+1}</a>' for i, u in enumerate(result['sources']))
    return ('<h2>단기 건강편익 · 연구 대표값</h2><p>배출→농도 환산은 검증되지 않은 대표 가정입니다. '
            '회피 사망은 통계적 기대값이며 장기 건강편익과 합산하지 않습니다.</p>'
            '<table><tr><th>안</th><th>PM2.5 감소 가정(µg/m³)</th><th>회피 사망 기대값(건)</th>'
            '<th>금전 환산(백만원)</th><th>연구 계수만 바꾼 범위(백만원)</th></tr>' + ''.join(rows) + '</table>'
            f'<p>{escape(result["baseline_note"])}</p><p>{escape(result["profile"]["note"])}</p>'
            f'<p>전 연령 {result["profile"]["population"]:,.0f}명 · {result["profile"]["price_year"]}년 가격 · '
            f'종료 다음 날 {escape(result["followup_end"])}까지 당일·전일 평균 노출 반영.</p>'
            f'<p>{escape(result["note"])}</p><p>{links}</p>')
