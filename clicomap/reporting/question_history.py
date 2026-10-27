"""Portable historical context with identical chart/table values across UI and report."""
import csv
from copy import deepcopy
from datetime import date,datetime
from hashlib import sha256
from html import escape
import io
from urllib.parse import urlsplit
from clicomap.planning.documents import dumps
from clicomap.planning.question_history import checked

WEATHER_LABELS=dict(wind_speed_mean_ms='풍속 m/s',pblh_m='혼합높이 m',precipitation_mm='일강수 mm/일',temperature_2m_c='기온 °C')
ACTIVITY_LABELS=dict(industrial_mandatory_reported='사업장 가동조정 · 의무*',industrial_other_reported='사업장 가동조정 · 비의무',
    construction_mandatory_reported='공사장 가동조정 · 의무*',construction_other_reported='공사장 가동조정 · 비의무',
    cleaning_vehicle_count_reported='도로청소 보고대수',cleaning_km_reported='도로청소 운영거리')

# Public document renderers validate at entry. Private formatting helpers below
# reuse that validation only within the same call; no validation cache or token.


def display(value):
    if value is None:return '미산출'
    if type(value) is int:return f'{value:,}'
    if type(value) is float:return f'{value:,.4f}'.rstrip('0').rstrip('.')
    return str(value)


def summary(doc):
    checked(doc)
    return _summary(doc)


def _summary(doc):
    r=doc['request'];w=doc['windows'][0];a=doc['availability']
    available='유효 관측 없음' if a['first_valid'] is None else f"{a['first_valid']}부터 {a['last_valid']}까지"
    mean='미산출' if w['observed_full_mean'] is None else display(w['observed_full_mean'])+'µg/m³'
    text=f"{r['region_name']}의 보유 관측은 {available}입니다. 조회한 {w['start']}부터 {w['end']}까지의 유효 관측은 {w['valid_days']}/{w['expected_days']}일, 전기간 평균은 {mean}입니다."
    if w['valid_days']!=w['expected_days']:
        text+=' 결측이 있어 전기간 평균·과거 창과의 전기간 차이는 산출하지 않습니다. 부분평균은 별도로 표시합니다.'
    text+=f" 이전 {len(doc['windows'])-1}개 연도의 같은 시작 월일·동일 일수 창을 함께 확인했습니다."
    text+=' 관측 추이와 회고 모델 오차의 대조이며 정책효과 검증·미래 예보·건강편익 산출과 구분합니다.'
    return text


def review_answer(doc):
    """A short factual answer from this frozen record; no new effect inference."""
    checked(doc)
    return _review_answer(doc)


def _review_answer(doc):
    r=doc['request'];window=doc['windows'][0];case=doc.get('policy_case_comparison')
    if case:
        event=case['announcement'];value=case['after_minus_before_observed_mean']
        change='직전·직후3일의 완비 관측이 부족해 전후 평균 차이는 미산출입니다.' if value is None else f'직후3일과 직전3일의 관측 평균 차이(직후−직전,24시간 일평균 자료)는 {value:+,.4f}µg/m³입니다.'
        facts=f"{r['region_name']}에 연결한 {event['date']} 공고의 차량 조건은 ‘{event['vehicle_note']}’입니다. {change}"
        context=case.get('policy_context')
        if context:
            prior=context.get('prior_action')
            if prior:facts+=f" 직전3일 중 {prior['date']}에도 비상조치 시행이 정부자료에 보고되어, 정책이 없던 기간과의 비교가 아닙니다."
            if context.get('context_kind')=='narrative':
                activities=context['narrative_report']['activities']
                inspected='·'.join(row['subject'] for row in activities if row['status']=='reported_field_inspection')
                planned='·'.join(row['subject'] for row in activities if row['status']=='planned')
                facts+=f" {context['region_name']} 공식 본문은 전날 {inspected}의 현장점검을 보고하고, {planned}는 다음날 계획으로 서술합니다. 실제 집행량·해당 구의 현장 실적은 미확보입니다."
            else:facts+=' 같은 시도의 집행보고는 참고자료로 연결했으며, 시군구별 실측 이행강도를 검증한 자료는 아닙니다.'
        weather=case.get('weather_comparison')
        if weather:
            details=[]
            for field,label in [('wind_speed_mean_ms','풍속(m/s)'),('pblh_m','혼합높이(m)')]:
                before,after=[row['variables'][field]['full_mean'] for row in (weather['rows'][0],weather['rows'][2])]
                if before is not None and after is not None:details.append(f'{label} {before:.2f}→{after:.2f}')
            if details:facts+=' 같은 직전·직후3일의 보유 기상 배경은 '+', '.join(details)+'입니다. 재분석·관측 기반 대용의 구성은 아래 표에서 구분하며 기상보정은 아닙니다.'
    else:
        mean=window['observed_full_mean']
        value='전기간 평균은 미산출입니다.' if mean is None else f'전기간 관측 평균은 {display(mean)}µg/m³입니다.'
        facts=f"{r['region_name']}의 조회기간 유효 관측은 {window['valid_days']}/{window['expected_days']}일이며 {value} 이 조회에 공고·실제 이행 사례를 연결하지 않았습니다."
    if doc.get('traffic_context'):
        from .traffic_history import summary as traffic_summary
        facts+=' '+traffic_summary(doc['traffic_context'])
    if doc.get('speed_context'):
        from .traffic_speed import summary as speed_summary
        facts+=' '+speed_summary(doc['speed_context'])
    if doc.get('comparability_context'):
        from .history_comparability import summary as comparability_summary
        facts+=' '+comparability_summary(doc['comparability_context'])
    if doc.get('surface_reference_context'):
        from .surface_reference import summary as surface_summary
        facts+=' '+surface_summary(doc['surface_reference_context'])
    if doc.get('ghcnh_reference_context'):
        from .ghcnh_reference import summary as ghcnh_summary
        facts+=' '+ghcnh_summary(doc['ghcnh_reference_context'])
    return facts+' 이 자료는 정책의 실제 감축량·인과효과를 검증하지 않습니다. 실제 이행 강도·동시 정책·기상과 외부유입의 영향, 같은 범위의 비용과 건강 근거가 추가로 필요합니다.'


