"""Plain-language clock PM support, plots and inspectable decoded source cells."""
from datetime import date
from html import escape


def value(x):return '미산출' if x is None else f'{x:,.4f}'.rstrip('0').rstrip('.')
def label(context):
    a=context['reference_announcement'];return f"{a['start_hour']:02}:00–{a['end_hour']:02}:00"
def window_label(key):return '조회기간' if key=='requested' else key.removeprefix('prior-')+'년 같은 월일'


def summary(context):
    w=next(w for w in context['windows'] if w['window']=='requested')
    coverage=context.get('monthly_coverage');prefix=''
    if coverage:
        required={r['month'] for r in coverage};available={r['month'] for r in coverage if r['national_source_available']}
        prefix=f'조회·과거 비교에 필요한 {len(required)}개월 중 국가 월 원문 {len(available)}개월을 확인했습니다. 월 파일과 지역 관측·시간대 완비는 별도로 셉니다. '
    if context.get('version')==2 and not w['source_available']:
        return prefix+'이 지역·공고 기간의 시간별 PM 원문 행은 미확보입니다. 보관 월의 존재와 지역 관측의 존재를 구분하며 기존 일평균 조회는 유지합니다.'
    if not w['source_available']:return '이 공고 기간의 시간별 PM 원문은 미확보입니다. 보관한2024년1월·2025년1월 이외의 시각 자료를 채우지 않으며 기존 일평균 조회는 유지합니다.'
    if not context['matched_sites']:
        if context.get('version')==2:return prefix+'비교 창에서 코드·명칭·도로명 주소 대조와18시간 유효일 조건을 만족하는 고정 PM 측정소가 없어 시간대 평균은 미산출입니다. 기존 일평균은 유지하며 제외 이유를 상세 근거에 보존합니다.'
        return '비교 창에서 원문 코드·명칭·주소와18시간 유효일 조건을 함께 만족하는 고정 PM 측정소를 확보하지 못해 시간대 평균은 미산출입니다. 기존 일평균 조회는 유지합니다.'
    at=next(r for r in context['daily'] if r['window']=='requested' and r['date']==context['reference_announcement']['date'])
    result=prefix+f"공고 시각 {label(context)}의 도시대기 고정 {context['matched_sites']}개 측정소를 대조했습니다. "
    if context.get('address_alias_sites'):
        result+=f"이 중 {context['address_alias_sites']}개는 주소 표기를 도로명·번호로 대조한 대용 연결이며 과거 위치·기기 불변은 미검증입니다. "
    result+=(f"공고일 해당 시간 평균은 {value(at['clock_mean'])}µg/m³입니다. " if at['clock_mean'] is not None else
        f"공고일 시간대 완비 측정소는 {at['clock_complete_sites']}/{at['expected_sites']}개로 평균은 미산출입니다. ")
    result+=f"조회 {w['expected_days']}일 중 PM 시간대 완비 {w['clock_valid_days']}일"
    result+=(f", 교통과 같은 날짜·시각 모두 완비 {w['same_clock_both_days']}일입니다. " if w['traffic_comparison_available'] else '입니다. 같은 시각 교통 비교는 미확보입니다. ')
    if context.get('version')==2:
        prior=[(p['start'][:4]+'년' if p['start'][:4]==p['end'][:4] else p['start']+'~'+p['end'])+f" {p['clock_valid_days']}/{p['expected_days']}일" for p in context['windows'] if p['window']!='requested' and p['source_available']]
        if prior:result+='과거 비교 창의 PM 시간대 완비일은 '+', '.join(prior)+'입니다. '
    if context['case_comparison']['clock_after_minus_before'] is None:result+='공고 전후3일의 시간대 평균 차이는 자료 부족으로 미산출입니다. '
    return result+'도시대기와 도로 검지기는 측정 위치가 다르며 실제 규제 이행·정책 효과를 검증한 결과가 아닙니다.'


def window_rows(context):
    rows=[dict(기간=window_label(w['window']),시작=w['start'],종료=w['end'],시간대=label(context),고정측정소=context['matched_sites'],
        시간별원문='확보' if w['source_available'] else '미확보',PM시간대완비일=f"{w['clock_valid_days']}/{w['expected_days']}",
        PM시간대_전기간평균=value(w['clock_full_mean']),전24시간완비일=f"{w['full_day_valid_days']}/{w['expected_days']}",
        전24시간_전기간평균=value(w['full_day_full_mean']),동일시각_PM교통_동시완비일=f"{w['same_clock_both_days']}/{w['expected_days']}" if w['traffic_comparison_available'] else '교통 미확보') for w in context['windows']]
    if context.get('version')==2:
        for row,w in zip(rows,context['windows']):row.update(국가월파일='확보' if w['national_months_available'] else '미확보',지역원문행=w['region_hour_rows'],주소표기대용측정소=context['address_alias_sites'])
    if context.get('monthly_coverage'):
        for row,w in zip(rows,context['windows']):
            row.update(국가월파일='모두 확보' if w['national_months_complete'] else '일부 미확보' if w['national_months_available'] else '미확보',
                필요한월=' · '.join(w['required_months']),미확보월=' · '.join(w['missing_months']) or '없음')
    return rows


