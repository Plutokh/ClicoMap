"""Version-four funding contracts and the unchanged cohort cost decomposition."""
from copy import deepcopy
import math

import numpy as np

from . import policy_pathways_v3 as v3

COMPONENTS=('capex','variable_opex','fixed_opex')
PAYMENT_BASIS='사용자가 지정한 비용별 전액 지급처 시나리오 · 실제 회계 집행 아님'
PAYMENT_SPLIT_BASIS='사용자가 지정한 비용별 재원 분담 시나리오 · 실제 회계 집행 아님'


def is_payment_split(rule):
    return (rule['basis']==PAYMENT_SPLIT_BASIS and len(rule['shares'])>=2 and rule['timing']=='monthly'
            and rule['scope']=='per_policy' and rule['cost_basis']=='each_component')


def is_payment_rule(rule):
    return is_payment_split(rule) or (rule['basis']==PAYMENT_BASIS and list(rule['shares'].values())==[1.]
            and rule['timing']=='monthly' and rule['scope']=='per_policy' and rule['cost_basis']=='each_component')


def legacy(request):
    r=deepcopy(request);r['schema']=3;r.pop('financing',None)
    return r


def defaults(r):
    policies=[p['id'] for p in r['policies']]
    return dict(matching=[],minimum_spend=[],
        eligibility={f['id']:[f['policy']] if f['policy'] else policies.copy() for f in r['funds']},
        eligible_components={f['id']:list(COMPONENTS) for f in r['funds']},fixed_allocations=[])


def promote(request,financing=None):
    if request.get('schema')==4:
        if financing is not None:raise ValueError('이미 버전4인 계획의 재정 조건은 명시적으로 수정하세요.')
        return validate_request(request)
    r=v3.promote(request);r['schema']=4;r['financing']=deepcopy(financing) if financing is not None else defaults(r)
    return validate_request(r)


def validate_request(request):
    if not isinstance(request,dict) or request.get('schema')!=4:raise ValueError('매칭·집행 조건의 입력 버전을 확인하세요.')
    r=deepcopy(request);v3.validate_request(legacy(r));n=r['months'];pids={p['id'] for p in r['policies']};funds={f['id']:f for f in r['funds']}
    f=r.get('financing')
    if not isinstance(f,dict) or set(f)!={'matching','minimum_spend','eligibility','eligible_components','fixed_allocations'}:
        raise ValueError('매칭·최소 집행·재원 사용 후보·비용 범위·확정 분담 지급을 명시하세요.')
    def amount(value):
        if type(value) not in (int,float) or not math.isfinite(value) or not 0<=value<=1e15:raise ValueError('지급액은0원 이상 유한한 값이어야 합니다.')
    def selection(value,allowed,label):
        if not isinstance(value,list) or not value or any(not isinstance(x,str) for x in value) or len(value)!=len(set(value)) or any(x not in allowed for x in value):raise ValueError(label+' 목록을 확인하세요.')
    def window(rule):
        a,b=rule['from_month'],rule['through_month']
        if type(a) is not int or type(b) is not int or not 0<=a<=b<n:raise ValueError('재정 조건의 시작·종료 월을 확인하세요.')
        if not isinstance(rule['basis'],str) or not rule['basis'].strip():raise ValueError('매칭·집행 조건의 근거 또는 가정을 적어주세요.')
    for key,allowed in [('eligibility',pids),('eligible_components',set(COMPONENTS))]:
        if not isinstance(f[key],dict) or set(f[key])!=set(funds):raise ValueError('모든 재원의 사용 범위를 확인하세요.')
        for fid,values in f[key].items():
            selection(values,allowed,'재원의 '+key)
            if key=='eligibility' and funds[fid]['policy'] and values!=[funds[fid]['policy']]:raise ValueError('기존 전용 계정의 지급 가능 정책을 자동 확대하지 않습니다.')
    if not isinstance(f['matching'],list) or len(f['matching'])>64:raise ValueError('매칭 조건은 최대64개입니다.')
    covered=set()
    for rule in f['matching']:
        if not isinstance(rule,dict) or set(rule)!={'policies','components','from_month','through_month','timing','scope','cost_basis','shares','basis'}:
            raise ValueError('매칭의 정책·비용·기간·시점·비율·근거를 명시하세요.')
        selection(rule['policies'],pids,'매칭 정책');selection(rule['components'],set(COMPONENTS),'매칭 비용');window(rule)
        if rule['timing'] not in ('monthly','window_total') or rule['scope'] not in ('per_policy','aggregate') or rule['cost_basis'] not in ('each_component','combined_components'):
            raise ValueError('매칭 비율을 적용할 지급 시점·사업별 범위·비용 합산 기준을 확인하세요.')
        shares=rule['shares']
        if not isinstance(shares,dict) or not shares or set(shares)-funds.keys():raise ValueError('매칭 부담 재원을 확인하세요.')
        for value in shares.values():
            if type(value) not in (int,float) or not math.isfinite(value) or not 0<=value<=1:raise ValueError('매칭 분율은0~1입니다.')
        if not math.isclose(sum(shares.values()),1.,rel_tol=0,abs_tol=1e-10):raise ValueError('명시한 매칭 분율의 합계가1이어야 합니다. 미확보 재원 몫을 다른 재원에 자동 배분하지 않습니다.')
        for pid in rule['policies']:
            for component in rule['components']:
                for t in range(rule['from_month'],rule['through_month']+1):
                    key=(pid,component,t)
                    if key in covered:raise ValueError('같은 정책·비용·월의 매칭 조건이 겹칩니다.')
                    covered.add(key)
    if not isinstance(f['minimum_spend'],list) or len(f['minimum_spend'])>32:raise ValueError('최소 집행 조건은 최대32개입니다.')
    seen=set()
    for target in f['minimum_spend']:
        if not isinstance(target,dict) or set(target)!={'fund','from_month','through_month','minimum_krw','basis'}:raise ValueError('최소 집행의 재원·기간·금액·근거를 명시하세요.')
        if target['fund'] is not None and target['fund'] not in funds:raise ValueError('최소 집행 재원이 없습니다.')
        window(target);amount(target['minimum_krw']);key=(target['fund'],target['from_month'],target['through_month'])
        if key in seen:raise ValueError('같은 재원·기간의 최소 집행이 중복됩니다.')
        seen.add(key)
    if not isinstance(f['fixed_allocations'],list) or len(f['fixed_allocations'])>50000:raise ValueError('확정 비용별 지급 내역을 확인하세요.')
    observed={}
    for item in f['fixed_allocations']:
        if not isinstance(item,dict) or set(item)!={'fund','policy','component','month','payment_krw','basis'}:raise ValueError('확정 지급의 재원·정책·비용·월·금액·근거를 명시하세요.')
        fid,pid,c,t=item['fund'],item['policy'],item['component'],item['month']
        if fid not in funds or pid not in f['eligibility'][fid] or c not in f['eligible_components'][fid] or type(t) is not int or not 0<=t<n:raise ValueError('확정 지급의 사용 범위를 확인하세요.')
        amount(item['payment_krw'])
        if not isinstance(item['basis'],str) or not item['basis'].strip():raise ValueError('확정 비용별 지급의 근거를 명시하세요.')
        key=(fid,pid,c,t)
        if key in observed:raise ValueError('확정 비용별 지급이 중복됩니다.')
        observed[key]=item['payment_krw']
    for fid,fund in funds.items():
        for t in range(r['frozen_months']):
            expected=[(fid,pid,c,t) for pid in f['eligibility'][fid] for c in f['eligible_components'][fid]]
            if fund['fixed_payments_krw'][t]>0 and any(key not in observed for key in expected):
                raise ValueError('과거 지급이 확정된 재원에는 비용·정책별 지급 내역이 필요합니다. 미래 비율로 과거 지급처를 재배분하지 않습니다.')
            if all(key in observed for key in expected) and not math.isclose(sum(observed[key] for key in expected),fund['fixed_payments_krw'][t],abs_tol=.01,rel_tol=0):
                raise ValueError('과거 비용별 지급 합계와 계정 확정 지급이 다릅니다.')
    return r


