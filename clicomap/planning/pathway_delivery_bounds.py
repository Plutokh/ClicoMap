"""Refresh labelled numerical bounds, never declared local stock/capacity."""


def refresh(request):
    if request['frozen_months'] or request['provenance'].get('kind') not in ('public_proxy','mixed_public_and_declared'):return
    total=sum(request['budget_krw']);changes=[]
    for p in request['policies']:
        meta=request['provenance'].get('derived_delivery_bounds',{}).get(p['id'])
        if not meta or any(c!=meta['unit_cost_krw'] for c in p['capex_krw']):continue
        old=meta['upper'];new=min(100000,total//max(1,meta['unit_cost_krw']))
        if new==old:continue
        if meta['stock'] and p['stock']==old:p['stock']=new;changes.append(p['name']+' 신규 재고 계산상 상한')
        mask=meta['capacity_mask']
        if meta['capacity'] and len(mask)==request['months'] and p['capacity']==[old if allowed else 0 for allowed in mask]:
            p['capacity']=[new if allowed else 0 for allowed in mask];changes.append(p['name']+' 설치 가능 월의 계산상 상한')
        meta['upper']=new;meta['total_budget_krw']=total
    if changes:request['provenance'].setdefault('conversation_assumptions',[]).append('추가 교부에 따른 수치 상한 갱신: '+', '.join(changes)+'. 총예산/동일 공개 단가로 계산한 한도이며 관내 적격 재고·시공 능력의 실측이 아님. 사용자가 명시한 재고·시공 상한은 유지.')