def month_rows(context):
    return [dict(기간=window_label(r['window']),필요한월=r['month'],국가월원문='확보' if r['national_source_available'] else '미확보',
        지역원문일=f"{r['region_observed_days']}/{r['expected_days']}",지역원문시간행=r['region_source_hour_rows'],
        유효PM시간값=r['valid_pm_hour_cells'],원문0시간값=r['published_zero_hour_cells'],
        고정시간대완비일=f"{r['clock_complete_days']}/{r['expected_days']}",원본=r['source_file'],원본SHA256=r['source_sha256']) for r in context.get('monthly_coverage',[])]


def case_rows(context):
    return [dict(구간=r['period'],시작=r['start'],종료=r['end'],PM시간대완비일=f"{r['clock_valid_days']}/{r['expected_days']}",
        PM시간대평균=value(r['clock_full_mean']),그밖시간평균=value(r['outside_full_mean']) if r['outside_applicable'] else '해당 시간 없음',
        전24시간완비평균=value(r['full_day_full_mean'])) for r in context['case_comparison']['rows']]


def daily_rows(context):
    return [dict(기간=window_label(r['window']),날짜=r['date'],PM시간대_관측시간값=f"{r['clock_observed_hour_cells']}/{r['clock_expected_hour_cells']}",
        PM시간대_완비측정소=f"{r['clock_complete_sites']}/{r['expected_sites']}",PM시간대평균=r['clock_mean'],
        그밖시간평균=r['outside_mean'],전24시간완비평균=r['full_day_mean'],기존지역일평균_18시간기준=r['existing_regional_day18_mean'],
        같은시각_교통통과대수=r['traffic_clock_total'],같은날짜시각_양쪽완비=r['same_clock_both_observed']) for r in context['daily']]


def source_cell_rows(context,stamp):
    result=[];chosen=set(context['fixed_station_keys'])
    names=dict(published_value='원문 수치',blank='공란',row_not_present='행 미확보',negative_or_sentinel='음수·이상 표기',
        nonfinite='비유한 수',invalid_text='비수치',invalid_boolean='불리언')
    for row in context['source_rows']:
        if row['date']!=stamp:continue
        for h,(number,token,status,pos) in enumerate(zip(row['hourly_pm25'],row['hourly_raw_text'],row['hourly_status'],row['source_rows'])):
            result.append(dict(날짜=stamp,측정소=row['station_code'],명칭=row['station_name'],
                고정비교='포함' if row['station_key'] in chosen else '제외',원문종료시각=f'{h+1:02}시',시각구간=f'{h:02}:00–{h+1:02}:00',
                원문시트=row['source_sheet'],원문행_1부터=pos,읽은원문값='공란' if token is None else token,
                원문상태=names[status],사용PM25=number))
    return result


def identity_rows(context):
    if context.get('version')!=2:return []
    return [dict(측정소=r['station_code'],명칭=r['station_name'],대조방식='도로명·번호 대조(대용)' if r['identity_basis']=='street_address_proxy' else '원문 주소 표기 동일',
        원문주소=' / '.join(r['addresses']),동결대조주소=r['reference_address'],현재서울공식주소=r['current_seoul_address'],현장위치와기기연속성='미검증') for r in context['fixed_stations']]


def exclusion_rows(context):
    if context.get('version')!=2:return []
    return [dict(측정소=r['station_code'],제외이유=r['reason'],원문주소=' / '.join(sorted({s['address'] for s in context['source_rows'] if s['station_code']==r['station_code']}))) for r in context['excluded_stations']]


