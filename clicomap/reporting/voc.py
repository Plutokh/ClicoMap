"""Traceable VOC estimates, unit conversions and missing atmospheric/paid-cost endpoints."""
import csv
from html import escape
import io
from urllib.parse import urlsplit

from clicomap.planning.documents import dumps,fingerprint
from clicomap.planning.voc import BASIS


def quantity_conversions(result):
    doc=result['document']
    if doc['request']['mode']!='material_scenario' or len(doc['rows'])!=1:
        return {}
    fields=result['adapter_request']['fields']
    conversions={}
    for side in ('base','policy'):
        snapshot=doc['rows'][0][side]['input_snapshot']
        unit=fields.get(side+'_quantity_unit',fields.get('quantity_unit'))
        normalized_unit='L' if snapshot['basis']=='volume' else 'kg'
        if unit and unit!=normalized_unit and side+'_density' in fields:
            conversions[side]=dict(quantity=fields.get(side+'_quantity',fields.get('quantity')),unit=unit,
                                   density=fields[side+'_density'],normalized=snapshot['quantity'],normalized_unit=normalized_unit)
    return conversions


def display(value):
    if value is None:return '미산출'
    if type(value) is bool:return '예' if value else '아니오'
    if type(value) is int or (type(value) is float and value.is_integer()):return f'{value:,.0f}'
    return f'{value:,.8g}' if type(value) in (int,float) else str(value)


def summary(doc):
    x=doc['result']
    if doc['request']['mode']=='record_review':
        s=doc['source_record']
        return (f"{s['year']}년 {s['program']}의 선택한 산정행에서 원문 발표 VOC 변화는 "
            f"{display(x['reported_change_kg_per_year'])}kg/년, 표시 입력을 단위에 맞게 재계산한 변화는 "
            f"{display(x['recalculated_change_kg_per_year'])}kg/년입니다. 반올림 전 자료는 미확보입니다. "
            '공개 산정과 지원 실적을 조회한 것으로 실측 배출·인과효과·전체 설치/운영 지급액·미세먼지나 건강편익과 구분합니다.')
    if not x['complete']:
        if not x['known_supported_segments']:
            return '함유량·공기배출분율이 완비된 구간이 없어 전체 공기방출 VOC 변화와 그 소계는 미산출입니다. 함유량만 확인돼도 배출분율을 임의로 채우지 않으며 효과0을 뜻하지 않습니다.'
        return (f"미확보 입력이 있어 전체 공기방출 VOC 변화는 미산출입니다. 완비된 {x['known_supported_segments']}구간의 "
            f"변화 소계는 {display(x['known_air_voc_change_subtotal_kg'])}kg이며 전체 효과가 아닙니다.")
    return (f"명시한 용제 사용·함유량에서 함유VOC 변화는 {display(x['conditional_contained_voc_change_kg'])}kg, "
        f"공기배출분율 가정에 따른 방출VOC 변화는 {display(x['conditional_air_voc_change_kg'])}kg(기준−대안)입니다. "
        '음수는 증가입니다. 실측 인과효과·PM2.5/오존 반응·건강편익은 미산출입니다.')


