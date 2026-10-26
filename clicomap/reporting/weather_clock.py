"""Shared weather background language, tables, event-zero plots and source lineage."""
from html import escape
from clicomap.planning.weather_clock import FIELDS
from .pm_clock import _table, window_label, value


def label(context):
    e=context['reference_announcement'];return f"{e['start_hour']:02}:00–{e['end_hour']:02}:00"


def summary(context):
    w=next(w for w in context['windows'] if w['period']=='requested')
    joint='PM은 별도 미확보입니다.' if w['joint_complete_days'] is None else f"PM·기상 동시 완비는 {w['joint_complete_days']}/{w['expected_days']}일입니다."
    return f"같은 시각 {label(context)}의 재분석 기상 배경은 {w['weather_complete_days']}/{w['expected_days']}일 완비입니다. "+joint+' 0.25° 격자의 면적가중 공간 대용이며 현장 기상 관측·기상보정된 정책효과와 구분합니다.'


def period_rows(context,case=False):
    rows=context['case_comparison'] if case else context['windows'];output=[]
    for r in rows:
        for field,(name,unit,kind,*_) in FIELDS.items():
            v=r['variables'][field]
            output.append(dict(기간=r['period'] if case else window_label(r['period']),시작=r['start'],종료=r['end'],변수=name,
                집계='구간 누적강수 합' if kind=='accum' else '정시 순간값 표본평균',단위=unit,완비일=f"{v['valid_days']}/{r['expected_days']}",
                전기간값=value(v['full_value']),PM완비일='미확보' if r['pm_complete_days'] is None else r['pm_complete_days'],
                기상4종완비일=r['weather_complete_days'],PM기상동시완비일='미확보' if r['joint_complete_days'] is None else r['joint_complete_days']))
    return output


def daily_rows(context):
    return [dict(기간=window_label(r['window']),날짜=r['date'],공고일기준일=r['relative_day'],변수=FIELDS[f][0],단위=FIELDS[f][1],
        집계='구간 누적강수 합' if FIELDS[f][2]=='accum' else '정시 순간값 표본평균',표본=f"{v['valid_samples']}/{v['expected_samples']}",값=v['value'],
        기존24시간값=r['legacy_daily_reconciliation'][f]['existing_daily_value'],기존24시간대조=r['legacy_daily_reconciliation'][f]['matches'])
        for r in context['daily'] for f in FIELDS for v in [r['variables'][f]]]


def source_rows(context,stamp):
    selected=next((r for r in context['daily'] if r['window']=='requested' and r['date']==stamp),None)
    if selected is None:selected=next((r for r in context['daily'] if r['date']==stamp),None)
    if selected is None:return []
    sources={s['id']:s for s in context['source_version']['verified_sources']};profiles={p['source_id']:p for p in context['source_version']['profiles']}
    native=dict(wind_speed_mean_ms='u10/v10',pblh_m='blh',temperature_2m_c='t2m',precipitation_mm='tp')
    rows=[]
    for f in FIELDS:
        v=selected['variables'][f]
        for sample in v['samples']:
            source=sources.get(sample['source_id']);profile=profiles.get(sample['source_id']);short=native[f].split('/')[0]
            rows.append(dict(KST날짜=stamp,변수=FIELDS[f][0],원본변수=native[f],종류=FIELDS[f][2],UTC유효시각=sample['utc'],
                UTC좌표위치=sample['source_time_index'],지역면적가중파생값=sample['value'],단위=FIELDS[f][1],
                원본=None if source is None else source['path'],멤버=None if profile is None else profile['members'][short],
                원본SHA256=None if source is None else source['sha256']))
    return rows


def chart_svg(context,window='requested'):
    rows=[r for r in context['daily'] if r['window']==window];charts=[]
    if not rows:return ''
    lo=min(r['relative_day'] for r in rows);hi=max(r['relative_day'] for r in rows);span=max(hi-lo,1)
    for field,(name,unit,kind,*_) in FIELDS.items():
        values=[r['variables'][field]['value'] for r in rows if r['variables'][field]['value'] is not None]
        low=min(values) if values else 0.;high=max(values) if values else 1.;padding=max((high-low)*.12,.01)
        low-=padding;high+=padding
        x=lambda n:20+(n-lo)/span*75
        y=lambda n:166-(n-low)/(high-low)*110
        title=f'{window_label(window)} · {name} ({unit}) · '+('구간 누적합' if kind=='accum' else '순간값 표본평균')
        p=[f'<svg width="100%" height="225" role="img" aria-label="{escape(title)}"><title>{escape(title)}</title>',
            f'<text x="2%" y="18" font-size="13" fill="currentColor">{escape(name)} ({escape(unit)})</text>',
            '<rect x="20%" y="46" width="75%" height="130" fill="none" stroke="currentColor" opacity=".25"/>']
        for n in (low,(low+high)/2,high):p.append(f'<text x="18%" y="{y(n)+4:.2f}" text-anchor="end" font-size="12" fill="currentColor">{n:.2f}</text>')
        if lo<=0<=hi:p.append(f'<line x1="{x(0):.3f}%" x2="{x(0):.3f}%" y1="46" y2="176" stroke="currentColor" stroke-dasharray="3 4" opacity=".5"/>')
        for n in sorted({lo,0,hi}):
            if lo<=n<=hi:p.append(f'<text x="{x(n):.3f}%" y="194" text-anchor="middle" font-size="12" fill="currentColor">{n:+d}</text>')
        p.append('<text x="57%" y="216" text-anchor="middle" font-size="12" fill="currentColor">공고일 기준 날짜 (일, 공고일=0)</text>')
        previous=None
        for row in rows:
            number=row['variables'][field]['value']
            if number is None:previous=None;continue
            a,b=x(row['relative_day']),y(number)
            if previous is not None:p.append(f'<line class="weather-clock-series" x1="{previous[0]:.3f}%" y1="{previous[1]:.3f}" x2="{a:.3f}%" y2="{b:.3f}" stroke="currentColor" stroke-width="2"/>')
            p.append(f'<circle cx="{a:.3f}%" cy="{b:.3f}" r="3" fill="currentColor"><title>{escape(row["date"])}: {number:.5f} {escape(unit)}</title></circle>');previous=(a,b)
        if not values:p.append('<text x="57%" y="110" text-anchor="middle" font-size="12" fill="currentColor">완비 값 미확보</text>')
        charts.append(''.join(p)+'</svg>')
    return '<p>'+escape(window_label(window)+' · '+rows[0]['date']+'부터 '+rows[-1]['date']+'까지')+'</p>'+''.join(charts)


def fragment(doc):
    context=doc.get('weather_clock_context')
    if context is None:
        note=doc['source_snapshot'].get('weather_clock_status');return '' if note is None else '<p>'+escape(note)+'</p>'
    return '<h4>공고 시각의 기상 배경·공고일=0 비교</h4><p>'+escape(summary(context))+'</p><details><summary>기상 시간대의 완결성·시계열·출처</summary>'+_table(period_rows(context))+_table(period_rows(context,True))+''.join(chart_svg(context,w['period']) for w in context['windows'])+_table(daily_rows(context))+'<ul>'+''.join('<li>'+escape(n)+'</li>' for n in context['limitations'])+'</ul><p>'+escape(context['source_version']['acquisition_note'])+'</p><details><summary>원본 UTC 시각·변수와 면적가중 파생값</summary>'+''.join(_table(source_rows(context,d)) for d in sorted({r['date'] for r in context['daily']}))+'</details></details>'
