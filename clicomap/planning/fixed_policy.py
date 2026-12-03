"""Assess a requested execution plan without changing its quantities.

This is an effect calculation, not an optimizer. Budget/cap/target failures are
reported alongside the retained plan; an unknown species never drops an action.
"""
from copy import deepcopy
from datetime import date
import math
import re

from .documents import fingerprint
from .policy_portfolio import KEYS as PORTFOLIO_KEYS,LIMITS as PORTFOLIO_LIMITS
from .portfolio_units import build,window,VERSION as UNIT_VERSION
from clicomap.scenarios.emission_inventory import SPECIES

VERSION='fixed_execution_effects_v1'
KEYS=PORTFOLIO_KEYS|{'bus_quantity','boiler_quantity'}


def _number(value,label,lower,upper):
    if type(value) not in (int,float) or not math.isfinite(value) or not lower<=value<=upper:
        raise ValueError(label+'의 범위·단위를 확인하세요.')


def _validate(r):
    if not isinstance(r,dict) or set(r)-{'boiler_planned_quantity'}!=KEYS:raise ValueError('고정 실행량 효과 계산의 입력 형식을 확인하세요.')
    if r['mode']!='fixed_effect' or r['confirmed'] is not True or r['budget_scope']!='public_support_reserve':
        raise ValueError('고정 실행량과 공개자료·가정의 적용 범위를 확인하세요.')
    for key in ('question','region_name'):
        if not isinstance(r[key],str) or not r[key].strip() or len(r[key])>4000:raise ValueError('정책 질문과 대상 지역을 확인하세요.')
    if not isinstance(r['region'],str) or not re.fullmatch(r'\d{5}',r['region']):raise ValueError('대상 시군구를 확인하세요.')
    if type(r['years']) is not int or not 1<=r['years']<=3:raise ValueError('현재 실행 단위 효과의 평가기간은1~3년입니다.')
    if type(r['lead_days']) is not int or not 0<=r['lead_days']<=366:raise ValueError('설치 준비기간은0~366일 정수입니다.')
    if r['budget_krw'] is not None and (type(r['budget_krw']) is not int or not 0<=r['budget_krw']<=1_000_000_000_000):
        raise ValueError('예산 한도가 있으면0~1조원의 정수 원화 금액으로 알려주세요.')
    if not isinstance(r['goal'],str) or r['goal'] not in {*SPECIES,'all','tradeoffs'}:raise ValueError('확인할 물질 또는 전체 물질을 선택하세요.')
    if type(r['allow_mix']) is not bool:raise ValueError('동시 실행 허용 여부를 확인하세요.')
    for key in ('bus_quantity','boiler_quantity','boiler_planned_quantity'):
        if key not in r:continue
        if type(r[key]) is not int or not 0<=r[key]<=1_000_000:raise ValueError('실제로 계산할 대수는0~100만대 정수입니다.')
    for key in ('bus_capacity','boiler_capacity'):
        if r[key] is not None and (type(r[key]) is not int or not 0<=r[key]<=1_000_000):
            raise ValueError('지원·시공 상한은0~100만대 정수입니다.')
    if not isinstance(r['minimum_tonnes'],dict) or set(r['minimum_tonnes'])-set(SPECIES):raise ValueError('물질별 최소 목표를 확인하세요.')
    for value in r['minimum_tonnes'].values():_number(value,'물질별 최소 순감축 목표',0,1e9)
    for key,label,lower,upper in [('daily_km','일평균 주행거리',.001,2000),('speed_kmh','차량 속도',5,120),
        ('annual_gas_m3','보일러 연간 기준 연료량',0,1e7),('reference_efficiency','기준 보일러 효율',.01,1)]:
        if r[key] is not None:_number(r[key],label,lower,upper)
    if r['vehicle_month'] is not None:
        month=r['vehicle_month']
        if not isinstance(month,str) or not re.fullmatch(r'\d{4}-\d{2}',month):raise ValueError('차량 제작연월은 YYYY-MM 형식입니다.')
        date.fromisoformat(month+'-01')
    if not isinstance(r['start'],str):raise ValueError('평가 시작일은 YYYY-MM-DD로 알려주세요.')
    first,_=window(r)
    if not 2025<=first.year<=2100:raise ValueError('평가 시작연도는2025~2100년 범위로 알려주세요.')


def _status(values):
    values=list(values)
    if 'fail' in values:return 'fail'
    if 'unknown' in values:return 'unknown'
    return 'pass' if 'pass' in values else 'not_set'


