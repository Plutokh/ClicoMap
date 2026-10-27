"""Frozen source223 references and explicit product-version comparisons."""
from datetime import datetime,timezone
from html import escape
import json
from clicomap.planning.ghcnh_reference import FIELDS,METHODS,KST,decode
from .pm_clock import _table,window_label,value

STATUS=dict(accepted='적격 보고(Good)',value_missing='원문 값 없음',source_unreviewed='미검토 원천',
    station_unreviewed='원문 지점 미확인',calculated_excluded='계산표시값·평균 제외',removed_excluded='제거표시값·평균 제외',
    quality_excluded='다른 품질·평균 제외',report_type_excluded='다른 보고형·평균 제외',measurement_unreviewed='미검토 측정코드',
    inconsistent_wind='풍속·측정코드 불일치',archive_year_missing='해당 연도 미확보',outside_archive_file_period='보관기간 밖',no_report='해당 정시 보고 없음')


def summary(context):
    w=next(w for w in context['windows'] if w['window']=='requested' and w['method']=='three_hour')
    t=w['variables']['temperature_c'];v=w['variables']['wind_speed_ms']
    return (f"선택한 후속 지상 참고는 {context['source_version']['station_name']} GHCNh 원천223의 공통3시간 SYNOP입니다. "
            f"기온 {t['valid_days']}/{w['expected_days']}일·보고 풍속 {v['valid_days']}/{w['expected_days']}일 적격이며 계산표시값은 제외했습니다. 지점 참고값입니다.")


def period_rows(context):
    return [dict(기간=window_label(w['window']),방법=METHODS[w['method']],시작=w['start'],종료=w['end'],
        KST표본시각='·'.join(f'{h:02}' for h in w['hours']),변수=FIELDS[f][0],단위=FIELDS[f][1],
        GHCNh적격일=f"{v['valid_days']}/{w['expected_days']}",적격표본=f"{v['valid_samples']}/{v['expected_samples']}",
        원문행표본=v['row_samples'],값있는표본=v['reported_samples'],전기간평균=value(v['full_value']),
        ERA5완비일=f"{v['era5_valid_days']}/{w['expected_days']}",ERA5동일시각평균=value(v['era5_full_value']),
        ISD대조완비일='미연결' if context['legacy_source_version'] is None else f"{v['source_comparison_days']}/{w['expected_days']}",GHCNh빼기ISD_전기간평균차=value(v['ghcnh_minus_isd']))
        for w in context['windows'] for f in FIELDS for v in [w['variables'][f]]]


def daily_rows(context):
    return [dict(기간=window_label(r['window']),방법=METHODS[r['method']],날짜=r['date'],공고일기준일=r['relative_day'],
        변수=FIELDS[f][0],단위=FIELDS[f][1],적격표본=f"{v['valid_samples']}/{v['expected_samples']}",
        원문행표본=v['row_samples'],값있는표본=v['reported_samples'],GHCNh적격평균=value(v['value']),
        ERA5동일시각평균=value(v['era5_value']),ISD적격평균=value(v['isd_value']),GHCNh빼기ISD=value(v['ghcnh_minus_isd']),
        공고시간전체원문행=r['report_rows_in_period'],그중정시외행=r['off_clock_rows_in_period'])
        for r in context['daily'] for f in FIELDS for v in [r['variables'][f]]]


def metadata_rows(context):
    meta=context['source_version']['station_metadata'];raw=meta['ghcnh_inventory'];current=meta['kma_current']
    return [dict(근거='제품 원문·보관 목록',위도=raw['LATITUDE'],경도=raw['LONGITUDE'],고도_m=raw['ELEVATION'],풍속계지상높이_m='미확인'),
            dict(근거='현재 국내 지점정보',위도=current['latitude'],경도=current['longitude'],고도_m=current['ground_elevation_m'],풍속계지상높이_m=current['wind_sensor_height_m'])]