def window_rows(doc):
    return [dict(구분='조회기간' if w['id']=='requested' else '과거 같은 시기',시작=w['start'],종료=w['end'],
        유효일=f"{w['valid_days']}/{w['expected_days']}",부분평균=display(w['observed_partial_mean']),
        전기간평균=display(w['observed_full_mean']),조회기간빼기과거=display(w['requested_minus_prior_full_mean']),
        참여측정소수=', '.join(map(str,w['station_counts'])) or '미확인') for w in doc['windows']]


def model_rows(doc):
    result=[]
    for w in doc['windows']:
        for key,label in [('model_v4','기존 v4'),('model_selected','보완 선택모형')]:
            m=w['model_metrics'][key]
            result.append(dict(기간=w['start']+'~'+w['end'],모형=label,동일날짜대조일=m['n'],전체달력일=w['expected_days'],
                MAE=display(m['mae']),RMSE=display(m['rmse']),평균잔차_관측빼기모델=display(m['bias_observed_minus_model']),
                관측불일치제외일=w['model_observation_mismatch_days']))
    return result


def weather_rows(doc):
    return [dict(기간=w['start']+'~'+w['end'],변수=WEATHER_LABELS[k],유효일=f"{v['valid_days']}/{w['expected_days']}",부분평균=display(v['partial_mean']))
        for w in doc['windows'] for k in WEATHER_LABELS for v in [w['weather'][k]]]


def case_rows(doc):
    case=doc.get('policy_case_comparison')
    if not case:return []
    return [dict(기간=row['period'],시작=row['start'],종료=row['end'],
        유효관측일=f"{row['valid_days']}/{row['expected_days']}",완비관측평균=display(row['observed_full_mean']),
        동일날짜모델대조일=row['model_paired_days'],완비평균잔차_v4=display(row['residual_v4_full_mean']),
        완비평균잔차_선택=display(row['residual_selected_full_mean'])) for row in case['rows']]


def case_weather_rows(doc):
    weather=doc.get('policy_case_comparison',{}).get('weather_comparison')
    if not weather:return []
    labels={'reanalysis':'재분석','asos_idw':'ASOS 관측 기반 공간대용'}
    rows=[]
    for period in weather['rows']:
        for field in WEATHER_LABELS:
            value=period['variables'][field]
            counts={}
            for source in value['source_records']:
                label=labels.get(source['quality_flag'],'근거종류 미확인')
                if source['aggregation'] and 'fallback' in source['aggregation']:label+=' · 격자 대용'
                counts[label]=counts.get(label,0)+source['valid_days']
            rows.append(dict(구간=period['period'],시작=period['start'],종료=period['end'],변수=WEATHER_LABELS[field],
                유효일=f"{value['valid_days']}/{period['expected_days']}",유효일부분평균=display(value['partial_mean']),
                전일완비평균=display(value['full_mean']),근거구성=' · '.join(f'{key} {n}일' for key,n in counts.items()) or '미확보'))
    return rows


