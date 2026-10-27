"""Portable, escaped reports for electricity and part-load scenarios."""
import csv
from html import escape
from io import StringIO

from clicomap.planning.documents import dumps, fingerprint


def html_report(doc,sources):
    e=lambda v:escape(str(v),quote=True)
    title={'energy_power_comparison':'전력 상류 포함 배출 비교','part_load_fuel':'부분부하 연료 계산'}[doc['kind']]
    rows=doc['rows']
    columns=(['profile','pollutant','period','electricity_kwh','onsite_replaced_kg','upstream_kg',
              'net_replaced_kg','break_even_consumption_kg_kwh','consumption_kg_kwh','status']
             if doc['kind']=='energy_power_comparison' else
             ['hours','load_fraction','sfoc_g_shaft_kwh','shaft_kwh','electric_kwh','fuel_kg','fuel_l','fuel_cost_krw'])
    labels={'profile':'발전원 대용','pollutant':'물질','period':'기간','electricity_kwh':'계량 kWh',
            'onsite_replaced_kg':'현장 대체 kg','upstream_kg':'상류 kg','net_replaced_kg':'순대체 kg',
            'break_even_consumption_kg_kwh':'손익분기 kg/kWh소비','consumption_kg_kwh':'대용 kg/kWh소비',
            'status':'자료 구분','hours':'가동시간 h','load_fraction':'축부하율',
            'sfoc_g_shaft_kwh':'SFOC g/kWh축','shaft_kwh':'kWh축','electric_kwh':'kWh전기',
            'fuel_kg':'연료 kg','fuel_l':'연료 L','fuel_cost_krw':'연료비 KRW'}
    head=''.join('<th>'+e(labels[k])+'</th>' for k in columns)
    body=''.join('<tr>'+''.join('<td>'+('미산출' if r.get(k) is None else e(format(r[k],'.8g') if isinstance(r[k],float) else r[k]))+'</td>' for k in columns)+'</tr>' for r in rows)
    notes=''.join('<li>'+e(s)+'</li>' for s in doc['limitations']+doc.get('missing',[]))
    refs=''.join('<li><a href="'+e(r['url'])+'">'+e(r['id'])+'</a> · SHA256 '+e(r['sha256'])+'</li>' for r in sources.values())
    return ('<!doctype html><html lang="ko"><meta charset="utf-8"><title>'+e(title)+'</title>'
            '<style>body{font:16px/1.65 system-ui;max-width:1200px;margin:36px auto;padding:0 24px;color:#17283b}'
            'table{border-collapse:collapse;font-size:13px;width:100%}td,th{padding:9px;border:1px solid #c6d3de;text-align:left}'
            'th{background:#eaf0f5}pre{white-space:pre-wrap;overflow-wrap:anywhere;font-size:12px}a{color:#145b89}</style>'
            '<h1>'+e(title)+'</h1><p>대용값·사용자 가정을 포함한 조건부 계산. 실측 정책효과·전국 전력 평균·건강편익으로 확정하지 않습니다.</p>'
            '<p>'+e(doc.get('case_name','사용자 부하별 운전 시나리오'))+'</p><p>계산식: '+e(doc['formula'])+'</p>'
            '<table><thead><tr>'+head+'</tr></thead><tbody>'+body+'</tbody></table>'
            + ('<h2>합계</h2><pre>'+e(dumps(doc['totals']))+'</pre>' if 'totals' in doc else '')
            +'<h2>가정·적용 한계</h2><ul>'+notes+'</ul><h2>입력</h2><pre>'+e(dumps(doc['assumptions']))+'</pre>'
            '<h2>원문</h2><ul>'+refs+'</ul><details><summary>전체 입력·결과·근거 버전</summary><pre>'+e(dumps(doc))+'</pre></details>'
            '<p>입력·결과 지문: '+e(fingerprint(doc))+'</p></html>')


def csv_report(doc):
    stream=StringIO(newline='');writer=csv.writer(stream)
    writer.writerow(['record_type','field','value_json'])
    for key in sorted(doc):
        values=doc[key] if key=='rows' else [doc[key]]
        for v in values:writer.writerow(['result' if key=='rows' else 'context',key,dumps(v)])
    return '\ufeff'+stream.getvalue()
