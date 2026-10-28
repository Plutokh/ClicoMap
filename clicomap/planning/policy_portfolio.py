"""Replayable municipal support-budget alternatives and integer portfolios."""
from copy import deepcopy
from datetime import date
import math
import re

from .documents import fingerprint
from .portfolio_optimizer import solve,VERSION as OPTIMIZER_VERSION
from .portfolio_units import build,window,VERSION as UNIT_VERSION
from clicomap.scenarios.emission_inventory import SPECIES

VERSION='municipal_policy_portfolio_v1'
KEYS={'question','region','region_name','start','years','budget_krw','goal','mode','minimum_tonnes',
      'allow_mix','bus_capacity','boiler_capacity','daily_km','speed_kmh','vehicle_month','annual_gas_m3',
      'reference_efficiency','lead_days','confirmed','budget_scope'}
LIMITS=[
 '공개 단가·계수와 확인한 대용·가정 안에서의 예비 대안입니다. 선정 제품·관내 대상·시공능력·실제 집행 효과를 검증한 실행 확정안이 아닙니다.',
 '예산은 국비·시도비·구비를 나누지 않은 공공지원액과 표시된 유지관리 지원예약액입니다. 지자체 자체재원 부담액·사회적 총비용·B/C로 해석하지 않습니다.',
 '차량 장치의 묶음 유지관리 지원액은 한 번 예약합니다. 실제 정산·전체 운영비·집행 인건비·추가 검사비와 보일러 가구의 유지비는 이 예산 경계에 미확보입니다.',
 '차량은2025 시도 주행거리 전용·명시 속도·제작군·인증시험 기준 시나리오입니다. 해당 구의 실제 버스 VKT·장착 적합성·효율 지속성능이 관측된 것은 아닙니다.',
 '차량 감축은 지원 대상 차량의 열간 배기관 귀속분으로 역외 운행이 포함될 수 있습니다. 지역 내 도로 순감축·상류 배출·재비산 효과는 별도입니다.',
 '보일러는 일반형/콘덴싱 신제품 실험 평균과 동일 열서비스 연료량 가정입니다. 노후 주택의 실제 교체 전후 성능이나 응축성 PM까지 검증한 결과가 아닙니다.',
 'PM2.5·PM10은 중첩 입경이며 물질별 톤수를 더하지 않습니다. NH3 slip·SOx·VOC·BC 등 미평가 효과를0으로 채우거나 제약 충족에 사용하지 않습니다.',
 '최소/최대 값은 명시한 경우들 사이의 범위이며 통계적 신뢰구간이 아닙니다. 농도·노출·건강 편익과2차 생성은 연결되지 않았습니다.',
 '탐색 결과는 연결한 두 정책과 입력된 물량·기간 안의 정수 최적해입니다. 전 정책·전 지역의 전역 최적해 또는 예타 인증을 뜻하지 않습니다.',
]


def _validate(r):
    if not isinstance(r,dict) or set(r)!=KEYS:raise ValueError('실행 정책 비교의 입력 형식을 확인하세요.')
    if r['confirmed'] is not True or r['budget_scope']!='public_support_reserve':
        raise ValueError('공공지원 예산 범위와 자료·가정을 확인하세요.')
    for k in ('question','region_name'):
        if not isinstance(r[k],str) or not r[k].strip() or len(r[k])>4000:raise ValueError('정책 질문과 대상 지역을 확인하세요.')
    if not isinstance(r['region'],str) or not re.fullmatch(r'\d{5}',r['region']):raise ValueError('대상 시군구를 확인하세요.')
    if type(r['years']) is not int or not 1<=r['years']<=3:raise ValueError('현재 장치 근거의 평가기간은1~3년입니다.')
    if type(r['lead_days']) is not int or not 0<=r['lead_days']<=366:raise ValueError('설치 준비기간은0~366일 정수로 알려주세요.')
    if type(r['budget_krw']) is not int or not 0<=r['budget_krw']<=1_000_000_000_000:
        raise ValueError('예산은0~1조원의 정수 원화 금액입니다.')
    if r['goal'] not in ('NOx','PM2.5','CO','PM10','tradeoffs') or r['mode'] not in ('max_reduction','min_cost'):
        raise ValueError('NOx·직접 PM2.5의 우선순위 또는 최소비용 목표를 확인하세요.')
    if type(r['allow_mix']) is not bool:raise ValueError('단일 정책·조합 허용 여부를 확인하세요.')
    for key in ('bus_capacity','boiler_capacity'):
        if r[key] is not None and (type(r[key]) is not int or not 0<=r[key]<=1_000_000):raise ValueError('지원·시공 가능 대수는0~100만대 정수입니다.')
    minima=r['minimum_tonnes']
    if not isinstance(minima,dict) or set(minima)-set(SPECIES):raise ValueError('물질별 목표를 확인하세요.')
    for v in minima.values():
        if type(v) not in (int,float) or not math.isfinite(v) or not 0<=v<=1e9:raise ValueError('물질별 최소 순감축량은 유한한 비음수 톤입니다.')
    if r['mode']=='min_cost' and not minima:raise ValueError('최소비용 비교에는 달성할 물질별 감축 목표가 필요합니다.')
    if r['mode']=='min_cost' and r['goal']=='tradeoffs':raise ValueError('최소비용은 우선 물질과 달성할 목표를 정해 검토하세요. 대표 절충안은 예산 내 최대 효과 비교로 선택할 수 있습니다.')
    first,_=window(r)
    if not 2025<=first.year<=2100:raise ValueError('평가 시작연도는2025년 이후로 알려주세요.')


