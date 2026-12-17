"""A common allocation problem for reference and locally specified projects."""
from math import fsum

from .allocation_catalog import options
from .joint_targets import validate, spend_limits, SITE_SECTORS, SECTORS
from .program_references import DIESEL, LOCAL_FACTORS
from .portfolio_optimizer import MAX_ACTIONS, solve
from clicomap.scenarios.emission_inventory import SPECIES


def _prepare(fields, bundle, needed):
    custom, _, floors, _ = validate(fields)
    if fields['scope'] not in ('public','allocation'):
        raise ValueError('지원금·직접 발주액의 비교 범위를 확인해 주세요.')
    rows, unavailable = options(fields, bundle)
    known = {row['name'] for row in rows}
    if known.intersection(custom) or len(rows)+len(custom)>MAX_ACTIONS:
        raise ValueError(f'새 사업에는 다른 이름을 붙여 주세요. 기본 후보 포함 최대 {MAX_ACTIONS}개입니다.')
    for item in custom.values():
        if any(k not in item for k in ('cost','capacity','unit')):
            raise ValueError(item['name']+'의 단위 비용과 실행 상한을 함께 알려주세요.')
        factor = fields['years'] if item.get('effect_basis')=='annual' else 1
        values = {s:v*factor for s,v in item['effects'].items() if v is not None}
        rows.append(dict(item, path='local', cost=int(item['cost']), capacity=int(item['capacity']),
                         effects=values, upper=values.copy(), period_factor=1, grant=fields['scope']=='public',
                         effect_basis='period', source='사용자 입력 · 원자료 미검증',
                         assumption=f'입력 계수 × {factor} · 다른 사업과 대상 중복 없음 가정'))
    lookup = {r['name']:r for r in rows}
    if set(floors)-lookup.keys():
        raise ValueError('필수 사업의 단가와 감축 근거를 먼저 알려주세요.')
    caps = fields.get('caps',{})
    if any(type(v) is not int or not 0<=v<=1_000_000
           for v in (*caps.values(),fields.get('diesel_cap',0))):
        raise ValueError('대상 물량 상한을 0~100만 사이 정수로 알려주세요.')
    for name, values in fields.get('unit_kg',{}).items():
        if name not in LOCAL_FACTORS or not set(values)<=set(SPECIES):
            raise ValueError('현장 감축량을 적용할 사업과 물질을 확인해 주세요.')
    for r in rows:
        name = r['name']
        gaps = []
        if r.get('condition'):
            gaps.append(r['condition'])
        if 'reference_capacity' in r:
            r['assumption'] += ' · 공개 규모는 비교 상한, 현지 잔여 물량 미확인'
            r['capacity'] = min(r['capacity'],max(0,spend_limits(fields)[1]//r['cost']))
        if name=='경유버스 저감장치' and fields['years']>3:
            gaps.append('3년 초과 장치 성능 근거 필요')
        if fields.get('only') and name not in fields['only'] and name not in custom:
            gaps.append('요청 범위 밖')
        if name in fields.get('exclude',[]):
            gaps.append('사용자 제외')
        if fields['scope']=='public' and not r['grant']:
            gaps.append('구매·발주 비용으로 지원금 범위 밖')
        missing = [s for s in needed if s not in r['effects']]
        if missing:
            gaps.append('·'.join(missing)+' 직접 감축계수 필요')
        if r['capacity'] is None:
            r['capacity'] = min(1_000_000,int(fields['budget']//r['cost']))
            r['assumption'] += ' · 현지 재고 미확인, 예산 내 조달 가정'
        if name in caps:
            r['capacity'] = min(r['capacity'],caps[name])
            r['assumption'] += f" · 사용자 상한 {caps[name]}{r['unit']}"
        if name in DIESEL and 'diesel_cap' in fields:
            r['assumption'] += f" · 조기폐차·DPF 합계 {fields['diesel_cap']}대 이하"
        if r['sector']=='industrial':
            r['capacity'] = min(r['capacity'],fields.get('industry_cap',2))
        r.update(gaps=gaps, floor=floors.get(name,0))
    return lookup, unavailable


def _plan(rows, fields, primary, targets, single=False):
    minimum, budget = spend_limits(fields)
    omitted = {k:v['gaps'] for k,v in rows.items() if v['gaps']}
    active = {k:r for k,r in rows.items() if k not in omitted}
    blocking = {k:v for k,v in omitted.items() if rows[k]['floor'] or not active}
    label = '단일 사업 기준' if single else ('최소 지출' if fields.get('least_cost') else primary+' 순감축 최대')
    plan = dict(label=label, primary=primary, applied_minima=targets, eligible=list(active),
                omitted=omitted, blocking=blocking, feasible=False)
    low = 0 if single else fields.get('min_count',0)
    high = min(len(active),1 if single else fields.get('max_count',len(active)))
    if not active or blocking or low>high or minimum>budget:
        return plan
    actions = [dict(id=k,capacity=r['capacity'],public_cost_krw=r['cost'],
                    effects_kg={case:{s:r[key].get(s) for s in SPECIES}
                                for case,key in [('low','effects'),('high','upper')]})
               for k,r in active.items()]
    constraints = {'industry':(fields.get('industry_cap',2),
                                {k:1 for k,r in active.items() if r['sector']=='industrial'})}
    if 'site_cap' in fields:
        constraints['sites'] = (fields['site_cap'],{k:1 for k,r in active.items() if _site(r)})
    if 'diesel_cap' in fields:
        constraints['diesel'] = (fields['diesel_cap'],{k:1 for k in DIESEL if k in active})
    choice = solve(actions, ['low','high'], primary=primary, budget_krw=budget,
                   minimum_spend_krw=minimum, minimum_kg=targets, min_policies=low, max_policies=high,
                   minimum_quantities={k:r['floor'] for k,r in active.items() if r['floor']},
                   resource_caps=constraints, minimize_cost=fields.get('least_cost',False))
    if not choice['feasible']:
        return plan
    qty = dict(zip(active,choice['quantities'],strict=True))
    effects = choice['effects_kg']
    # Reconstruct the displayed account independently of the solver.
    cost = sum(q*rows[k]['cost'] for k,q in qty.items())
    species = list(dict.fromkeys([primary,*targets]))
    totals = {s:fsum(q*rows[k]['effects'][s] for k,q in qty.items()) for s in species}
    if cost!=choice['public_cost_krw'] or any(totals[s]!=effects['low'][s] for s in species):
        raise ValueError('배분 결과와 개별 사업의 비용·감축량 합계가 다릅니다.')
    return dict(plan,feasible=True,quantities=qty,totals=totals,cost=cost,remaining=fields['budget']-cost,
                bounds=effects,site_count=sum(q for k,q in qty.items() if _site(rows[k])),
                industry_count=sum(q for k,q in qty.items() if rows[k]['sector']=='industrial'),
                margins={s:totals[s]-goal for s,goal in targets.items()},meets_goal=True)


def _site(row):
    return row['sector'] in SITE_SECTORS and row['unit']=='곳'


def individual_choices(fields, rows, species, targets):
    """Single-project comparators. Relax only the number of different actions."""
    minimum, budget = spend_limits(fields)
    mandatory = {name for name,r in rows.items() if r['floor']}
    choices = []
    for name,r in rows.items():
        if r['gaps'] or mandatory-{name} or fields.get('max_count')==0:
            continue
        cap = min(r['capacity'], budget//r['cost'])
        if _site(r):
            cap = min(cap, fields.get('site_cap',cap))
        if name in DIESEL:
            cap = min(cap, fields.get('diesel_cap',cap))
        if cap<max(1,r['floor']) or cap*r['cost']<minimum:
            continue
        if any(cap*r['effects'][p]<target for p,target in targets.items()):
            continue
        # Account for a minimum-cost question without changing its objective.
        if fields.get('least_cost'):
            lo = max(1,r['floor'])
            while lo<cap:
                mid = (lo+cap)//2
                if mid*r['cost']>=minimum and all(mid*r['effects'][p]>=t for p,t in targets.items()):
                    cap = mid
                else:
                    lo = mid+1
        for s in species:
            if r['effects'].get(s,0)>0:
                choices.append(dict(name=name, sector=SECTORS[r['sector']], quantity=cap, unit=r['unit'],
                                    cost=cap*r['cost'], species=s, low=cap*r['effects'][s],
                                    high=cap*r['upper'][s]))
    return choices


def preview(fields,bundle):
    _,targets,_,_ = validate(fields)
    rows,_ = _prepare(fields,bundle,list(targets))
    return individual_choices(fields, rows, SPECIES, targets)


def assess(fields,bundle):
    primary = fields['decision'].split(':')[1]
    _,targets,_,_ = validate(fields)
    if fields.get('least_cost') and not targets:
        raise ValueError('비용을 최소화하려면 달성할 물질별 감축량을 알려주세요.')
    species = list(dict.fromkeys([primary,*targets]))
    rows, unavailable = _prepare(fields,bundle,species)
    plans = [_plan(rows,fields,primary,targets,single) for single in (False,True)]
    review = []
    for p in bundle['paths']:
        related = [r for r in rows.values() if p['id']==r['path']]
        matched = [r['name'] for r in related if not r['gaps']]
        reason = unavailable.get(p['id'])
        if not reason and not matched:
            reason = (' · '.join(dict.fromkeys(g for r in related for g in r['gaps'])) or
                      ('직접 배출량과 합산 불가' if p['endpoint']!='emissions' else '같은 예산 범위의 단가·물량·직접 감축량 필요'))
        if matched and reason:
            matched.append(reason)
        review.append({'분야':p['sector'],'정책 경로':p['name'],'산정 후보 또는 보류 사유':', '.join(matched) or reason,
                       '현장 확인 항목':p['needs']})
    result = dict(rows=rows,plans=plans,targets=targets,decision=fields['decision'],species=species,
                  review=review,questions=[],plan_evidence=True,status='partial')
    if not bundle.get('legacy'):
        choices = individual_choices(fields, rows, [primary], targets)
        result['alternatives'] = sorted(choices, key=lambda a:(a['cost'],-a['low'])
                                        if fields.get('least_cost') else (-a['low'],a['cost']))
    return result
