"""Finite long-term EV/industry grid with declared period-total public costs."""
from copy import deepcopy
from itertools import product
import math
import numpy as np
import pandas as pd
from .drafts import evaluation_window,active_reference
from .documents import fingerprint
from .policy_actions import make_action,missing_baseline
from clicomap.scenarios.regional import POLICY_SECTORS,POLLUTANTS,PolicyScenario
from clicomap.scenarios.assessment import ReferencePathway

KINDS={'ev_transition':'전기차 전환','industrial_control':'산업 저감시설'}
GRID=(0.,25.,50.,75.,100.)


def scope(draft):
    return {key:deepcopy(draft[key]) for key in ('region','project_kind','pollutant','base_year','year','end_year','activity','factor','reference_mode','plans') if key!='plans'} | {'reference':deepcopy(active_reference(draft))}


def source_hash(draft,capss,config,versions):
    sectors={sector for kind in config.get('kinds',[]) for sector in POLICY_SECTORS[kind]}
    stock=capss.loc[capss.sgg_code.eq(draft['region'])&capss.year.eq(draft['base_year'])&capss.sector.isin(sectors),
        ['sgg_code','year','sector',POLLUTANTS[draft['pollutant']]]]
    return fingerprint(dict(scope=scope(draft),input=config,inventory=stock.to_dict('records'),versions=versions))


def explore(draft,capss,config,versions=None):
    if draft.get('project_kind')!='long_term' or draft['workflow']!='emissions':raise ValueError('장기 계획에서 사용할 수 있습니다.')
    if active_reference(draft):raise ValueError('현재 장기 탐색은 추가 대책 없음 기준을 지원합니다. 예정 계획이 있으면 정책 비교에서 검토하세요.')
    kinds=config.get('kinds',[])
    if not kinds or len(set(kinds))!=len(kinds) or not set(kinds)<=set(KINDS):raise ValueError('탐색할 대책을 선택하세요.')
    budget=config.get('budget');costs=config.get('full_costs',{})
    for value in [budget,*(costs.get(k) for k in kinds)]:
        if isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(value) or not 0<=value<=1e12:
            raise ValueError('예산과 선택한 정책의 기간 전체 공공 지출을 입력하세요. 확인한 무비용 항목만 0을 입력하세요.')
    if not isinstance(config.get('source'),str) or not config['source'].strip():raise ValueError('비용 근거 또는 명시적 가정을 기록하세요.')
    start,end=evaluation_window(draft);days=pd.date_range(start,end)
    if not draft['base_year']<days.year.min()<=days.year.max()<=draft['base_year']+5:raise ValueError('배출 기준연도 이후 5년 이내의 평가기간을 선택하세요.')
    pathway=ReferencePathway(draft['activity'],draft['factor'])
    stock=capss.loc[capss.sgg_code.eq(draft['region'])&capss.year.eq(draft['base_year'])]
    effects={};policies={}
    for kind in kinds:
        if missing_baseline(capss,[draft['region']],draft['base_year'],kind,draft['pollutant']):raise ValueError(KINDS[kind]+'의 부문별 배출자료가 부족합니다.')
        base=float(stock.loc[stock.sector.isin(POLICY_SECTORS[kind]),POLLUTANTS[draft['pollutant']]].sum())
        for rate in GRID:
            raw=make_action(kind,'persistent',[draft['region']],start,end,draft['pollutant'],rate)
            policy=PolicyScenario(**raw);policy.validate([draft['region']])
            values=[base*pathway.multiplier(draft['base_year'],day.year)*policy.fraction(day)/(366 if day.is_leap_year else 365) for day in days]
            effects[(kind,rate)]=float(np.sum(values));policies[(kind,rate)]=raw
    candidates=[]
    for rates in product(GRID,repeat=len(kinds)):
        cost=sum(costs[kind]*rate/100 for kind,rate in zip(kinds,rates))
        reduction=sum(effects[(kind,rate)] for kind,rate in zip(kinds,rates))
        records=[deepcopy(policies[(kind,rate)]) for kind,rate in zip(kinds,rates) if rate>0]
        candidate_id='-'.join(f'{kind}:{rate:g}' for kind,rate in zip(kinds,rates))
        candidates.append(dict(candidate_id=candidate_id,rates=dict(zip(kinds,rates)),public_outlay=cost,
            reduction_tonnes=reduction,feasible=cost<=budget,policies=records))
    feasible=[row for row in candidates if row['feasible']]
    best=max(feasible,key=lambda row:(row['reduction_tonnes'],-row['public_outlay'],row['candidate_id']))
    return dict(version='long_term_grid_v1',input=deepcopy(config),scope=scope(draft),versions=deepcopy(versions or {}),
        source_hash=source_hash(draft,capss,config,versions or {}),candidates=candidates,best_id=best['candidate_id'],
        interpretation='Declared0/25/50/75/100pct grid; constant marginal period-total public cost; no global optimum/causal/concentration claim.')


def apply(draft,result,selected,plan,capss,versions=None):
    if plan not in ('A','B') or result['source_hash']!=source_hash(draft,capss,result['input'],versions or {}):raise ValueError('지역·기간·비용·자료가 바뀌었습니다. 후보를 다시 탐색하세요.')
    actual=explore(draft,capss,result['input'],versions)
    if fingerprint(actual)!=fingerprint(result):raise ValueError('탐색 기록이 원 계산과 다릅니다. 다시 탐색하세요.')
    chosen=next((row for row in actual['candidates'] if row['candidate_id']==selected and row['feasible']),None)
    if chosen is None:raise ValueError('예산을 충족하는 후보를 선택하세요.')
    changed=deepcopy(draft);changed['plans'][plan]=deepcopy(chosen['policies'])
    if plan=='B':changed['b_enabled']=True
    from .decision_review import defaults
    review=deepcopy(changed.get('decision_review',defaults()))
    review['budget_million_krw']=result['input']['budget'];review['budget_outlay'][plan]=chosen['public_outlay']
    note=f"장기 후보 {selected} · 기간총공공비용은 실행비율에 선형비례한 사용자 가정 · {result['input']['source']}"
    review['constraint_source']=note[:4000]
    if review['nonmonetary'][plan]:review['nonmonetary'][plan]=('이전 대안 메모 · 재검토 필요: '+review['nonmonetary'][plan])[:4000]
    changed['decision_review']=review
    for raw in changed['plans'][plan]:raw['assumption_note']=(raw['assumption_note']+'\n'+note)[-4000:]
    if changed.get('decision_support',{}).get('economics'):
        from .economics import empty_economics
        changed['decision_support']['economics']['plans'][plan]=empty_economics()['plans'][plan]
    from .validation import validate_draft
    validate_draft(changed,capss.sgg_code.unique().tolist(),[])
    return changed
