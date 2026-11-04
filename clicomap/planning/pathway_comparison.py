"""Explicit counterfactual input transformations, never a hidden budget waiver."""
from copy import deepcopy
from .pathway_service import assess,fiscal_schema

OPTIONS={
 'flat_budget':('연차 균등 교부 참고안','기초 예산 총액을 각 연차에 균등 교부하는 별도 재원 가정. 원래 연차별 한도를 충족하는 안이라는 뜻이 아님.'),
 'front_budget':('첫달 전액 교부 참고안','기초 예산 총액을 첫달에 미리 교부할 수 있다는 별도 재원 가정. 미래 돈을 원래 예산에서 빌려 쓴 결과가 아님.'),
 'zero_lag':('효과 지연0 민감도','설치 준비는 유지하고 준공 뒤 효과 지연만0으로 둔 민감도. 즉시 효과가 보장된 대안이 아님.'),
 'without_rule':('성과별 예산 변경 없는 참고안','성과 규칙에 따른 추가 증감액을 적용하지 않는 별도 기초 예산 경로.')}

def requests(request,options):
    if not isinstance(options,list) or len(options)>3 or len(set(options))!=len(options) or any(o not in OPTIONS for o in options):raise ValueError('추가 비교는 정해진 민감도·예산 경로 중 최대3개입니다.')
    out=[]
    for flag in options:
        r=deepcopy(request);name,basis=OPTIONS[flag]
        if flag in ('flat_budget','front_budget'):
            if r['frozen_months'] or r['rules']:raise ValueError('확정 과거·성과별 재원 규칙이 있는 계획은 교부시점을 임의로 바꾸어 비교하지 않습니다. 효과 지연 민감도 또는 성과 규칙 없는 참고안을 선택하세요.')
            total=sum(r['budget_krw']);n=r['months'];r['budget_krw']=[0]*n
            if flag=='front_budget':r['budget_krw'][0]=total
            else:
                count=(n+11)//12;unit=total//count
                for y in range(count):r['budget_krw'][y*12]=unit+(total%count if y==count-1 else 0)
            if fiscal_schema(r)>=3:
                for fund in r['funds']:
                    amount=sum(fund['grants_krw']);fund['grants_krw']=[0]*n
                    if flag=='front_budget':fund['grants_krw'][0]=amount
                    else:
                        for y in range(count):fund['grants_krw'][y*12]=amount//count+(amount%count if y==count-1 else 0)
                r['budget_krw']=[sum(f['grants_krw'][t] for f in r['funds']) for t in range(n)]
                origin=r['provenance'].pop('conversation_source_funding',None)
                if origin is not None:r['provenance']['comparison_source_funding_origin']=origin
                basis+=' 재원별 총액·사용 범위·소멸 월·매칭·최소 집행은 유지하고 각 재원의 교부 월만 변경합니다.'
                r['provenance'].setdefault('conversation_assumptions',[]).append(basis)
        elif flag=='zero_lag':
            for p in r['policies']:p['lag_months']=0
            if r.get('schema')==5:
                for profile in r['cohort_response']:
                    profile['lag_months']=0;profile['basis']+=' / '+basis
        elif flag=='without_rule':r['rules']=[];r['observations']=[]
        out.append(dict(id=flag,name=name,basis=basis,request=r))
    return out

def build(request,options):
    return [dict(id=v['id'],name=v['name'],basis=v['basis'],document=assess(v['request'])) for v in requests(request,options)]
