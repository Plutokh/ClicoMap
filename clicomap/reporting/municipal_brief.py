"""One replayable municipal review: native calculation + separate observed context."""
from copy import deepcopy
import csv
from html import escape
import io
import json

from clicomap.planning.documents import fingerprint
from clicomap.planning.municipal_context import validate as validate_context
from clicomap.scenarios.emission_inventory import SPECIES

VERSION='municipal_policy_review_v1'
REFERENCES=[
    ('KDI 예비타당성조사 일반부문 지침(2021)', 'https://www.kdi.re.kr/research/reportEtcView?pub_no=17181'),
    ('KDI 규제영향분석의 편익 추정 연구(2025)', 'https://www.kdi.re.kr/research/reportView?pub_no=18871'),
    ('PIMAC 정책성·지역균형 평가항목 개편(2026)', 'https://pimac.kdi.re.kr/guide/guideline_list.jsp?pageNo=1&showListSize=20'),
    ('LIMAC 지방재정투자사업 일반지침(2021)', 'https://krila.re.kr/download_report.php?idx=1909&type=pdf'),
]
STATUS={'pass':'충족','fail':'미충족','unknown':'근거 확인 필요','not_set':'한도 없음'}


def create(result,context,interpretation=None):
    from clicomap.assistant.conversation_models import validate_result
    validate_result(result)
    if result['kind'] not in ('comparison','portfolio','requirements','calendar','capacity'):raise ValueError('지역 정책 비교 결과가 필요합니다.')
    validate_context(context,result['document']['request']['region'])
    review=dict(version=VERSION,result=deepcopy(result),observations=deepcopy(context))
    if interpretation is not None:
        from clicomap.assistant.interpretation import validate as validate_interpretation
        validate_interpretation(interpretation,result);review['interpretation']=deepcopy(interpretation)
    review['seal']=fingerprint(review)
    return review


def validate(review):
    unsigned=deepcopy(review);seal=unsigned.pop('seal',None)
    if fingerprint(unsigned)!=seal or review.get('version')!=VERSION:
        raise ValueError('종합 검토 기록이 변경되었습니다.')
    if create(review['result'],review['observations'],review.get('interpretation'))!=review:
        raise ValueError('종합 검토 기록과 계산·관측 근거가 다릅니다.')
    return review


def number(value):
    if value is None:return '근거 필요'
    if value==0:return '0'
    return f'{value:,.4g}' if abs(value)<1 else f'{value:,.3f}'.rstrip('0').rstrip('.')


