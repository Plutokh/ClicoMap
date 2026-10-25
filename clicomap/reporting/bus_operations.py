"""Inspectable descriptive bus history shared by UI and frozen exports."""
from datetime import date, timedelta
from html import escape


def value(number):
    return '미산출' if number is None else f'{number:,.4f}'.rstrip('0').rstrip('.')


def summary(context):
    p = context['windows'][0]
    return (f"서울 {context['route']}번 노선명 전체 구간의 정산 자료는 {p['source_days']}/{p['expected_days']}일, "
            f"전기간 완비 운행건수 일평균은 {value(p['full_trip_mean'])}입니다. "
            '선택 시군구 안의 활동량과 다릅니다. 거리 단위·차량군 연결이 미검증이어서 배출·실제 비용을 산출하지 않습니다.')


def window_rows(context):
    return [dict(기간=p['start']+'~'+p['end'],원문존재일=f"{p['source_days']}/{p['expected_days']}",
        유효일부분평균=value(p['partial_trip_mean']),전기간완비평균=value(p['full_trip_mean']),
        조회기간빼기과거=value(p['requested_minus_prior_full_trip_mean']),소수정산건수일=p['fractional_trip_days'])
        for p in context['windows']]


def daily_rows(context):
    return [dict(날짜=r['date'],노선명=r['route'],원문운행건수=r['trips'],
        원문거리값_단위미검증=r['distance_as_published'],엑셀행=r['source_row']) for r in context['source_rows']]


def chart_svg(context):
    periods = context['windows']
    rows = {r['date']:r for r in context['source_rows']}
    values = [r['trips'] for r in rows.values() if any(p['start']<=r['date']<=p['end'] for p in periods)]
    maximum = max(values, default=1) or 1
    width, height = 760, 220
    colors = ['#12617d','#ab5c21','#8b4789','#557d37']
    parts = ['<svg xmlns="http://www.w3.org/2000/svg" role="img" aria-label="같은 노선명 정산 운행건수 시계열" viewBox="0 0 760 220">',
             '<rect width="760" height="220" fill="white"/><text x="35" y="18" font-size="12">운행건수 원문 수치 · 결측은 선을 연결하지 않음</text>']
    parts.append(f'<text x="3" y="44" font-size="10">{maximum:g}</text><text x="15" y="164" font-size="10">0</text>')
    for index, p in enumerate(periods):
        first = date.fromisoformat(p['start']); count = p['expected_days']; previous = None
        for i in range(count):
            row = rows.get((first+timedelta(days=i)).isoformat())
            if row is None:
                previous = None
                continue
            x, y = 40+650*i/max(count-1,1), 160-120*row['trips']/maximum
            color = colors[index%len(colors)]
            if previous:
                parts.append(f'<line x1="{previous[0]:.2f}" y1="{previous[1]:.2f}" x2="{x:.2f}" y2="{y:.2f}" stroke="{color}"/>')
            parts.append(f'<circle cx="{x:.2f}" cy="{y:.2f}" r="2" fill="{color}"><title>{escape(row["date"])}: {row["trips"]}</title></circle>')
            previous = (x,y)
        parts.append(f'<text x="{35+(index%2)*365}" y="{185+(index//2)*17}" font-size="11" fill="{colors[index%len(colors)]}">{escape(p["start"])} → {escape(p["end"])}</text>')
    case = context.get('case_comparison')
    if case and periods:
        day0 = (date.fromisoformat(case['event_date'])-date.fromisoformat(periods[0]['start'])).days
        count = periods[0]['expected_days']
        if 0<=day0<count:
            x=40+650*day0/max(count-1,1)
            parts.append(f'<line x1="{x:.2f}" x2="{x:.2f}" y1="25" y2="165" stroke="#555" stroke-dasharray="4 4"/><text x="{x+4:.2f}" y="35" font-size="11">공고일=0</text>')
    return ''.join(parts)+'</svg>'


def fragment(doc):
    context = doc.get('bus_operations_context')
    if context is None:
        return ''
    rows = window_rows(context)
    table = '<table><tr>'+''.join('<th>'+escape(k)+'</th>' for k in rows[0])+'</tr>'+''.join(
        '<tr>'+''.join('<td>'+escape(str(v))+'</td>' for v in r.values())+'</tr>' for r in rows)+'</table>'
    case = context.get('case_comparison')
    note = '' if not case else '<p>공고 직후−직전3일 완비 평균 차이 '+value(case['after_minus_before_full_trip_mean'])+'; 공고일−전주 같은 요일 '+value(case['event_minus_prior_week_full_trip_mean'])+' · 정책효과 아님.</p>'
    return ('<details><summary>선택한 서울 버스 노선의 과거 정산 운행건수</summary><p>'+escape(summary(context))+
            '</p>'+chart_svg(context)+table+note+'<ul>'+''.join('<li>'+escape(n)+'</li>' for n in context['limitations'])+'</ul></details>')
