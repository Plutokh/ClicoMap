"""Reports that keep concentration observations, pathway balances and reference costs distinct."""
import csv
from html import escape
import io
from urllib.parse import urlsplit

from clicomap.planning.cooking import POLLUTANTS
from clicomap.planning.documents import dumps,fingerprint


def display(value):
    if value is None:return '미산출'
    if type(value) is bool:return '예' if value else '아니오'
    return f'{value:,.7g}' if type(value) in (int,float) else str(value)


def summary(doc):
    x=doc['result'];pm=POLLUTANTS[doc['request']['pollutant']]
    if doc['request']['mode']=='observations':
        return (f"선택한 {x['selected_sites']}개 현장 {pm} 농도쌍 {x['selected_pairs']}개에서 발표 장치제거율의 단순평균은 "
            f"{display(x['mean_published_device_concentration_reduction_pct'])}%, 표시농도 합계의 비율은 "
            f"{display(x['rounded_concentration_ratio_of_sums_pct'])}%입니다. 집계 방법이 다릅니다. "
            '후드 포집률·실측 질량감축·정책 인과효과·건강편익은 미산출이며 같은 현장의 실제 설치·운영 지급액은 미확보입니다.')
    if not x['complete']:
        if not x['known_supported_segments']:
            return '포집·덕트·장치 입력이 완비된 구간이 없어 전체 미처리경로 변화와 소계 모두 미산출입니다. 효과0을 뜻하지 않습니다.'
        return (f"미확보 입력이 있어 전체 미처리경로 변화는 미산출입니다. 조건이 완비된 {x['known_supported_segments']}구간의 "
            f"{pm} 변화 소계는 {display(x['known_untreated_change_subtotal_kg'])}kg이며 전체 효과가 아닙니다.")
    return (f"명시한 발생량·후드 포집·덕트 전달·장치 제거분율에서 {pm} 미처리경로(미포집+장치출구) 변화는 "
        f"{display(x['conditional_untreated_pathway_change_kg'])}kg(기준−대안)입니다. 음수는 증가입니다. "
        '조건부 물질수지이며 실외방출 감축·실내농도·현장 인과효과·건강편익은 미산출입니다.')


def result_rows(doc):
    common=[
        ('assumed_incremental_cost_krw','명시한 추가비용','원','사용자 시나리오; 문헌 참고비 자동 연결 없음'),
        ('actual_observed_mass_removed_kg','실측 장치 포집질량','kg','전후 유량·농도 기준 대응 미확보'),
        ('causal_outdoor_pm_reduction_kg','인과 실외 PM감축','kg','미확보'),
        ('outdoor_released_mass_kg','실외 방출량','kg','실내 체류/침착·경계 미확보'),
        ('actual_installation_paid_krw','같은 현장 실제 설치 지급액','원','미확보'),
        ('actual_incremental_om_paid_krw','같은 현장 실제 증분운영 지급액','원','미확보'),
        ('health_benefit_krw','건강편익','원','미확보'),('full_net_benefit_krw','전체 순편익','원','미확보')]
    if doc['request']['mode']=='observations':
        metrics=[
            ('selected_pairs','선택한 장치 전후 농도쌍','개','원문Table7;인과 전후평가 아님'),
            ('mean_published_device_concentration_reduction_pct','선택 발표 장치제거율의 단순평균','%','표의 효율 평균'),
            ('rounded_concentration_ratio_of_sums_pct','표시농도 합계의 비율','%','유량·시간 가중 질량제거율 아님'),
            ('reported_all_sites_conclusion_pct','원문 전체 현장 결론의 제거율','%','선택 현장의 평균과 별도;집계정의 미확정')]
    else:
        metrics=[]
        for prefix,label in [('base','기준'),('policy','대안')]:
            for key,name in [('generated_kg','발생량'),('uncaptured_kg','미포집'),('duct_retained_kg','덕트 잔류'),
                             ('device_inlet_kg','장치 입구'),('device_collected_kg','장치 포집'),
                             ('device_outlet_kg','장치 출구'),('untreated_pathway_kg','미처리경로')]:
                metrics.append(('conditional_'+prefix+'_'+key,label+' '+name,'kg','명시한 같은 입도의 물질수지 가정'))
        metrics.extend([
            ('conditional_untreated_pathway_change_kg','미처리경로 변화(기준−대안)','kg','실외배출 감축 아님'),
            ('known_untreated_change_subtotal_kg','조건 확인된 변화 소계','kg','미확보 구간 포함한 전체 결과 아님'),
            ('conditional_cost_per_positive_kg','명시비용/양의 미처리경로 변화','원/kg','조건부 산술비;투자 순위·실제 비용효과 아님')])
    return [dict(항목=label,값=display(doc['result'][key]),단위=unit,구분=status) for key,label,unit,status in metrics+common]


