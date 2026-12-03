"""Explicit-date policy effects, support allocation and required funding; independent of v1 records."""
from copy import deepcopy
from datetime import date
import math
import pandas as pd
from clicomap.planning.documents import fingerprint
from clicomap.planning.fixed_policy import _validate as physical_validation
from clicomap.planning.policy_portfolio import KEYS as OLD_KEYS,LIMITS
from clicomap.planning.portfolio_optimizer import solve
from clicomap.planning.support_requirements_optimizer import requirements
from clicomap.scenarios.emission_inventory import SPECIES
from .calendar_execution_units import build as calendar_units
from .calendar_activity import VERSION as ACTIVITY_VERSION
from .portfolio_units import VERSION as REFERENCE_UNIT_VERSION
from .support_requirements_optimizer import VERSION as REQUIREMENTS_VERSION

VERSION='calendar_execution_policy_v1'
KEYS=(OLD_KEYS-{'years'})|{'end','lead_months','bus_quantity','boiler_quantity','gas_price_krw_m3'}


def _validate(r):
    if not isinstance(r,dict) or set(r)!=KEYS:raise ValueError('달력 기반 평가의 입력 항목을 확인하세요.')
    if r['mode'] not in ('fixed_effect','max_reduction','min_cost'):raise ValueError('효과 계산·예산 내 최대 감축·목표의 최소 지원규모 중 선택하세요.')
    if any(not isinstance(r[key],str) for key in ('start','end')):raise ValueError('시작·종료일은 YYYY-MM-DD 형식입니다.')
    first=date.fromisoformat(r['start']);last=date.fromisoformat(r['end'])
    if first.isoformat()!=r['start'] or last.isoformat()!=r['end'] or not first<=last<(pd.Timestamp(first)+pd.DateOffset(years=3)).date():
        raise ValueError('평가창은 시작일 이후의 양수 기간이며 최대3년입니다.')
    if r['lead_months'] is not None:
        if r['lead_days'] is not None or type(r['lead_months']) is not int or not 0<=r['lead_months']<=12:raise ValueError('설치 준비기간은0~12달력 개월 또는0~366일 중 한 단위로 알려주세요.')
        lead=((pd.Timestamp(first)+pd.DateOffset(months=r['lead_months'])).date()-first).days
    else:lead=r['lead_days']
    fixed=r['mode']=='fixed_effect'
    if not fixed and (r['bus_quantity'] is not None or r['boiler_quantity'] is not None):raise ValueError('고정 실행량을 최적화 상한으로 바꾸지 않습니다. 실행량과 상한을 구분하세요.')
    check={k:deepcopy(r[k]) for k in OLD_KEYS if k!='years'}|dict(years=1,mode='fixed_effect',lead_days=lead,
        bus_quantity=r['bus_quantity'] if fixed else 0,boiler_quantity=r['boiler_quantity'] if fixed else 0)
    physical_validation(check)
    if not fixed and r['goal'] not in SPECIES:raise ValueError('최적화의 우선 물질을 알려주세요. 물질별 질량을 임의로 합산하지 않습니다.')
    if r['mode']=='max_reduction' and r['budget_krw'] is None:raise ValueError('최대 감축 배분에는 예산 한도가 필요합니다.')
    if r['mode']=='min_cost' and not r['minimum_tonnes']:raise ValueError('최소 지원규모에는 물질별 목표가 필요합니다.')
    price=r['gas_price_krw_m3']
    if price is not None and (type(price) not in (int,float) or not math.isfinite(price) or not 0<=price<=1_000_000):raise ValueError('가스 변동단가는 같은 부피 단위의0~100만원/m³로 알려주세요.')
    return lead