def case_weather_difference_rows(doc):
    weather=doc.get('policy_case_comparison',{}).get('weather_comparison')
    if not weather:return []
    return [dict(변수=WEATHER_LABELS[key],직후빼기직전_완비평균차이=display(weather['after_minus_before_full_mean'][key])) for key in WEATHER_LABELS]


def context_activity_rows(doc):
    context=doc.get('policy_case_comparison',{}).get('policy_context')
    if not context or context.get('context_kind')=='narrative':return []
    values=context['activity_report']['row']['values'];rows=[]
    for key,label in ACTIVITY_LABELS.items():
        unit='km' if key=='cleaning_km_reported' else '대 · 고유/누적 집계 미확인' if key=='cleaning_vehicle_count_reported' else '개소 · 정부보고'
        rows.append(dict(항목=label,보고값='미확인(원문 –)' if values[key] is None else display(values[key]),단위=unit))
    row=context['activity_report']['row']
    for key,label in [('vehicle_grade5_mark_reported','5등급 차량운행 제한'),('public_vehicle_rotation_mark_reported','행정·공공기관 차량2부제')]:
        rows.append(dict(항목=label,보고값=row[key],단위='정부표의 시행보고 표시 · 준수율 아님'))
    return rows


def context_validation_rows(doc):
    context=doc.get('policy_case_comparison',{}).get('policy_context')
    if not context or context.get('context_kind')=='narrative':return []
    return [dict(항목=ACTIVITY_LABELS[key],발표합=value['published_total'],비결측행합=value['sum_nonmissing'],
        미확인셀=value['missing_cells'],행합빼기발표=value['sum_minus_published']) for key in sorted(ACTIVITY_LABELS) for value in [context['validation']['table_checks'][key]]]


def context_narrative_rows(doc):
    context=doc.get('policy_case_comparison',{}).get('policy_context')
    if not context or context.get('context_kind')!='narrative':return []
    return [dict(일자=row['date'],근거단계='시의 현장점검 보고' if row['status']=='reported_field_inspection' else '다음날 시행 계획',
        항목=row['subject'],보고된장소범위=row['location'],내용=row['description']) for row in context['narrative_report']['activities']]


def context_narrative_scope(doc):
    context=doc['policy_case_comparison']['policy_context'];report=context['narrative_report']
    return '보고 지역: '+context['region_name']+' · 시도 수준. 게시일 '+report['publication_date']+' · '+report['scope']


def context_source_note(source):
    labels={'rendered_dom':'브라우저 렌더링 DOM · 서버 원응답과 구분',
            'rendered_visible_text':'같은 페이지의 표시 텍스트 · 독립 출처 아님',
            'downloaded_attachment':'다운로드한 첨부 원본 바이트 · 내부 내용 미검수'}
    label=labels.get(source.get('capture_kind'),'')
    return label+(' · 공개 본문 내용 확인' if source.get('content_review_status')=='body_reviewed' else '')


def context_notice(doc):
    context=doc.get('policy_case_comparison',{}).get('policy_context')
    if context is None:return doc['source_snapshot'].get('policy_context_status','이 기록의 인접일 조치·집행 맥락은 미확보입니다. 다른 조치가 없었다는 뜻이 아닙니다.')
    prior=context.get('prior_action')
    if prior:return prior['date']+'에도 비상저감조치 시행이 정부자료에 보고되었습니다. 직전3일을 정책이 없던 비처리 대조기간으로 볼 수 없습니다.'
    return context['prior_action_unavailable_note']


def context_end_description(doc):
    context=doc.get('policy_case_comparison',{}).get('policy_context')
    if context is None or context.get('release') is None:return ''
    release=context['release'];end=datetime.fromisoformat(release['reported_end']).strftime('%Y-%m-%d %H:%M')
    return f"{release['publication_date']} 사후 문서는 {end}(한국시간) 종료를 보고했습니다. 게시일은 새로운 조치 시행일이 아닙니다."


