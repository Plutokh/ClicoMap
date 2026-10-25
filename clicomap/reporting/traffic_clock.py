"""Inspectable clock-window observations, without unlike-duration effect arithmetic."""
from datetime import date
from html import escape


def value(number):
    if number is None:return '미산출'
    return f'{number:,.4f}'.rstrip('0').rstrip('.') if type(number) is float else f'{number:,}'


def clock_label(context):
    a=context['reference_announcement']
    return f"{a['start_hour']:02}:00–{a['end_hour']:02}:00"


def window_label(key):
    return '조회기간' if key=='requested' else key.removeprefix('prior-')+'년 같은 월일' if key.startswith('prior-') else key


def summary(context):
    if not context['matched_sites']:
        return (f'공고 발령시각 {clock_label(context)}에 맞춰 대조할 고정 지점 집합을 확보하지 못해 합계는 미산출입니다. '
            '확보 월은2024년1월·2025년1월이며 미확보는 무통행이 아닙니다.')
    first=next(w for w in context['windows'] if w['window']=='requested')
    event=next(r for r in context['daily'] if r['window']=='requested' and r['date']==context['reference_announcement']['date'])
    result=f"공고 발령시각 {clock_label(context)}의 같은 {context['matched_sites']}개 지점·방향을 대조했습니다. "
    if event['clock_total'] is None:
        result+=f"공고일 해당 시간대의 가용 완비 지점은 {event['clock_usable_sites']}/{event['expected_sites']}개로 합계는 미산출입니다. "
    else:result+=f"공고일 해당 {context['clock_hours_per_site']}시간의 통과 합계는 {value(event['clock_total'])}대입니다. "
    result+=f"조회 {first['expected_days']}일 중 시간대 합계 완비 {first['clock_valid_days']}일,24시간 합계 완비 {first['full_day_valid_days']}일입니다. "
    return result+'공고 시각에 맞춘 기술통계이며 실제 이행·주행감소·정책 인과효과는 미검증입니다.'


def window_rows(context):
    return [dict(기간=window_label(w['window']),시작=w['start'],종료=w['end'],고정지점=context['matched_sites'],
        공고시간대=clock_label(context),공고시간대완비일=f"{w['clock_valid_days']}/{w['expected_days']}",
        공고시간대_전기간평균통과대수=value(w['clock_full_mean']),
        그밖시간_완비일='해당 시간 없음' if not context['outside_applicable'] else f"{w['outside_valid_days']}/{w['expected_days']}",
        그밖시간_전기간평균통과대수='해당 시간 없음' if not context['outside_applicable'] else value(w['outside_full_mean']),
        전24시간완비일=f"{w['full_day_valid_days']}/{w['expected_days']}",전24시간_전기간평균통과대수=value(w['full_day_full_mean']))
        for w in context['windows']]


def case_rows(context):
    return [dict(구간=r['period'],시작=r['start'],종료=r['end'],
        공고시간대완비일=f"{r['clock_valid_days']}/{r['expected_days']}",공고시간대_평균통과대수=value(r['clock_full_mean']),
        그밖시간_평균통과대수='해당 시간 없음' if not context['outside_applicable'] else value(r['outside_full_mean']),
        전24시간_평균통과대수=value(r['full_day_full_mean']),
        달력요일='·'.join('월화수목금토일'[i] for i in r['calendar_weekdays'])) for r in context['case_comparison']['rows']]


def daily_rows(context):
    return [dict(기간=window_label(r['window']),날짜=r['date'],달력요일='월화수목금토일'[r['calendar_weekday']],
        원문요일='·'.join(r['reported_day_labels']) or '미확보',
        공고시간대_관측셀=f"{r['clock_observed_hour_cells']}/{r['clock_expected_hour_cells']}",
        공고시간대_가용완비지점=f"{r['clock_usable_sites']}/{r['expected_sites']}",공고시간대_전부0의심지점=r['clock_zero_suspect_sites'],
        공고시간대_통과합계=r['clock_total'],그밖시간_관측셀=f"{r['outside_observed_hour_cells']}/{r['outside_expected_hour_cells']}",
        그밖시간_통과합계=r['outside_total'],전24시간_통과합계=r['full_day_total']) for r in context['daily']]


