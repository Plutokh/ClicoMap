"""Minimum support requirements, with optional fiscal ceiling and explicit stock gaps."""
from copy import deepcopy
from .documents import fingerprint
from .policy_portfolio import KEYS as PORTFOLIO_KEYS,LIMITS
from .portfolio_units import build,VERSION as UNIT_VERSION
from .fixed_policy import _validate as validate_physical_request
from .support_requirements_optimizer import requirements,VERSION as OPTIMIZER_VERSION
from clicomap.scenarios.emission_inventory import SPECIES

VERSION='minimum_support_requirements_v1'
KEYS=PORTFOLIO_KEYS


def _validate(r):
    if not isinstance(r,dict) or set(r)!=KEYS:raise ValueError('필요 지원규모 산정의 입력 형식을 확인하세요.')
    if r['mode']!='min_cost' or r['goal'] not in SPECIES:raise ValueError('우선 물질과 최소 지원규모 목적을 확인하세요.')
    if not r['minimum_tonnes']:raise ValueError('필요 지원규모에는 달성할 물질별 목표가 필요합니다.')
    check={**r,'mode':'fixed_effect','bus_quantity':0,'boiler_quantity':0}
    validate_physical_request(check)


def unit_response(material,request):
    """Read-only unit preview, without asserting user confirmation or stock."""
    r=deepcopy(request)
    bridge=deepcopy(r);bridge['budget_krw']=0
    # These zeroes only stop build() deriving capacity from a fiscal budget.
    # All per-unit responses are independent of quantity. Restore the declared
    # None/actual capacity on each action below; None is never measured stock.
    bridge.update(bus_capacity=0,boiler_capacity=0)
    units=build(material['catalog'],bridge)
    for action,key in zip(units['actions'],('bus_capacity','boiler_capacity')):
        action['capacity']=r[key]
        action['capacity_basis']=('필요 대수를 역산하는 수학적 설계 범위 · 관내 적격 재고·시공 상한 미확보' if r[key] is None else
            '사용자가 제시한 지원·시공 상한 · 현장 및 법적 적격성 검증 전')
    return units


def assess(material,request):
    r=deepcopy(request);_validate(r)
    units=unit_response(material,r)
    cases=[c['id'] for c in units['scenarios']]
    out=requirements(units['actions'],cases,primary=r['goal'],minimum_kg={s:v*1000 for s,v in r['minimum_tonnes'].items()},
        allow_mix=r['allow_mix'],budget_limit=r['budget_krw'])
    best=out['best'];nominal=cases[len(cases)//2]
    plans=[]
    for index,trial in enumerate(out['trials']):
        if not trial['feasible']:continue
        q=trial['quantities'];used=[(a,n) for a,n in zip(units['actions'],q) if n]
        if any(p['quantities']==q for p in plans):continue
        low={s:None if any(trial['effects_kg'][c].get(s) is None for c in cases) else min(trial['effects_kg'][c][s] for c in cases)/1000 for s in SPECIES}
        high={s:None if any(trial['effects_kg'][c].get(s) is None for c in cases) else max(trial['effects_kg'][c][s] for c in cases)/1000 for s in SPECIES}
        plans.append(dict(id='requirements_'+fingerprint(q)[:10],quantities=q,
            kind='combination' if len(used)>1 else 'single',
            name=' + '.join(a['name']+' '+str(n)+'대' for a,n in used),public_cost_krw=trial['public_cost_krw'],
            reductions={s:None if trial['effects_kg'][nominal].get(s) is None else trial['effects_kg'][nominal][s]/1000 for s in SPECIES},
            minimum_reductions=low,maximum_reductions=high,scenario_effects_kg=trial['effects_kg'],
            budget_limit_pass=trial['budget_limit_pass'],inventory_verified=False,physical_effect_validated=False,
            mathematical_targets_met=True,computational_cost_bound_krw=trial['computational_cost_bound_krw']))
    if best and not any(best['quantities']):
        plans.append(dict(id='requirements_baseline',quantities=best['quantities'],kind='baseline',name='추가 실행 없음',public_cost_krw=0,
            reductions={s:0. for s in SPECIES},minimum_reductions={s:0. for s in SPECIES},maximum_reductions={s:0. for s in SPECIES},
            scenario_effects_kg={c:{s:0. for s in SPECIES} for c in cases},budget_limit_pass=best['budget_limit_pass'],inventory_verified=False,
            physical_effect_validated=False,mathematical_targets_met=True,computational_cost_bound_krw=0))
    chosen=next((p for p in plans if best and p['quantities']==best['quantities']),None)
    status='conditional_design_requirement' if chosen else 'required_effect_unknown' if out['excluded'] else 'infeasible_with_declared_bounds'
    conditions=[*LIMITS,
        '이 결과는 연결한 계수·기술·지원표로 목표 달성에 필요한 대수와 지원예약액을 역산한 설계 시나리오입니다. 관내 적격 재고·실제 보조금 집행·시공 가능성의 확인과 구분합니다.',
        '예산 상한은 선택 사항입니다. 최적화 내부의 유한 비용 경계는 먼저 찾은 가능안으로 만든 계산용 값이며 사용자가 입력한 예산이나 관내 가용 재고가 아닙니다.',
        '기본 차량 제작군은2005-06입니다. 현행 사업용 버스 차령·등록·장착 적합성·잔여 운행기간에 맞는 현장 재고인지 미확보이며, 계산된 필요 대수를 실제 지원 가능한 버스로 표시하지 않습니다.',
        '목적·제약 물질의 효과가 없는 후보는 배제해 알려진 후보만 비교합니다. 배제한 후보가 있으면 원래 전체 후보의 최저 비용을 검증한 것으로 해석하지 않습니다.']
    if chosen and r['budget_krw'] is not None and not chosen['budget_limit_pass']:
        conditions.append('산정된 최소 지원예약액은 입력 예산을 초과합니다. 목표를 만족하는 안을 예산에 맞춰 축소하거나 필요 예산을 미산출로 숨기지 않습니다.')
    doc=dict(model=VERSION,request=r,source_snapshot=deepcopy(material),unit_response=units,
        model_versions=dict(units=UNIT_VERSION,optimizer=OPTIMIZER_VERSION),status=status,candidates=plans,
        best_id=None if chosen is None else chosen['id'],solver_outcome=out,conditions=conditions,
        budget_gap_krw=None if chosen is None or r['budget_krw'] is None else max(0,chosen['public_cost_krw']-r['budget_krw']))
    doc['seal']=fingerprint(doc)
    return doc


def validate(doc):
    unsigned=deepcopy(doc);seal=unsigned.pop('seal',None)
    if fingerprint(unsigned)!=seal or doc.get('model')!=VERSION:raise ValueError('필요 지원규모 기록이 변경되었습니다.')
    if assess(doc['source_snapshot'],doc['request'])!=doc:raise ValueError('필요 지원규모의 입력·자료·재계산 결과가 다릅니다.')
    return doc
