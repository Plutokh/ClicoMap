"""Traceable reports without equating captured material with avoided atmospheric emissions."""
import csv
from html import escape
import io
from urllib.parse import urlsplit

from clicomap.planning.documents import dumps,fingerprint


def display(value):
    if value is None:return '미산출'
    if type(value) is bool:return '예' if value else '아니오'
    return f'{value:,.6g}' if type(value) in (int,float) else str(value)


def summary(doc):
    x=doc['result']
    if doc['request']['mode']=='collection':
        proxy='균일밀도 전용을 선택하지 않아 입도 질량 대용은 미산출입니다.'
        if doc['request']['uniform_density_confirmed']:
            proxy=(f"명시한 균일밀도 가정의 기하학적 입도 질량 대용은10µm이하 {display(x['proxy_geometric_pm10_kg'])}kg, "
                f"2.5µm이하 {display(x['proxy_geometric_pm25_kg'])}kg입니다. 실측 공기역학적 PM 질량은 아닙니다.")
        return (f"선택한 공개 수거 {x['visits']}회에 청소차 반복 운행거리 {display(x['observed_cleaning_vehicle_km'])}km, "
            f"수거 미사 {display(x['observed_collected_silt_kg'])}kg이 보고됐습니다. {proxy} "
            '일반교통 VKT·대기배출 감축·농도·건강편익·실제 비용과 구분합니다.')
    if not x['complete']:
        if not x['known_supported_segments']:
            return '적용 가능한 구간이 없어 전체 재비산 변화와 부분 소계 모두 미산출입니다. 미확보·원식 범위·건조 포장도로 조건을 확인하세요. 효과가0이라는 뜻이 아닙니다.'
        return ('미확보 또는 원식 범위 밖 구간이 있어 전체 재비산 변화는 미산출입니다. '
            f"확인된 일반교통 {display(x['known_supported_traffic_vkt'])}VKT에서 PM10 변화 소계는 "
            f"{display(x['known_pm10_change_subtotal_kg'])}kg입니다. 이 소계는 전체 결과가 아닙니다.")
    return (f"명시한 건조 포장도로·일반교통 {display(x['requested_traffic_vkt'])}VKT에서 미국 경험식의 전용 가정에 따른 "
        f"재비산 변화(기준−대안)는 PM10 {display(x['conditional_resuspended_pm10_change_kg'])}kg, "
        f"PM2.5 {display(x['conditional_resuspended_pm25_change_kg'])}kg입니다. 음수는 증가입니다. "
        '국내 실측 감축·정책 인과효과·주변 농도나 건강편익은 미산출입니다.')


def result_rows(doc):
    common=[
        ('assumed_incremental_cost_krw','명시한 추가비용','원','사용자 시나리오; 실제 지급액 아님'),
        ('actual_observed_pm10_capture_kg','실측 공기역학적 PM10 포집질량','kg','미확보'),
        ('actual_observed_pm25_capture_kg','실측 공기역학적 PM2.5 포집질량','kg','미확보'),
        ('causal_pm10_reduction_kg','정책 인과 PM10 감축','kg','미확보'),
        ('causal_pm25_reduction_kg','정책 인과 PM2.5 감축','kg','미확보'),
        ('actual_installation_paid_krw','실제 설치 지급액','원','미확보'),
        ('actual_incremental_om_paid_krw','실제 증분운영 지급액','원','미확보'),
        ('health_benefit_krw','건강편익','원','미확보'),('full_net_benefit_krw','전체 순편익','원','미확보')]
    if doc['request']['mode']=='collection':
        metrics=[
            ('visits','선택한 표의 수거 회차','회','원문 Table5-4에 보이는 기록'),
            ('observed_cleaning_vehicle_km','청소차 반복 운행거리','km','공개 관측; 일반교통VKT 아님'),
            ('observed_collected_silt_kg','75µm이하 수거 미사','kg','공개 보고 질량; 배출감축 아님'),
            ('collected_silt_g_per_cleaning_km','수거 미사/총 청소차 거리','g/km','관측 합계의 비율'),
            ('published_row_mean_estimated_pm10_g_km','선택 회차 원문 PM10 추정원단위의 평균','g/km','원문 표의 추정량 평균; 실측PM질량 아님'),
            ('published_row_mean_estimated_pm25_g_km','선택 회차 원문 PM2.5 추정원단위의 평균','g/km','원문 표의 추정량 평균'),
            ('reported_all_roads_mean_pm10_g_km','원문 전체도로 PM10 표시 평균','g/km','선택 도로 평균과 별도'),
            ('reported_all_roads_mean_pm25_g_km','원문 전체도로 PM2.5 표시 평균','g/km','선택 도로 평균과 별도'),
            ('proxy_geometric_pm10_kg','10µm이하 기하학적 입도 질량 대용','kg','명시한 균일밀도 전용 시에만'),
            ('proxy_geometric_pm25_kg','2.5µm이하 기하학적 입도 질량 대용','kg','실측 공기역학적PM 질량 아님'),
            ('proxy_pm10_g_per_total_cleaning_km','10µm이하 대용 총질량/총거리','g/km','원단위 평균과 다른 집계량'),
            ('proxy_pm25_g_per_total_cleaning_km','2.5µm이하 대용 총질량/총거리','g/km','명시한 균일밀도 가정')]
    else:
        metrics=[
            ('requested_traffic_vkt','입력 일반교통 주행량','VKT','청소차 거리와 별도'),
            ('known_supported_traffic_vkt','조건 확인된 구간 주행량','VKT','완전성 분모와 구분'),
            ('conditional_base_pm10_kg','기준 재비산 PM10','kg','외국 건조 경험식 전용 가정'),
            ('conditional_policy_pm10_kg','대안 재비산 PM10','kg','외국 건조 경험식 전용 가정'),
            ('conditional_resuspended_pm10_change_kg','재비산 PM10 변화 (기준−대안)','kg','조건부; 인과효과 아님'),
            ('conditional_resuspended_pm25_change_kg','재비산 PM2.5 변화 (기준−대안)','kg','원문 등급D 경험식; 국내 검증 아님'),
            ('known_pm10_change_subtotal_kg','확인된 PM10 변화 소계','kg','미확정 구간을0으로 채우지 않음'),
            ('conditional_cost_per_pm10_kg','추가비용/양의 PM10 조건부 변화','원/kg','명시한 비용·전용식의 비율; 투자 순위 아님')]
    return [dict(항목=label,값=display(doc['result'][key]),단위=unit,구분=status) for key,label,unit,status in metrics+common]