def detail_rows(doc):
    if doc['request']['mode']=='observations':
        return [dict(현장=row['site_id'],회차=row['campaign'],입도=POLLUTANTS[row['pollutant']],
            입구_mg_m3=row['inlet_mg_m3'],출구_mg_m3=row['outlet_mg_m3'],
            발표_농도제거_pct=row['reported_device_concentration_reduction_pct'],
            표시농도_재계산_pct=row['recalculated_rounded_concentration_reduction_pct'],
            발표_재계산_차이_pp=row['reported_minus_recalculated_pp'],
            월일=row['episode']['sampling_month_day'],연도='본문2018/각주2017 충돌',
            덕트유량_m3_s=row['episode']['duct_flow_m3_s'],샘플링_분=row['episode']['sampling_minutes'],
            청소월일=row['episode']['cleaning_month_day']) for row in doc['rows']]
    out=[]
    for row in doc['rows']:
        for prefix,label in [('base','기준'),('policy','대안')]:
            x=row[prefix];s=x['input_resolved']
            out.append(dict(구간=row['input_snapshot']['label'],상태=label,발생_kg=s['generated_kg'],
                후드포집_pct=s['capture_pct'],덕트전달_pct=s['duct_delivery_pct'],장치제거_pct=s['device_efficiency_pct'],
                전용관측ID=s['efficiency_record_id'],미포집_kg=x['uncaptured_kg'],덕트잔류_kg=x['duct_retained_kg'],
                장치포집_kg=x['device_collected_kg'],장치출구_kg=x['device_outlet_kg'],미처리경로_kg=x['untreated_pathway_kg'],
                구간변화_kg=row['untreated_pathway_change_kg'],근거=row['input_snapshot']['evidence'],
                설명=row['input_snapshot']['note'],미산출이유=' · '.join(x['issues'])))
    return out


def cost_rows(doc):
    return [dict(기술=r['label'],설치_참고_원=display(r['installation_reference_krw']),
        연간유지_참고_원=display(r['annual_maintenance_reference_krw']),공개문헌연도=r['reference_year'],
        실제지급='미확보',용량_세금_가격기준='미확인',현장매칭='미확보;자동 결합하지 않음',비고=r['note'])
        for r in doc['reference_snapshot']['cost_references']]


def _table(rows):
    if not rows:return ''
    columns=list(rows[0])
    return '<div class="scroll"><table><tr>'+''.join('<th>'+escape(k)+'</th>' for k in columns)+'</tr>'+''.join(
        '<tr>'+''.join('<td>'+escape(display(row[k]))+'</td>' for k in columns)+'</tr>' for row in rows)+'</table></div>'


def html_report(doc):
    parts=['<!doctype html><html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">',
        '<title>'+escape(doc['title'])+'</title><style>body{font:16px/1.65 system-ui;color:#16384a;max-width:1200px;margin:32px auto;padding:0 24px}.note{background:#fff1d9;border-left:4px solid #c88300;padding:16px}.scroll{overflow:auto}table{border-collapse:collapse;width:100%;margin:20px 0}td,th{border:1px solid #cfdbe4;padding:10px;text-align:left;vertical-align:top}th{background:#eef4f7}pre{white-space:pre-wrap;overflow-wrap:anywhere}a{color:#12617d}</style>',
        '<h1>'+escape(doc['title'])+'</h1><p>질문: '+escape(doc['request']['question'])+'</p>',
        '<p class="note">공개 장치 농도쌍·명시한 포집/물질수지 가정·별도 기술비용 문헌을 구분합니다. 장치제거율을 전체 조리 발생량의 제거율로 치환하거나,연결 식탁 비율을 후드 포집률로 쓰지 않습니다. 실제 설치·운영 지급액과 건강편익은 미확정입니다.</p>',
        '<p>'+escape(summary(doc))+'</p>',_table(result_rows(doc)),
        '<h2>관측 또는 구간별 경로</h2>',_table(detail_rows(doc)),
        '<h2>별도 문헌의 기술비용 참고</h2><p>충남연구원2024 Table12. AAQR 현장의 실제 지급액과 다르며 계산에 자동 결합하지 않습니다.</p>',_table(cost_rows(doc)),
        '<h2>방법과 한계</h2><p>'+escape(doc['method'])+'</p><ul>']
    parts.extend('<li>'+escape(note)+'</li>' for note in doc['limitations'])
    parts.append('</ul><h2>원문 불일치·집계 검토</h2><ul>')
    parts.extend('<li>'+escape(note)+'</li>' for note in doc['reference_snapshot']['conflicts'])
    parts.extend(['</ul><p>'+escape(doc['reference_snapshot']['aggregation_note'])+'</p>',
        '<h2>명시한 입력과 가정</h2><pre>'+escape(dumps(doc['request']))+'</pre>',
        '<h2>확보 자료와 적용범위</h2><pre>'+escape(dumps(doc['reference_snapshot']))+'</pre>',
        '<h2>출처와 보존 해시</h2>'])
    for s in doc['source_snapshot']['sources']:
        if urlsplit(s['url']).scheme in ('http','https'):
            parts.append('<p><a href="'+escape(s['url'],quote=True)+'">'+escape(s['title'])+'</a> · '+escape(s['locator'])+'<br>SHA256 '+escape(s['sha256'])+'</p>')
    parts.append('<p>입력·결과 지문: '+fingerprint(doc)+'</p><details><summary>전체 계산·버전</summary><pre>'+escape(dumps(doc))+'</pre></details></html>')
    return ''.join(parts)


def csv_report(doc):
    out=io.StringIO(newline='');writer=csv.writer(out,lineterminator='\n')
    writer.writerow(['section','index','value_json']);writer.writerow(['document',0,dumps(doc)])
    for section,rows in [('metric',result_rows(doc)),('detail',detail_rows(doc)),('separate_cost_reference',cost_rows(doc))]:
        for i,row in enumerate(rows):writer.writerow([section,i,dumps(row)])
    return '\ufeff'+out.getvalue()