def _source_fields(row,source):
    return dict(CSV레코드번호=None if row is None else row['record'],CSV종료줄=None if row is None else row['line_end'],
        원문위도=None if row is None else row['latitude'],원문경도=None if row is None else row['longitude'],
        원본=None if source is None else source['path'],원본SHA256=None if source is None else source['sha256'])


def source_rows(context,stamp,method='three_hour',window='requested'):
    daily=next((r for r in context['daily'] if r['date']==stamp and r['method']==method and r['window']==window),None)
    if daily is None:return []
    originals={r['utc']:r for group in context['source_rows'].values() for r in group}
    sources={s['id']:s for s in context['source_version']['source_files']};output=[]
    for field in FIELDS:
        for s in daily['variables'][field]['samples']:
            output.append(dict(변수=FIELDS[field][0],KST표본시각=s['kst_hour'],원문UTC=s['utc'],원문수치=s['raw'],
                품질부호=s['qc'],보고형=s['report'],측정코드=s['measurement'],원천코드=s['source'],원천지점=s['source_station'],
                판정=STATUS[s['status']],원문해석값=s['source_value'],평균에쓰는값=s['value'],
                **_source_fields(originals.get(s['utc']),sources.get(s['source_id']))))
    return output


def off_clock_rows(context,stamp):
    sources={s['id']:s for s in context['source_version']['source_files']};output=[];event=context['reference_announcement']
    for group in context['source_rows'].values():
        for row in group:
            local=datetime.fromisoformat(row['utc']).replace(tzinfo=timezone.utc).astimezone(KST)
            if local.date().isoformat()!=stamp or not event['start_hour']<=local.hour<event['end_hour'] or local.minute==local.second==0:continue
            for field in FIELDS:
                s=decode(row['variables'][field],field,context['source_version']['original_station_id'])
                output.append(dict(변수=FIELDS[field][0],원문UTC=row['utc'],KST=local.isoformat(),원문수치=s['raw'],품질부호=s['qc'],
                    보고형=s['report'],원천코드=s['source'],원문판정=STATUS[s['status']],집계제외='선택한 정시 표본이 아님',
                    **_source_fields(row,sources[row['source_id']])))
    return output


