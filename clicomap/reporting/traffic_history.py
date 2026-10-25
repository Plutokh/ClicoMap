"""Shared traffic evidence display from the frozen historical record only."""
from html import escape
from urllib.parse import urlsplit
from datetime import date


def _value(value):
    return '미산출' if value is None else f'{value:,.2f}'.rstrip('0').rstrip('.')


def summary(context):
    window=context['windows'][0]
    text=(f"서울 TOPIS 주소 기준의 고정 지점·방향 {context['matched_sites']}개를 대조했습니다. "
        f"후보 {context['candidate_sites']}개 중 {context['excluded_sites']}개는 비교 집합에서 제외했습니다. "
        f"조회기간 교통 합계 완비일은 {window['valid_days']}/{window['expected_days']}일입니다. ")
    case=context.get('case_comparison')
    if case:
        event=case['rows'][1]['fixed_panel_full_mean']
        text+='공고일의 고정 지점 통과 합계는 '+_value(event)+'대/일이며, 전주 같은 요일과의 차이는 '+_value(case['event_minus_prior_week'])+'대/일입니다. '
        text+=('직전·직후3일 완비 자료가 부족해 전후 평균 차이는 미산출입니다. ' if case['after_minus_before'] is None else
               '직후−직전3일 평균 차이는 '+_value(case['after_minus_before'])+'대/일입니다. ')
    return text+'지점 통과 대수의 기술적 비교이며 구 전체 주행량·규제 준수율·정책 감축량이 아닙니다.'


def window_rows(context):
    return [dict(기간=w['start']+'부터 '+w['end'],자료존재='확보' if w['source_available'] else '미확보',
        고정지점=context['matched_sites'],완비일=f"{w['valid_days']}/{w['expected_days']}",
        고정지점_일평균통과대수=_value(w['fixed_panel_full_mean'])) for w in context['windows']]


def case_rows(context):
    return [dict(구간=r['period'],시작=r['start'],종료=r['end'],완비일=f"{r['valid_days']}/{r['expected_days']}",
        고정지점_일평균통과대수=_value(r['fixed_panel_full_mean']),
        달력요일='·'.join('월화수목금토일'[n] for n in r['calendar_weekdays']),
        원문요일표시=' / '.join('·'.join(labels) or '미확보' for labels in r['reported_day_labels']))
        for r in context.get('case_comparison',{}).get('rows',[])]


def daily_rows(context,historical_daily):
    pm={(r['window'],r['date']):r['pm25'] for r in historical_daily}
    return [dict(기간=r['window'],날짜=r['date'],달력요일='월화수목금토일'[r['calendar_weekday']],
        원문요일='·'.join(r['reported_day_labels']) or '미확보',완비지점=f"{r['complete_sites']}/{r['expected_sites']}",
        고정지점통과대수=r['fixed_panel_count'],PM25_도시대기일평균=pm.get((r['window'],r['date']))) for r in context['daily']]


def station_rows(context):
    return [dict(지점=r['station_id'],지점명=r['station_name'],방향=r['direction'],구간=r['movement'],
        주소시군구=r['district'],위도=r['latitude'],경도=r['longitude']) for r in context['stations']]