def _plan(q,r,units,role,*,gas_rate=None):
    used=[(a,n) for a,n in zip(units['actions'],q) if n];cases=[c['id'] for c in units['scenarios']]
    effects={c:{s:None if any(a['effects_kg'][c][s] is None for a,n in used) else math.fsum(n*a['effects_kg'][c][s] for a,n in used) for s in SPECIES} for c in cases}
    low={s:None if any(effects[c][s] is None for c in cases) else min(effects[c][s] for c in cases)/1000 for s in SPECIES}
    high={s:None if any(effects[c][s] is None for c in cases) else max(effects[c][s] for c in cases)/1000 for s in SPECIES}
    components={s:dict(known_by_case_kg={c:math.fsum(n*a['effects_kg'][c][s] for a,n in used if a['effects_kg'][c][s] is not None) for c in cases},
        known_actions=[a['id'] for a,n in used if all(a['effects_kg'][c][s] is not None for c in cases)],
        unknown_actions=[a['id'] for a,n in used if any(a['effects_kg'][c][s] is None for c in cases)]) for s in SPECIES}
    cost=sum(a['public_cost_krw']*n for a,n in zip(units['actions'],q));budget=r['budget_krw']
    flags=dict(budget='not_set' if budget is None else 'pass' if cost<=budget else 'fail',
        quantity='fail' if any(r[key] is not None and n>r[key] for key,n in zip(('bus_capacity','boiler_capacity'),q)) else 'not_set' if all(r[key] is None for key in ('bus_capacity','boiler_capacity')) else 'pass',
        mix='pass' if r['allow_mix'] or len(used)<=1 else 'fail',
        targets='not_set' if not r['minimum_tonnes'] else 'unknown' if any(low[s] is None for s in r['minimum_tonnes']) else 'pass' if all(low[s]>=target-64*math.ulp(max(abs(low[s]),abs(target))) for s,target in r['minimum_tonnes'].items()) else 'fail')
    energy={}
    for shape,key,monthly_key in [('national_monthly','seasonal_gas_m3','seasonal_reference_gas_m3'),
                                  ('uniform_daily','uniform_gas_m3','uniform_reference_gas_m3')]:
        base=q[1]*units['calendar'][key];post=base*units['resolved']['reference_efficiency']/units['resolved']['policy_efficiency'];saved=base-post
        energy[shape]=dict(reference_gas_m3=base,policy_gas_m3=post,gas_reduction_m3=saved,
            variable_cost_reduction_krw=0. if saved==0 else None if r['gas_price_krw_m3'] is None else saved*r['gas_price_krw_m3'],
            price_basis='미입력' if r['gas_price_krw_m3'] is None else '사용자 가정의 일치 부피 단위 일정 변동단가; 고정료·세금·할인·전력·설비 유지비 제외')
        if q[1] and gas_rate is not None and r['gas_price_krw_m3'] is None:
            energy[shape]['price_basis']=gas_rate['basis']
            if gas_rate.get('monthly_heat'):
                monthly = []
                eff = units['resolved']['reference_efficiency']/units['resolved']['policy_efficiency']
                for row in units['monthly_unit_activity']:
                    month = f"{row['year']}-{row['month']:02d}"
                    reference = row[monthly_key]*q[1]
                    reduction = reference-reference*eff
                    heat = gas_rate['monthly_heat'][month]
                    price = gas_rate['krw_per_mj']
                    monthly.append(dict(month=month,reduction_nm3=reduction,gross_mj_nm3=heat,
                                        rate_krw_mj=price,savings_krw=reduction*heat*price))
                energy[shape].update(monthly_costs=monthly,
                                     variable_cost_reduction_krw=math.fsum(row['savings_krw'] for row in monthly))
            else:
                energy[shape]['variable_cost_reduction_range_krw']=sorted(saved*rate for rate in gas_rate['krw_per_nm3_range'])
    return dict(id='calendar_'+fingerprint(q)[:10],quantities=list(q),roles=[role],energy_by_shape=energy,
        name='추가 실행 없음' if not used else ' + '.join(a['name']+' '+str(n)+'대' for a,n in used),
        kind='baseline' if not used else 'single' if len(used)==1 else 'combination',
        public_cost_krw=cost,budget_gap_krw=None if budget is None else max(0,cost-budget),constraint_flags=flags,
        scenario_effects_kg=effects,minimum_reductions=low,maximum_reductions=high,component_evidence=components,
        assessed_species=[s for s in SPECIES if low[s] is not None],increases=[s for s in SPECIES if low[s] is not None and low[s]<0],
        conditional_constraints_satisfied=False if 'fail' in flags.values() else None if 'unknown' in flags.values() else True,
        inventory_verified=False,eligibility_verified=False,physical_effect_validated=False)


def unit_response(material,request):
    """Resolve the same physical responses for preflight and the sealed assessment."""
    r=deepcopy(request);lead=_validate(r);fixed=r['mode']=='fixed_effect'
    bridge={k:deepcopy(v) for k,v in r.items() if k not in ('lead_months','bus_quantity','boiler_quantity','gas_price_krw_m3')};bridge['lead_days']=lead
    if r['mode']=='min_cost':bridge['budget_krw']=None
    unused=[]
    if fixed:
        for key,q in zip(('bus_capacity','boiler_capacity'),(r['bus_quantity'],r['boiler_quantity'])):
            bridge[key]=q if r[key] is None else r[key]
        for q,fields in [(r['bus_quantity'],('daily_km','speed_kmh','vehicle_month')),(r['boiler_quantity'],('annual_gas_m3','reference_efficiency'))]:
            if q==0:
                for k in fields:
                    if bridge[k] is not None:unused.append(dict(field=k,value=deepcopy(bridge[k])))
                    bridge[k]=None
    return calendar_units(material['catalog'],bridge,material['profile']),unused