def detail_rows(doc):
    if doc['request']['mode']=='collection':
        return [dict(도로=row['road_id'],수거일=row['date'],청소차_km=row['cleaning_vehicle_km'],미사_kg=row['collected_silt_kg'],
            보고_부피10_pct=row['reported_volume_pm10_pct'],보고_부피25_pct=row['reported_volume_pm25_pct'],
            원문_PM10추정_g_km=row['published_estimated_pm10_g_km'],원문_PM25추정_g_km=row['published_estimated_pm25_g_km'],
            균일밀도_10대용_kg=row['proxy_geometric_pm10_kg'],균일밀도_25대용_kg=row['proxy_geometric_pm25_kg'],비고=row['note']) for row in doc['rows']]
    return [dict(구간=row['input_snapshot']['label'],일반교통_VKT=row['input_snapshot']['vkt'],
        평균중량_Mg=row['input_snapshot']['mean_weight_mg'],환산_short_ton=row['mean_weight_short_ton'],
        기준_sL_g_m2=row['input_snapshot']['base_silt_g_m2'],대안_sL_g_m2=row['input_snapshot']['policy_silt_g_m2'],
        PM10변화_kg=row['pm10_change_kg'],PM25변화_kg=row['pm25_change_kg'],
        근거=row['input_snapshot']['evidence'],설명=row['input_snapshot']['note'],미산출이유=' · '.join(row['issues'])) for row in doc['rows']]


def _table(rows):
    if not rows:return ''
    columns=list(rows[0])
    return '<div class="scroll"><table><tr>'+''.join('<th>'+escape(k)+'</th>' for k in columns)+'</tr>'+''.join(
        '<tr>'+''.join('<td>'+escape(display(row[k]))+'</td>' for k in columns)+'</tr>' for row in rows)+'</table></div>'


def html_report(doc):
    parts=['<!doctype html><html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">',
        '<title>'+escape(doc['title'])+'</title><style>body{font:16px/1.65 system-ui;color:#16384a;max-width:1200px;margin:32px auto;padding:0 24px}.note{background:#fff1d9;border-left:4px solid #c88300;padding:16px}.scroll{overflow:auto}table{border-collapse:collapse;width:100%;margin:20px 0}td,th{border:1px solid #cfdbe4;padding:10px;text-align:left;vertical-align:top}th{background:#eef4f7}pre{white-space:pre-wrap;overflow-wrap:anywhere}a{color:#12617d}</style>',
        '<h1>'+escape(doc['title'])+'</h1><p>질문: '+escape(doc['request']['question'])+'</p>',
        '<p class="note">수거 관측·입도 대용·외국 경험식 시나리오를 구분합니다. 수거량이나 청소차 거리를 대기배출 감축·일반교통VKT로 자동 변환하지 않습니다. 국내 정책 인과효과·실제 비용·건강편익은 미확정입니다.</p>',
        '<p>'+escape(summary(doc))+'</p>',_table(result_rows(doc)),
        '<h2>회차 또는 구간별 기록</h2>',_table(detail_rows(doc)),
        '<h2>방법과 한계</h2><p>'+escape(doc['method'])+'</p><ul>']
    parts.extend('<li>'+escape(note)+'</li>' for note in doc['limitations'])
    parts.extend(['</ul><h2>명시한 입력과 가정</h2><pre>'+escape(dumps(doc['request']))+'</pre>',
        '<h2>확보 자료·적용 제외·원문 집계 차이</h2><pre>'+escape(dumps(doc['reference_snapshot']))+'</pre>',
        '<h2>출처와 보존 해시</h2>'])
    for s in doc['source_snapshot']['sources']:
        if urlsplit(s['url']).scheme in ('http','https'):
            parts.append('<p><a href="'+escape(s['url'],quote=True)+'">'+escape(s['title'])+'</a> · '+escape(s['locator'])+'<br>SHA256 '+escape(s['sha256'])+'</p>')
    parts.append('<p>입력·결과 지문: '+fingerprint(doc)+'</p><details><summary>전체 계산·버전</summary><pre>'+escape(dumps(doc))+'</pre></details></html>')
    return ''.join(parts)


def csv_report(doc):
    out=io.StringIO(newline='');writer=csv.writer(out,lineterminator='\n')
    writer.writerow(['section','index','value_json']);writer.writerow(['document',0,dumps(doc)])
    for section,rows in [('metric',result_rows(doc)),('detail',detail_rows(doc))]:
        for i,row in enumerate(rows):writer.writerow([section,i,dumps(row)])
    return '\ufeff'+out.getvalue()
