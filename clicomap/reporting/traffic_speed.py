"""Shared display of frozen link speeds and their explicit transfer assumptions."""
from datetime import date
from html import escape


def value(number):
    return '미산출' if number is None else f'{number:,.4f}'.rstrip('0').rstrip('.')


def summary(context):
    w = context['windows'][0]
    text=(f"선택 링크 {context['link_id']}의24개 시간대 산술평균 완비일은 {w['valid_days']}/{w['expected_days']}일, "
            f"기간 완비 평균은 {value(w['full_mean_kmh'])}km/h입니다. "
            '단일 링크의 공개 집계 속도이며 공식 도로 일평균·차량군 VKT 분포·정책효과와 구분합니다.')
    case=context.get('case_comparison')
    if case:text+=' 공고일 속도는 '+value(case['event_mean_kmh'])+'km/h, 직후−직전3일 차이는 '+value(case['after_minus_before'])+'km/h입니다. 요일·기상 보정이나 정책 인과효과가 아닙니다.'
    return text


def window_rows(context):
    return [dict(기간=w['start']+'부터 '+w['end'],원문존재일=w['source_days'],구간식별불일치일=w['identity_mismatch_days'],
        완비일=f"{w['valid_days']}/{w['expected_days']}",유효일부분평균_kmh=value(w['partial_mean_kmh']),
        전기간완비산술평균_kmh=value(w['full_mean_kmh']),조회기간빼기과거_kmh=value(w['requested_minus_prior_full_mean_kmh'])) for w in context['windows']]


def hourly_rows(context):
    return [dict(날짜=r['date'],도로=r['road'],시점=r['start_node_name'],종점=r['end_node_name'],방향=r['direction'],
        원문시간=hour,공개집계속도_kmh=speed,계수적용범위내=speed is not None and 5 <= speed <= 120,
        원문행=r['source_row']) for r in context['source_rows']
        for hour,speed in zip(context['source_version']['hour_labels'][r['date'][:7]],r['hourly_speeds'])]


def chart_svg(context, window_id='requested'):
    w = next(w for w in context['windows'] if w['window'] == window_id)
    rows = [r for r in context['daily'] if r['window'] == window_id]
    peak = max([r['arithmetic_mean_kmh'] for r in rows if r['arithmetic_mean_kmh'] is not None]+[1])
    parts = ['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 900 260" role="img" aria-label="선택 링크 일별 시간대 산술평균 속도">',
        '<title>원문24개 시간대 속도의 산술평균. 결측을 연결하지 않음.</title>',
        '<path d="M85,25V205H870" fill="none" stroke="#999"/>',
        f'<text x="5" y="35" font-size="12">{peak:,.1f}</text><text x="55" y="205" font-size="12">0</text>',
        f'<text x="85" y="225" font-size="12">{escape(w["start"])}</text><text x="870" y="225" text-anchor="end" font-size="12">{escape(w["end"])}</text>']
    case = context.get('case_comparison') if window_id == 'requested' else None
    if case:
        offset = (date.fromisoformat(case['event_date'])-date.fromisoformat(w['start'])).days
        x = 85+offset/max(1,w['expected_days']-1)*785
        parts.append(f'<path d="M{x:.2f},25V205" stroke="#12617d" stroke-dasharray="3 5"/><text x="{x:.2f}" y="17" text-anchor="middle" font-size="12">공고일=0 · {escape(case["event_date"])}</text>')
    points = []
    def flush():
        if points:
            parts.append('<polyline fill="none" stroke="#12617d" stroke-width="2" points="'+' '.join(points)+'"/>'); points.clear()
    for r in rows:
        speed = r['arithmetic_mean_kmh']
        if speed is None: flush(); continue
        x = 85+(r['relative_day']-1)/max(1,w['expected_days']-1)*785; y = 205-speed/peak*180
        points.append(f'{x:.2f},{y:.2f}')
        parts.append(f'<circle cx="{x:.2f}" cy="{y:.2f}" r="3" fill="#12617d"><title>{escape(r["date"])}: {speed:.4f}km/h</title></circle>')
    flush()
    if not any(r['arithmetic_mean_kmh'] is not None for r in rows):
        parts.append('<text x="450" y="110" text-anchor="middle">동일 링크의24개 시간대 완비 속도 없음</text>')
    parts.append('<text x="5" y="252" font-size="12">단위 km/h · 공개 시간대 집계의 산술평균 · 공식 일평균/VKT 가중/정책효과 아님</text></svg>')
    return ''.join(parts)