def assess(material,request):
    r=deepcopy(request);_validate(r)
    catalog=material['catalog'];units=build(catalog,r);actions=units['actions']
    cases=[s['id'] for s in units['scenarios']];nominal=cases[len(cases)//2]
    thresholds={s:float(v)*1000 for s,v in r['minimum_tonnes'].items()}
    if set(thresholds)&set(units['unsupported']):
        raise ValueError('이 실행 정책의 '+', '.join(sorted(set(thresholds)&set(units['unsupported'])))+' 목표는 근거가 없어 검증할 수 없습니다. 해당 조건을 보완하거나 연결한 물질로 검토하세요.')
    pools={a['pool']:a['capacity'] for a in actions};plans=[];trials=[]
    def record(outcome,role):
        trials.append(dict(role=role,feasible=outcome['feasible'],excluded=outcome.get('excluded',[])))
        if not outcome['feasible']:return None
        q=outcome['quantities'];existing=next((p for p in plans if p['quantities']==q),None)
        if existing is not None:
            if role not in existing['roles']:existing['roles'].append(role)
            return existing['id']
        used=[a for a,n in zip(actions,q) if n]
        name='추가 실행 없음' if not used else ' + '.join(a['name']+' '+str(n)+'대' for a,n in zip(actions,q) if n)
        effects={case:{s:outcome['effects_kg'][case].get(s) for s in SPECIES} for case in cases}
        # Retain supported components even when a portfolio total is unknown.
        # These subtotals are neither full-policy effects nor lower bounds.
        components={s:dict(known_by_case_kg={c:math.fsum(n*a['effects_kg'][c][s] for a,n in zip(actions,q)
                if n and a['effects_kg'][c].get(s) is not None) for c in cases},
            unknown_actions=[a['id'] for a,n in zip(actions,q) if n and any(a['effects_kg'][c].get(s) is None for c in cases)],
            known_actions=[a['id'] for a,n in zip(actions,q) if n and all(a['effects_kg'][c].get(s) is not None for c in cases)]) for s in SPECIES}
        worst={s:None if any(effects[c][s] is None for c in cases) else min(effects[c][s] for c in cases)/1000 for s in SPECIES}
        best={s:None if any(effects[c][s] is None for c in cases) else max(effects[c][s] for c in cases)/1000 for s in SPECIES}
        p=dict(id='plan_'+fingerprint(q)[:10],name=name,roles=[role],quantities=q,
            kind='baseline' if not used else 'single' if len(used)==1 else 'combination',
            public_cost_krw=outcome['public_cost_krw'],remaining_budget_krw=r['budget_krw']-outcome['public_cost_krw'],
            reductions={s:None if effects[nominal][s] is None else effects[nominal][s]/1000 for s in SPECIES},
            minimum_reductions=worst,maximum_reductions=best,
            scenario_effects_kg=effects,component_evidence=components,feasible=True,eligibility_verified=False,
            physical_effect_validated=False,assessed_species=[s for s in SPECIES if worst[s] is not None],
            increases=[s for s,v in worst.items() if v is not None and v<0],
            conditional_public_cost_per_tonne={s:None if worst[s] is None or worst[s]<=0 else outcome['public_cost_krw']/worst[s] for s in SPECIES})
        plans.append(p);return p['id']
    def run(primary,role,*,allowed=None,min_count=0,max_count=None,extra=None,min_cost=False):
        target=thresholds| (extra or {})
        return record(solve(actions,cases,budget_krw=r['budget_krw'],primary=primary,
            minimum_kg=target,pool_caps=pools,max_policies=max_count if max_count is not None else (2 if r['allow_mix'] else 1),
            min_policies=min_count,allowed=allowed,minimize_cost=min_cost),role)
    primary='NOx' if r['goal']=='tradeoffs' else r['goal']
    best_ids=[]
    winner=run(primary,'NOx 우선' if r['goal']=='tradeoffs' else '현재 목표 우선안',min_cost=r['mode']=='min_cost')
    if winner and r['goal']!='tradeoffs':best_ids=[winner]
    for action in actions:
        run(primary,'단일 정책 · '+action['name'],allowed={action['id']},min_count=1,max_count=1,min_cost=r['mode']=='min_cost')
    if r['allow_mix']:
        run(primary,'복합 실행 참고안',min_count=2,min_cost=r['mode']=='min_cost')
    if r['goal']=='tradeoffs':
        pm_id=run('PM2.5','직접 PM2.5 우선')
        if pm_id:
            max_pm=next(p for p in plans if p['id']==pm_id)['minimum_reductions']['PM2.5']*1000
            for share in (.25,.5,.75):
                if max_pm>0:
                    run('NOx',f'직접 PM2.5 목표 {share:.0%} 구간',extra={'PM2.5':max(thresholds.get('PM2.5',0),max_pm*share)})
    baseline_pass=all(v==0 for v in thresholds.values())
    if not any(p['kind']=='baseline' for p in plans):
        baseline=dict(feasible=True,quantities=[0]*len(actions),public_cost_krw=0,
            effects_kg={c:{s:0. for s in SPECIES} for c in cases},excluded=[])
        bid=record(baseline,'추가 실행 없음 · 비교 기준')
        # Baseline arithmetic is explicit; feasibility still obeys the user targets.
        b=next(p for p in plans if p['id']==bid);b['feasible']=baseline_pass
        trials[-1]['feasible']=baseline_pass
    if winner is None and r['goal']!='tradeoffs':best_ids=[]
    dominated=[]
    comparable=[p for p in plans if p['feasible'] and p['minimum_reductions']['NOx'] is not None and p['minimum_reductions']['PM2.5'] is not None]
    for p in comparable:
        if any(o['id']!=p['id'] and o['public_cost_krw']<=p['public_cost_krw']
            and all(o['minimum_reductions'][s]>=p['minimum_reductions'][s] for s in ('NOx','PM2.5'))
            and (o['public_cost_krw']<p['public_cost_krw'] or any(o['minimum_reductions'][s]>p['minimum_reductions'][s] for s in ('NOx','PM2.5'))) for o in comparable):dominated.append(p['id'])
    doc=dict(schema=1,kind='municipal_policy_portfolio',model=VERSION,request=r,
        unit_response=units,candidates=plans,best_ids=best_ids,primary_pollutant=primary,
        representative_nondominated_ids=[p['id'] for p in comparable if p['id'] not in dominated],
        comparison_trials=trials,source_snapshot=deepcopy(material),
        versions=dict(model=VERSION,units=UNIT_VERSION,optimizer=OPTIMIZER_VERSION,**material['versions']),
        assessment_boundary='지자체 지원 대상 차량·가구의 직접 배출 귀속과 공공지원 예약액. 지역 내 농도/순배출·역외 전이·사회적 편익과 별도',
        conditions=[*LIMITS,*catalog['notes']],policy_effect_validated=False,
        ambient_concentration=None,health_benefit=None,social_benefit_cost_ratio=None)
    doc['seal']=fingerprint(doc)
    return doc


def validate(doc):
    unsigned=deepcopy(doc);seal=unsigned.pop('seal',None)
    if fingerprint(unsigned)!=seal or doc.get('model')!=VERSION:raise ValueError('정책 조합 기록이 변경되었습니다.')
    if assess(doc['source_snapshot'],doc['request'])!=doc:raise ValueError('실행량·조합·비용·효과가 저장된 근거의 재계산과 다릅니다.')
    return doc