def chart_svg(context,window_id='requested'):
    w=next(w for w in context['windows'] if w['window']==window_id);rows=[r for r in context['daily'] if r['window']==window_id]
    peak=max([r['clock_mean'] for r in rows if r['clock_mean'] is not None]+[1]);top,height=42,168
    # Percentage x coordinates reflow; no viewBox scales the 12px labels down on phones.
    description=f'{window_label(window_id)} · {w["start"]}부터 {w["end"]}까지 · {label(context)} · PM2.5 µg/m³'
    parts=['<svg xmlns="http://www.w3.org/2000/svg" width="100%" height="270" role="img" aria-label="'+escape(description)+'">',
        '<title>'+escape(description)+'</title><desc>동일 고정 측정소의 평균. 결측은 연결하지 않으며 정책 인과효과가 아닙니다.</desc>',
        '<line x1="16%" y1="42" x2="16%" y2="210" stroke="currentColor" opacity="0.4"/>',
        '<line x1="16%" y1="210" x2="96%" y2="210" stroke="currentColor" opacity="0.4"/>',
        f'<text x="1%" y="49" font-size="12" fill="currentColor">{peak:.1f}</text><text x="10%" y="214" font-size="12" fill="currentColor">0</text>',
        '<text x="1%" y="30" font-size="12" fill="currentColor">µg/m³</text>',
        f'<text x="16%" y="235" font-size="12" fill="currentColor">{escape(w["start"])}</text><text x="96%" y="235" text-anchor="end" font-size="12" fill="currentColor">{escape(w["end"])}</text>',
        '<text x="56%" y="258" text-anchor="middle" font-size="12" fill="currentColor">날짜</text>']
    if window_id=='requested':
        offset=(date.fromisoformat(context['reference_announcement']['date'])-date.fromisoformat(w['start'])).days
        x=16+offset/max(1,w['expected_days']-1)*80
        parts.append(f'<line x1="{x:.4f}%" y1="{top}" x2="{x:.4f}%" y2="210" stroke="currentColor" stroke-dasharray="3 5"/><text x="50%" y="16" text-anchor="middle" font-size="12" fill="currentColor">공고일=0 · {escape(context["reference_announcement"]["date"])}</text>')
    previous=None
    for row in rows:
        n=row['clock_mean']
        if n is None:previous=None;continue
        x=16+(row['relative_day']-1)/max(1,w['expected_days']-1)*80;y=top+height-n/peak*height
        if previous is not None:
            px,py=previous
            parts.append(f'<line class="pm-clock-series" x1="{px:.4f}%" y1="{py:.4f}" x2="{x:.4f}%" y2="{y:.4f}" stroke="currentColor" stroke-width="2"/>')
        parts.append(f'<circle cx="{x:.4f}%" cy="{y:.4f}" r="3" fill="currentColor"><title>{escape(row["date"])} · {label(context)}: {n:.4f}µg/m³</title></circle>');previous=(x,y)
    if not any(r['clock_mean'] is not None for r in rows):
        parts.append('<text x="50%" y="120" text-anchor="middle" font-size="12" fill="currentColor">시간대 완비 평균 없음</text>')
    return ''.join(parts)+'</svg><p>'+escape(label(context))+' 평균 · 도시대기 고정 측정소 · 결측 유지 · 정책효과 미검증</p>'


def _table(rows):
    if not rows:return '<p>해당 원문 행 없음</p>'
    keys=list(rows[0]);return '<div class="scroll"><table><tr>'+''.join('<th>'+escape(k)+'</th>' for k in keys)+'</tr>'+''.join(
        '<tr>'+''.join('<td>'+escape('미산출' if r[k] is None else str(r[k]))+'</td>' for k in keys)+'</tr>' for r in rows)+'</table></div>'


def fragment(doc):
    context=doc.get('pm_clock_context')
    if context is None:
        note=doc['source_snapshot'].get('pm_clock_status');return '' if note is None else '<p>'+escape(note)+'</p>'
    extra=''
    if context.get('version')==2:extra='<p>측정소 주소 대조와 현장 이력의 확인 범위</p>'+_table(identity_rows(context))
    if exclusion_rows(context):extra+='<p>고정 비교에서 제외한 측정소와 이유</p>'+_table(exclusion_rows(context))
    note=doc['source_snapshot'].get('pm_catalog_status')
    if note is not None:extra='<p>'+escape(note)+'</p>'+extra
    if month_rows(context):extra='<p>비교 창에 필요한 월과 지역 관측</p>'+_table(month_rows(context))+extra
    note=doc['source_snapshot'].get('pm_history_status');notice='' if note is None else '<p>'+escape(note)+'</p>'
    return notice+'<h4>공고 시각에 맞춘 도시대기 PM 관측</h4><p>'+escape(summary(context))+'</p><details><summary>PM 시간대 완결성·시계열·원문</summary>'+extra+_table(window_rows(context))+_table(case_rows(context))+'<p>평균 농도 단위 µg/m³. 시간 범위가 다른 평균의 차이는 정책 효과가 아닙니다.</p>'+''.join(chart_svg(context,w['window']) for w in context['windows'] if w['source_available'])+_table(daily_rows(context))+'<p>'+escape(context['timezone_basis'])+'</p><p>'+escape(context['source_version']['acquisition_note'])+'</p><p>'+escape(context['source_version']['publication_note'])+'</p><ul>'+''.join('<li>'+escape(n)+'</li>' for n in context['limitations'])+'</ul><details><summary>원문 종료시각·자료 행·읽은 값</summary>'+''.join(_table(source_cell_rows(context,stamp)) for stamp in sorted({r['date'] for r in context['source_rows']}))+'</details></details>'
