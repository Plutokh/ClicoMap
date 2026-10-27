"""Readable reports with observations, reference costs, gaps and assumptions."""
import csv
from html import escape
import io
from urllib.parse import urlsplit

from clicomap.planning.documents import dumps,fingerprint
from .policy_workspace import LABELS


def _table(headers,rows):
    return '<table><thead><tr>'+''.join('<th>'+escape(h)+'</th>' for h in headers)+'</tr></thead><tbody>'+''.join(
        '<tr>'+''.join('<td>'+escape('미확보' if v is None else str(v))+'</td>' for v in row)+'</tr>' for row in rows)+'</tbody></table>'


def _body(doc,sources):
    c=doc['case'];o=doc['observed_calculation'];parts=[
        '<h1>'+escape(c['name'])+'</h1>','<p>'+escape(c['region'])+'<br>'+escape(c['period'])+'</p>',
        '<p><strong>공개 보고값 재계산 · 검증된 정책 인과효과 아님</strong></p>',
        '<h2>공개자료로 계산한 부분</h2>',_table(['항목','값','단위·범위','계산'],
            [(r['label'],f"{r['value']:,.8g}",r['unit'],r['formula']) for r in o['values']]),
        '<h2>확보한 현장·보고·추정 자료</h2>',_table(['자료','성격','출처','위치'],
            [(r['item'],r['status'],r['source_id'],r['locator']) for r in c['evidence']]),
        '<h2>실제 비용·계약·지급과 참고 비용</h2>',
        '<p>아래 금액의 범위는 선택 현장의 전체 비용과 다릅니다. 회사 전체·다른 시설·다른 시점 금액을 이 현장의 설치·운영비로 자동 배분하지 않습니다. 지원 상한은 견적이나 지출 실적이 아닙니다.</p>',
        _table(['항목','값','단위','성격','대상·가격연도','원문 위치'],
            [(r['item'],r.get('value_krw',r.get('value')),'KRW' if 'value_krw' in r else r['unit'],r['kind'],
              r['scope']+' / '+str(r['price_year']),r['source_id']+' / '+r['locator']) for r in c['costs']]),
        '<p>현장별 NPV·운영비 총액 미산출: '+escape(o['cost_reason'])+'</p>',
        '<h2>기존 물리모델에 연결할 입력값</h2>',
        '<p>미확보 값은 0이 아닙니다. 관측 원단위와 물리모델 입력은 단위·공간·기간이 같을 때 연결합니다. 대용값·가정을 포함한 비교는 별도 선택 사항입니다.</p>',
        _table(['변수','단위','값','구분','출처·가정'],[(r['label'],r['unit'],r['value'],r['status'],
               r['note']+' / '+str(r['source_id'])) for r in c['scenario_parameters']])]
    scenario=doc['conditional_scenario']
    if scenario:
        parts+=['<h2>명시적 대용값·가정에 따른 비교</h2>']
        if scenario['status']=='not_calculated_missing_inputs':
            parts+=['<p>정량 미산출: '+escape(' · '.join(scenario['missing']))+'</p>']
        else:
            parts+=['<p><strong>가정이 포함된 조건부 결과입니다. 원 관측일의 재현·실측 정책효과가 아닙니다.</strong></p>',
                    '<p>'+escape(scenario['formula'])+'</p>',_table(['항목','값'],
                        [(LABELS[k],f"{scenario['values'][k]:,.8g}") for k in LABELS if k in scenario['values']]),
                    '<p>'+escape(scenario['boundary'])+'</p>']
    parts+=['<h2>미확보 자료</h2><ul>'+''.join('<li>'+escape(s)+'</li>' for s in c['gaps'])+'</ul>',
            '<h2>불일치와 해석 한계</h2><ul>'+''.join('<li>'+escape(s)+'</li>' for s in c['caveats'])+'</ul>',
            '<p>도시 대기농도·건강편익·사회적 BCR 미산출. CO2eq·총먼지·PM2.5·NOx를 서로 치환하지 않습니다.</p>',
            '<h2>실제 확보한 원문과 재사용 자료</h2>']
    used={r['source_id'] for r in c['evidence']+c['costs']}
    used.update(r['source_id'] for r in c['scenario_parameters'] if r['source_id'])
    for key in sorted(used):
        ref=sources[key];url=ref['url']
        if urlsplit(url).scheme in ('http','https'):
            parts+=['<p><a href="'+escape(url,quote=True)+'">'+escape(key)+'</a> · SHA256 '+escape(ref['sha256'])+'</p>']
    parts+=['<p>보고서 지문 '+fingerprint(doc)+'</p>',
            '<details><summary>입력·결과·버전 JSON</summary><pre>'+escape(dumps(doc))+'</pre></details>']
    return ''.join(parts)


def html_report(docs,sources):
    if isinstance(docs,dict): docs=[docs]
    head='<!doctype html><html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>국내 정책 사례 검토</title><style>body{font-family:system-ui,sans-serif;max-width:1100px;margin:24px auto;padding:0 20px;line-height:1.65;color:#173045}table{border-collapse:collapse;width:100%;display:block;overflow:auto;margin:16px 0}td,th{border:1px solid #ccd8df;padding:8px;text-align:left;vertical-align:top;overflow-wrap:anywhere}th{background:#e8f1f4}pre{white-space:pre-wrap;overflow-wrap:anywhere}section{margin-bottom:60px}a{color:#096c89}@media print{details{display:none}}</style>'
    return head+''.join('<section>'+_body(d,sources)+'</section>' for d in docs)+'</html>'


def csv_report(docs):
    if isinstance(docs,dict): docs=[docs]
    stream=io.StringIO(newline='');writer=csv.writer(stream,lineterminator='\n')
    def write(*cells):
        writer.writerow([("'"+v if v.lstrip().startswith(('=','+','-','@')) else v) if isinstance(v,str) else v for v in cells])
    write('사례','구분','항목','값','단위·성격','출처·범위·계산')
    for d in docs:
        c=d['case'];name=c['name']
        write(name,'평가 범위',c['region'],'',c['period'],d['interpretation'])
        for r in d['observed_calculation']['values']:write(name,'공개값 재계산',r['label'],r['value'],r['unit'],r['formula'])
        for r in c['evidence']:write(name,'확보 자료',r['item'],'',r['status'],r['source_id']+' / '+r['locator'])
        for r in c['costs']:write(name,'비용 참고 원장',r['item'],r.get('value_krw',r.get('value')),
            'KRW' if 'value_krw' in r else r['unit'],r['kind']+'; '+r['scope']+'; 가격연도 '+str(r['price_year'])+'; '+r['source_id'])
        for r in c['scenario_parameters']:write(name,r['status'],r['label'],r['value'],r['unit'],r['note']+' / '+str(r['source_id']))
        for gap in c['gaps']:write(name,'미확보',gap,'','','')
        for note in c['caveats']:write(name,'한계·불일치',note,'','','')
        s=d['conditional_scenario']
        if s and s['status']!='not_calculated_missing_inputs':
            for k in LABELS:
                if k in s['values']:write(name,'가정 포함 조건부',LABELS[k],s['values'][k],s['endpoint'],'실측 정책효과 아님')
        write(name,'재현 지문','',fingerprint(d),'','')
    return ('\ufeff'+stream.getvalue()).encode('utf-8')
