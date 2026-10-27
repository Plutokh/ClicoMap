"""Escaped reports that keep plant year, endpoint gaps and rounding visible."""
from html import escape

from clicomap.planning.documents import dumps,fingerprint
from .energy_profiles import csv_report


def html_report(doc,sources):
    e=lambda v:escape(str(v),quote=True)
    def fmt(v):
        if v is None:return '미산출'
        if isinstance(v,list):return ' ~ '.join(format(x,'.8g') for x in v)
        return format(v,'.8g') if isinstance(v,float) else str(v)
    columns=[('plant','대용 발전소'),('pollutant','물질'),('activity_year','활동연도'),('factor_year','계수연도'),
             ('onsite_replaced_kg','현장대체 kg'),('upstream_kg','상류 kg'),('net_replaced_kg','순대체 kg'),
             ('source_rounding_net_bounds_kg','원단위 반올림만의 순대체 경계 kg')]
    head=''.join('<th>'+e(label)+'</th>' for _,label in columns)
    body=''.join('<tr>'+''.join('<td>'+e(fmt(r[k]))+'</td>' for k,_ in columns)+'</tr>' for r in doc['rows'])
    notes=''.join('<li>'+e(note)+'</li>' for note in doc['limitations'])
    gaps=''.join('<li>'+e(r['plant']+' '+r['pollutant']+': '+' · '.join(r['missing']))+'</li>' for r in doc['rows'] if r['missing'])
    source_items=''.join('<li><a href="'+e(r['source_page'])+'">'+e(r.get('title',r['id']))+'</a> · '+e(r['id'])+' · SHA256 '+e(r['sha256'])+'</li>' for r in sources.values())
    return ('<!doctype html><html lang="ko"><meta charset="utf-8"><title>2025 발전소 원단위 조건부 비교</title>'
            '<style>body{font:16px/1.65 system-ui;max-width:1200px;margin:36px auto;padding:0 24px;color:#17283b}'
            'table{border-collapse:collapse;width:100%;font-size:14px}th,td{padding:9px;border:1px solid #c6d3de;text-align:left}'
            'th{background:#eaf0f5}pre{white-space:pre-wrap;overflow-wrap:anywhere;font-size:12px}a{color:#145b89}</style>'
            '<h1>2025 발전소 원단위 조건부 비교</h1><p>'+e(doc['case_name'])+'</p>'
            '<p>공개 발전소 실적의 다른 현장·연도 전용입니다. 전국 계통계수·실측 정책효과로 확정하지 않습니다.</p>'
            '<p>계산식: '+e(doc['formula'])+'</p><table><thead><tr>'+head+'</tr></thead><tbody>'+body+'</tbody></table>'
            '<p>'+e(doc['rounding_interpretation'])+'</p><h2>종점별 미산출</h2><ul>'+gaps+'</ul>'
            '<h2>가정</h2><pre>'+e(dumps(doc['assumptions']))+'</pre><h2>해석·적용 한계</h2><ul>'+notes+'</ul>'
            '<h2>원문</h2><ul>'+source_items+'</ul><details><summary>전체 입력·결과·근거 버전</summary><pre>'+e(dumps(doc))+'</pre></details>'
            '<p>입력·결과 지문: '+e(fingerprint(doc))+'</p></html>')