def policy_context_fragment(doc):
    context=doc.get('policy_case_comparison',{}).get('policy_context')
    notice='<p>'+escape(context_notice(doc))+'</p>'
    if context is None:return '<h4>인접일 조치·집행 맥락</h4>'+notice
    sources=''.join('<li><a href="'+escape(source['url'],quote=True)+'">'+escape(source['id'])+'</a> · 게시일 '+escape(source['publication_date'])+' · SHA256 '+escape(source['sha256'])+(' · '+escape(context_source_note(source)) if source.get('capture_kind') else '')+'</li>'
        for source in context['source_version']['verified_sources'] if urlsplit(source['url']).scheme in ('http','https'))
    quality=context['validation']
    if context.get('context_kind')=='narrative':
        return ('<h4>공식 본문의 현장점검 보고·다음날 계획</h4>'+notice+'<p>'+escape(context_narrative_scope(doc))+'</p>'+_table(context_narrative_rows(doc))+
            '<p>공고 당일 5등급 차량 제한: 휴일로 미시행. 정량 집행량·준수율·감축량·비용·건강편익: 미확보.</p><p>'+escape(quality['capture_note'])+'</p><ul>'+
            ''.join('<li>'+escape(note)+'</li>' for note in quality['limitations']+context['limitations'])+'</ul><h4>공식 본문·보관 자료 출처</h4><ul>'+sources+'</ul>')
    report=context['activity_report'];conflict=quality['date_conflict']
    scope=f"보고 지역: {context['region_name']} · 시도 수준. 선택 시군구의 실제 활동량으로 나누어 쓰지 않습니다. 보고기간은 {report['start']}부터 {report['end']}까지, 게시일은 {report['publication_date']}입니다."
    return ('<h4>인접일 조치·정부 집행보고 맥락</h4>'+notice+'<p>'+escape(scope)+'</p><p>'+escape(report['scope'])+'</p>'+_table(context_activity_rows(doc))+
        '<p>'+escape(report['footnote_raw'])+'</p><p>'+escape(context_end_description(doc))+'</p><h4>원문 전체지역 표의 발표합·행합·미확인 셀</h4><p>아래는 원문 전체지역 합계의 검산이며, 선택 시도의 보고값과 구분합니다.</p>'+_table(context_validation_rows(doc))+
        '<p>원문 배포란 '+escape(conflict['distribution_date_raw'])+' / 게시·보도시점 '+escape(conflict['publication_and_release_header_date'])+' · 원문 날짜 충돌을 보존합니다.</p><ul>'+
        ''.join('<li>'+escape(note)+'</li>' for note in quality['limitations']+context['limitations'])+'</ul><h4>집행보고 원문</h4><ul>'+sources+'</ul>')


def case_weather_fragment(doc):
    weather=doc.get('policy_case_comparison',{}).get('weather_comparison')
    if not weather:return '<p>이 기록에는 공고 전후 기상 비교가 없습니다. 새 값을 추정하지 않습니다.</p>'
    return ('<h4>같은 기간의 기상 배경</h4>'+_table(case_weather_rows(doc))+_table(case_weather_difference_rows(doc))+
        '<p>'+escape(weather['provenance_note'])+'</p><ul>'+''.join('<li>'+escape(note)+'</li>' for note in weather['limitations'])+
        '</ul><details><summary>기상 행의 근거 메타데이터</summary><pre>'+escape(dumps(weather['rows']))+'</pre></details>')


def case_fragment(doc):
    case=doc.get('policy_case_comparison')
    if not case:return ''
    event=case['announcement']
    source='<p>원본 SHA256 '+escape(event['source_sha256'])+'</p>'
    if urlsplit(event['source_url']).scheme in ('http','https'):
        source+='<p><a href="'+escape(event['source_url'],quote=True)+'">선택한 사례의 공식 공고</a></p>'
    return ('<h3>선택한 실제 공고와 전후 관측</h3><p>'+escape(event['title'])+'</p><p>'+escape(event['vehicle_note'])+'</p><p>'+escape(event['industry_note'])+'</p><p>'+escape(event['scope_note'])+'</p>'+
        '<p>'+escape(f"{event['date']} {event['start_hour']:02}:00부터 {event['end_hour']:02}:00까지의 공고입니다. 아래는24시간 관측 일평균입니다.")+'</p>'+source+
        '<p>농도·잔차 단위 µg/m³. 3일 구간은 달력 전일이 완비된 경우에만 평균을 표시합니다.</p>'+_table(case_rows(doc))+
        '<p>직후−직전 완비 관측 평균 차이 (µg/m³): '+escape(display(case['after_minus_before_observed_mean']))+' · 정책의 인과효과 아님</p>'+policy_context_fragment(doc)+case_weather_fragment(doc)+'<ul>'+
        ''.join('<li>'+escape(v)+'</li>' for v in case['limitations'])+'</ul><p>'+escape(doc['source_snapshot']['policy_case_catalog']['coverage_note'])+'</p>')


