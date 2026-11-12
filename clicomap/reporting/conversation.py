"""Portable conversation result exports; numerical model replay precedes rendering."""
import csv
from html import escape
import io
import json


def exports(result):
    kind = result.get('kind') if isinstance(result, dict) else None
    # These exporters replay and verify their own document before formatting.
    if kind == 'forecast_review':
        from .forecast_review import exports as review_exports
        return review_exports(result)
    if kind == 'pathway':
        from .policy_pathways import exports as pathway_exports
        return pathway_exports(result)
    from clicomap.assistant.conversation_models import validate_result
    validate_result(result)
    if result['kind']=='capacity':
        from .support_capacity import exports_result
        return exports_result(result)
    if result['kind']=='calendar':
        from .calendar_policy import exports_result
        return exports_result(result)
    if result['kind']=='requirements':
        from .support_requirements import exports_result
        return exports_result(result)
    if result['kind']=='portfolio':
        from .policy_portfolio import exports_result
        return exports_result(result)
    if result['kind']=='regional_iam':
        from .regional_iam_conversation import exports as iam_exports
        return iam_exports(result)
    esc=lambda v:escape('미산출' if v is None else str(v),quote=True)
    def table(rows,keys):
        return '<table><tr>'+''.join('<th>'+esc(k)+'</th>' for k in keys)+'</tr>'+''.join('<tr>'+''.join('<td>'+esc(r.get(k))+'</td>' for k in keys)+'</tr>' for r in rows)+'</table>'
    payload=json.dumps(result,ensure_ascii=False,indent=2,sort_keys=True,allow_nan=False)
    html='<!doctype html><html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>'+esc(result['title'])+'</title><style>body{max-width:1100px;margin:40px auto;padding:0 24px;font:15px/1.8 system-ui;color:#173338}h1,h2{color:#164e50}table{border-collapse:collapse;width:100%;margin:18px 0}td,th{padding:10px;border:1px solid #dbe5e5;text-align:left}th{background:#eff7f5}pre{white-space:pre-wrap;overflow-wrap:anywhere}li{margin:8px 0}</style><h1>'+esc(result['title'])+'</h1><p>'+esc(result['summary'])+'</p><h2>결과</h2>'+table(result['metrics'],['label','value','unit','basis'])+'<h2>사용한 조건과 근거</h2>'+table(result['inputs'],['label','value','unit','basis','source'])+'<h2>해석 범위</h2><ul>'+''.join('<li>'+esc(x)+'</li>' for x in result['limitations'])+'</ul><details><summary>재현 가능한 계산 기록</summary><pre>'+esc(payload)+'</pre></details></html>'
    buf=io.StringIO(newline='');writer=csv.writer(buf)
    safe=lambda values:[json.dumps({'text':v},ensure_ascii=False) if isinstance(v,str) else v for v in values]
    if result.get('stages'):
        extra=''.join('<h2>'+esc(title)+'</h2>'+table(result['tables'][title],sorted(result['tables'][title][0])) for title in sorted(result['tables']) if result['tables'][title])
        extra+='<h2>물질별 공동 배출 원장과 근거</h2>'+table(result['rows'],sorted(result['rows'][0]))
        extra+='<h2>통합평가 연결 상태</h2>'+table(result['stages'],['stage','status','reason'])
        html=html.replace('<h2>사용한 조건과 근거</h2>',extra+'<h2>사용한 조건과 근거</h2>',1)
        from .integrated_policy import export_rows
        writer.writerow(['계산 구분','후보','물질','지표','값','단위','구분','근거'])
        writer.writerows(safe(row) for row in export_rows(result['document']))
    else:
        writer.writerow(['항목','값','단위','구분'])
        for row in result['metrics']:
            writer.writerow(safe([row['label'],row['value'],row['unit'],row['basis']]))
        if result['kind'] in ('industry_reference', 'incinerator_reference', 'stack_mass', 'road_treatment', 'road_observation', 'road_cleaning_study', 'road_hourly_case', 'exhaust_balance'):
            extra=''
            table_basis = {'incinerator_reference': '공표 관측·지급 기록', 'industry_reference': '공개자료와 가동조건',
                           'stack_mass': '질문 입력으로 계산', 'road_treatment': '사용자 입력·가정으로 계산',
                           'road_observation': '공표 관측·등록 기록', 'road_cleaning_study': '공표된 전후 실측과 재계산',
                           'road_hourly_case': '공개 시간별 관측과 전후 비교 계산',
                           'exhaust_balance': '사용자 조건과 별도 공표자료'}[result['kind']]
            for title,data in result['tables'].items():
                if data:extra+='<h2>'+esc(title)+'</h2>'+table(data,list(data[0]))
                for row in data:writer.writerow(safe([title,json.dumps(row,ensure_ascii=False),'',table_basis]))
            for row in result['inputs']:writer.writerow(safe([row['label'],row['value'],row['unit'],row['basis']+' · '+row['source']]))
            html=html.replace('<h2>사용한 조건과 근거</h2>',extra+'<h2>사용한 조건과 근거</h2>',1)
            doc = result['document']
            if 'cheongju_extract_sha256' in doc or result['kind'] in ('road_treatment', 'road_observation', 'road_cleaning_study', 'road_hourly_case', 'exhaust_balance'):
                method = '<p>'+esc(doc['method'])+'</p>'
                links = ''.join('<li><a href="'+esc(source['url'])+'">'+esc(source['title'])+'</a></li>'
                                for source in doc['source_snapshot']['sources'] if source['url'].startswith('https://'))
                html = html.replace('<h2>해석 범위</h2>', method+'<ul>'+links+'</ul><h2>해석 범위</h2>', 1)
        if result['kind']=='voc' or result['kind']=='shore' and result.get('adapter_request',{}).get('fields',{}).get('shore_mode')=='load_scenario_v1':
            extra=''
            for title,data in result.get('tables',{}).items():
                if data:extra+='<h2>'+esc(title)+'</h2>'+table(data,list(data[0]))
                for row in data:writer.writerow(safe([title,json.dumps(row,ensure_ascii=False,sort_keys=True),'','동일 전력 공급의 부하별 모델 원장']))
            if result['rows']:extra+='<h2>산출 범위와 미확보 항목</h2>'+table(result['rows'],list(result['rows'][0]))
            for row in result['rows']:writer.writerow(safe([row['항목'],row['값'],row.get('단위',''),row['구분']]))
            for row in result['inputs']:writer.writerow(safe([row['label'],row['value'],row['unit'],row['basis']+'; '+row['source']]))
            html=html.replace('<h2>사용한 조건과 근거</h2>',extra+'<h2>사용한 조건과 근거</h2>',1)
    return dict(html=html,csv=buf.getvalue().encode('utf-8-sig'),json=payload)
