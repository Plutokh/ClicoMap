"""Display and export the same replayed execution/portfolio calculation."""
import csv
from html import escape
import io
import json
from urllib.parse import urlsplit

from clicomap.scenarios.emission_inventory import SPECIES

KINDS={'baseline':'추가 실행 없음','single':'단일 정책','combination':'복합 정책'}
UPTAKE_TITLE='당초 보일러 계획과 확인 실행안'


def number(value):
    if value is None:return '효과 근거 필요'
    if value==0:return '0'
    return f'{value:,.4g}' if abs(value)<1 else f'{value:,.3f}'.rstrip('0').rstrip('.')


def annual_goal_note(rates,years,minima):
    if not rates:
        return ''
    return '\n\n연평균 목표 · '+' · '.join(
        f'{species} {number(rate*1000)}kg/년 × {years}년 = {number(rate*years*1000)}kg'
        +(f' · 동시 누적 하한 {number(minima[species]*1000)}kg 적용' if minima[species]>rate*years+1e-12 else '')
        for species,rate in rates.items())


def uptake_plans(doc):
    comparison=doc['uptake_comparison']
    candidates={plan['id']:plan for plan in doc['candidates']}
    return candidates[comparison['planned_id']],candidates[comparison['execution_id']]


def uptake_rows(doc):
    planned,executed=uptake_plans(doc)
    changes=doc['uptake_comparison']
    rows=[('보일러 물량','대',planned['quantities'][1],executed['quantities'][1],changes['boiler_change']),
          ('공공지원 예약액','원',planned['public_cost_krw'],executed['public_cost_krw'],changes['public_cost_change_krw'])]
    for species in dict.fromkeys((doc['primary_pollutant'],'NOx','PM2.5')):
        before,after=(plan['minimum_reductions'][species] for plan in (planned,executed))
        change=changes['minimum_reductions_change'][species]
        rows.append((species+' 직접 순감축','kg',*(None if value is None else value*1000 for value in (before,after,change))))
    return [dict(항목=label,단위=unit,당초계획=before,확인실행=after,변화=change) for label,unit,before,after,change in rows]


def summary(doc):
    r=doc['request']
    if doc.get('model')=='fixed_execution_effects_v1':
        p=next(p for p in doc['candidates'] if p['id']==doc['requested_plan_id'])
        if 'uptake_comparison' in doc:
            original,actual=uptake_plans(doc)
            change=doc['uptake_comparison']
            text=f"당초 {original['quantities'][1]:,}대 → 확인 실행 {actual['quantities'][1]:,}대. "
            text+=f"공공지원 예약액 {number(original['public_cost_krw']/10000)}만원 → {number(actual['public_cost_krw']/10000)}만원입니다. "
            species=doc['primary_pollutant']
            if (difference:=change['minimum_reductions_change'][species]) is not None:
                text+=f"{species} 직접 순감축 변화 {difference*1000:+,.3f}kg. "
            if p['constraint_statuses']['budget']['status']=='fail':
                text+='확인 실행안도 입력 예산을 초과합니다. '
            return text+'같은 기간과 대당 계수를 적용한 조건부 비교입니다.'
        text=p['name']+'를 지정한 대수 그대로 계산했습니다. 계획 공공지원예약액 '+number(p['public_cost_krw']/10000)+'만원입니다. '
        focus=r['goal'] if r['goal'] in SPECIES else 'NOx'
        value=p['minimum_reductions'][focus]
        text+=(focus+' 전체 효과는 추가 근거가 필요합니다. ' if value is None else focus+' 순감축 '+number(value)+'t(설정한 경우 중 최소)입니다. ')
        budget=p['constraint_statuses']['budget']
        if budget['status']=='fail':text+='입력 예산을 '+number(budget['overrun_krw']/10000)+'만원 초과하며 수량을 줄여 계산하지 않았습니다. '
        return text+'현장 효과·지원 적합성을 검증한 값이 아니며 정책 추천 순위와 구분합니다.'
    if r['goal']=='tradeoffs':
        return '공개 단가·계수와 명시한 가정으로 단일·복합 실행의 대표 대안을 계산했습니다. NOx와 직접 PM2.5의 우선순위에 따라 대안이 달라지므로 한 안을 종합 최적으로 정하지 않습니다.'
    winner=next((p for p in doc['candidates'] if p['id'] in doc['best_ids']),None)
    if winner is None:return '현재 예산·물량·물질별 목표를 모두 만족하는 실행안을 찾지 못했습니다. 대상 물량·기간·예산과 미평가 물질 조건을 확인하세요.'
    if winner['kind']=='baseline':return '현재 연결한 정책·목표 안에서는 추가 실행 없는 기준안이 우선입니다. 감축이 확인되지 않거나 다른 물질이 증가하는 정책을 예산 소진 목적으로 권하지 않습니다.'
    return (winner['name']+'의 '+KINDS[winner['kind']]+'이 현재 조건의 우선 검토안입니다. '
        +'계획 공공지원예약액 '+number(winner['public_cost_krw']/10000)+'만원, '+doc['primary_pollutant']
        +' 순감축 '+number(winner['minimum_reductions'][doc['primary_pollutant']])+'t입니다. '
        +'명시한 경우 중 최소 계산값이며 현장 효과·실행 적합성은 검증 전입니다.')