def chart_svg(doc):
    checked(doc)
    return _chart_svg(doc)


def _chart_svg(doc):
    width,height=900,280;left,top,plot_w,plot_h=65,20,800,190
    days=doc['request']['days'];peak=max([r['pm25'] for r in doc['daily'] if r['pm25'] is not None]+[1.])
    colors=['#12617d','#a14c20','#537035','#8062a0']
    parts=[f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" role="img" aria-label="같은 시기 일별 PM2.5 관측 비교">',
        '<title>같은 시작 월일·동일 일수의 일별 관측. 빈 구간은 선을 연결하지 않음.</title>',
        f'<path d="M{left},{top}V{top+plot_h}H{left+plot_w}" fill="none" stroke="#999"/>',
        f'<text x="4" y="{top+12}" font-size="12">{peak:.1f}</text><text x="20" y="{top+plot_h}" font-size="12">0</text>',
        f'<text x="{left}" y="{top+plot_h+18}" font-size="12">1일</text><text x="{left+plot_w-35}" y="{top+plot_h+18}" font-size="12">{days}일</text>',
        '<text x="4" y="265" font-size="12">PM2.5 µg/m³ · 각 창의 시작일부터 일수 · 결측 유지</text>']
    for j,w in enumerate(doc['windows']):
        points=[]
        def flush():
            if points:
                parts.append('<polyline fill="none" stroke="'+colors[j]+'" stroke-width="2" points="'+' '.join(points)+'"/>')
                points.clear()
        for row in [v for v in doc['daily'] if v['window']==w['id']]:
            value=row['pm25']
            if value is None:flush();continue
            x=left+(row['relative_day']-1)/max(1,days-1)*plot_w;y=top+plot_h-value/peak*plot_h
            points.append(f'{x:.2f},{y:.2f}')
            parts.append(f'<circle cx="{x:.2f}" cy="{y:.2f}" r="2" fill="{colors[j]}"><title>{escape(w["start"])} · {escape(row["date"])}: {value:.4f}µg/m³</title></circle>')
        flush()
        parts.append(f'<text x="{left+j*198}" y="246" fill="{colors[j]}" font-size="12">{escape(w["start"])} ({w["valid_days"]}/{days}일)</text>')
    parts.append('</svg>');return ''.join(parts)


def model_daily_rows(doc,window_id='requested'):
    checked(doc)
    return _model_daily_rows(doc,window_id)


def _model_daily_rows(doc,window_id='requested'):
    if window_id not in {w['id'] for w in doc['windows']}:raise ValueError('대조할 관측 창을 확인하세요.')
    result=[]
    for row in sorted((r for r in doc['daily'] if r['window']==window_id),key=lambda r:r['relative_day']):
        observed=row['pm25'];base=row['model_v4'];selected=row['model_selected']
        event=doc.get('policy_case_comparison',{}).get('announcement') if window_id=='requested' else None
        relative={} if event is None else {'공고일대비일':(date.fromisoformat(row['date'])-date.fromisoformat(event['date'])).days}
        result.append(dict(날짜=row['date'],**relative,관측=display(observed),기존v4=display(base),보완선택=display(selected),
            관측빼기v4=display(observed-base if observed is not None and base is not None else None),
            관측빼기선택=display(observed-selected if observed is not None and selected is not None else None)))
    return result


def model_chart_svg(doc,window_id='requested'):
    """Plot only frozen daily values. Missing days break each trace independently."""
    checked(doc)
    return _model_chart_svg(doc,window_id)


