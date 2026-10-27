"""Exports read the same validated snapshot; no provider configuration is accepted."""
import csv
import html
import io
import json
from clicomap.planning.policy_demo import validate,OBJECTIVES,SERVICES

STATUS={'pass':'충족','fail':'미충족','unknown':'자료 확인 필요','not_set':'조건 없음'}


def summary(doc):
    validate(doc)
    names=[r['name'] for r in doc['candidates'] if r['id'] in doc['best_ids']]
    uncertain=any(r['status']=='unknown' for r in doc['candidates'])
    return (('판정 가능한 후보 중 추천: '+', '.join(names)) if names else '현재 조건에서 추천을 확정할 수 없습니다. 예산·목표·미확보 입력을 확인하세요.')+' · '+OBJECTIVES[doc['request']['objective']]+' · 입력한 가정 범위의 비교입니다.'+(' 자료가 부족한 후보의 우열은 미확정입니다.' if uncertain else '')


def rows(doc):
    validate(doc)
    return [dict(후보=x['name'],정책=SERVICES[x['policy']]['label'],NOx감축_t=x['reduction_tonnes'],총지출_백만원=x['gross_cost_million'],
        순현재비용_백만원=x['net_present_cost_million'],감축t당_백만원=x['unit_cost_million_per_tonne'],
        예산=STATUS[x['budget_status']],목표=STATUS[x['target_status']],판정=STATUS[x['status']],추천=x['id'] in doc['best_ids']) for x in doc['candidates']]


def csv_report(doc):
    records=rows(doc);buf=io.StringIO(newline='');writer=csv.writer(buf)
    writer.writerow(list(records[0]))
    for record in records:writer.writerow([json.dumps({'text':v},ensure_ascii=False) if isinstance(v,str) else v for v in record.values()])
    return buf.getvalue().encode('utf-8-sig')


def html_report(doc):
    records=rows(doc);esc=lambda v:html.escape('미산출' if v is None else str(v),quote=True)
    table='<table><tr>'+''.join('<th>'+esc(k)+'</th>' for k in records[0])+'</tr>'+''.join('<tr>'+''.join('<td>'+esc(v)+'</td>' for v in row.values())+'</tr>' for row in records)+'</table>'
    return '<!doctype html><html lang="ko"><meta charset="utf-8"><title>정책 후보 비교</title><style>body{font:15px/1.7 system-ui;margin:36px}table{border-collapse:collapse}td,th{border:1px solid #ccc;padding:8px}pre{white-space:pre-wrap;overflow-wrap:anywhere}</style><h1>정책 후보 비교</h1><p>'+esc(summary(doc))+'</p><p>'+esc(doc['request']['question'])+'</p>'+table+'<p>'+esc(doc['limitation'])+'</p><p>'+esc(doc['cost_basis'])+'</p><h2>입력·근거·버전</h2><pre>'+esc(json.dumps(doc,ensure_ascii=False,indent=2,sort_keys=True))+'</pre></html>'
