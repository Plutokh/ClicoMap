"""Inspectable, escaped HTML/CSV for stationary combustion comparisons."""
import csv
from html import escape
import io
from urllib.parse import urlsplit

from clicomap.planning.documents import dumps,fingerprint


def html_report(doc,sources):
    def cell(v):
        if v is None:return '미산출'
        if isinstance(v,float):return f'{v:,.6g}'
        return escape(str(v))
    columns=[('profile','발전원 대용'),('pollutant','물질'),
        ('uncontrolled_potential_replaced_kg','방지 전 잠재대체 kg'),
        ('conditional_outlet_replaced_kg','조건부 배출구대체 kg'),
        ('upstream_change_kg','상류 증감 kg'),('conditional_net_replaced_kg','조건부 순감축 kg'),
        ('missing','미확정 항목')]
    parts=['<!doctype html><html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">',
        '<title>연소·전기화 조건부 검토</title><style>body{font:16px/1.7 system-ui;max-width:1200px;margin:30px auto;padding:0 22px;color:#173045}table{display:block;overflow:auto;border-collapse:collapse}td,th{border:1px solid #bdcbd3;padding:10px;text-align:left}th{background:#eaf2f7}pre{white-space:pre-wrap;overflow-wrap:anywhere}.notice{padding:15px;background:#fff4d9}</style>',
        '<h1>'+escape(doc['title'])+'</h1><p class="notice">공개 보고 활동량·인벤토리 대용계수·사용자 방지효율을 구분한 조건부 계산입니다. 실제 정책 실현성과가 아닙니다.</p>',
        '<p>'+escape(doc['activity']['activity_status'])+'</p><p>'+escape(doc['activity']['scope'])+'</p>',
        '<h2>입력·계산 경계</h2><p>LNG 대체 '+cell(doc['activity']['gas_nm3'])+' Nm³ / 전력 증감 '+cell(doc['activity']['additional_electric_kwh'])+' kWh</p>',
        '<pre>'+escape(dumps(doc['inputs']))+'</pre><p>계수: '+escape(doc['factor_snapshot']['label'])+' · '+escape(doc['factor_snapshot']['locator'])+'</p>',
        '<h2>배출 질량 비교</h2><p>양수는 조건부 순감축, 음수는 증가. 방지 전 잠재대체는 배출구·농도·건강 편익이 아닙니다.</p><table><tr>',
        ''.join('<th>'+escape(label)+'</th>' for _,label in columns),'</tr>']
    for r in doc['rows']:
        parts.append('<tr>'+''.join('<td>'+cell(r[k])+'</td>' for k,_ in columns)+'</tr>')
    parts.append('</table><h2>같은 사례의 비용 근거</h2>')
    cost=doc['activity']['investment_review']
    if cost is not None:
        parts.append('<pre>'+escape(dumps(cost))+'</pre>')
    else:
        parts.append('<p>감전동 비용은 별도 국내 현장 비용·운전 보고서의 가구 신축대안 LCC로 검토합니다. 실측 전력과 가구 추정 비용을 혼합하지 않습니다.</p>')
    parts.append('<p>실제 전체 O&M·원/kg·실현 NPV·건강편익·사회적BCR 미산출.</p><h2>식·한계</h2><ul>')
    parts.extend('<li>'+escape(s)+'</li>' for s in doc['formulas']+doc['limitations'])
    parts.append('</ul><h2>원문·SHA256</h2>')
    for s in sources.values():
        url=s.get('url',s.get('request_url',''))
        if urlsplit(url).scheme not in ('http','https'):
            continue
        parts.append('<p><a href="'+escape(url,quote=True)+'">'+escape(s.get('title',s['id']))+'</a> · '+escape(s['sha256'])+'</p>')
    parts.append('<p>입력·결과 지문: '+fingerprint(doc)+'</p><details><summary>재현 입력·원문 스냅샷·결과</summary><pre>'+escape(dumps(doc))+'</pre></details></html>')
    return ''.join(parts)


def csv_report(doc):
    stream=io.StringIO(newline='');w=csv.writer(stream)
    w.writerow(['section','index','value_json']);w.writerow(['document',0,dumps(doc)])
    for i,r in enumerate(doc['rows']):w.writerow(['comparison',i,dumps(r)])
    return '\ufeff'+stream.getvalue()