def _model_chart_svg(doc,window_id='requested'):
    windows={w['id']:w for w in doc['windows']}
    if window_id not in windows:raise ValueError('대조할 관측 창을 확인하세요.')
    window=windows[window_id]
    rows=sorted((r for r in doc['daily'] if r['window']==window_id),key=lambda r:r['relative_day'])
    traces=[('pm25','관측','#16455c',''),('model_v4','기존 v4','#a45122','8 4'),('model_selected','보완 선택모형','#587335','3 4')]
    days=window['expected_days'];left,top,plot_w,plot_h=65,25,800,180
    peak=max([r[field] for r in rows for field,*_ in traces if r[field] is not None]+[1.])
    event=doc.get('policy_case_comparison',{}).get('announcement') if window_id=='requested' else None
    title=f"{window['start']}부터 {window['end']}까지 일별 관측과 모델 대조"
    if event:title+=' · 공고일=0'
    height=320 if event else 295
    parts=[f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 900 {height}" role="img" aria-label="'+escape(title,quote=True)+'">',
        '<title>'+escape(title)+'. 같은 날짜·축의 회고 재현이며 결측은 연결하지 않습니다.</title>',
        f'<path d="M{left},{top}V{top+plot_h}H{left+plot_w}" fill="none" stroke="#999"/>',
        f'<text x="4" y="{top+12}" font-size="12">{peak:.1f}</text><text x="20" y="{top+plot_h}" font-size="12">0</text>',
        f'<text x="{left}" y="226" font-size="12">{escape(window["start"])}</text><text x="{left+plot_w}" y="226" text-anchor="end" font-size="12">{escape(window["end"])}</text>']
    if event:
        first=date.fromisoformat(window['start']);day=date.fromisoformat(event['date']);offset=(day-first).days
        x=left+offset/max(1,days-1)*plot_w
        parts.append(f'<path d="M{x:.2f},{top}V{top+plot_h}" fill="none" stroke="#725390" stroke-dasharray="2 5"/><text x="{x:.2f}" y="17" text-anchor="middle" font-size="12">공고일=0 · {escape(event["date"])}</text>')
        for position,number,anchor in [(left,-offset,'start'),(x,0,'middle'),(left+plot_w,days-1-offset,'end')]:
            parts.append(f'<text x="{position:.2f}" y="243" text-anchor="{anchor}" font-size="12">{number:+d}일</text>')
    for j,(field,label,color,dash) in enumerate(traces):
        points=[];count=0
        def flush():
            if points:
                parts.append(f'<polyline fill="none" stroke="{color}" stroke-width="2" stroke-dasharray="{dash}" points="'+ ' '.join(points)+'"/>')
                points.clear()
        for row in rows:
            value=row[field]
            if value is None:flush();continue
            count+=1;x=left+(row['relative_day']-1)/max(1,days-1)*plot_w;y=top+plot_h-value/peak*plot_h
            points.append(f'{x:.2f},{y:.2f}')
            parts.append(f'<circle cx="{x:.2f}" cy="{y:.2f}" r="2" fill="{color}"><title>{escape(row["date"])} · {label}: {value:.4f}µg/m³</title></circle>')
        flush()
        parts.append(f'<path d="M{left+j*250},{273 if event else 248}h25" stroke="{color}" stroke-width="2" stroke-dasharray="{dash}"/><text x="{left+j*250+32}" y="{277 if event else 252}" fill="{color}" font-size="12">{label} ({count}/{days}일)</text>')
    if not any(r['pm25'] is not None for r in rows):
        parts.append('<text x="450" y="110" text-anchor="middle" font-size="15" fill="#555">이 창의 유효 관측·모델 대조 자료 없음</text>')
    note=' · 0일은 공고일, 실제 이행 확인 아님' if event else ''
    parts.append(f'<text x="4" y="{306 if event else 281}" font-size="12">PM2.5 µg/m³ · 당일 확정 기상 포함 회고 재현 · 정책효과/발행 예보 검증 아님{note}</text></svg>')
    return ''.join(parts)


def _table(rows):
    if not rows:return '<p>비교 가능한 행 없음</p>'
    keys=list(rows[0]);return '<div class="scroll"><table><tr>'+''.join('<th>'+escape(k)+'</th>' for k in keys)+'</tr>'+''.join(
        '<tr>'+''.join('<td>'+escape(display(r[k]))+'</td>' for k in keys)+'</tr>' for r in rows)+'</table></div>'


def fragment(doc):
    checked(doc)
    return _fragment(doc)