def source_rows(context,stamp):
    rows=[]
    for r in context['source_rows']:
        if r['date']!=stamp:continue
        item=dict(날짜=r['date'],지점=r['station_id'],방향=r['direction'],구간=r['movement'],원문시트=r['source_sheet'],원문행_1부터=r['source_row'])
        item.update({f'{i}시_열{i+7}':'공란' if n is None else str(n) for i,n in enumerate(r['hourly_counts'])})
        rows.append(item)
    return rows


def chart_svg(context,window_id='requested'):
    window=next(w for w in context['windows'] if w['window']==window_id)
    rows=[r for r in context['daily'] if r['window']==window_id]
    peak=max([r['clock_total'] for r in rows if r['clock_total'] is not None]+[1])
    label=clock_label(context);parts=[
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 900 270" role="img" aria-label="공고 시간대 고정 지점 통과 대수">',
        '<title>같은 지점의 공고 시각 범위 합계. 결측은 연결하지 않음. 정책 인과효과 아님.</title>',
        '<path d="M85,25V205H870" fill="none" stroke="#999"/>',
        f'<text x="3" y="35" font-size="12">{peak:,.0f}</text><text x="55" y="205" font-size="12">0</text>',
        f'<text x="85" y="228" font-size="12">{escape(window["start"])}</text><text x="870" y="228" text-anchor="end" font-size="12">{escape(window["end"])}</text>']
    if window_id=='requested':
        offset=(date.fromisoformat(context['reference_announcement']['date'])-date.fromisoformat(window['start'])).days
        x=85+offset/max(1,window['expected_days']-1)*785
        parts.append(f'<path d="M{x:.2f},25V205" stroke="#286b54" stroke-dasharray="3 5"/><text x="{x:.2f}" y="17" text-anchor="middle" font-size="12">공고일=0 · {escape(context["reference_announcement"]["date"])}</text>')
    points=[]
    def flush():
        if points:parts.append('<polyline fill="none" stroke="#286b54" stroke-width="2" points="'+' '.join(points)+'"/>');points.clear()
    for row in rows:
        n=row['clock_total']
        if n is None:flush();continue
        x=85+(row['relative_day']-1)/max(1,window['expected_days']-1)*785;y=205-n/peak*180
        points.append(f'{x:.2f},{y:.2f}')
        parts.append(f'<circle cx="{x:.2f}" cy="{y:.2f}" r="3" fill="#286b54"><title>{escape(row["date"])} · {label}: {n:,}대</title></circle>')
    flush()
    if not any(r['clock_total'] is not None for r in rows):parts.append('<text x="450" y="110" text-anchor="middle">고정 지점 시간대 완비 합계 없음</text>')
    return ''.join(parts)+f'<text x="5" y="254" font-size="12">{label} · {context["clock_hours_per_site"]}시간 통과 합계 · 단위 대 · 결측 유지 · 정책효과 미검증</text></svg>'


def _table(rows):
    if not rows:return '<p>해당 원문 행 없음</p>'
    keys=list(rows[0])
    return '<div class="scroll"><table><tr>'+''.join('<th>'+escape(k)+'</th>' for k in keys)+'</tr>'+''.join(
        '<tr>'+''.join('<td>'+escape('미산출' if r[k] is None else str(r[k]))+'</td>' for k in keys)+'</tr>' for r in rows)+'</table></div>'


def fragment(doc):
    context=doc.get('traffic_clock_context')
    if context is None:
        note=doc['source_snapshot'].get('traffic_clock_status')
        return '' if note is None else '<p>'+escape(note)+'</p>'
    case=context['case_comparison']
    return ('<h4>공고 발령시간에 맞춘 교통 관측</h4><p>'+escape(summary(context))+'</p>'+
        '<details><summary>시간대별 완결성·과거 비교·원문 셀</summary>'+_table(window_rows(context))+_table(case_rows(context))+
        '<p>같은 공고 시각 범위의 직후−직전3일 평균 차이: '+value(case['clock_after_minus_before'])+'대. 공고일−전주 같은 요일: '+value(case['clock_event_minus_prior_week'])+'대. 요일·휴일 보정과 정책 인과효과는 미검증입니다.</p>'+
        ''.join(chart_svg(context,w['window']) for w in context['windows'] if w['source_available'])+
        _table(daily_rows(context))+'<details><summary>공고일 원문 셀 · 다른 날짜는 JSON source_rows에 보존</summary>'+
        _table(source_rows(context,context['reference_announcement']['date']))+'</details><p>'+escape(context['timezone_basis'])+'</p><ul>'+
        ''.join('<li>'+escape(n)+'</li>' for n in context['limitations'])+'</ul></details>')