def assess(material,request):
    r=deepcopy(request);units,unused=unit_response(material,r);fixed=r['mode']=='fixed_effect';cases=[c['id'] for c in units['scenarios']]
    plans=[];trials=[];best=None
    def add(q,role):
        existing=next((p for p in plans if p['quantities']==q),None)
        if existing:
            if role not in existing['roles']:existing['roles'].append(role)
            return existing
        p=_plan(q,r,units,role,gas_rate=material.get('public_gas_rate'));plans.append(p);return p
    if fixed:
        best=add([r['bus_quantity'],r['boiler_quantity']],'requested_execution')
    elif r['mode']=='min_cost':
        out=requirements(units['actions'],cases,primary=r['goal'],minimum_kg={s:t*1000 for s,t in r['minimum_tonnes'].items()},allow_mix=r['allow_mix'],budget_limit=r['budget_krw'])
        trials=[dict(role='required_support',outcome=out)]
        for trial in out['trials']:
            if trial['feasible']:add(trial['quantities'],'required_support_subset')
        if out['best']:best=add(out['best']['quantities'],'minimum_required_support')
    else:
        def run(role,**extra):
            out=solve(units['actions'],cases,budget_krw=r['budget_krw'],primary=r['goal'],minimum_kg={s:t*1000 for s,t in r['minimum_tonnes'].items()},max_policies=2 if r['allow_mix'] else 1,**extra)
            trials.append(dict(role=role,outcome=out))
            return add(out['quantities'],role) if out['feasible'] else None
        best=run('budget_priority')
        for a in units['actions']:run('single_'+a['id'],allowed={a['id']},min_policies=1)
        if r['allow_mix']:run('combination',min_policies=2)
    add([0,0],'no_additional_execution')
    missing_actions=[dict(id=a['id'],species=sorted(s for s in ({r['goal']}|set(r['minimum_tonnes'])) if any(a['effects_kg'][c].get(s) is None for c in cases))) for a in units['actions'] if a['capacity']!=0] if not fixed else []
    missing_actions=[a for a in missing_actions if a['species']];unknown=bool(missing_actions)
    doc=dict(schema=1,kind='calendar_policy_assessment',model=VERSION,request=r,source_snapshot=deepcopy(material),unit_response=units,candidates=plans,
        model_versions=dict(activity=ACTIVITY_VERSION,reference_units=REFERENCE_UNIT_VERSION,requirements=REQUIREMENTS_VERSION),
        display_plan_id=None if best is None else best['id'],best_id=None if fixed or best is None else best['id'],
        status='fixed_execution' if fixed else 'conditional_design' if best else 'required_effect_unknown' if unknown else 'infeasible_with_declared_bounds',
        complete_menu_optimal=None if fixed else not unknown,unassessed_actions=missing_actions,
        trials=trials,unused_inputs=unused,
        conditions=[*LIMITS,'평가창은 실제 날짜와 달력으로 계산. 연간 결과를 기간 비율로 나누지 않음.',
            '국내2025전국 가정용 도시가스 월별 에너지 비중과 일별 균등 연료 사용을 별도 경우로 대조. 지역 실측·통계적 하한/상한 아님. 월별 발열량/부피 환산이 같다는 대용 가정.',
            '기기 지원금과 묶음 유지관리 예약액은 한 번 반영. 평가기간이6개월이어도 절반으로 나누지 않음. 평가창 밖 의무운행·자산수명·전체 운영비·사회적 B/C는 별도.',
            '설치 준비 완료 전 효과는0. 지원 적격 재고·현재 공고 잔여물량은 미검증.',
            '연료 절감량은 같은 유효 열량의 효율 비교입니다. 가스 변동단가를 입력하면 해당 부피 단위가 일치한다는 사용자 가정 아래 연료 변동비만 별도 환산합니다. 지원예산과 상계하거나 전체 운영비·순편익·사회적 B/C로 표시하지 않습니다.',
            *material['profile']['limits']])
    doc['seal']=fingerprint(doc);return doc


def validate(doc):
    unsigned=deepcopy(doc);seal=unsigned.pop('seal',None)
    if seal!=fingerprint(unsigned) or doc.get('model')!=VERSION:raise ValueError('달력 기반 정책 계산 기록이 변경되었습니다.')
    if assess(doc['source_snapshot'],doc['request'])!=doc:raise ValueError('달력 기반 정책의 입력·자료·재계산 결과가 다릅니다.')
    return doc