def _fragment(doc):
    from .question_requirements import fragment as scope_fragment
    from .question_context import fragment as context_fragment
    from .traffic_history import fragment as traffic_fragment
    from .traffic_clock import fragment as clock_fragment
    from .pm_clock import fragment as pm_clock_fragment
    from .weather_clock import fragment as weather_clock_fragment
    from .surface_reference import fragment as surface_reference_fragment
    from .ghcnh_reference import fragment as ghcnh_reference_fragment
    from .traffic_speed import fragment as speed_fragment
    from .bus_operations import fragment as bus_fragment
    from .operator_finance import fragment as finance_fragment
    from .history_comparability import fragment as comparability_fragment
    coverage=scope_fragment(doc['answer_scope']) if 'answer_scope' in doc else ''
    return ('<h2>질문의 과거 관측·시계열 근거</h2><h3>현재 자료로 답할 수 있는 범위</h3><p>'+escape(_review_answer(doc))+'</p>'+context_fragment(doc['source_snapshot'].get('question_context'))+coverage+pm_clock_fragment(doc)+weather_clock_fragment(doc)+clock_fragment(doc)+'<p>'+escape(_summary(doc))+'</p>'+case_fragment(doc)+_chart_svg(doc)+
        comparability_fragment(doc)+'<p>농도 단위 µg/m³. 부분평균은 유효일만 집계하며 전기간 평균과 구분합니다. 평균 차이의 부호는 조회기간−과거입니다.</p>'+_table(window_rows(doc))+
        '<h3>동일 날짜의 관측·모델 오차</h3><p>모두 µg/m³. 같은 날짜 쌍으로 대조한 회고 오차이며 신뢰도 점수·정책 검증이 아닙니다.</p>'+_table(model_rows(doc))+
        '<h3>일별 관측과 모델 곡선</h3><p>각 창의 동결 일별 값만 대조합니다. 결측 구간을 연결하거나 미래 값을 만들지 않습니다. 관측만 있는 창은 모델 원장 미확보를 뜻합니다.</p>'+
        ''.join('<h4>'+escape(w['start']+'부터 '+w['end']+'까지')+'</h4>'+_model_chart_svg(doc,w['id'])+
        '<details><summary>날짜별 농도·잔차 표 (µg/m³)</summary>'+_table(_model_daily_rows(doc,w['id']))+'</details>' for w in doc['windows'])+
        (surface_reference_fragment(doc) if doc.get('surface_reference_context') or not doc.get('ghcnh_reference_context') else '')+ghcnh_reference_fragment(doc)+
        traffic_fragment(doc)+speed_fragment(doc)+bus_fragment(doc)+finance_fragment(doc)+'<h3>동시 기상 배경</h3><p>부분평균이며 기상보정·원인 기여도가 아닙니다.</p>'+_table(weather_rows(doc))+
        '<h3>답변의 적용 범위와 다음 확인</h3><ul>'+''.join('<li>'+escape(v)+'</li>' for v in doc['limitations'])+'</ul>'+
        '<p>추가 확인: 실제 시행일·시간, 같은 현장의 활동량·배출 측정·기상과 외부유입, 우회·동시 정책·대조지역, 실제 비용의 기간과 지급 경계를 확인하세요.</p>'+
        '<h3>확인한 조건·출처</h3><pre>'+escape(dumps(doc['request']))+'</pre><pre>'+escape(dumps(doc['source_snapshot']))+'</pre>'+
        '<p>기록 지문 '+escape(doc['content_hash'])+'</p>')


def html_report(doc):
    checked(doc)
    return _html_report(doc)


def _html_report(doc):
    return ('<!doctype html><html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
        '<title>ClicoMap 과거 관측 근거</title><style>body{font:16px/1.65 system-ui;max-width:1100px;margin:32px auto;padding:0 24px;color:#183442}table{border-collapse:collapse;width:100%}td,th{border:1px solid #cfd8df;padding:8px;text-align:left}pre{white-space:pre-wrap;overflow-wrap:anywhere}.scroll{overflow:auto}svg{max-width:100%;height:auto}h2,h3{color:#12617d}</style>'+
        _fragment(doc)+'<details><summary>전체 일별 기록</summary><pre>'+escape(dumps(doc))+'</pre></details></html>')


def download_artifacts(doc):
    """Freeze one record and give each exact payload its own media identity.

    Large-file media caches may sample the payload. Including its full digest in
    the filename also separates equal-size files changed outside those samples.
    Renderer changes are covered even when the record itself is unchanged.
    """
    snapshot=deepcopy(doc)
    checked(snapshot)
    payloads=(('html',html_report(snapshot),'text/html'),
              ('csv',csv_report(snapshot),'text/csv'),
              ('json',dumps(snapshot)+'\n','application/json'))
    window=next(w for w in snapshot['windows'] if w['id']=='requested')
    prefix=(f"question-history-{snapshot['request']['region']}-"
            f"{window['start']}-{window['end']}-{snapshot['content_hash'][:12]}")
    files=[]
    for extension,text,mime in payloads:
        data=text.encode('utf-8');digest=sha256(data).hexdigest()
        files.append(dict(format=extension,data=data,mime=mime,sha256=digest,
                          file_name=f'{prefix}-{digest}.{extension}'))
    return dict(record_hash=snapshot['content_hash'],region_name=snapshot['request']['region_name'],
                start=window['start'],end=window['end'],files=files)