def result_rows(doc):
    common=[
        ('assumed_incremental_cost_krw','명시한 추가비용','원','사용자 시나리오;지원 실적 자동 전용 없음'),
        ('actual_installation_paid_krw','실제 전체 설치 지급액','원','미확보'),
        ('actual_incremental_om_paid_krw','실제 증분운영 지급액','원','미확보'),
        ('measured_policy_voc_reduction_kg','실측 정책 VOC감축','kg','미확보'),
        ('causal_voc_reduction_kg','인과 VOC감축','kg','미확보'),
        ('ambient_pm25_change_ug_m3','주변 PM2.5 변화','µg/m³','성분별 대기반응 미연결'),
        ('ozone_change_ug_m3','주변 오존 변화','µg/m³','VOC총량 고정비율 환산 없음'),
        ('health_benefit_krw','건강편익','원','미확보'),('full_net_benefit_krw','전체 순편익','원','미확보')]
    if doc['request']['mode']=='record_review':
        metrics=[
            ('year','선택한 코호트/산정 연도','년','여러 연도 합을 한 해로 표시하지 않음'),
            ('reported_baseline_kg_per_year','원문 발표 기준 VOC','kg/년','재고식·대용·설문에 따른 산정'),
            ('reported_policy_kg_per_year','원문 발표 대안 VOC','kg/년','실측 배출량 아님'),
            ('reported_change_kg_per_year','원문 발표 변화','kg/년','원문 값을 보존'),
            ('difference_of_reported_endpoints_kg_per_year','원문 표시 전후 값의 차이','kg/년','발표 변화와 반올림 차이가 있을 수 있음'),
            ('recalculated_baseline_kg_per_year','표시 입력 재계산 기준 VOC','kg/년','원문 단위·분율의 산술 재현'),
            ('recalculated_policy_kg_per_year','표시 입력 재계산 대안 VOC','kg/년','숨은 원자료 정밀값 미추정'),
            ('recalculated_change_kg_per_year','표시 입력 재계산 변화','kg/년','현장 실측·인과검증 아님'),
            ('reported_minus_recalculated_change_kg_per_year','발표 변화−재계산 변화','kg/년','불일치를 덮어쓰지 않음'),
            ('reported_program_support_krw','같은 사업·연도 보고 지원액','원','지급 증빙·전체 설치/운영비 아님')]
    else:
        metrics=[]
        for prefix,label in [('base','기준'),('policy','대안')]:
            for key,name in [('contained_voc_kg','함유VOC'),('conditional_air_voc_kg','조건부 공기방출VOC'),('remaining_voc_kg','공기방출로 계상하지 않은 투입VOC')]:
                metrics.append((prefix+'_'+key,label+' '+name,'kg','명시한 사용량·함유량·배출분율'))
        metrics.extend([
            ('conditional_contained_voc_change_kg','함유VOC 변화(기준−대안)','kg','공기배출 변화와 별도'),
            ('conditional_air_voc_change_kg','조건부 공기방출VOC 변화','kg','분율 가정;PM2.5/오존 변화 아님'),
            ('known_air_voc_change_subtotal_kg','완비 구간의 공기방출VOC 변화 소계','kg','미확보 포함한 전체 결과 아님'),
            ('conditional_cost_per_positive_air_kg','명시비용/양의 조건부 VOC 변화','원/kg','같은 입력범위 산술비;실제 투자수익 아님')])
    return [dict(항목=label,값=str(doc['result'][key]) if key=='year' else display(doc['result'][key]),단위=unit,구분=status) for key,label,unit,status in metrics+common]


def detail_rows(doc):
    if doc['request']['mode']=='record_review':
        s=doc['source_record']
        return [dict(사업=s['program'],연도=str(s['year']),산정행=s['id'],표시_산정요소=dumps(s['parameters']),
            활동량_근거=s['activity_basis'],분율_근거=s['share_basis'],위치=s['locator'])]
    rows=[]
    for row in doc['rows']:
        for prefix,label in [('base','기준'),('policy','대안')]:
            x=row[prefix];s=x['input_snapshot']
            rows.append(dict(구간=row['input_snapshot']['label'],상태=label,단위체계=BASIS[s['basis']],
                사용량=s['quantity'],함유량=s['content'],공기배출_pct=s['airborne_pct'],
                함유VOC_kg=x['contained_voc_kg'],조건부_공기VOC_kg=x['conditional_air_voc_kg'],잔여VOC_kg=x['remaining_voc_kg'],
                구간_공기VOC변화_kg=row['air_voc_change_kg'],근거=row['input_snapshot']['evidence'],
                설명=row['input_snapshot']['note'],미산출이유=' · '.join(x['issues'])))
    return rows