def assess(material,request):
    r=deepcopy(request);_validate(r)
    q=[r['bus_quantity'],r['boiler_quantity']]
    planned_boilers=r.get('boiler_planned_quantity')
    quantity_bounds=[q[0],max(q[1],planned_boilers) if planned_boilers is not None else q[1]]
    # build() only needs a budget to derive *missing capacity*. In this route
    # explicit quantities supply calculation bounds, never inferred local stock.
    bridge={k:deepcopy(r[k]) for k in PORTFOLIO_KEYS}
    bridge['budget_krw']=r['budget_krw'] if r['budget_krw'] is not None else 0
    for key,value in zip(('bus_capacity','boiler_capacity'),quantity_bounds):
        if bridge[key] is None:bridge[key]=value
    unused=[]
    if q[0]==0:
        for key in ('daily_km','speed_kmh','vehicle_month'):
            if bridge[key] is not None:unused.append(dict(field=key,value=deepcopy(bridge[key]),reason='지정 차량 실행량0대이므로 해당 차량 입력은 효과에 사용하지 않음'))
            bridge[key]=None
    if quantity_bounds[1]==0:
        for key in ('annual_gas_m3','reference_efficiency'):
            if bridge[key] is not None:unused.append(dict(field=key,value=deepcopy(bridge[key]),reason='지정 보일러 실행량0대이므로 해당 보일러 입력은 효과에 사용하지 않음'))
            bridge[key]=None
    units=build(material['catalog'],bridge);actions=units['actions'];cases=[s['id'] for s in units['scenarios']]
    for i,a in enumerate(actions):
        a['active_for_requested_plan']=q[i]>0
        if r['bus_capacity' if i==0 else 'boiler_capacity'] is None:
            a['capacity_basis']='요청 실행량을 보존하기 위한 계산용 범위 · 관내 가용·지원 적합 물량을 확보한 값이 아님'
    nominal=cases[len(cases)//2]

    def candidate(quantities,identifier,role):
        used=[(a,n) for a,n in zip(actions,quantities) if n]
        effects={c:{s:None if any(a['effects_kg'][c][s] is None for a,n in used)
            else math.fsum(n*a['effects_kg'][c][s] for a,n in used) for s in SPECIES} for c in cases}
        components={s:dict(known_by_case_kg={c:math.fsum(n*a['effects_kg'][c][s] for a,n in used if a['effects_kg'][c][s] is not None) for c in cases},
            known_actions=[a['id'] for a,n in used if all(a['effects_kg'][c][s] is not None for c in cases)],
            unknown_actions=[a['id'] for a,n in used if any(a['effects_kg'][c][s] is None for c in cases)]) for s in SPECIES}
        low={s:None if any(effects[c][s] is None for c in cases) else min(effects[c][s] for c in cases)/1000 for s in SPECIES}
        high={s:None if any(effects[c][s] is None for c in cases) else max(effects[c][s] for c in cases)/1000 for s in SPECIES}
        cost=sum(a['public_cost_krw']*n for a,n in zip(actions,quantities));budget=r['budget_krw']
        quantity_items=[dict(policy=a['id'],requested=n,maximum=r[key],status='not_set' if r[key] is None else 'pass' if n<=r[key] else 'fail')
            for a,n,key in zip(actions,quantities,('bus_capacity','boiler_capacity'))]
        species_items={s:dict(status='unknown' if low[s] is None else 'pass' if low[s]>=float(value)-max(1e-12,abs(float(value))*1e-9) else 'fail',
            minimum_tonnes=float(value),calculated_minimum_tonnes=low[s]) for s,value in r['minimum_tonnes'].items()}
        constraints=dict(budget=dict(status='not_set' if budget is None else 'pass' if cost<=budget else 'fail',
                limit_krw=budget,calculated_krw=cost,overrun_krw=None if budget is None else max(0,cost-budget)),
            quantity=dict(status=_status(x['status'] for x in quantity_items),items=quantity_items),
            mix=dict(status='pass' if r['allow_mix'] or len(used)<=1 else 'fail',allowed=r['allow_mix'],active_policies=len(used)),
            species=dict(status=_status(x['status'] for x in species_items.values()),items=species_items))
        aggregate=_status(c['status'] for c in constraints.values())
        return dict(id=identifier,name='추가 실행 없음' if not used else ' + '.join(a['name']+' '+str(n)+'대' for a,n in used),
            roles=[role],quantities=list(quantities),kind='baseline' if not used else 'single' if len(used)==1 else 'combination',
            public_cost_krw=cost,remaining_budget_krw=None if budget is None else budget-cost,
            reductions={s:None if effects[nominal][s] is None else effects[nominal][s]/1000 for s in SPECIES},
            minimum_reductions=low,maximum_reductions=high,scenario_effects_kg=effects,component_evidence=components,
            constraint_statuses=constraints,constraint_status=aggregate,
            feasible=False if aggregate=='fail' else None if aggregate=='unknown' else True,
            eligibility_verified=False,physical_effect_validated=False,
            assessed_species=[s for s in SPECIES if low[s] is not None],increases=[s for s in SPECIES if low[s] is not None and low[s]<0],
            conditional_public_cost_per_tonne={s:None if low[s] is None or low[s]<=0 else cost/low[s] for s in SPECIES})

    requested=candidate(q,'fixed_requested','사용자가 지정한 실행량')
    baseline=candidate([0,0],'fixed_baseline','추가 실행 없음 · 비교 기준')
    candidates=[requested,baseline]
    uptake=None
    if planned_boilers is not None:
        planned=candidate([q[0],planned_boilers],'fixed_original_plan','당초 보일러 계획 · 가정')
        requested['roles']=['확인한 보일러 실행량 · 사용자 입력']
        candidates=[requested,planned,baseline]
        reduction_changes={}
        for species in SPECIES:
            original=planned['minimum_reductions'][species]
            executed=requested['minimum_reductions'][species]
            reduction_changes[species]=None if None in (original,executed) else executed-original
        uptake=dict(planned_id=planned['id'],execution_id=requested['id'],
                    boiler_change=q[1]-planned_boilers,
                    public_cost_change_krw=requested['public_cost_krw']-planned['public_cost_krw'],
                    minimum_reductions_change=reduction_changes)
    contributions=[]
    profiles={'bus_pm_nox':'vehicle','lng_boiler':'boiler'}
    for action,quantity in zip(actions,q):
        if not quantity:continue
        effects={case:{species:None if value is None else quantity*value
            for species,value in action['effects_kg'][case].items()} for case in cases}
        low={s:None if any(effects[c][s] is None for c in cases) else min(effects[c][s] for c in cases)/1000 for s in SPECIES}
        high={s:None if any(effects[c][s] is None for c in cases) else max(effects[c][s] for c in cases)/1000 for s in SPECIES}
        contributions.append(dict(id=action['id'],policy=action['id'],name=action['name'],quantity=quantity,
            scenario_effects_kg=effects,minimum_reductions=low,maximum_reductions=high,
            assessed_species=[s for s in SPECIES if low[s] is not None],increases=[s for s in SPECIES if low[s] is not None and low[s]<0],
            public_cost_krw=quantity*action['public_cost_krw'],
            source_boundary=material['catalog'][profiles[action['id']]]['boundary'],
            accounting_basis='지정 실행량×대당 조건부 직접 배출 효과의 산술 귀속. 농도·화학반응·현장 인과효과의 기여도 분해가 아님',
            physical_effect_validated=False))
    conditions=[note for note in PORTFOLIO_LIMITS if not note.startswith('탐색 결과는')]
    conditions.extend(['사용자가 지정한 실행 대수를 그대로 계산한 효과 검토입니다. 예산·물량·목표를 넘거나 해당 물질이 미평가여도 대수를 줄이거나 다른 정책으로 대체하지 않습니다.',
        '예산을 입력하지 않아도 알려진 단가의 계획 지원예약액은 계산합니다. 입력하지 않은 예산 한도의 충족 여부는 판정하지 않습니다.',
        '표시한 제약 판정은 입력 조건의 산술 검토이며 현장 지원자격·실제 집행 가능성·통계적 신뢰도를 검증한 판정이 아닙니다.',
        *material['catalog']['notes']])
    doc=dict(schema=1,kind='fixed_policy_effects',model=VERSION,request=r,unit_response=units,
        candidates=candidates,requested_plan_id=requested['id'],best_ids=[],primary_pollutant=r['goal'] if r['goal'] in SPECIES else 'NOx',
        representative_nondominated_ids=[],comparison_trials=[],policy_contributions=contributions,
        unused_inputs=unused,source_snapshot=deepcopy(material),
        versions=dict(model=VERSION,units=UNIT_VERSION,**material['versions']),
        assessment_boundary='지정한 지원 대상 차량·가구의 직접 배출 귀속과 공공지원 예약액. 지역 내 농도/순배출·역외 전이·사회적 편익과 별도',
        conditions=conditions,policy_effect_validated=False,ambient_concentration=None,health_benefit=None,social_benefit_cost_ratio=None)
    if uptake is not None:
        doc['uptake_comparison']=uptake
        conditions.append('당초 물량과 확인 실행량에 같은 기간·대당 조건을 적용했습니다. 변화는 확인 실행안에서 당초 계획안을 뺀 값입니다.')
    doc['seal']=fingerprint(doc)
    return doc


def validate(doc):
    if not isinstance(doc,dict):raise ValueError('고정 실행량의 계산 기록을 확인하세요.')
    unsigned=deepcopy(doc);seal=unsigned.pop('seal',None)
    if fingerprint(unsigned)!=seal or doc.get('model')!=VERSION:raise ValueError('고정 실행량의 계산 기록이 변경되었습니다.')
    if assess(doc['source_snapshot'],doc['request'])!=doc:raise ValueError('지정 대수·제약·물질 효과가 저장된 근거의 재계산과 다릅니다.')
    return doc