def csv_report(doc):
    checked(doc)
    return _csv_report(doc)


def _csv_report(doc):
    out=io.StringIO(newline='');writer=csv.writer(out,lineterminator='\n')
    writer.writerow(['section','index','value_json'])
    snapshot=dumps(doc)
    if ('operator_finance_context' in doc or 'traffic_clock_context' in doc or 'traffic_clock_status' in doc['source_snapshot'] or
        'pm_clock_context' in doc or 'pm_clock_status' in doc['source_snapshot'] or 'weather_clock_context' in doc or
        'surface_reference_context' in doc or 'ghcnh_reference_context' in doc):
        chunks=[snapshot[i:i+16000] for i in range(0,len(snapshot),16000)]
        writer.writerow(['document',0,dumps(dict(format='question_history_chunked_snapshot_v1',
            content_hash=doc['content_hash'],parts=len(chunks),characters=len(snapshot)))])
        for i,chunk in enumerate(chunks):writer.writerow(['document_chunk',i,dumps(chunk)])
    else:writer.writerow(['document',0,snapshot])
    for section,rows in [('window',doc['windows']),('daily',doc['daily'])]:
        for i,row in enumerate(rows):writer.writerow([section,i,dumps(row)])
    if 'answer_scope' in doc:
        for i,row in enumerate(doc['answer_scope']['items']):writer.writerow(['answer_scope',i,dumps(row)])
    if 'bus_operations_context' in doc:
        for i,row in enumerate(doc['bus_operations_context']['windows']):writer.writerow(['bus_window',i,dumps(row)])
        for i,row in enumerate(doc['bus_operations_context']['source_rows']):writer.writerow(['bus_source_row',i,dumps(row)])
    if 'operator_finance_context' in doc:
        for i,row in enumerate(doc['operator_finance_context']['records']):writer.writerow(['company_financial_year',i,dumps(row)])
        for i,row in enumerate(doc['operator_finance_context']['facts']['observations']):writer.writerow(['company_financial_source_cell',i,dumps(row)])
    if 'traffic_clock_context' in doc:
        for section,rows in [('traffic_clock_daily',doc['traffic_clock_context']['daily']),
            ('traffic_clock_period',doc['traffic_clock_context']['case_comparison']['rows']),
            ('traffic_clock_source_row',doc['traffic_clock_context']['source_rows'])]:
            for i,row in enumerate(rows):writer.writerow([section,i,dumps(row)])
    if 'pm_clock_context' in doc:
        for section,rows in [('pm_clock_daily',doc['pm_clock_context']['daily']),('pm_clock_period',doc['pm_clock_context']['case_comparison']['rows']),
            ('pm_clock_source_row',doc['pm_clock_context']['source_rows'])]:
            for i,row in enumerate(rows):writer.writerow([section,i,dumps(row)])
        for i,row in enumerate(doc['pm_clock_context'].get('monthly_coverage',[])):
            writer.writerow(['pm_clock_month',i,dumps(row)])
    if 'weather_clock_context' in doc:
        for section,rows in [('weather_clock_daily',doc['weather_clock_context']['daily']),('weather_clock_window',doc['weather_clock_context']['windows']),
            ('weather_clock_period',doc['weather_clock_context']['case_comparison']),('weather_clock_source_row',doc['weather_clock_context']['source_rows'])]:
            for i,row in enumerate(rows):writer.writerow([section,i,dumps(row)])
    if 'surface_reference_context' in doc:
        context=doc['surface_reference_context']
        for section,rows in [('surface_reference_daily',context['daily']),('surface_reference_window',context['windows']),
            ('surface_reference_source_row',[row for group in context['source_rows'].values() for row in group])]:
            for i,row in enumerate(rows):writer.writerow([section,i,dumps(row)])
    if 'ghcnh_reference_context' in doc:
        context=doc['ghcnh_reference_context']
        for section,rows in [('ghcnh_reference_daily',context['daily']),('ghcnh_reference_window',context['windows']),
            ('ghcnh_reference_source_row',[row for group in context['source_rows'].values() for row in group])]:
            for i,row in enumerate(rows):writer.writerow([section,i,dumps(row)])
    return '\ufeff'+out.getvalue()