def cost_rows(doc):
    return [dict(지원사업=c['program'],연도=str(c['year']),보고_대상수=str(c['reported_supported_units'])+c['reported_supported_unit'],
        보고_지원액_원=c['reported_program_support_krw'],전체설치비_운영비='미확보',실제지급='미확인',근거=c['note'])
        for c in doc['reference_snapshot']['cost_references']]


def _table(rows):
    if not rows:return ''
    columns=list(rows[0])
    return '<div class="scroll"><table><tr>'+''.join('<th>'+escape(k)+'</th>' for k in columns)+'</tr>'+''.join(
        '<tr>'+''.join('<td>'+escape(display(row[k]))+'</td>' for k in columns)+'</tr>' for row in rows)+'</table></div>'


def html_report(doc):
    parts=['<!doctype html><html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">',
        '<title>'+escape(doc['title'])+'</title><style>body{font:16px/1.65 system-ui;color:#16384a;max-width:1200px;margin:32px auto;padding:0 24px}.note{background:#fff1d9;border-left:4px solid #c88300;padding:16px}.scroll{overflow:auto}table{border-collapse:collapse;width:100%;margin:20px 0}td,th{border:1px solid #cfdbe4;padding:10px;text-align:left;vertical-align:top}th{background:#eef4f7}pre{white-space:pre-wrap;overflow-wrap:anywhere}a{color:#12617d}</style>',
        '<h1>'+escape(doc['title'])+'</h1><p>질문: '+escape(doc['request']['question'])+'</p>',
        '<p class="note">공개 사업의 산정·지원 실적과 명시한 용제 시나리오를 구분합니다. 사용량·함유기준·설문·재고계수는 실측 정책 배출감축과 다릅니다. VOC총량을 PM2.5/오존·건강편익으로 고정 비율 환산하지 않습니다.</p>',
        '<p>'+escape(summary(doc))+'</p>',_table(result_rows(doc)),
        '<h2>선택한 산정행 또는 용제 구간</h2>',_table(detail_rows(doc)),
        '<h2>연도별 지원 실적 보고액</h2><p>개별 현장의 지급 증빙·전체 설치비·운영비와 구분하며 계산에 자동 전용하지 않습니다.</p>',_table(cost_rows(doc)),
        '<h2>계수 버전과 단위</h2><pre>'+escape(dumps(doc['reference_snapshot']['current_inventory_context']))+'</pre>',
        '<h2>방법과 한계</h2><p>'+escape(doc['method'])+'</p><ul>']
    parts.extend('<li>'+escape(note)+'</li>' for note in doc['limitations'])
    parts.append('</ul><h2>원문 불일치·집계 경계</h2><ul>')
    parts.extend('<li>'+escape(note)+'</li>' for note in doc['reference_snapshot']['conflicts'])
    parts.extend(['</ul><pre>'+escape(dumps(doc['reference_snapshot']['published_program_summaries']))+'</pre>',
        '<h2>입력과 가정</h2><pre>'+escape(dumps(doc['request']))+'</pre>',
        '<h2>확보 자료와 출처</h2><pre>'+escape(dumps(doc['reference_snapshot']))+'</pre>'])
    for s in doc['source_snapshot']['sources']:
        if urlsplit(s['url']).scheme in ('http','https'):
            parts.append('<p><a href="'+escape(s['url'],quote=True)+'">'+escape(s['title'])+'</a> · '+escape(s['locator'])+'<br>SHA256 '+escape(s['sha256'])+'</p>')
    parts.append('<p>입력·결과 지문: '+fingerprint(doc)+'</p><details><summary>전체 계산·버전</summary><pre>'+escape(dumps(doc))+'</pre></details></html>')
    return ''.join(parts)


def csv_report(doc):
    out=io.StringIO(newline='');writer=csv.writer(out,lineterminator='\n')
    writer.writerow(['section','index','value_json']);writer.writerow(['document',0,dumps(doc)])
    for section,rows in [('metric',result_rows(doc)),('detail',detail_rows(doc)),('separate_support_reference',cost_rows(doc))]:
        for i,row in enumerate(rows):writer.writerow([section,i,dumps(row)])
    return '\ufeff'+out.getvalue()
