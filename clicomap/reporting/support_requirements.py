"""One target-first view of replayable support requirements, not a field forecast."""
import csv
from html import escape
import io
import json
from urllib.parse import urlsplit

from clicomap.scenarios.emission_inventory import SPECIES
from .policy_portfolio import number,KINDS


def selected(doc):
    return next((p for p in doc['candidates'] if p['id']==doc['best_id']),None)


def summary(doc):
    best=selected(doc)
    if best is None:
        return ('목표 물질의 전체 효과 계수가 없어 필요한 지원규모의 판정을 보류합니다. 미평가 물질을0으로 보아 통과시키지 않습니다.'
            if doc['status']=='required_effect_unknown' else '선언한 물량 상한과 연결한 기술·계수 안에서는 목표를 만족하는 대수를 찾지 못했습니다. 다른 기술까지 불가능하다는 뜻은 아닙니다.')
    text=best['name']+'에 필요한 최소 공공지원예약액은 '+number(best['public_cost_krw']/10000)+'만원입니다. '
    if doc['budget_gap_krw']:
        text+='입력 예산보다 '+number(doc['budget_gap_krw']/10000)+'만원 더 필요합니다. '
    return text+'연결한 후보·공개 계수·명시한 가정 안의 역산이며, 관내 적격 재고·시공 가능성과 실제 총사업비는 확인 전입니다.'


def plans(doc):
    return [dict(대안=p['name'],구성=KINDS[p['kind']],필요_버스_대=p['quantities'][0],필요_보일러_대=p['quantities'][1],
        필요_공공지원예약액_원=p['public_cost_krw'],입력예산='상한 미입력' if p['budget_limit_pass'] is None else '상한 이내' if p['budget_limit_pass'] else '상한 초과',
        설계범위_우선안=p['id']==doc['best_id'],현장재고='적격 재고·시공 가능성 확인 전') for p in doc['candidates']]


def effects(doc):
    return [dict(대안=p['name'],물질=s,최소경우_순감축_t=p['minimum_reductions'][s],최대경우_순감축_t=p['maximum_reductions'][s],
        상태='추가 근거 필요' if p['minimum_reductions'][s] is None else '조건부 증가' if p['minimum_reductions'][s]<0 else '조건부 산정',
        기준='설정한 속도 경우의 범위 · 통계적 신뢰구간·현장 검증 아님') for p in doc['candidates'] for s in SPECIES]


def targets(doc):
    best=selected(doc)
    return [dict(목표물질=s,목표_t=v,계산_최소경우_t=None if best is None else best['minimum_reductions'][s],
        판정='설계 조건 내 충족 · 현장 검증 전' if best else '판정 보류' if doc['status']=='required_effect_unknown' else '선언한 상한 내 미충족') for s,v in doc['request']['minimum_tonnes'].items()]


def present_review(review):
    from .municipal_brief import validate
    validate(review)
    doc=review['result']['document'];r=doc['request']
    return dict(title=r['region_name']+' 목표·필요 지원규모',region=r['region_name'],best=selected(doc),
        summary=review['result']['summary'],plans=plans(doc),effects=effects(doc),targets=targets(doc),
        complete_menu_optimal=doc['solver_outcome']['complete_menu_optimal'],record_id=review['result']['seal'][:12])


