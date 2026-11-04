"""Order-vintage response regimes on unchanged version-one to four finances.

Profiles change lag/ramp only. Existing assets retain their original response;
commissioning, lifetime, activity warranty, all costs and fiscal constraints are
the base contract. There is no mutable global kernel or duplicate policy/stock.
"""
from copy import deepcopy

from . import policy_pathways as v1
from .documents import fingerprint

VERSION='monthly_policy_pathways_v5'
LIMIT='발주 월별 효과 지연·상승 조건은 명시한 신규 설치분에만 적용하는 시나리오입니다. 기존 설비·확정 발주의 조건과 비용·수명은 보존하며 실제 관측한 성능으로 해석하지 않습니다.'


def legacy(request):
    r=deepcopy(request)
    r['schema']=r.pop('base_schema')
    r.pop('cohort_response')
    return r


def wrap(base,profiles):
    r=deepcopy(base)
    r['base_schema']=r['schema'];r['schema']=5
    r['cohort_response']=deepcopy(profiles)
    return validate_request(r)


def preserve(original,base):
    if original.get('schema')!=5:return base
    base=deepcopy(base);options=base.pop('comparisons',None)
    ids={p['id'] for p in base['policies']};profiles=[p for p in original['cohort_response'] if p['policy'] in ids]
    r=wrap(base,profiles) if profiles else base
    if options is not None:r['comparisons']=options
    return r


def validate_request(request):
    from .pathway_service import validate_request as validate_base
    if not isinstance(request,dict) or request.get('schema')!=5 or type(request.get('base_schema')) is not int or request['base_schema'] not in (1,2,3,4):
        raise ValueError('발주 시점별 효과 입력의 버전과 기초 재정 버전을 확인하세요.')
    if 'cohort_response' not in request:raise ValueError('신규 설치분의 효과 조건과 적용 발주 월을 명시하세요.')
    r=deepcopy(request);base=validate_base(legacy(r));profiles=r['cohort_response']
    if not isinstance(profiles,list) or not 1<=len(profiles)<=960:raise ValueError('발주 시점별 효과 조건은1~960개입니다.')
    ids={p['id'] for p in base['policies']};seen=set()
    for profile in profiles:
        if not isinstance(profile,dict) or set(profile)!={'policy','from_month','lag_months','ramp_months','basis'}:
            raise ValueError('효과 조건의 정책·적용 발주 월·지연·상승 시간상수·근거를 명시하세요.')
        if profile['policy'] not in ids:raise ValueError('효과 조건에 해당하는 정책이 없습니다.')
        v1._num(profile['from_month'],'효과 조건 적용 발주 월',0,r['months']-1,True)
        v1._num(profile['lag_months'],'신규 설치분 효과 지연',0,120,True)
        v1._num(profile['ramp_months'],'신규 설치분 상승 시간상수',0,120)
        if not isinstance(profile['basis'],str) or not profile['basis'].strip():raise ValueError('발주 시점별 효과의 출처·가정을 명시하세요.')
        key=(profile['policy'],profile['from_month'])
        if key in seen:raise ValueError('같은 정책·발주 월의 효과 조건이 중복됩니다.')
        seen.add(key)
    return r


def response(request,policy,order,existing=None):
    values=dict(lag_months=policy['lag_months'],ramp_months=policy['ramp_months'])
    if existing is None:
        profiles=[p for p in request['cohort_response'] if p['policy']==policy['id'] and p['from_month']<=order]
        if profiles:
            selected=max(profiles,key=lambda p:p['from_month'])
            values.update({k:selected[k] for k in values})
    return values


def kernel(request):
    def cohort(policy,order,n,clock,cases,existing=None):
        local={**policy,**response(request,policy,order,existing)}
        return v1._cohort(local,order,n,clock,cases,existing)
    return cohort


def scope_rows(r,orders):
    clock=v1.months(r['start'],r['months']);rows=[]
    for p in r['policies']:
        if p['existing']:
            rows.append(dict(policy=p['id'],kind='existing',from_order_month=None,through_order_month=None,
                quantity=sum(e['quantity'] for e in p['existing']),lag_months=p['lag_months'],ramp_months=p['ramp_months'],basis='기존 설치분의 원래 준공 후 경과·효과 조건 유지'))
        first=0
        while first<r['months']:
            values=response(r,p,first);last=first
            boundaries={x['from_month'] for x in r['cohort_response'] if x['policy']==p['id']}
            while last+1<r['months'] and last+1 not in boundaries and response(r,p,last+1)==values and (last+1<r['frozen_months'])==(first<r['frozen_months']):last+=1
            applicable=[x for x in r['cohort_response'] if x['policy']==p['id'] and x['from_month']<=first]
            basis=max(applicable,key=lambda x:x['from_month'])['basis'] if applicable else p['effect_basis']
            rows.append(dict(policy=p['id'],kind='committed' if first<r['frozen_months'] else 'new',from_order_month=clock[first],through_order_month=clock[last],
                quantity=sum(orders[p['id']][first:last+1]),**values,basis=basis))
            first=last+1
    return rows


def assess(request):
    from .pathway_service import _engine
    r=validate_request(request);base=legacy(r)
    doc=_engine(base).assess(base,cohort=kernel(r));doc.pop('seal')
    doc.update(schema=5,model=VERSION,request=r,base_model=doc['model'],cohort_response_ledger=scope_rows(r,doc['orders']),conditions=[*doc['conditions'],LIMIT])
    doc['seal']=fingerprint(doc)
    return doc


def validate(document):
    plain=deepcopy(document);seal=plain.pop('seal',None)
    if document.get('model')!=VERSION or fingerprint(plain)!=seal:raise ValueError('발주 시점별 효과 계산 기록이 변경되었습니다.')
    if assess(document['request'])!=document:raise ValueError('기존·신규 효과의 입력·원장·재계산이 다릅니다.')
    return document