def cost_components(r,m):
    """Decompose costs using the v1/v2 commissioning and lifetime definitions."""
    n=r['months'];np_=len(r['policies']);nq=n*np_
    matrices=np.zeros((np_,3,n,nq));fixed=np.zeros((np_,3,n))
    for pi,p in enumerate(r['policies']):
        for order in range(n):
            j=pi*n+order;matrices[pi,0,order,j]=p['capex_krw'][order]
            commissioned=order+p['lead_months']
            for t in range(n):
                if 0<=t-commissioned<p['life_months']:
                    matrices[pi,1,t,j]=p['opex_krw'][t]*p['duty'][t]
                    matrices[pi,2,t,j]=p['fixed_opex_krw'][t]
        for old in p['existing']:
            for t in range(n):
                if 0<=t+old['age_months']<p['life_months']:
                    fixed[pi,1,t]+=old['quantity']*p['opex_krw'][t]*p['duty'][t]
                    fixed[pi,2,t]+=old['quantity']*p['fixed_opex_krw'][t]
    if not np.allclose(matrices.sum(axis=(0,1)),m['costs'],rtol=1e-12,atol=1e-6) or not np.allclose(fixed.sum(axis=(0,1)),m['fixedcost'],rtol=1e-12,atol=1e-6):
        raise ValueError('설치·고정·변동 비용의 분해가 기존 코호트 비용과 다릅니다.')
    return matrices,fixed


def matching_groups(r):
    ids=[p['id'] for p in r['policies']]
    for ri,rule in enumerate(r['financing']['matching']):
        ps=[[ids.index(p)] for p in rule['policies']] if rule['scope']=='per_policy' else [[ids.index(p) for p in rule['policies']]]
        cs=[[COMPONENTS.index(c)] for c in rule['components']] if rule['cost_basis']=='each_component' else [[COMPONENTS.index(c) for c in rule['components']]]
        ts=[[t] for t in range(rule['from_month'],rule['through_month']+1)] if rule['timing']=='monthly' else [list(range(rule['from_month'],rule['through_month']+1))]
        for policies in ps:
            for components in cs:
                for times in ts:yield ri,rule,[(pi,ci,t) for pi in policies for ci in components for t in times]