def present(review):
    """Derive every board label from the same stored record; never rank new effects."""
    validate(review)
    if review['result']['kind']=='capacity':
        from .support_capacity import present_review
        return present_review(review)
    if review['result']['kind']=='calendar':
        from .calendar_policy import present_review
        return present_review(review)
    if review['result']['kind']=='requirements':
        from .support_requirements import present_review
        return present_review(review)
    if review['result']['kind']=='portfolio':
        from .policy_portfolio import present_review
        return present_review(review)
    result=review['result'];doc=result['document'];request=doc['request']
    candidates=doc['candidates'];policies=[c for c in candidates if c['id']!='baseline']
    primary=doc.get('primary_pollutant','NOx')
    joint=doc['kind']=='integrated_policy_comparison'
    best=[c['name'] for c in candidates if c['id'] in doc['best_ids']]
    pending=[c['name'] for c in policies if c['status']=='unknown']
    objective={'max_reduction':primary+' 감축량 최대','min_cost':'순현재비용 최소',
               'min_unit_cost':primary+' 1t당 순현재비용 최소'}[request['objective']]
    headline=' · '.join(best) if best else '조건 보완 후 판단'
    label='현재 조건의 우선 검토안' if best and not pending else '계산 가능한 후보 중 우선안' if best else '추천 보류'
    caveat='검토한 후보·입력 가정 안에서의 비교입니다. 모든 정책을 탐색한 최적해가 아닙니다.'
    if pending:caveat+=' '+', '.join(pending)+'의 미확인 조건에 따라 순위가 달라질 수 있습니다.'
    from clicomap.planning.integrated_policy import window
    start,end=window(request)
    covered=sum(len(c['assessed_species']) if joint else int(c.get('reduction_tonnes') is not None) for c in policies)
    total=len(policies)*(len(SPECIES) if joint else 1)
    rows=[]
    thresholds=request.get('minimum_tonnes_by_pollutant',{}) if joint else ({'NOx':request['minimum_tonnes']} if request.get('minimum_tonnes') is not None else {})
    target_note=' · '.join(s+' ≥ '+number(thresholds[s])+'t 순감축' for s in SPECIES if s in thresholds) or '물질별 최소 목표 미설정'
    for c in candidates:
        reduction=c['reductions'][primary] if joint else c['reduction_tonnes']
        target_status=c.get('target_status',{})
        target_label=' · '.join(s+' '+STATUS[target_status[s]] for s in SPECIES if s in target_status) if isinstance(target_status,dict) else STATUS[target_status]
        rows.append(dict(후보=c['name'],총지출_백만원=c['gross_cost_million'],순현재비용_백만원=c['net_present_cost_million'],물질목표=target_label or '목표 미설정',
            대표물질=primary,감축_t=reduction,예산=STATUS[c['budget_status']],판정=STATUS[c['status']],우선검토=c['id'] in doc['best_ids']))
    species=[]
    for s in (list(SPECIES) if joint else ['NOx']):
        row={'물질':s}
        names=[c['name'] for c in candidates]
        for i,c in enumerate(candidates):
            v=c['reductions'][s] if joint else c['reduction_tonnes']
            name=c['name']+(f' ({i+1})' if names.count(c['name'])>1 else '')
            row[name]='효과 근거 필요' if v is None else ('↑ 증가 ' if v<0 else '↓ 감축 ' if v>0 else '변화 없음 ')+number(abs(v))
        species.append(row)
    increases=[c['name']+' · '+', '.join(c.get('increases',[])) for c in policies if c.get('increases')]
    stages=deepcopy(result.get('stages') or [])
    fiscal_note='총지출=초기비+기간 운영비. 순현재비용은 초기비와 운영비−절감액의 합계로, 단기는 기간 합계·장기는 연말 할인입니다. 비용은 정책별 한 번 계산합니다.'
    actions=[]
    if pending:actions.append('판정 보류 후보의 효과·비용 근거를 보완한 뒤 추천 순위를 다시 확인하세요.')
    if any(c['budget_status']=='fail' for c in policies):actions.append('예산을 초과한 후보는 시행 규모·기간 조정 또는 추가 재원 확보안을 검토하세요.')
    if covered<total:actions.append('미평가 물질의 활동량·배출계수 또는 현장 전후 측정자료를 확보하세요. 다른 물질의 감축률을 복사하지 않습니다.')
    if increases:actions.append('배출이 증가하는 물질과 상류 전력·우회 통행의 영향을 확인하세요.')
    actions+=['시비·국비·민간부담을 나누고 집행 권한·참여율·착수 가능 시기를 확인하세요.',
              '취약계층·우심지역의 수혜와 소상공인·운전자 등의 부담을 함께 검토하세요.']
    history=review['observations'];months=history['monthly']
    basis_label=('일부 효과·비용에 설명용 가정 포함' if result['adapter_request']['fields'].get('illustrative') else
                 '정책 입력에 따른 조건부 계산 · 현장 효과 미검증')
    budget=request['budget_million']
    budget_label=('한도 미설정' if budget is None else '0원' if budget==0 else
                  number(budget/100)+'억원' if budget>=100 else number(budget*100)+'만원')
    discount_note=(f"단기 기간 합계 · 할인 미적용 · {request['price_year']}년 불변가격." if request['group']=='short' else
                   f"할인율 {number(request['discount_pct'])}% · {request['price_year']}년 불변가격. 입력값 또는 명시한 기본 가정이며 예타 적용값 자동 인증이 아닙니다.")
    return dict(title='정책 검토 보드',region=request['region_name'],region_code=request['region'],
        period=f'{start.isoformat()} – {end.isoformat()}',inventory_year=request['base_year'],price_year=request['price_year'],
        objective=objective,target_note=target_note,headline=headline,decision_label=label,decision_note=caveat,
        basis_label=basis_label,
        policy_count=len(policies),feasible_count=sum(c['status']=='pass' for c in policies),pending_count=len(pending),
        budget=budget,budget_label=budget_label,covered=covered,total=total,coverage_label=f'{covered} / {total}',
        species=species,candidates=rows,increases=increases,stages=stages,
        fiscal_note=fiscal_note,discount=request['discount_pct'],discount_note=discount_note,
        budget_note='현재 예산 판정은 입력한 총지출 기준입니다. 지출 주체가 분리되지 않아 시비 부담액으로 해석할 수 없습니다.',
        economic_note='현재 순현재비용은 사회적 순편익(NPV)·B/C가 아닙니다. 건강·환경 편익, 민간 준수비용·기회비용과 이전지출의 구분이 필요합니다.',
        baseline_note=f"{request['base_year']}년 보고 배출 재고를 평가기간에 환산한 조건부 기준입니다. 기존 정책·자연 차량교체를 반영한 미래 기준선은 아직 연결되지 않았습니다.",
        scope=request.get('boundary_note','입력한 지역·기간·대상 부문'),
        effect_note='명시한 감축률·활동 감소 또는 활동량×계수에 따른 조건부 계산. 현장 집행 효과를 검증한 결과와 구분합니다.',
        actions=actions,history_available=history['available'],history_months=months,
        history_period=f"{months[0]['month']} – {months[-1]['month']}" if months else '관측 자료 확인 필요',
        history_days=sum(m['valid_days'] for m in months),history_expected=sum(m['expected_days'] for m in months),
        assumptions=deepcopy(result['inputs']),source_versions=deepcopy(doc.get('versions',{})),
        record_id=result['seal'][:12],review_id=review['seal'][:12])


