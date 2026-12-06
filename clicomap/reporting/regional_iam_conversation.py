"""Question-specific report with frozen evidence and explicit application limits."""
import csv
from html import escape
import io
import json


def exports(result):
    from clicomap.assistant.regional_iam_conversation import validate_result
    validate_result(result)
    esc=lambda x:escape(str(x),quote=True)
    def table(rows):
        if not rows:return ''
        keys=list(rows[0])
        return '<table><tr>'+''.join('<th>'+esc(k)+'</th>' for k in keys)+'</tr>'+''.join('<tr>'+''.join('<td>'+esc(r[k])+'</td>' for k in keys)+'</tr>' for r in rows)+'</table>'
    html='<!doctype html><html lang="ko"><meta charset="utf-8"><title>'+esc(result['title'])+'</title><style>body{max-width:1100px;margin:40px auto;padding:20px;font:15px/1.8 system-ui}table{border-collapse:collapse;width:100%}td,th{border:1px solid #ddd;padding:10px}pre{white-space:pre-wrap}</style><h1>'+esc(result['title'])+'</h1><p>'+esc(result['summary'])+'</p><h2>질문 원문</h2><pre>'+esc(result['document']['question'])+'</pre><h2>조건</h2>'+table(result['inputs'])
    for title,rows in result['tables'].items():html+='<h2>'+esc(title)+'</h2>'+table(rows)
    html+='<h2>해석 범위</h2><ul>'+''.join('<li>'+esc(v)+'</li>' for v in result['limitations'])+'</ul>'
    document=result['document']
    evidence=document['evidence']
    sources=[document['method_source']] if document.get('method_source') else evidence['sources']+evidence['reused_sources']
    html+='<h2>출처</h2><ul>'+''.join('<li><a href="'+esc(s['url'])+'">'+esc(s.get('title') or s['id'])+'</a></li>' for s in sources)+'</ul></html>'
    buf=io.StringIO(newline='');writer=csv.writer(buf)
    writer.writerow(['표','항목','값'])
    for title,rows in result['tables'].items():
        for i,row in enumerate(rows):
            for k,v in row.items():writer.writerow([json.dumps(title,ensure_ascii=False),json.dumps(f'{i+1}: {k}',ensure_ascii=False),json.dumps(v,ensure_ascii=False)])
    return dict(html=html,csv=buf.getvalue().encode('utf-8-sig'),json=json.dumps(result,ensure_ascii=False,allow_nan=False,indent=2))
