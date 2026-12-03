"""Calendar effects within the requested policy menu and separate public funds."""
from copy import deepcopy
from clicomap.planning.calendar_policy import KEYS as CALENDAR_KEYS,_validate,_plan
from clicomap.planning.calendar_execution_units import build
from clicomap.planning.documents import fingerprint
from clicomap.planning.policy_portfolio import LIMITS
from clicomap.scenarios.emission_inventory import SPECIES
from .resource_policy_optimizer import solve,VERSION as OPTIMIZER_VERSION
from .support_requirements_optimizer import requirements

VERSION='earmarked_calendar_policy_v1'
KEYS=CALENDAR_KEYS|{'policy_fund_caps_krw','policy_focus'}


def _prepare(material,request):
    if not isinstance(request,dict) or set(request)!=KEYS:raise ValueError('재원별 달력 평가의 입력 항목을 확인하세요.')
    r=deepcopy(request);funds=r.pop('policy_fund_caps_krw');focus=r.pop('policy_focus')
    if focus not in (None,'vehicle','boiler','both'):raise ValueError('비교할 정책 종류를 확인하세요.')
    if not isinstance(funds,dict) or set(funds)-{'vehicle','boiler'} or any(type(v) is not int or not 0<=v<=1_000_000_000_000 for v in funds.values()):
        raise ValueError('차량·보일러별 예산 한도는0 이상의 정수 원 단위입니다.')
    fixed=r['mode']=='fixed_effect'
    if not fixed:
        if r['bus_quantity'] is not None or r['boiler_quantity'] is not None:raise ValueError('지정 실행량을 최적화 상한으로 바꾸지 않습니다.')
        if r['goal'] not in SPECIES or r['mode'] not in ('min_cost','max_reduction'):raise ValueError('최적화 우선 물질과 목적을 확인하세요.')
        if r['mode']=='min_cost' and not r['minimum_tonnes']:raise ValueError('최소 지원규모에는 물질별 목표가 필요합니다.')
        # Validate physical/date fields without inventing an aggregate budget.
        # These zero validation quantities are not used for activities or effects.
        lead=_validate(r|dict(mode='fixed_effect',bus_quantity=0,boiler_quantity=0))
    else:lead=_validate(r)
    bridge={k:deepcopy(v) for k,v in r.items() if k not in ('lead_months','bus_quantity','boiler_quantity','gas_price_krw_m3')}
    bridge['lead_days']=lead;unused=[]
    if r['mode']=='min_cost' and not funds:bridge['budget_krw']=None
    if fixed:
        for q,key,fields in [(r['bus_quantity'],'bus_capacity',('daily_km','speed_kmh','vehicle_month')),(r['boiler_quantity'],'boiler_capacity',('annual_gas_m3','reference_efficiency'))]:
            if bridge[key] is None:bridge[key]=q
            if q==0:
                for field in fields:
                    if bridge[field] is not None:unused.append(dict(field=field,value=deepcopy(bridge[field])))
                    bridge[field]=None
    units=build(material['catalog'],bridge,material['profile']);actions=units['actions']
    excluded=[i for i,name in enumerate(('vehicle','boiler')) if focus in ('vehicle','boiler') and name!=focus]
    for i in excluded:
        if fixed and r['bus_quantity' if i==0 else 'boiler_quantity']:
            raise ValueError('지정 실행량과 비교할 정책 종류가 다릅니다. 원래 실행 대수와 포함할 정책을 확인하세요.')
        actions[i]['capacity']=0
        actions[i]['capacity_basis']='사용자가 비교할 정책 종류에서 제외 · 실제 적격 재고가0대라는 뜻이 아님'
    limits=[dict(id=name+'_earmark',unit='KRW',coefficients=[actions[0]['public_cost_krw'],0] if name=='vehicle' else [0,actions[1]['public_cost_krw']],upper=funds[name]) for name in ('vehicle','boiler') if name in funds]
    if not fixed:
        for i,action in enumerate(actions):
            if i in excluded:
                action['declared_site_capacity']=r['bus_capacity' if i==0 else 'boiler_capacity']
                continue
            bounds=[] if action['capacity'] is None else [action['capacity']]
            if r['budget_krw'] is not None and not (r['mode']=='min_cost' and not limits):bounds.append(r['budget_krw']//action['public_cost_krw'])
            for item in limits:
                if item['coefficients'][i]>0:bounds.append(item['upper']//item['coefficients'][i])
            if not bounds and (r['mode']!='min_cost' or limits):raise ValueError('전체 예산이 없으면 각 후보의 개별 예산 또는 실제 실행 상한이 필요합니다. 한도가 없는 후보의 예산을 만들지 않습니다.')
            action['declared_site_capacity']=r['bus_capacity' if i==0 else 'boiler_capacity']
            action['capacity']=min(bounds) if bounds else None
            if action['capacity'] is not None and action['capacity']>1_000_000:raise ValueError('기술적 실행량 범위를 초과했습니다. 실제 정책 불가능 판정은 아닙니다.')
            action['capacity_basis']='입력한 재원·물량 한도의 계산 상한; 현재 지원 적격 재고 확인 전'
    return r,units,unused,limits


def unit_response(material,request):
    _,units,unused,_=_prepare(material,request)
    return units,unused


def _ledger(q,limits):
    rows=[]
    for item in limits:
        amount=sum(n*c for n,c in zip(q,item['coefficients']))
        rows.append(dict(id=item['id'],unit='KRW',limit=item['upper'],amount=amount,status='pass' if amount<=item['upper'] else 'fail',gap=max(0,amount-item['upper'])))
    return rows


def assess(material,request):
    return _assess_prepared(material,request,_prepare(material,request))


def _assess_prepared(material,request,prepared):
    """Shared pure plan kernel; callers validate and version their unit responses."""
    r,units,unused,limits=prepared;fixed=r['mode']=='fixed_effect';actions=units['actions'];cases=[c['id'] for c in units['scenarios']]
    computational=None if fixed or any(a['capacity'] is None for a in actions) else sum(a['capacity']*a['public_cost_krw'] for a in actions)
    solver_budget=r['budget_krw'] if r['budget_krw'] is not None else computational
    plans=[];trials=[];best=None
    def add(q,role):
        exists=next((p for p in plans if p['quantities']==list(q)),None)
        if exists:
            if role not in exists['roles']:exists['roles'].append(role)
            return exists
        p=_plan(list(q),r,units,role,gas_rate=material.get('public_gas_rate'));p['resource_ledger']=_ledger(q,limits)
        p['constraint_flags']['resources']='fail' if any(item['status']=='fail' for item in p['resource_ledger']) else 'pass' if limits else 'not_set'
        flags=list(p['constraint_flags'].values());p['conditional_constraints_satisfied']=False if 'fail' in flags else None if 'unknown' in flags else True
        plans.append(p);return p
    if fixed:best=add([r['bus_quantity'],r['boiler_quantity']],'requested_execution')
    elif r['mode']=='min_cost' and not limits:
        out=requirements(actions,cases,primary=r['goal'],minimum_kg={s:v*1000 for s,v in r['minimum_tonnes'].items()},allow_mix=r['allow_mix'],budget_limit=r['budget_krw'])
        trials.append(dict(role='required_support',outcome=out))
        for trial in out['trials']:
            if trial['feasible']:add(trial['quantities'],'required_support_subset')
        if out['best']:best=add(out['best']['quantities'],'minimum_required_support')
    else:
        def run(role,**extra):
            out=solve(actions,cases,budget_krw=solver_budget,primary=r['goal'],minimum_kg={s:v*1000 for s,v in r['minimum_tonnes'].items()},
                max_policies=2 if r['allow_mix'] else 1,minimize_cost=r['mode']=='min_cost',resource_limits=limits,**extra)
            trials.append(dict(role=role,outcome=out))
            return add(out['quantities'],role) if out['feasible'] else None
        best=run('fund_priority')
        for a in actions:run('single_'+a['id'],allowed={a['id']},min_policies=1)
        if r['allow_mix']:run('combination',min_policies=2)
    add([0,0],'no_additional_execution')
    missing=[] if fixed else [dict(id=a['id'],species=sorted(s for s in ({r['goal']}|set(r['minimum_tonnes'])) if any(a['effects_kg'][c].get(s) is None for c in cases))) for a in actions if a['capacity']!=0]
    missing=[a for a in missing if a['species']]
    diagnostic=None
    if not fixed and best is None and not missing and computational is not None:
        out=solve(actions,cases,budget_krw=solver_budget,primary=r['goal'],minimum_kg={},max_policies=2 if r['allow_mix'] else 1,resource_limits=limits)
        trials.append(dict(role='attainable_under_funds_without_target_claim',outcome=out))
        if out['feasible']:
            diagnostic=add(out['quantities'],'attainable_under_funds_without_target_claim')
            if diagnostic['constraint_flags']['targets']!='fail':raise ValueError('목표 충족 여부와 최적화 판정이 다릅니다. 수치 탐색을 다시 확인해야 합니다.')
    displayed=best if best is not None else diagnostic
    doc=dict(schema=1,kind='calendar_policy_assessment',model=VERSION,request=deepcopy(request),source_snapshot=deepcopy(material),unit_response=units,
        model_versions=dict(activity='monthly_calendar_activity_v1',reference_units='calendar_execution_units_v1',optimizer=OPTIMIZER_VERSION),
        candidates=plans,display_plan_id=None if displayed is None else displayed['id'],best_id=None if fixed or best is None else best['id'],diagnostic_plan_id=None if diagnostic is None else diagnostic['id'],trials=trials,unused_inputs=unused,
        resource_limits=limits,computational_public_cost_bound_krw=computational,actual_aggregate_public_budget_krw=r['budget_krw'],
        complete_menu_optimal=None if fixed else not missing,unassessed_actions=missing,
        status='fixed_execution' if fixed else 'conditional_design' if best else 'required_effect_unknown' if missing else 'infeasible_with_declared_funds',
        conditions=[*LIMITS,*material['profile']['limits'],
            '비교에서 제외한 정책의 계산 상한0은 관내 실제 적격 재고0을 뜻하지 않습니다.',
            '보일러 지원 단가는2025강남구 공개 참고표입니다. 현재 신청 가능한 사업·잔여 재원으로 확인되지 않았으며 신규 지자체 사업 설계의 명시 가정과 구분해야 합니다.',
            '차량·보일러 목적별 예산은 같은 공개 지원금·유지관리 예약액 비용 범위에 각각 적용하며 서로 전용하지 않습니다.' if limits else '목적별 한도를 적용하지 않는 사용자 시나리오입니다. 실제 재원 전용 권한을 검증한 결과가 아닙니다.',
            '총예산 미입력 시 후보별 재원·물량 한도로 계산하며, 계산용 총비용 경계는 실제 확보한 총예산이 아닙니다.',
            '지정 실행 대수는 재원 한도를 초과하더라도 그대로 표시하고 부족액을 별도로 계산합니다.',
            '같은 유효 열량을 공급하는 효율 비교이며 전국2025가정용 월별 이용과 균등 일별 이용을 대조합니다. 관내 계량기·순수 난방 수요·통계적 신뢰구간이 아닙니다.',
            '설치 준비 전 효과는0이며 지원예약액은 한 번 지출합니다. 미래 실제 잔여 재원·지원 적격 재고·분담표·전체 민간비용·전체 운영비·사회적 B/C는 검증 전입니다.',
            '입력 가스 단가는 같은 부피 단위의 일정 변동비 가정입니다. 고정료·세금·할인을 포함한 실제 고지서 절감액이 아닙니다.',
            '현재 재원으로 목표를 충족할 수 없으면 목표 미달 참고안을 별도로 표시할 수 있습니다. 이는 최소 필요 지원규모나 목표를 달성한 추천안이 아닙니다.'])
    doc['seal']=fingerprint(doc);return doc


def validate(doc):
    unsigned=deepcopy(doc);seal=unsigned.pop('seal',None)
    if seal!=fingerprint(unsigned) or doc.get('model')!=VERSION:raise ValueError('재원별 달력 평가 기록이 변경되었습니다.')
    if assess(doc['source_snapshot'],doc['request'])!=doc:raise ValueError('재원별 달력 평가의 재현 결과가 다릅니다.')
    return doc