def exports(review):
    if review['result']['kind']=='capacity':
        from .support_capacity import exports_review
        return exports_review(review)
    if review['result']['kind']=='calendar':
        from .calendar_policy import exports_review
        return exports_review(review)
    if review['result']['kind']=='requirements':
        from .support_requirements import exports_review
        return exports_review(review)
    if review['result']['kind']=='portfolio':
        from .policy_portfolio import exports_review
        return exports_review(review)
    board=present(review)
    from .conversation import exports as native_exports
    native=native_exports(review['result'])
    esc=lambda v:escape(str(v),quote=True)
    def table(rows):
        if not rows:return '<p>해당 자료 없음</p>'
        keys=list(rows[0])
        return '<div class="scroll"><table><thead><tr>'+''.join('<th>'+esc(k)+'</th>' for k in keys)+'</tr></thead><tbody>'+''.join('<tr>'+''.join('<td>'+esc('근거 필요' if r[k] is None else r[k])+'</td>' for k in keys)+'</tr>' for r in rows)+'</tbody></table></div>'
    panel=lambda title,body:'<section><h2>'+esc(title)+'</h2>'+body+'</section>'
    history=review['observations']
    months=[dict(월=m['month'],PM25_ug_m3=m['pm25'],유효일=m['valid_days'],달력일=m['expected_days'],
                 유효측정소_최소=m['station_min'],유효측정소_최대=m['station_max'],
                 전체보고소_최소=m['reporting_min'],전체보고소_최대=m['reporting_max']) for m in history['monthly']]
    body=panel('우선 검토안','<strong>'+esc(board['headline'])+'</strong><p>'+esc(board['decision_label'])+' · '+esc(board['objective'])+'</p><p>'+esc(board['basis_label'])+'</p><p>'+esc(board['decision_note'])+'</p>')
    body+=panel('공동 배출 변화 · t',table(board['species']))+panel('정책별 비용·제약',table(board['candidates']))
    body+=panel('비용과 경제성의 범위',''.join('<p>'+esc(board[k])+'</p>' for k in ('fiscal_note','discount_note','budget_note','economic_note')))
    body+=panel('기준안과 영향권','<p>'+esc(board['baseline_note'])+'</p><p>'+esc(board['scope'])+'</p><p>'+esc(board['effect_note'])+'</p>')
    body+=panel('지역의 과거 관측 · 정책효과와 별도',table(months)+'<p>'+esc(history['reason'])+'</p>'+''.join('<p>'+esc(n)+'</p>' for n in history['notes']))
    body+=panel('실행 전 확인','<ul>'+''.join('<li>'+esc(a)+'</li>' for a in board['actions'])+'</ul>')
    body+=panel('평가 관점 참고','<p>경제성·재무성·정책성의 구분을 참고한 사전 검토이며 정식 예비타당성조사를 대체하지 않습니다.</p>'+''.join('<p><a href="'+esc(u)+'">'+esc(t)+'</a></p>' for t,u in REFERENCES))
    payload=json.dumps(review,ensure_ascii=False,indent=2,sort_keys=True,allow_nan=False)
    # Preserve the complete native report and same calculation; historical context
    # is explicitly additional, not a hidden input to that model's recommendation.
    html='<!doctype html><html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>지자체 정책 종합 검토</title><style>body{margin:28px auto;padding:0 20px;max-width:1440px;font:14px/1.7 system-ui;color:#182f3c;background:#f3f6f8}h1{font-size:27px}h2{font-size:16px;margin-top:0}.grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px}section{background:white;border:1px solid #d6e0e6;border-top:3px solid #247eaa;padding:20px;min-width:0}.scroll{overflow:auto}table{width:100%;border-collapse:collapse;font-size:12px}th,td{text-align:left;padding:7px;border-bottom:1px solid #e1e8ec}th{background:#edf3f6}pre{white-space:pre-wrap;overflow-wrap:anywhere}@media(max-width:780px){.grid{grid-template-columns:1fr}}@media print{body{background:white}section{break-inside:avoid}.grid{display:block}}</style><h1>'+esc(board['region'])+' · 정책 종합 검토</h1><p>'+esc(board['period'])+' | 배출 기준 '+str(board['inventory_year'])+'년 | 가격 기준 '+str(board['price_year'])+'년 | 검토 기록 '+esc(board['review_id'])+'</p><main class="grid">'+body+'</main><details><summary>원래 계산 보고서</summary>'+native['html'].split('<body>',1)[-1]+'</details><details><summary>계산과 과거 관측의 전체 재현 기록</summary><pre>'+esc(payload)+'</pre></details></html>'
    # Embed only the native body's content, avoiding nested document metadata.
    native_body=native['html'].split('</style>',1)[-1].rsplit('</html>',1)[0]
    html=html.replace(native['html'].split('<body>',1)[-1],native_body,1)
    buf=io.StringIO(newline='');writer=csv.writer(buf)
    writer.writerows(csv.reader(io.StringIO(native['csv'].decode('utf-8-sig'))))
    safe=lambda v:json.dumps({'text':v},ensure_ascii=False) if isinstance(v,str) else v
    for m in history['monthly']:
        writer.writerow([safe('과거 관측·정책효과 아님'),safe(board['region']),'PM2.5',safe(m['month']+' 관측 일값 평균'),m['pm25'],'µg/m³',safe(f"유효 {m['valid_days']}/{m['expected_days']}일"),safe(history['source'].get('dataset','보관 관측'))])
    bundle=dict(html=html,csv=buf.getvalue().encode('utf-8-sig'),json=payload)
    if review.get('interpretation') or review['result']['adapter_request']['fields'].get('view_purpose'):
        from .adaptive_report import render
        bundle['html']=render(review)
    if review.get('interpretation'):
        from clicomap.assistant.interpretation import append_csv
        bundle['csv']=append_csv(bundle['csv'],review['interpretation'])
    return bundle
