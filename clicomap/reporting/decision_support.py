"""Readable optional decision inputs, rendered from the saved calculation only."""
from html import escape
from clicomap.planning.economics import compare_costs


def support_html(draft, calculation=None):
    support = draft.get('decision_support', {})
    if not support:
        return ''
    parts = ['<h2>농도 참고값과 직접 비용</h2>']
    baseline = support.get('baseline')
    if baseline:
        value = baseline['pm25']
        parts.append('<p>계획에 기록한 PM2.5: ' + ('미입력' if value is None else f'{value:g} µg/m³')
                     + ' · 기준일: ' + escape(baseline['date']) + ' · 지역: ' + escape(baseline['region'])
                     + ' · 출처: ' + escape(baseline['source']) + '</p>')
        parts.append('<p>관측 참고값이며 A/B 정책 적용 후 농도 예측이 아닙니다. 수일~수주 정책 농도 예측은 미산출입니다.</p>')
    if 'compound_comparison' in draft:
        parts.append('<p>비용 카드와 예산 판정은 복합 비용 근거표의 공공 집행비를 사용합니다. 기존 감축량 대표 단가는 적용하지 않습니다. 민간 손실·건강편익·절감액은 이 집행비 범위에 포함하지 않습니다.</p>')
        return ''.join(parts)
    results = compare_costs(draft, calculation)
    if results:
        parts.append('<p>단위: 백만원. 기준계획 대비 대안 전체의 추가 비용입니다. 순비용 = 비용 − 절감액, 음수는 순절감. 건강·사회적 편익은 포함하지 않습니다.</p>')
        config = support['economics']
        if 'representative' in config:
            from clicomap.planning.representative import NOTICE
            parts.append('<p><strong>' + escape(NOTICE) + '</strong></p>')
            parts.append('<p>자동 비용은 선택 지역의 감축량만 포함합니다. 다른 지역 비용은 제외하며, 직접 입력한 총액은 우선 적용합니다. 절감액·손실의 기본 0은 제외 가정입니다.</p>')
            p = config['representative']
            parts.append(f'<p>적용 단가 ({p["price_year"]}년 백만원): 투자 {p["investment_per_tpy"]:g}/연간 감축능력 t, '
                         f'운영 {p["operating_per_tonne"]:g}/t, 절감 {p["savings_per_tonne"]:g}/t, 손실 {p["disruption_per_tonne"]:g}/t.</p>')
        if 'activity' in config:
            from .activity_costs import breakdown_html
            parts.append(f'<p>연 할인율: {config["discount_pct"]:g}%.</p>')
            parts.append(breakdown_html(draft, results))
        elif draft['project_kind'] == 'long_term':
            parts.append(f'<p>초기 투자비는 시작 시점, 반복 금액은 매년 말 동일하게 발생한다고 가정합니다. 연 할인율: {config["discount_pct"]:g}%.</p>')
        else:
            parts.append('<p>금액은 단기 평가기간 전체의 합계이며 일수 곱셈·할인은 적용하지 않습니다.</p>')
        rows = []
        for result in results:
            label = result['plan']
            if not result['complete']:
                rows.append(f'<tr><td>{label}</td><td colspan="4">미입력 금액이 있어 미산출</td></tr>')
            else:
                rows.append('<tr><td>' + label + '</td>' + ''.join(f'<td>{result[key]:,.2f}</td>' for key in ('total_cost', 'total_savings', 'net_cost', 'present_cost')) + '</tr>')
        parts.append('<table><thead><tr><th>대안</th><th>총비용</th><th>총절감액</th><th>순비용</th><th>현재가치 순비용</th></tr></thead><tbody>' + ''.join(rows) + '</tbody></table>')
        parts.append('<p>비용 산정 근거: ' + escape(config['note']) + '</p>')
    return ''.join(parts)
