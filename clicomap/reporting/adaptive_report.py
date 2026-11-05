"""Self-contained, escaped purpose-aware HTML over an already validated review."""
from html import escape
import json

from .adaptive_results import build,LABELS,STATUS_LABELS
from .policy_portfolio import number

_STYLE='''body{max-width:1480px;margin:28px auto;padding:0 24px;font:14px/1.65 system-ui,sans-serif;color:#193341;background:#f3f6f8}h1{font-size:26px;margin:8px 0}h2{font-size:17px;margin:0 0 10px}h3{font-size:14px}p{margin:8px 0}.kicker{font-size:12px;color:#456c80}.hero,section{background:white;border:1px solid #d6e2e9;padding:18px;min-width:0}.hero{border-left:4px solid #2e7c9f;margin-bottom:12px}.hero strong{display:block;font-size:19px}.tiles{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:10px;margin:12px 0}.tile{background:white;border:1px solid #d6e2e9;padding:13px}.tile span,.tile small{display:block;color:#4d6676}.tile strong{display:block;margin:6px 0;font-size:18px}.grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px}.wide{grid-column:1/-1}section{border-top:3px solid #2e7c9f}.scroll{overflow:auto}table{border-collapse:collapse;width:100%;font-size:11px}td,th{text-align:left;padding:8px;border-bottom:1px solid #dde5eb;vertical-align:top}th{background:#eef4f7;word-break:keep-all}small{overflow-wrap:anywhere}pre{white-space:pre-wrap;overflow-wrap:anywhere;background:#f5f8fa;padding:12px;font-size:11px}details{margin:10px 0}summary{cursor:pointer;font-weight:600}.notice{background:#fff7dc;border-left:3px solid #b98a37;padding:10px 14px;margin:8px 0}a{color:#1b6589}footer{margin:20px 0;color:#526a77;font-size:12px}@media(max-width:800px){body{padding:0 12px}.grid{grid-template-columns:1fr}.tiles{grid-template-columns:repeat(2,minmax(0,1fr))}.wide{grid-column:auto}}@media print{body{background:white;max-width:none}.grid{display:block}section{margin-bottom:10px;break-inside:avoid}.scroll{overflow:visible}.tiles{grid-template-columns:repeat(4,1fr)}}'''
_PANEL_TITLES=dict(allocation='실행량·비용·제약',effects='물질별 조건부 효과',physics='활동·물리계수와 계산 경계',history='지역의 과거 관측',evidence='입력·자료·가정과 근거')
_HIDDEN={'id','plan_id','focused','requested','quantities','cost_kind'}


def _value(value):
    if value is None:return '근거 확인 필요'
    if type(value) is bool:return '예' if value else '아니오'
    if type(value) in (int,float):return number(value)
    if isinstance(value,(dict,list,tuple)):return json.dumps(value,ensure_ascii=False,sort_keys=True,allow_nan=False)
    return STATUS_LABELS.get(value,str(value))


def _table(rows):
    if not rows:return '<p>해당 기록 없음</p>'
    keys=sorted(set().union(*(r.keys() for r in rows))-_HIDDEN)
    inputs=set(keys)=={'label','value','unit','basis','source'}
    if inputs:keys=['label','value','unit','basis','source']
    elif '물질' in keys:keys=['물질',*[k for k in keys if k!='물질']]
    elif 'label' in keys:keys=['label',*[k for k in keys if k!='label']]
    elif 'plan' in keys:keys=['plan',*[k for k in keys if k!='plan']]
    esc=lambda x:escape(str(x),quote=True)
    headers=''.join('<th>'+esc('항목' if inputs and k=='label' else LABELS.get(k,k))+'</th>' for k in keys)
    body=''.join('<tr>'+''.join('<td>'+esc(_value(r.get(k)))+'</td>' for k in keys)+'</tr>' for r in rows)
    return '<div class="scroll"><table><thead><tr>'+headers+'</tr></thead><tbody>'+body+'</tbody></table></div>'


def _safe_interpretation(value):
    """Drop configuration/credential fields if a caller supplies extra metadata."""
    hidden={'api_key','apikey','authorization','password','secret','token','access_token','base_url','endpoint','provider','config'}
    if isinstance(value,dict):return {k:_safe_interpretation(v) for k,v in value.items() if str(k).lower() not in hidden}
    if isinstance(value,list):return [_safe_interpretation(v) for v in value]
    return value