def chart_svg(context,window='requested',method='three_hour'):
    rows=[r for r in context['daily'] if r['window']==window and r['method']==method]
    if not rows:return ''
    series=[('value','GHCNh 보고',''),('era5_value','ERA5 면적대용','7 3')]
    if context['legacy_source_version'] is not None:series.append(('isd_value','ISD 보고','2 3'))
    lo=min(r['relative_day'] for r in rows);hi=max(r['relative_day'] for r in rows);charts=[]
    for field,(name,unit,_,_) in FIELDS.items():
        numbers=[r['variables'][field][k] for r in rows for k,_,_ in series if r['variables'][field][k] is not None]
        low=min(numbers) if numbers else 0.;high=max(numbers) if numbers else 1.;pad=max((high-low)*.12,.1);low-=pad;high+=pad
        x=lambda n:20+(n-lo)/max(hi-lo,1)*75
        y=lambda n:166-(n-low)/(high-low)*110
        title=f'{window_label(window)} · {METHODS[method]} · {name} ({unit}) · 후속 보고·재분석·자료 버전'
        p=[f'<svg width="100%" height="{226+22*len(series)}" role="img" aria-label="{escape(title)}"><title>{escape(title)}</title>',
            f'<text x="2%" y="18" font-size="13" fill="currentColor">{escape(name)} ({escape(unit)})</text>',
            '<rect x="20%" y="46" width="75%" height="130" fill="none" stroke="currentColor" opacity=".25"/>']
        for n in (low,(low+high)/2,high):p.append(f'<text x="18%" y="{y(n)+4:.2f}" text-anchor="end" font-size="12" fill="currentColor">{n:.2f}</text>')
        if lo<=0<=hi:p.append(f'<line x1="{x(0):.3f}%" x2="{x(0):.3f}%" y1="46" y2="176" stroke="currentColor" stroke-dasharray="3 4" opacity=".4"/>')
        for n in sorted({lo,0,hi}):
            if lo<=n<=hi:p.append(f'<text x="{x(n):.3f}%" y="194" text-anchor="middle" font-size="12" fill="currentColor">{n:+d}</text>')
        p.append('<text x="57%" y="214" text-anchor="middle" font-size="12" fill="currentColor">공고일 기준 날짜 (일, 공고일=0)</text>')
        for i,(key,label,dash) in enumerate(series):
            previous=None;count=0
            for row in rows:
                n=row['variables'][field][key]
                if n is None:previous=None;continue
                count+=1;a,b=x(row['relative_day']),y(n)
                if previous is not None:p.append(f'<line class="ghcnh-reference-series" x1="{previous[0]:.3f}%" y1="{previous[1]:.3f}" x2="{a:.3f}%" y2="{b:.3f}" stroke="currentColor" stroke-width="2" stroke-dasharray="{dash}"/>')
                p.append(f'<circle cx="{a:.3f}%" cy="{b:.3f}" r="2.5" fill="currentColor"><title>{escape(row["date"])} · {escape(label)}: {n:.5f} {escape(unit)}</title></circle>');previous=(a,b)
            yy=234+i*22;p.append(f'<line x1="20%" x2="27%" y1="{yy-4}" y2="{yy-4}" stroke="currentColor" stroke-width="2" stroke-dasharray="{dash}"/><text x="30%" y="{yy}" font-size="12" fill="currentColor">{escape(label)} ({count}/{len(rows)}일)</text>')
        if not numbers:p.append('<text x="57%" y="110" text-anchor="middle" font-size="12" fill="currentColor">적격 값 미확보</text>')
        charts.append(''.join(p)+'</svg>')
    return '<p>'+escape(window_label(window)+' · '+METHODS[method]+' · '+rows[0]['date']+'부터 '+rows[-1]['date']+'까지')+'</p>'+''.join(charts)


def fragment(doc):
    context=doc.get('ghcnh_reference_context')
    if context is None:
        note=doc['source_snapshot'].get('ghcnh_reference_status');return '' if not note else '<p>'+escape(note)+'</p>'
    first=next(r for r in context['daily'] if r['window']=='requested' and r['method']=='hourly')
    note='기본 ISD 참고도 별도 원장에 보존했습니다.' if context['legacy_source_version'] is not None else '선택 지역의 기본 ISD 참고는 미확보이며 이 후속 자료와 구분합니다.'
    return ('<h4>선택한 후속 지상 보고 · GHCNh 원천223</h4><p>'+escape(summary(context))+'</p><p>'+escape(note)+'</p>'+
        '<details><summary>완결성·자료 버전·시계열·원문</summary>'+_table(period_rows(context))+
        ''.join(chart_svg(context,w['window'],w['method']) for w in context['windows'])+_table(daily_rows(context))+
        '<ul>'+''.join('<li>'+escape(n)+'</li>' for n in context['limitations'])+'</ul><p>'+escape(context['source_version']['acquisition_note'])+'</p>'+
        '<details><summary>관측소 계열과 현재 국내 장비정보</summary>'+_table(metadata_rows(context))+'<pre>'+escape(json.dumps(context['source_version']['station_metadata'],ensure_ascii=False,indent=2))+'</pre></details>'+
        '<details><summary>원문 예시 · 조회 첫날 정시와 정시 외 보고</summary><p>모든 비교 창의 원문 행·시각·속성은 전체 동결 기록과 CSV·JSON에 보존합니다.</p>'+
        _table(source_rows(context,first['date'],'hourly'))+_table(off_clock_rows(context,first['date']))+'</details></details>')