def chart_svg(context,window_id='requested'):
    window=next(w for w in context['windows'] if w['window']==window_id)
    rows=[r for r in context['daily'] if r['window']==window_id]
    peak=max([r['fixed_panel_count'] for r in rows if r['fixed_panel_count'] is not None]+[1])
    parts=['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 900 270" role="img" aria-label="고정 지점 일별 통과 대수">',
        '<title>동일 지점·방향 집합의24시간 통과 대수. 결측을 연결하지 않음. 정책 인과효과 아님.</title>',
        '<path d="M85,25V205H870" fill="none" stroke="#999"/>',
        f'<text x="5" y="35" font-size="12">{peak:,.0f}</text><text x="55" y="205" font-size="12">0</text>',
        f'<text x="85" y="228" font-size="12">{escape(window["start"])}</text><text x="870" y="228" text-anchor="end" font-size="12">{escape(window["end"])}</text>']
    case=context.get('case_comparison') if window_id=='requested' else None
    if case:
        offset=(date.fromisoformat(case['event_date'])-date.fromisoformat(window['start'])).days
        x=85+offset/max(1,window['expected_days']-1)*785
        parts.append(f'<path d="M{x:.2f},25V205" fill="none" stroke="#75558e" stroke-dasharray="3 5"/><text x="{x:.2f}" y="17" text-anchor="middle" font-size="12">공고일=0 · {escape(case["event_date"])}</text>')
    points=[]
    def flush():
        if points:
            parts.append('<polyline fill="none" stroke="#75558e" stroke-width="2" points="'+' '.join(points)+'"/>');points.clear()
    for row in rows:
        value=row['fixed_panel_count']
        if value is None:flush();continue
        x=85+(row['relative_day']-1)/max(1,window['expected_days']-1)*785;y=205-value/peak*180
        points.append(f'{x:.2f},{y:.2f}')
        parts.append(f'<circle cx="{x:.2f}" cy="{y:.2f}" r="3" fill="#75558e"><title>{escape(row["date"])}: {value:,.0f}대/일</title></circle>')
    flush()
    if not any(r['fixed_panel_count'] is not None for r in rows):parts.append('<text x="450" y="110" text-anchor="middle">고정 지점 전일 완비 합계 없음</text>')
    parts.append('<text x="5" y="254" font-size="12">단위 대/일 · 지점 통과 대수의 합 · 고유 차량/구 전체 VKT/정책효과 아님</text></svg>')
    return ''.join(parts)


def _table(rows):
    if not rows:return '<p>비교 가능한 행 없음</p>'
    keys=list(rows[0])
    return '<div class="scroll"><table><tr>'+''.join('<th>'+escape(k)+'</th>' for k in keys)+'</tr>'+''.join(
        '<tr>'+''.join('<td>'+escape('미산출' if row[k] is None else str(row[k]))+'</td>' for k in keys)+'</tr>' for row in rows)+'</table></div>'


def fragment(doc):
    context=doc.get('traffic_context')
    if context is None:
        status=doc['source_snapshot'].get('traffic_history_status')
        return '' if status is None else '<h3>동시 도로 활동량 관측</h3><p>'+escape(status)+'</p>'
    links=[]
    for source in context['source_version']['verified_sources']:
        url=source['url'];parsed=urlsplit(url)
        if parsed.scheme in ('https','http') and parsed.hostname:
            links.append('<p>'+escape(source['id'])+' · 공식 원문 요청 주소(POST): '+escape(url)+' · SHA256 '+escape(source['sha256'])+'</p>')
    case=context.get('case_comparison');case_html=''
    if case:
        case_html=('<h4>같은 공고일의 활동량 비교</h4>'+_table(case_rows(context))+
            '<p>직후−직전 완비 일평균 차이: '+_value(case['after_minus_before'])+'대/일 · 공고일−전주 같은 요일: '+
            _value(case['event_minus_prior_week'])+'대/일. 요일·휴일 보정이나 정책 인과효과가 아닙니다.</p>')
    return ('<h3>동시 도로 활동량 관측</h3><p>'+escape(summary(context))+'</p>'+_table(window_rows(context))+case_html+
        ''.join('<h4>'+escape(w['start']+'부터 '+w['end']+'까지')+'</h4>'+chart_svg(context,w['window']) for w in context['windows'])+
        '<details><summary>같은 달력의 교통·도시대기 관측</summary><p>통과 대수와 PM2.5는 측정 경계·단위가 다릅니다. 상관·원인 기여도를 산출하지 않습니다.</p>'+_table(daily_rows(context,doc['daily']))+'</details>'+
        '<details><summary>고정 지점 · 원문 행은 JSON source_rows에 보존</summary>'+_table(station_rows(context))+'</details><ul>'+
        ''.join('<li>'+escape(v)+'</li>' for v in context['limitations'])+'</ul><p><a href="https://topis.seoul.go.kr/">서울 TOPIS 공식 자료실</a></p>'+''.join(links))