def render(review,packet=None):
    """Render after caller validation; packet only controls embedded replay JSON."""
    vm=build(review);purpose=vm['purpose'];esc=lambda v:escape(str(v),quote=True)
    tiles='<div class="tiles">'+''.join('<div class="tile"><span>'+esc(label)+'</span><strong>'+esc(value)+'</strong><small>'+esc(detail)+'</small></div>' for label,value,detail in vm['tiles'])+'</div>'
    header='<header><p class="kicker">CLICOMAP · '+esc(purpose['label'])+' · 기록 '+esc(vm['record_id'])+'</p><h1>'+esc(vm['region'])+' · '+esc(purpose['title'])+'</h1><p>'+esc(vm['period'])+'</p></header>'
    hero='<div class="hero"><p class="kicker">'+esc(purpose['lead_label'])+'</p><strong>'+esc(vm['headline'])+'</strong><p>'+esc(vm['summary'])+'</p><small>'+esc(purpose['lead_note'])+'</small></div>'
    notices=''.join('<p class="notice">'+esc(text)+'</p>' for text in vm['notices'])
    allocation_main=[]
    execution=all(p['cost_kind']=='public_support_reserve' for p in vm['allocation_rows'])
    unit_comparison=review['result']['document']['request'].get('objective')=='min_unit_cost' or purpose['purpose']=='comparison'
    for p in vm['allocation_rows']:
        row={'대안':p['label'],'실행량':p['quantity_text'],
            '공공지원예약액 (원)' if execution else '총지출 (원)':p['cost_krw'],
            '예산 잔액·초과 (원)':'한도 미설정' if vm['budget_krw'] is None else p['remaining_budget_krw'],'제약 판정':p['status']}
        if not execution:row['순현재비용 (원)']=p['net_present_cost_krw']
        if unit_comparison:row['조건부 순감축1t당 비용 (원/t)']=p['unit_cost_krw_per_tonne']
        allocation_main.append(row)
    focused_targets=[r for r in vm['target_rows'] if r['plan_id']==vm['focus_id']]
    targets=focused_targets or vm['target_rows']
    targets=[dict(r,required='미설정' if r['required'] is None and r['status']=='not_set' else r['required']) for r in targets]
    allocation=_table(allocation_main)+'<p>'+('공공지원금과 표시된 유지관리 예약액의 합계이며, 자부담·전체 사업비·사회적 B/C와 구분합니다.' if execution else '총지출은 예산 판정, 순현재비용은 명시한 비교 기준입니다. 지자체 자체재원·사회적 순편익과 구분합니다.')+'</p><h3>명시한 제약의 판정</h3>'+_table(targets)
    allocation+='<details><summary>모든 대안의 비용 범위·물량·제약 원장</summary>'+_table(vm['allocation_rows'])+_table(vm['target_rows'])+'</details>'
    effects=('<h3>지정 계획 전체와 추가 실행 없는 기준안</h3>' if vm['fixed'] else '')+_table(vm['matrix'])+'<p>단위t · 음수는 증가입니다. 명시한 경우의 범위이며 통계적 신뢰구간이 아닙니다. 중첩되는 PM입경·BC와 다른 물질의 톤수를 더하지 않습니다.</p><details><summary>전체 물질·부분 효과 원장</summary>'+_table(vm['effects'])+'</details>'
    if vm['policy_contributions']:
        effects+='<div data-ledger="policy-contributions"><h3>정책별 지정 실행량의 직접 배출 산술 귀속 원장</h3><p>각 정책에 지정한 대수의 구성별 효과입니다. 위 전체 계획에 이미 포함된 값이며, 독립적인 최적 대안이나 현장 인과효과의 기여도 분석을 뜻하지 않습니다. 미연결 물질은 효과 미평가로 보존하고 음수는 조건부 증가로 표시합니다.</p>'
        for policy in vm['policy_contributions']:
            rows=[dict(물질=row['pollutant'],최소경우_순감축_t=row['minimum_tonnes'],최대경우_순감축_t=row['maximum_tonnes'],
                상태='자료 미연결 · 효과 미평가' if row['status']=='unknown' else STATUS_LABELS[row['status']])
                for row in vm['contribution_effects'] if row['policy']==policy['policy']]
            effects+='<h3>'+esc(policy['name'])+' · 지정 '+esc(policy['quantity'])+'대</h3><p>이 구성의 공공지원예약액 '+esc(number(policy['public_cost_krw']))+'원 · 현장 효과 검증 전</p>'+_table(rows)
            effects+='<p>'+esc(policy['accounting_basis'])+'</p><details><summary>이 구성의 공개자료 적용 경계</summary><pre>'+esc(_value(policy['source_boundary']))+'</pre></details>'
        effects+='<details><summary>정책별 지정량·경우별 효과 원본 원장</summary>'+_table(vm['contribution_effects'])+'</details></div>'
    physics=''.join('<details><summary>'+esc(label)+'</summary>'+_table(rows)+'</details>' for label,rows in vm['physics_tables'].items())
    h=vm['history'];months=h.get('monthly',[])
    observed=[dict(월=m['month'],PM25_ug_m3=m['pm25'],유효일=m['valid_days'],달력일=m['expected_days'],
        유효측정소_최소=m.get('station_min'),유효측정소_최대=m.get('station_max')) for m in months]
    history='<p>'+esc(h.get('reason',''))+'</p>'+_table(observed)+''.join('<p>'+esc(n)+'</p>' for n in h.get('notes',[]))
    history+='<p>과거 관측은 배경 맥락입니다. 결측을0으로 채우거나 전후 차이를 이번 정책의 인과효과로 해석하지 않습니다.</p>'
    if h.get('sources'):history+='<details><summary>관측 출처·완결성</summary>'+_table(h['sources'])+'</details>'
    evidence=_table(vm['evidence_rows'])
    interpretation=review.get('interpretation',review.get('result',{}).get('interpretation'))
    if interpretation is not None:
        clean=_safe_interpretation(interpretation)
        evidence+='<h3>질문 해석과 계산 입력의 연결</h3><p>AI 제안·로컬 확인·계산에 실제 사용한 값을 구분합니다. 해석 제안은 계산값이나 공개 관측이 아닙니다.</p>'
        if isinstance(clean,dict):
            if any(s.get('interpreter')=='compatible_llm' for s in clean.get('steps',[])) and not any(s.get('ai_updates') for s in clean.get('steps',[])):
                evidence+='<p>AI 응답은 수신했지만 채택한 조건이 없습니다. 이번 계산에는 문장에서 로컬로 확인한 조건을 사용했습니다.</p>'
            if clean.get('steps'):
                clean['proposals']=[p for step in clean['steps'] for p in step.get('proposals',[])]
            for key,title in [('rows','입력별 해석 근거'),('proposals','AI 제안'),('conflicts','재확인이 필요한 해석 충돌')]:
                rows=clean.get(key)
                if isinstance(rows,list) and all(isinstance(row,dict) for row in rows):evidence+='<h3>'+title+'</h3>'+_table(rows)
        evidence+='<details><summary>해석 연결 기록</summary><pre>'+esc(json.dumps(clean,ensure_ascii=False,sort_keys=True,indent=2,allow_nan=False))+'</pre></details>'
    evidence+='<h3>공개 원문 출처</h3>'+(''.join('<p><a href="'+esc(s['url'])+'">'+esc(s['title'])+'</a><br><small>SHA256 '+esc(s['sha256'])+'</small></p>' for s in vm['source_links']) or '<p>공개 원문 URL은 이 기록에 연결되지 않았습니다. 보존된 자료 버전·입력 근거를 확인하세요.</p>')
    evidence+='<h3>평가 단계와 미연결 부분</h3>'+_table(vm['stages'])+'<h3>적용 범위와 한계</h3><ul>'+''.join('<li>'+esc(n)+'</li>' for n in vm['limits'])+'</ul>'
    bodies=dict(allocation=allocation,effects=effects,physics=physics,history=history,evidence=evidence)
    panels=''.join('<section data-panel="'+name+'" class="'+('wide' if name in ('allocation','effects','evidence') else '')+'"><h2>'+_PANEL_TITLES[name]+'</h2>'+bodies[name]+'</section>' for name in purpose['panels'])
    # Optional explanation metadata may never expose connection settings. The
    # numerical record is untouched; only non-calculation interpretation is filtered.
    from copy import deepcopy
    embedded=deepcopy(review if packet is None else packet)
    if isinstance(embedded,dict):
        if 'interpretation' in embedded:embedded['interpretation']=_safe_interpretation(embedded['interpretation'])
        if isinstance(embedded.get('result'),dict) and 'interpretation' in embedded['result']:
            embedded['result']['interpretation']=_safe_interpretation(embedded['result']['interpretation'])
    payload=json.dumps(embedded,ensure_ascii=False,sort_keys=True,indent=2,allow_nan=False)
    return '<!doctype html><html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>'+esc(purpose['title'])+'</title><style>'+_STYLE+'</style></head><body>'+header+hero+tiles+notices+'<main class="grid">'+panels+'</main><details><summary>계산 기록 원본 · JSON</summary><pre>'+esc(payload)+'</pre></details><footer>표시 수치는 읽기 위해 반올림합니다. 원래 정밀도와 입력·근거는 JSON·CSV 기록에 보존합니다. 현재 결과는 명시한 경계의 조건부 검토이며 정식 예비타당성조사·사회적 B/C가 아닙니다.</footer></body></html>'
