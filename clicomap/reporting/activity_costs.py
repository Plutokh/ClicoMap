"""Saved physical quantities, prices and annual cashflows, with escaped sources."""
from html import escape
from clicomap.planning.ev_subsidies import uses_subsidy, notice, has_fiscal_cost, COMPARISON_NOTE


def breakdown_html(draft, results):
    p = draft['decision_support']['economics']['activity']
    ev, plant = p['ev'], p['industry']
    stock = p['regions'].get(draft['region'])
    out = ['<div style="overflow-x:auto;overflow-wrap:anywhere">', f'<p>{escape(notice(p))}</p>',
           '<p>수량은 실행 비율 × 대상 범위 × 도입 일정으로 계산한 예상 대수입니다. '
           '전기차 충전기 수는 올림합니다. 산업설비는 한 종류의 대표 설비 가정입니다.</p>']
    if stock:
        out.append(f'<p>지역 {escape(draft["region"])} · 대상 차량 {stock["vehicles"]:,.2f}대 · 대상 사업장 {stock["sites"]:,.2f}곳.</p>')
        out.append(f'<p>수량 근거: {escape(stock["vehicle_source"])}<br>{escape(stock["site_source"])}</p>')
    if uses_subsidy(p):
        subsidy = p['ev_subsidy']
        out.append(f'<p>{p["price_year"]}년 가격 · 전기차 지원 예산 = 신규 전환 대수 × '
                   f'(국비 {subsidy["national"] * 100:g}만원 + 지방비 {subsidy["local"] * 100:g}만원). '
                   '각 차량에 한 번 지급하며 민간 구입비·충전비·운영비·연료 절감은 제외합니다.</p>')
        if has_fiscal_cost(results):
            out.append(f'<p>{escape(COMPARISON_NOTE)}</p>')
    else:
        out.append(f'<p>{p["price_year"]}년 가격 · 전기차 투자비 = 전환 대수 × {ev["incremental_price"]:g}백만원 '
               f'+ 올림(전환 대수 ÷ {ev["vehicles_per_charger"]:g}) × {ev["charger_price"]:g}백만원. '
               f'차량당 연 추가 운영비 {ev["annual_operating"]:g}백만원, 연 절감액 {ev["annual_savings"]:g}백만원.</p>')
    out.append(f'<p>{escape(plant["equipment"])} 투자비 = 도입 사업장 수 × {plant["units_per_site"]:g}대/곳 '
               f'× {plant["capacity_per_unit"]:g}{escape(plant["capacity_unit"])} '
               f'× {plant["price_per_capacity"]:g}백만원/용량단위 × (1 + {plant["installation_pct"]:g}%). '
               f'연 유지비는 설치 포함 투자비의 {plant["annual_om_pct"]:g}%, 설비당 연 절감액 {plant["annual_savings_per_unit"]:g}백만원.</p>')
    out.append('<p>단가 근거: ' + escape(p['ev_subsidy']['source'] if uses_subsidy(p) else ev['source']) + '<br>' + escape(plant['source']) + '</p>')
    out.append('<p>설치비는 해당 연도 초, 운영비·절감액은 연말에 지출하는 연 단위 가정입니다. '
               '운영비·절감액은 일별 설치 수량의 연평균을 적용합니다. 평가 시작 전 설치분의 과거 투자비는 제외합니다. '
               '기준계획의 같은 비용을 빼며, 직접 입력한 총액은 해당 항목의 자동 계산을 대체합니다.</p>')
    for row in results:
        if not row['complete']:
            out.append(f'<p>{row["plan"]}안 미산출: {escape(" / ".join(row.get("reasons", [])))}</p>')
            continue
        out.append(f'<h4>{row["plan"]}안</h4>')
        for label, items in [('대안', row['items']), ('기준계획', row['reference_items'])]:
            for item in items:
                detail = (f'충전기 {item["chargers"]:,}기' if item['chargers'] is not None else
                          f'총 처리용량 {item["capacity"]:,.2f}{escape(item["capacity_unit"])}'
                          if item['capacity'] is not None else '구매 지원금 기준')
                out.append(f'<p>{label} 정책 {item["policy_index"]} · {escape(item["label"])}: '
                           f'종료 시점 {item["quantity"]:,.2f}대 (기간 중 신규 {item["added"]:,.2f}대) · {detail}.</p>')
        if row['overrides']:
            labels = dict(investment='투자비', operating='운영비', savings='절감액', disruption='손실')
            out.append('<p>직접 총액 우선 적용: ' + '·'.join(labels[k] for k in row['overrides']) +
                       '. 위 수량은 정책 실행량이며 이 항목의 비용에는 사용되지 않습니다.</p>')
        capital_label = '지원금·투자비' if uses_subsidy(p) else '투자비'
        out.append(f'<table><thead><tr><th>연도</th><th>{capital_label}</th><th>운영비</th><th>절감액</th><th>손실</th><th>순비용 현재가치</th></tr></thead><tbody>')
        for f in row['cashflows']:
            out.append('<tr><td>' + f['period'] + '</td>' + ''.join(f'<td>{f[k]:,.2f}</td>' for k in
                       ('investment', 'operating', 'savings', 'disruption', 'present_cost')) + '</tr>')
        out.append('</tbody></table><p>금액 단위: 백만원 · 기준계획 대비 증분, 음수는 기준보다 줄어든 비용/절감액.</p>')
    return ''.join(out) + '</div>'
