"""Shared annual company reference; explicit accounting and policy boundaries."""
from html import escape
from urllib.parse import urlsplit


def money(value):
    return '미확보' if value is None else f'{value/100_000_000:,.4f}'.rstrip('0').rstrip('.')


def summary(context):
    last=context['records'][-1];change=last['nominal_expenses_change_krw']
    note='전년 비교는 미산출입니다.' if change is None else f"전년보다 {money(abs(change))}억원 "+('감소' if change<0 else '증가' if change>0 else '변화 없음')+'입니다.'
    return (f"{context['operator']['name']} {last['year']}년 회사 전체 영업비용은 {money(last['operating_expenses_krw'])}억원(매출원가+판매관리비)입니다. "+note+
            ' 연간 명목 회계비용의 참고 이력이며 질문의 정책 대상·기간에 배분한 지급 예산·전환 수익과 구분합니다.')


def operating_rows(context):
    return [dict(회계연도=r['year'],회사영업비용_억원=money(r['operating_expenses_krw']),
        매출원가_억원=money(r['metrics_krw']['cost_of_sales']),판매관리비_억원=money(r['metrics_krw']['sga']),
        영업이익_억원=money(r['metrics_krw']['operating_profit']),순이익_억원=money(r['metrics_krw']['net_income']),
        지분법이익_억원=money(r['metrics_krw']['equity_method_income']),전년영업비용차액_억원=money(r['nominal_expenses_change_krw']))
        for r in context['records']]


def asset_rows(context):
    return [dict(회계연도=r['year'],차량장부취득_억원=money(r['metrics_krw']['asset_vehicle_additions']),
        정부보조금차감계정취득_억원=money(r['metrics_krw']['asset_vehicle_grant_additions']),
        현금흐름표차량취득_원문부호_억원=money(r['metrics_krw']['vehicle_acquisition_cashflow_as_printed']),
        영업현금흐름_억원=money(r['metrics_krw']['operating_cashflow']),정책실제지급설치비=money(r['actual_paid_vehicle_capex_krw']))
        for r in context['records']]


def period_rows(context):
    return [dict(회계연도=r['year'],회계기간=r['period_start']+' → '+r['period_end'],질문기간겹침일=r['overlapping_query_days'],
        질문과같은전체회계연도=r['query_is_same_complete_year'],확보묶음최저공시일=r['earliest_bundle_filing_date'],
        확보묶음최고공시일=r['latest_bundle_filing_date'],공시충돌항목='·'.join(r['conflicting_metrics']) or '없음') for r in context['records']]


def fact_rows(context):
    return [dict(회계연도=r['year'],항목=r['metric'],원문=r['raw'],원문단위=r['unit'],환산원=r['value_krw'],
        출처=r['source_id'],표번호_0부터=r['table_index'],행번호_0부터=r['row_index'],열번호_0부터=r['column_index'],단위표번호_0부터=r['unit_table_index'])
        for r in context['facts']['observations']]


def links(context):
    out=[]
    for s in context['source_version']['verified_sources']:
        url=urlsplit(s['url'])
        if s['id'].endswith('-main') and url.scheme=='https' and url.hostname=='dart.fss.or.kr':
            out.append(dict(label=f"{s['fiscal_current_year']}회계연도 DART 공시 · {s['filing_date']}",url=s['url']))
    return out


def chart_svg(context):
    records=context['records'];values=[r['operating_expenses_krw']/1e8 for r in records if r['operating_expenses_krw'] is not None]
    low,high=min([0]+values),max([0]+values);span=high-low or 1
    parts=['<svg xmlns="http://www.w3.org/2000/svg" role="img" aria-label="같은 회사 연간 영업비용 명목 회계금액 억원" viewBox="0 0 760 190">',
           '<rect width="760" height="190" fill="white"/><text x="45" y="18" font-size="12">영업비용 · 명목 회계금액 · 단위 억원 · 회사 전체</text>',
           f'<text x="3" y="43" font-size="10">{high:.1f}</text><text x="3" y="154" font-size="10">{low:.1f}</text>']
    previous=None
    for i,r in enumerate(records):
        x=60+640*i/max(len(records)-1,1)
        parts.append(f'<text x="{x-12:.1f}" y="178" font-size="11">{r["year"]}</text>')
        if r['operating_expenses_krw'] is None:previous=None;continue
        y=150-110*(r['operating_expenses_krw']/1e8-low)/span
        if previous:parts.append(f'<line x1="{previous[0]:.2f}" y1="{previous[1]:.2f}" x2="{x:.2f}" y2="{y:.2f}" stroke="#12617d" stroke-width="2"/>')
        parts.append(f'<circle cx="{x:.2f}" cy="{y:.2f}" r="3" fill="#12617d"><title>{r["year"]}: {r["operating_expenses_krw"]:,}원</title></circle>')
        previous=(x,y)
    return ''.join(parts)+'</svg>'


def _table(rows):
    if not rows:return ''
    return '<div class="scroll"><table><tr>'+''.join('<th>'+escape(k)+'</th>' for k in rows[0])+'</tr>'+''.join(
        '<tr>'+''.join('<td>'+escape(str(v))+'</td>' for v in r.values())+'</tr>' for r in rows)+'</table></div>'


def fragment(doc):
    context=doc.get('operator_finance_context')
    if context is None:return ''
    cross=context['route_crosscheck']
    return ('<p>'+escape(summary(context))+'</p><details><summary>선택 회사의 연간 회계비용·취득·보조금 참고 근거</summary>'+
        chart_svg(context)+_table(operating_rows(context))+'<p>장부 취득·보조금 차감계정과 현금흐름표 행은 측정 경계와 부호를 보존합니다. 합계에 중복 가산하거나 정책비용으로 배분하지 않습니다.</p>'+
        _table(asset_rows(context))+'<h4>질문 기간과 공시 시점</h4>'+_table(period_rows(context))+
        '<p>확보 묶음의 최저 공시일은 해당 값의 최초 공개일을 뜻하지 않습니다. 공시가 질문 기간 뒤에 있으면 당시 정보집합과도 구분합니다.</p>'+
        '<h4>노선·회사·연료 연결 검토</h4><p>'+escape(cross['inference'])+'</p>'+_table(cross['authorization_rows'])+
        '<ul>'+''.join('<li>'+escape(n)+'</li>' for n in context['limitations'])+'</ul>'+
        ''.join('<p><a href="'+escape(link['url'],quote=True)+'">'+escape(link['label'])+'</a></p>' for link in links(context))+
        '<details><summary>원문 셀·원/천원·당기/전기 근거</summary>'+_table(fact_rows(context))+'</details></details>')