def plan_rows(doc):
    actions=doc['unit_response']['actions']
    return [dict(검토역할=' / '.join(p['roles']),구성=KINDS[p['kind']],
        **{a['name']+' (대)':q for a,q in zip(actions,p['quantities'])},
        공공지원예약액_만원=p['public_cost_krw']/10000,예산잔액_만원=None if p['remaining_budget_krw'] is None else p['remaining_budget_krw']/10000,
        NOx_최소경우_t=p['minimum_reductions']['NOx'],직접_PM25_최소경우_t=p['minimum_reductions']['PM2.5'],
        목표='근거 확인 필요' if p['feasible'] is None else '충족 · 입력 조건 내' if p['feasible'] else '미충족',우선안=p['id'] in doc['best_ids']) for p in doc['candidates']]


def effect_rows(doc):
    rows=[]
    for action in doc['unit_response']['actions']:
        for case,values in action['effects_kg'].items():
            for s in SPECIES:
                v=values[s]
                rows.append(dict(실행정책=action['name'],경우=case,물질=s,대당_순감축_kg=v,
                    상태='추가 근거 필요' if v is None else '조건부 증가' if v<0 else '조건부 산정',
                    범위='지원대상 직접배출 · 현장 검증 전'))
    return rows


def present_review(review):
    doc=review['result']['document'];r=doc['request'];units=doc['unit_response']
    fixed=doc.get('model')=='fixed_execution_effects_v1'
    best=next((p for p in doc['candidates'] if p['id']==doc.get('requested_plan_id')),None) if fixed else next((p for p in doc['candidates'] if p['id'] in doc['best_ids']),None)
    alternatives=[p for p in doc['candidates'] if p['kind']!='baseline']
    months=review['observations']['monthly']
    from clicomap.planning.portfolio_units import window
    start,end=window(r)
    matrix=[]
    for species in SPECIES:
        row={'물질':species}
        for i,p in enumerate(doc['candidates']):
            value=p['minimum_reductions'][species]
            label=('지정안 · ' if fixed and p['id']==doc.get('requested_plan_id') else '우선안 · ' if p['id'] in doc['best_ids'] else '')+KINDS[p['kind']]+f' {i+1}'
            row[label]='효과 근거 필요' if value is None else ('↑ 증가 ' if value<0 else '↓ 감축 ' if value>0 else '변화 없음 ')+number(abs(value))
        matrix.append(row)
    known=sum(sum(v is not None for v in a['effects_kg'][units['scenarios'][0]['id']].values()) for a in units['actions'])
    return dict(title=r['region_name']+' 정책 실행·조합 보드',region=r['region_name'],
        period=start.isoformat()+' – '+end.isoformat(),budget_label='한도 미입력' if r['budget_krw'] is None else number(r['budget_krw']/10000)+'만원',
        goal='지정 물량의 물질별 효과' if fixed else 'NOx·직접 PM2.5 대표 대안' if r['goal']=='tradeoffs' else r['goal']+(' 목표의 최소 공공지원금' if r['mode']=='min_cost' else ' 최소 경우 순감축 최대'),
        headline=best['name'] if fixed else '효과별 대표 대안을 확인하세요' if r['goal']=='tradeoffs' else '충족하는 실행안 없음' if best is None else best['name'],
        best=best,summary=summary(doc),matrix=matrix,plans=plan_rows(doc),alternatives=alternatives,
        coverage=f'{known} / {len(units["actions"])*len(SPECIES)}',
        history_days=sum(m['valid_days'] for m in months),history_expected=sum(m['expected_days'] for m in months),
        history_period=months[0]['month']+' – '+months[-1]['month'] if months else '관측 자료 확인 필요',
        source_ids=[s['id'] for s in doc['source_snapshot']['catalog']['sources']],record_id=review['result']['seal'][:12],
        constraints=' · '.join(s+' ≥ '+number(v)+'t' for s,v in r['minimum_tonnes'].items()) or '물질별 최소 목표 미설정')