def _render(result,history,packet,trace=None):
    doc=result['document'];r=doc['request'];esc=lambda v:escape(str(v),quote=True)
    def table(rows):
        if not rows:return '<p>해당 기록 없음</p>'
        keys=list(rows[0])
        def cell(v):
            if v is None:return '미입력·근거 확인 필요'
            if type(v) is bool:return '예' if v else '아니오'
            if isinstance(v,(dict,list)):return json.dumps(v,ensure_ascii=False,sort_keys=True)
            return str(v)
        return '<div class="scroll"><table><tr>'+''.join('<th>'+esc(k)+'</th>' for k in keys)+'</tr>'+''.join('<tr>'+''.join('<td>'+esc(cell(row.get(k)))+'</td>' for k in keys)+'</tr>' for row in rows)+'</table></div>'
    section=lambda title,body:'<section><h2>'+esc(title)+'</h2>'+body+'</section>'
    body=section('필요 공공지원규모 · 단일·복합 대안',table(plans(doc)))
    body+=section('목표 충족과 예산 차이',table(targets(doc))+'<p>입력 예산 상한: '+esc('미입력' if r['budget_krw'] is None else str(r['budget_krw'])+'원')+' · 부족액: '+esc('상한 미입력 또는 산정 보류' if doc['budget_gap_krw'] is None else str(doc['budget_gap_krw'])+'원')+'</p>')
    body+=section('9종 물질의 공동 배출 변화',table(effects(doc)))
    from .portfolio_evidence import cost_components,diagnostics
    body+=section('공공지원·자부담·유지관리 비용 경계',table(cost_components(doc)))
    gaps=diagnostics(doc)
    if any(a['capacity'] is None for a in doc['unit_response']['actions']):gaps[0]['현재근거']='필요 대수 역산 · 관내 가용 재고로 사용하지 않음'
    body+=section('실행 전 확인할 자료',table(gaps))
    body+=section('연도별 대당 활동량',table(doc['unit_response']['yearly_unit_activity']))
    body+=section('입력·공개자료·대용값·가정',table(result['inputs']))
    body+=section('적용 범위와 제한','<ul>'+''.join('<li>'+esc(c)+'</li>' for c in result['limitations'])+'</ul>')
    if trace:body+=section('질문 해석에서 계산으로 전달한 조건',table(trace['rows']))
    if history:
        body+=section('과거 관측 · 이번 정책효과와 별도',table([dict(월=m['month'],관측_PM25=m['pm25'],유효일=m['valid_days'],달력일=m['expected_days']) for m in history['monthly']])+'<p>'+esc(history['reason'])+'</p>'+'<p>'+esc(' · '.join(history['notes']))+'</p>')
    body+=section('공개자료 출처',''.join('<p><a href="'+esc(s['url'])+'">'+esc(s['title'])+'</a><br>SHA256 '+esc(s['sha256'])+'</p>' for s in doc['source_snapshot']['catalog']['sources'] if urlsplit(s['url']).scheme in ('http','https')))
    payload=json.dumps(packet,ensure_ascii=False,indent=2,sort_keys=True,allow_nan=False)
    html='<!doctype html><html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>목표 감축량의 필요 지원규모</title><style>body{max-width:1440px;margin:30px auto;padding:0 24px;font:14px/1.7 system-ui;background:#f3f6f8;color:#182f3c}.grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px}section{background:white;border:1px solid #d6e0e6;border-top:3px solid #247eaa;padding:18px;min-width:0}.grid>section:first-child{grid-column:1/-1}.scroll{overflow:auto}table{width:100%;border-collapse:collapse;font-size:11px}td,th{padding:7px;border-bottom:1px solid #d6e0e6;text-align:left;word-break:keep-all}pre{white-space:pre-wrap;overflow-wrap:anywhere}p{overflow-wrap:anywhere}@media(max-width:780px){.grid{grid-template-columns:1fr}}@media print{.grid{display:block}section{break-inside:avoid}}</style><h1>'+esc(r['region_name'])+' · 목표 감축량의 필요 지원규모</h1><p>'+esc(result['summary'])+'</p><main class="grid">'+body+'</main><details><summary>전체 재현 기록</summary><pre>'+esc(payload)+'</pre></details></html>'
    buf=io.StringIO(newline='');writer=csv.writer(buf)
    safe=lambda values:[json.dumps({'text':v},ensure_ascii=False) if isinstance(v,str) else json.dumps(v,ensure_ascii=False,sort_keys=True) if isinstance(v,(dict,list)) else v for v in values]
    writer.writerow(['구분','안','정책','물질','지표','값','단위','근거'])
    for p in doc['candidates']:
        writer.writerow(safe(['필요 지원규모',p['name'],'','','공공지원예약액',p['public_cost_krw'],'원','연결한 설계 후보 안의 역산; 실제 총사업비·집행액 아님']))
        for a,q in zip(doc['unit_response']['actions'],p['quantities']):writer.writerow(safe(['필요 대수',p['name'],a['name'],'','대수',q,'대',a['capacity_basis']]))
        for case,values in p['scenario_effects_kg'].items():
            for s,v in values.items():writer.writerow(safe(['공동 배출 변화',p['name'],'',s,case,'효과 근거 필요' if v is None else v,'kg','미평가 물질은0이 아님']))
    writer.writerow(safe(['예산 비교','','','','예산 부족액',doc['budget_gap_krw'],'원','미입력 또는 산정 보류 시 비어 있음']))
    for item in result['inputs']:writer.writerow(safe(['입력·가정','','','',item['label'],item['value'],item['unit'],item['basis']+'; '+item['source']]))
    if history:
        for m in history['monthly']:writer.writerow(safe(['과거 관측·정책효과 아님',r['region_name'],'','PM2.5',m['month'],m['pm25'],'µg/m³',f"유효{m['valid_days']}/{m['expected_days']}일"]))
    content=buf.getvalue().encode('utf-8-sig')
    if trace:
        from clicomap.assistant.interpretation import append_csv
        content=append_csv(content,trace)
    return dict(html=html,csv=content,json=payload)


def exports_result(result):
    from clicomap.assistant.conversation_models import validate_result
    validate_result(result)
    return _render(result,None,result)


def exports_review(review):
    from .municipal_brief import validate
    validate(review)
    return _render(review['result'],review['observations'],review,review.get('interpretation'))
