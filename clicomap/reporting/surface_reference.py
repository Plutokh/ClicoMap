"""Source-qualified station references beside independently labeled reanalysis."""
from html import escape
import json
from clicomap.planning.surface_reference import FIELDS,METHODS
from .pm_clock import _table,window_label,value

STATUS=dict(accepted='적격',sentinel='원문 결측표지',qc_excluded='품질부호 제외',outside_source_range='원문 범위 이탈',
            no_report='해당 시각 보고 없음',archive_year_missing='해당 연도 보관 미확보',outside_archive_file_period='보관 파일의 관측기간 밖')


def summary(context):
    w=next(w for w in context['windows'] if w['window']=='requested' and w['method']=='three_hour')
    t=w['variables']['temperature_c'];v=w['variables']['wind_speed_ms'];name=context['source_version']['station_name']
    return (f"지상 참고는 {name} 보관 보고의 공통3시간 격자 표본입니다. 기온 {t['valid_days']}/{w['expected_days']}일·"
            f"보고 풍속 {v['valid_days']}/{w['expected_days']}일 완비이며 지점 참고값입니다. 구 평균·공고 전체 시간의 연속 평균과 구분합니다.")


def period_rows(context):
    return [dict(기간=window_label(w['window']),방법=METHODS[w['method']],시작=w['start'],종료=w['end'],
        KST표본시각='·'.join(f'{h:02}' for h in w['hours']),변수=FIELDS[f][0],단위=FIELDS[f][1],
        지상완비일=f"{v['valid_days']}/{w['expected_days']}",지상적격표본=f"{v['valid_samples']}/{v['expected_samples']}",
        지상보고표본=v['reported_samples'],지상전기간평균=value(v['full_value']),
        ERA5완비일=f"{v['era5_valid_days']}/{w['expected_days']}",ERA5동일시각표본평균=value(v['era5_full_value']))
        for w in context['windows'] for f in FIELDS for v in [w['variables'][f]]]


def daily_rows(context):
    return [dict(기간=window_label(r['window']),방법=METHODS[r['method']],날짜=r['date'],공고일기준일=r['relative_day'],
        변수=FIELDS[f][0],단위=FIELDS[f][1],지상적격표본=f"{v['valid_samples']}/{v['expected_samples']}",
        지상보고표본=v['reported_samples'],지상완비표본평균=value(v['value']),ERA5동일시각표본평균=value(v['era5_value']))
        for r in context['daily'] for f in FIELDS for v in [r['variables'][f]]]


def source_rows(context,stamp,method='three_hour',window='requested'):
    daily=next((r for r in context['daily'] if r['date']==stamp and r['method']==method and r['window']==window),None)
    if daily is None:return []
    originals={r['utc']:r for group in context['source_rows'].values() for r in group}
    sources={s['id']:s for s in context['source_version']['source_files']}
    output=[]
    for field in FIELDS:
        for s in daily['variables'][field]['samples']:
            row=originals.get(s['utc']);source=sources.get(s['source_id'])
            output.append(dict(변수=FIELDS[field][0],KST표본시각=s['kst_hour'],원문UTC=s['utc'],원문그룹=s['raw'],
                품질부호=s['qc'],판정=STATUS[s['status']],풍속보고종류=s['wind_type'],적격값=s['value'],
                CSV레코드번호=s['record'],CSV종료줄=None if row is None else row['line_end'],
                원문위도=None if row is None else row['latitude'],원문경도=None if row is None else row['longitude'],
                원본=None if source is None else source['path'],원본SHA256=None if source is None else source['sha256']))
    return output