def _render(result,history,packet):
    doc=result['document'];r=doc['request'];esc=lambda value:escape(str(value),quote=True)
    def table(rows):
        if not rows:return '<p>해당 기록 없음</p>'
        keys=list(rows[0])
        for order in [('year','active_days','vehicle_km','reference_gas_m3'),('label','value','unit','basis','source'),('stage','status','reason')]:
            if set(keys)==set(order):keys=list(order);break
        def cell(value):
            if value is None:return '효과 근거 필요'
            if type(value) is bool:return '예' if value else '아니오'
            if type(value) in (int,float):return number(value)
            return str(value)
        return '<div class="scroll"><table><tr>'+''.join('<th>'+esc(k)+'</th>' for k in keys)+'</tr>'+''.join('<tr>'+''.join('<td>'+esc(cell(x.get(k)))+'</td>' for k in keys)+'</tr>' for x in rows)+'</table></div>'
    payload=json.dumps(packet,ensure_ascii=False,indent=2,sort_keys=True,allow_nan=False)
    panel=lambda title,body:'<section><h2>'+esc(title)+'</h2>'+body+'</section>'
    compact=[dict(대안=('우선 · ' if p['id'] in doc['best_ids'] else '')+KINDS[p['kind']]+f' {i+1}',
        **{'버스 (대)':p['quantities'][0],'보일러 (대)':p['quantities'][1],
           '지원예약액 (만원)':p['public_cost_krw']/10000,'잔액 (만원)':None if p['remaining_budget_krw'] is None else p['remaining_budget_krw']/10000,
           'NOx 순감축 (t)':p['minimum_reductions']['NOx'],'직접 PM2.5 순감축 (t)':p['minimum_reductions']['PM2.5'],
           '목표':'충족 · 조건 내' if p['feasible'] else '미충족'}) for i,p in enumerate(doc['candidates'])]
    body=panel('실행 정책과 조합',table(compact)+'<p>차량 장치와 취약계층 LNG 보일러 지원의 정수 실행 대수입니다. 표는 읽기 위해 반올림하며 JSON·CSV에 계산 정밀도를 보존합니다.</p>')
    uptake=result['tables'].get(UPTAKE_TITLE)
    if uptake:
        body=panel(UPTAKE_TITLE,table(uptake))+body
    vectors=[dict(안=p['name'],물질=s,최소경우_순감축_t=p['minimum_reductions'][s],최대경우_순감축_t=p['maximum_reductions'][s],
                 상태='추가 근거 필요' if p['minimum_reductions'][s] is None else '조건부 증가' if p['minimum_reductions'][s]<0 else '조건부 산정') for p in doc['candidates'] for s in SPECIES]
    body+=panel('물질별 변화 · 경우 범위',table(vectors))
    body+=panel('실행 단위별 산정 근거',table(effect_rows(doc)))
    from .portfolio_evidence import diagnostics,components,cost_components
    body+=panel('지원·자부담·유지관리의 비용 경계',table(cost_components(doc)))
    body+=panel('부분 효과 · 전체 효과나 하한으로 사용하지 않음',table(components(doc)))
    body+=panel('필요한 자료·현재 근거·결과 영향',table(diagnostics(doc)))
    body+=panel('연도별 대당 활동량',table(doc['unit_response']['yearly_unit_activity']))
    body+=panel('입력·자료·가정',table(result['inputs']))
    body+=panel('비교 범위와 한계','<ul>'+''.join('<li>'+esc(v)+'</li>' for v in doc['conditions'])+'</ul>')
    body+=panel('계산 단계',table(result['stages']))
    if history is not None:
        rows=[dict(월=m['month'],관측일값평균_PM25=m['pm25'],유효일=m['valid_days'],달력일=m['expected_days'],
            유효측정소_최소=m['station_min'],유효측정소_최대=m['station_max']) for m in history['monthly']]
        body+=panel('지역 과거 관측 · 이번 정책효과와 별도',table(rows)+'<p>'+esc(history['reason'])+'</p>'+''.join('<p>'+esc(n)+'</p>' for n in history['notes']))
    source_links=''.join('<p><a href="'+esc(s['url'])+'">'+esc(s['title'])+'</a><br><small>SHA256 '+esc(s['sha256'])+'</small></p>'
        for s in doc['source_snapshot']['catalog']['sources'] if urlsplit(s['url']).scheme in ('http','https'))
    body+=panel('공개자료 출처',source_links)
    html='<!doctype html><html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>정책 실행·조합 검토</title><style>body{max-width:1440px;margin:30px auto;padding:0 24px;font:14px/1.7 system-ui;background:#f3f6f8;color:#182f3c}h1{font-size:26px}h2{font-size:16px;margin-top:0}.grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px}section{background:white;border:1px solid #d6e0e6;border-top:3px solid #247eaa;padding:18px;min-width:0}.scroll{overflow:auto}table{width:100%;border-collapse:collapse;font-size:11px}td,th{padding:7px;border-bottom:1px solid #d6e0e6;text-align:left}th{background:#edf3f6}pre{white-space:pre-wrap;overflow-wrap:anywhere}small{overflow-wrap:anywhere}@media(max-width:780px){.grid{grid-template-columns:1fr}}@media print{.grid{display:block}section{break-inside:avoid}}</style><h1>'+esc(r['region_name'])+' · 정책 실행·조합 검토</h1><p>'+esc(result['summary'])+'</p><p>공공지원 예약액 예산 '+esc('한도 미입력' if r['budget_krw'] is None else number(r['budget_krw']/10000))+'만원 · 목표 '+esc(r['goal'])+' · 현장 적합성·효과 검증 전</p><main class="grid">'+body+'</main><details><summary>계산·관측의 전체 재현 기록</summary><pre>'+esc(payload)+'</pre></details></html>'
    # Give the decision table full width; prevent one-letter Korean headers.
    html=html.replace('</style>','.grid>section:first-child{grid-column:1/-1}th{word-break:keep-all}</style>',1)
    buf=io.StringIO(newline='');writer=csv.writer(buf)
    safe=lambda values:[json.dumps({'text':v},ensure_ascii=False) if isinstance(v,str) else v for v in values]
    writer.writerow(['구분','안','정책','물질','지표','값','단위','근거'])
    if uptake:
        for row in uptake:
            for arm,label in (('당초계획','당초 보일러 계획'),('확인실행','확인 실행안'),('변화','확인 실행안 − 당초 계획안')):
                writer.writerow(safe([UPTAKE_TITLE,label,'LNG 보일러','',row['항목'],row[arm],row['단위'],'같은 기간과 대당 조건']))
    for p in doc['candidates']:
        writer.writerow(safe(['계획 지원예약액',p['name'],'','', '공공지원 합계',p['public_cost_krw'],'원','국비·지방비 미분리; 전체 사업비 아님']))
        for a,q in zip(doc['unit_response']['actions'],p['quantities']):writer.writerow(safe(['실행량',p['name'],a['name'],'','선정 수량',q,'대',a['capacity_basis']]))
        for s in SPECIES:
            for case in doc['unit_response']['scenarios']:
                value=p['scenario_effects_kg'][case['id']][s]
                writer.writerow(safe(['공동 배출 변화',p['name'],'',s,case['label'],'효과 근거 필요' if value is None else value,'kg','명시한 경우의 조건부 계산; 미평가는0이 아님']))
    for row in components(doc):
        writer.writerow(safe(['구성요소 부분효과',row['대안'],row['산정한정책'],row['물질'],row['완결성'],row['알려진구성_최소_kg'] if row['알려진구성_최소_kg'] is not None else '효과 근거 필요','kg','전체 효과/하한 아님; 추가 필요: '+row['추가필요정책']]))
    for row in diagnostics(doc):
        writer.writerow(safe(['자료 보강','','','',row['확인항목'],row['필요한자료'],'',row['현재근거']+'; 영향: '+row['결과영향']]))
    for item in result['inputs']:
        writer.writerow(safe(['입력·가정','','','',item['label'],item['value'],item['unit'],item['basis']+'; '+item['source']]))
    if history is not None:
        for m in history['monthly']:writer.writerow(safe(['과거 관측·정책효과 아님',r['region_name'],'','PM2.5',m['month'],m['pm25'],'µg/m³',f"유효{m['valid_days']}/{m['expected_days']}일"]))
    return dict(html=html,csv=buf.getvalue().encode('utf-8-sig'),json=payload)


def exports_result(result):
    from clicomap.assistant.conversation_models import validate_result
    validate_result(result)
    bundle=_render(result,None,result)
    if result['document'].get('model')=='fixed_execution_effects_v1' or result['adapter_request']['fields'].get('view_purpose'):
        from .municipal_brief import create
        from clicomap.planning.municipal_context import unavailable
        from .adaptive_report import render
        bridge=create(result,unavailable(result['document']['request']['region'],'개별 계산 기록에는 과거 관측을 첨부하지 않았습니다.'))
        bundle['html']=render(bridge,packet=result)
    return bundle


def exports_review(review):
    from .municipal_brief import validate
    validate(review)
    bundle=_render(review['result'],review['observations'],review)
    if review.get('interpretation') or review['result']['document'].get('model')=='fixed_execution_effects_v1' or review['result']['adapter_request']['fields'].get('view_purpose'):
        from .adaptive_report import render
        bundle['html']=render(review)
    if review.get('interpretation'):
        from clicomap.assistant.interpretation import append_csv
        bundle['csv']=append_csv(bundle['csv'],review['interpretation'])
    return bundle