def table(rows,columns=None):
    if not rows: return '<p>비교 가능한 행 없음</p>'
    keys = columns or list(rows[0])
    return '<div class="scroll"><table><tr>'+''.join('<th>'+escape(k)+'</th>' for k in keys)+'</tr>'+''.join(
        '<tr>'+''.join('<td>'+escape('미산출' if r[k] is None else str(r[k]))+'</td>' for k in keys)+'</tr>' for r in rows)+'</table></div>'


def fragment(doc):
    context = doc.get('speed_context')
    if context is None:
        status = doc['source_snapshot'].get('traffic_speed_status')
        return '' if status is None else '<h3>선택 도로의 과거 속도</h3><p>'+escape(status)+'</p>'
    return ('<h3>선택 도로의 과거 속도</h3><p>'+escape(summary(context))+'</p>'+table(window_rows(context))+
        ''.join('<h4>'+escape(w['start']+'부터 '+w['end']+'까지')+'</h4>'+chart_svg(context,w['window']) for w in context['windows'])+
        '<details><summary>원문 시간 열별 속도 · 원문 행·해시는 JSON에 보존</summary>'+table(hourly_rows(context))+'</details><ul>'+
        ''.join('<li>'+escape(v)+'</li>' for v in context['limitations'])+'</ul><p><a href="https://topis.seoul.go.kr/">서울 TOPIS 공식 자료실</a></p>')


def profile_summary(provenance):
    i = provenance['inputs']; row = provenance['material']['rows'][0]
    return (f"TOPIS {row['road']} · {row['start_node_name']}→{row['end_node_name']} · {row['direction']} · 링크 {i['link_id']}. "
        f"원문 시작 {i['source_start']}부터{i['source_days']}일, 평가 {i['evaluation_start']}부터{i['evaluation_days']}일. "
        '속도는 공개 집계값이며 VKT 비중은'+(' 시간 열별 동일 가정' if i['weight_basis'] == 'uniform_assumption' else ' 사용자 별도 입력')+
        '입니다. 실제 차량군 속도 분포·주행량과 구분합니다. '+i['transfer_note'])


def profile_fragment(result):
    parts = []
    for c in result['cohorts']:
        p = c.get('speed_profile_provenance')
        if not p: continue
        parts.append('<h2>공개 시간대 속도와 VKT 가중치 가정</h2><p>'+escape(profile_summary(p))+'</p>'+table(p['slots'],['date','source_hour','speed_kmh','vkt_share','policy_speed_kmh'])+
            '<p>원문 거리의 단위·교통량 지점 결합은 미검증입니다. 총 VKT는 별도 입력하며 여기서 환산하지 않습니다.</p>')
    if result.get('speed_aggregation_sensitivity'):
        parts.append('<h2>속도 집계 방식 민감도</h2><p>같은 VKT·차령·장치 조건에서 시간대별 EF 가중 계산과 평균 속도 하나의 EF 계산을 대조합니다. 정책효과 검증이 아닙니다.</p>'+table(result['speed_aggregation_sensitivity'],
            ['id','pollutant','reference_bins_kg','reference_mean_speed_kg','reference_aggregation_difference_kg','policy_bins_kg','policy_mean_speed_kg','mean_speed_factor_ids']))
    return ''.join(parts)
