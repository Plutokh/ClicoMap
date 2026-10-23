"""Inspectable standalone HTML/CSV for the supplemental boundary-aware ledger."""
import csv
from html import escape
import io
from urllib.parse import urlsplit

from clicomap.planning.documents import dumps,fingerprint


def _table(headers,rows):
    return '<table><thead><tr>'+''.join('<th>'+escape(h)+'</th>' for h in headers)+'</tr></thead><tbody>'+''.join(
        '<tr>'+''.join('<td>'+escape('미확보' if v is None else str(v))+'</td>' for v in row)+'</tr>' for row in rows)+'</tbody></table>'


def _results(rows):
    return _table(['항목','값','단위·기간','자료 구분','계산·해석'],
        [(r['label'],r['value'],r['unit'],r['status'],r['formula']) for r in rows])


def _body(doc,sources):
    c=doc['case']; parts=['<h1>'+escape(c['name'])+'</h1>',
        '<p>'+escape(c['scope'])+'<br>'+escape(c['period'])+'</p>',
        '<p><strong>공개 기록의 계산과 조건부 반사실 비교</strong></p>',
        '<p>'+escape(doc['interpretation'])+'</p>',
        '<p>설비별 완전 설치·운영 정산 원장은 미확보입니다. 원 지급 증빙의 독립 검증, 인과효과, 도시 PM2.5 농도·건강편익, 비용효과비·NPV는 미산출입니다.</p>',
        '<h2>확보한 기록으로 계산</h2>',_results(doc['record_calculation']['rows']),
        '<h2>같은 경계의 비용: 범위·금액 성격 확인</h2>',
        _table(['비용 항목','금액','단위·시점','가격연도','구분','대상 범위','근거'],
            [(r['label'],r['value'],r['unit'],r['price_year'],r['status'],r['scope'],str(r['source_id'])+' / '+r['locator']) for r in c['costs']]),
        '<h2>현장 기록의 단위와 위치</h2>',
        _table(['자료','값','단위','자료 성격','대상 범위','원문 위치'],
            [(r['label'],r['value'] if r['value'] is not None else '수치 원장 참조',r['unit'],r['status'],r['scope'],str(r['source_id'])+' / '+r['locator']) for r in c['evidence']]),
        '<h2>모델 연결</h2><p>'+escape(c['connection'])+'</p>']
    scenario=doc['scenario']
    params=scenario['parameters'] if scenario else c['parameters']
    if params:
        parts+=['<h3>대용값·가정·미확보 입력</h3>',_table(['변수','값','단위','구분','근거·사유'],
            [(r['label'],r['value'],r['unit'],r['status'],str(r['source_id'])+' / '+r['note']) for r in params])]
    if scenario:
        parts+=['<h2>사용자가 확인한 조건부 비교</h2>',
            '<p><strong>실측 정책효과·실제 연간 전체운영비 절감이 아닙니다.</strong></p>']
        if scenario.get('service_equivalent_assumed'):
            parts+=['<p>경유·히트펌프의 서로 다른 구역군이 동일 유효 난방서비스를 제공한다고 사용자가 가정했습니다.</p>']
        parts+=[_results(scenario['rows']),'<p>미산출·추가 입력: '+escape(' · '.join(scenario['missing']) or '물리 입력은 제공됨; 실제 인과효과와 완전 비용원장 검증은 별도')+'</p>']
    parts+=['<h2>남은 필수 자료</h2><ul>'+''.join('<li>'+escape(s)+'</li>' for s in c['gaps'])+'</ul>',
            '<h2>한계·원문 불일치</h2><ul>'+''.join('<li>'+escape(s)+'</li>' for s in c['limitations'])+'</ul>',
            '<h2>수치 원장</h2>']
    keys=sorted(c['records'][0])
    parts.append(_table(keys,[[r.get(k) for k in keys] for r in c['records']]))
    used={r['source_id'] for r in c['evidence']+c['costs']+c['parameters'] if r['source_id']}
    parts.append('<h2>확보 원문 · SHA256</h2>')
    for key in sorted(used):
        ref=sources[key];url=ref['url']
        if urlsplit(url).scheme in ('http','https'):
            parts.append('<p><a href="'+escape(url,quote=True)+'">'+escape(key)+'</a> · '+escape(ref['sha256'])+'</p>')
    parts+=['<p>입력·결과 지문 '+fingerprint(doc)+'</p>',
            '<details><summary>재현 입력·결과·버전</summary><pre>'+escape(dumps(doc))+'</pre></details>']
    return ''.join(parts)


def html_report(docs,sources):
    if isinstance(docs,dict):docs=[docs]
    return '<!doctype html><html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>산업·난방·항만 추가 현장 근거</title><style>body{font-family:system-ui,sans-serif;max-width:1180px;margin:30px auto;padding:0 20px;line-height:1.65;color:#173045}table{border-collapse:collapse;width:100%;display:block;overflow:auto;margin:16px 0}td,th{border:1px solid #cbd5df;padding:8px;text-align:left;vertical-align:top;overflow-wrap:anywhere}th{background:#e7f2f5}h1{font-size:1.7rem}pre{white-space:pre-wrap;overflow-wrap:anywhere}section{margin-bottom:65px}a{color:#08758a}@media print{details{display:none}}</style>'+''.join('<section>'+_body(d,sources)+'</section>' for d in docs)+'</html>'


def csv_report(docs):
    if isinstance(docs,dict):docs=[docs]
    stream=io.StringIO(newline='');writer=csv.writer(stream,lineterminator='\n')
    def write(*cells):
        writer.writerow(["'"+v if isinstance(v,str) and v.lstrip().startswith(('=','+','-','@')) else v for v in cells])
    write('사례','구분','항목','값','단위','계산·출처·범위')
    for d in docs:
        c=d['case'];name=c['name']
        write(name,'범위',c['scope'],'',c['period'],d['interpretation'])
        for r in d['record_calculation']['rows']:
            write(name,r['status'],r['label'],r['value'] if r['value'] is not None else '미확보',r['unit'],r['formula'])
        for r in c['costs']+c['evidence']:
            blank='미확보' if r in c['costs'] else '수치 원장 참조'
            price=' / 가격연도 '+str(r['price_year'] if r['price_year'] is not None else '미확보') if r in c['costs'] else ''
            write(name,r['status'],r['label'],r['value'] if r['value'] is not None else blank,r['unit'],str(r['source_id'])+' / '+r['locator']+' / '+r['scope']+price)
        s=d['scenario'];params=s['parameters'] if s else c['parameters']
        for r in params:write(name,r['status'],r['label'],r['value'] if r['value'] is not None else '미확보',r['unit'],str(r['source_id'])+' / '+r['note'])
        if s:
            for r in s['rows']:write(name,r['status'],r['label'],r['value'] if r['value'] is not None else '미산출',r['unit'],r['formula'])
            for missing in s['missing']:write(name,'미산출',missing,'','','')
        for r in c['records']:
            for key,value in sorted(r.items()):write(name,'원단위 기록',key,value if value is not None else '미확보','원장 필드명 참조',str(r.get('date',r.get('year','동일 농가'))))
        for note in c['limitations']:write(name,'한계',note,'','','')
        for gap in c['gaps']:write(name,'필수 미확보',gap,'','','')
        write(name,'재현 지문','',fingerprint(d),'','')
    return ('\ufeff'+stream.getvalue()).encode('utf-8')