def chart_svg(context,window='requested',method='three_hour'):
    rows=[r for r in context['daily'] if r['window']==window and r['method']==method]
    if not rows:return ''
    lo=min(r['relative_day'] for r in rows);hi=max(r['relative_day'] for r in rows);charts=[]
    for field,(name,unit,_) in FIELDS.items():
        numbers=[r['variables'][field][f] for r in rows for f in ('value','era5_value') if r['variables'][field][f] is not None]
        low=min(numbers) if numbers else 0.;high=max(numbers) if numbers else 1.;pad=max((high-low)*.12,.1);low-=pad;high+=pad
        x=lambda n:20+(n-lo)/max(hi-lo,1)*75
        y=lambda n:166-(n-low)/(high-low)*110
        title=f'{window_label(window)} · {METHODS[method]} · {name} ({unit}) · 지점 보고와 지역 재분석 대용'
        p=[f'<svg width="100%" height="270" role="img" aria-label="{escape(title)}"><title>{escape(title)}</title>',
           f'<text x="2%" y="18" font-size="13" fill="currentColor">{escape(name)} ({escape(unit)})</text>',
           '<rect x="20%" y="46" width="75%" height="130" fill="none" stroke="currentColor" opacity=".25"/>']
        for n in (low,(low+high)/2,high):p.append(f'<text x="18%" y="{y(n)+4:.2f}" text-anchor="end" font-size="12" fill="currentColor">{n:.2f}</text>')
        if lo<=0<=hi:p.append(f'<line x1="{x(0):.3f}%" x2="{x(0):.3f}%" y1="46" y2="176" stroke="currentColor" stroke-dasharray="3 4" opacity=".4"/>')
        for n in sorted({lo,0,hi}):
            if lo<=n<=hi:p.append(f'<text x="{x(n):.3f}%" y="194" text-anchor="middle" font-size="12" fill="currentColor">{n:+d}</text>')
        p.append('<text x="57%" y="214" text-anchor="middle" font-size="12" fill="currentColor">공고일 기준 날짜 (일, 공고일=0)</text>')
        for i,(key,label,dash) in enumerate([('value','지점 보고',''),('era5_value','ERA5 면적대용','6 4')]):
            previous=None;count=0
            for row in rows:
                n=row['variables'][field][key]
                if n is None:previous=None;continue
                count+=1;a,b=x(row['relative_day']),y(n)
                if previous is not None:p.append(f'<line class="surface-reference-series" x1="{previous[0]:.3f}%" y1="{previous[1]:.3f}" x2="{a:.3f}%" y2="{b:.3f}" stroke="currentColor" stroke-width="2" stroke-dasharray="{dash}"/>')
                p.append(f'<circle cx="{a:.3f}%" cy="{b:.3f}" r="2.5" fill="currentColor"><title>{escape(row["date"])} · {escape(label)}: {n:.5f} {escape(unit)}</title></circle>');previous=(a,b)
            yy=234+i*22;p.append(f'<line x1="20%" x2="27%" y1="{yy-4}" y2="{yy-4}" stroke="currentColor" stroke-width="2" stroke-dasharray="{dash}"/><text x="30%" y="{yy}" font-size="12" fill="currentColor">{escape(label)} ({count}/{len(rows)}일)</text>')
        if not numbers:p.append('<text x="57%" y="110" text-anchor="middle" font-size="12" fill="currentColor">완비 값 미확보</text>')
        charts.append(''.join(p)+'</svg>')
    return '<p>'+escape(title.split(' · ')[0]+' · '+METHODS[method]+' · '+rows[0]['date']+'부터 '+rows[-1]['date']+'까지')+'</p>'+''.join(charts)


def fragment(doc):
    context=doc.get('surface_reference_context')
    if context is None:
        note=doc['source_snapshot'].get('surface_reference_status');return '' if not note else '<p>'+escape(note)+'</p>'
    source=context['source_version'];metadata=source['station_metadata']
    first=next(r for r in context['daily'] if r['window']=='requested' and r['method']=='hourly')
    return ('<h4>지상 관측보고의 같은 시각 참고</h4><p>'+escape(summary(context))+'</p>'+
        '<details><summary>보고 간격·완비일·시계열·원문</summary>'+_table(period_rows(context))+
        ''.join(chart_svg(context,w['window'],w['method']) for w in context['windows'])+_table(daily_rows(context))+
        '<ul>'+''.join('<li>'+escape(n)+'</li>' for n in context['limitations'])+'</ul><p>'+escape(source['acquisition_note'])+'</p>'+
        '<details><summary>관측소 계열 식별·현재 장비정보·과거 유효성</summary><pre>'+escape(json.dumps(metadata,ensure_ascii=False,indent=2))+'</pre></details>'+
        '<details><summary>원문 예시 · 조회 첫날 전체 정시 보고</summary><p>모든 비교 창의 UTC·원 토큰·행은 이 HTML의 전체 일별 기록과 CSV·JSON에 보존합니다.</p>'+_table(source_rows(context,first['date'],'hourly'))+'</details></details>')
