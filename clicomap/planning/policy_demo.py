"""Finite same-scope policy screening. Declared goals are never fitted effects."""
from copy import deepcopy
from datetime import date,timedelta
import math
import pandas as pd
from clicomap.scenarios.regional import PolicyScenario,POLICY_SECTORS
from .documents import fingerprint

SERVICES={
 'vehicle_restriction':dict(label='차량 운행제한',group='short',engine='vehicle_restriction'),
 'industrial_operation':dict(label='사업장 가동조정',group='short',engine='industrial_control'),
 'ev_transition':dict(label='전기차 전환',group='long',engine='ev_transition'),
 'industrial_control':dict(label='산업 저감시설',group='long',engine='industrial_control')}
OBJECTIVES={'max_reduction':'예산 안에서 NOx 감축량 최대','min_cost':'목표를 충족하는 순현재비용 최소',
            'min_unit_cost':'감축 1t당 순현재비용 최소'}
LIMIT='입력한 부문 순감축 목표와 비용 가정에 따른 후보 비교입니다. 실제 정책효과·농도·건강편익·사회적 B/C·전체 가능한 정책의 최적해는 아닙니다.'


def number(value,label,low=0,high=1e12,optional=False):
    if value is None and optional:return None
    if type(value) not in (int,float) or not math.isfinite(value) or not low<=value<=high:
        raise ValueError(label+': 범위 안의 유한한 숫자가 필요합니다.')
    return value


def _text(value,label):
    if not isinstance(value,str) or not value.strip() or len(value)>4000:raise ValueError(label+'을 입력하세요.')


def assess(capss,request,versions=None):
    r=deepcopy(request)
    if r.get('confirmed') is not True:raise ValueError('자료·비용·감축 목표 가정을 확인하세요.')
    for key in ('question','region','region_name','source_note'):_text(r.get(key),key)
    if r.get('group') not in ('short','long') or r.get('objective') not in OBJECTIVES:raise ValueError('비교 분야·판단 기준을 선택하세요.')
    start=date.fromisoformat(r['start']);base=number(r['base_year'],'기준연도',2000,2100)
    if type(base) is not int:raise ValueError('기준연도는 정수여야 합니다.')
    short=r['group']=='short';period=r['days'] if short else r['years']
    if type(period) is not int or not 1<=period<=(30 if short else 5):raise ValueError('단기1~30일, 장기1~5년을 선택하세요.')
    if not short and (start.month!=1 or start.day!=1 or not base<start.year<=start.year+period-1<=base+5):
        raise ValueError('장기는 기준연도 다음 해부터5년 이내의 온전한 연도만 비교합니다.')
    discount=number(r['discount_pct'],'할인율',0,100)
    number(r['budget_million'],'총지출 예산',optional=True)
    number(r['minimum_tonnes'],'최소 NOx 목표',optional=True)
    if type(r['price_year']) is not int or not 2000<=r['price_year']<=2100:raise ValueError('공통 가격연도를 확인하세요.')
    rows=r['candidates']
    if not isinstance(rows,list) or not 2<=len(rows)<=8:raise ValueError('비교 후보를2~8개 입력하세요.')
    ids=set();needed=set()
    for row in rows:
        for key in ('id','name','source'):_text(row.get(key),key)
        if row['id'] in ids:raise ValueError('후보ID가 중복됐습니다.')
        ids.add(row['id']);service=SERVICES.get(row.get('policy'))
        if not service or service['group']!=r['group']:raise ValueError('같은 단기/장기 그룹의 지원 정책만 비교하세요.')
        number(row['reduction_pct'],'부문 순감축 목표',0,100,optional=True)
        for key in ('investment','operating','savings'):number(row[key],key,optional=True)
        if short and (type(row['active_days']) is not int or not 1<=row['active_days']<=period):raise ValueError('후보 시행일수는 평가기간 안의 정수여야 합니다.')
        needed.update(POLICY_SECTORS[service['engine']])
    selected=capss.loc[(capss.sgg_code.astype(str)==r['region'])&(capss.year==base)&capss.sector.isin(needed),['sgg_code','year','sector','nox_tpy']].copy()
    if selected.duplicated(['sgg_code','year','sector']).any():raise ValueError('배출자료의 지역·연도·부문이 중복됐습니다.')
    for v in selected.nox_tpy:
        if not pd.isna(v):number(float(v),'배출량')
    baseline=[dict(sgg_code=str(x.sgg_code),year=int(x.year),sector=x.sector,
                   nox_tpy=None if pd.isna(x.nox_tpy) else float(x.nox_tpy)) for x in selected.itertuples()]
    result=[]
    for row in rows:
        service=SERVICES[row['policy']];sectors=POLICY_SECTORS[service['engine']]
        stock=[x for x in baseline if x['sector'] in sectors]
        inventory=math.fsum(x['nox_tpy'] for x in stock) if len(stock)==len(sectors) and all(x['nox_tpy'] is not None for x in stock) else None
        effect=None
        if inventory is not None and row['reduction_pct'] is not None:
            end=start+timedelta(days=row['active_days']-1) if short else date(start.year+period-1,12,31)
            policy=PolicyScenario(service['engine'],(r['region'],),start.isoformat(),end.isoformat(),row['reduction_pct'],
                effect_mode='temporary' if short else 'persistent',pollutants=('NOx',),input_basis='emission_goal',
                target_group='지역 도로 부문 전체 순감축 목표 · 실행량 미산정' if service['engine']=='vehicle_restriction' else '',assumption_note=row['source'])
            policy.validate([r['region']])
            effect=math.fsum(inventory*policy.fraction(day)/(366 if day.is_leap_year else 365) for day in pd.date_range(start,end))
        complete=all(row[k] is not None for k in ('investment','operating','savings'))
        gross=net=unit=None
        count=row['active_days'] if short else period
        if row['investment'] is not None and row['operating'] is not None:
            gross=row['investment']+row['operating']*count
        if complete:
            factor=count if short else math.fsum((1+discount/100)**(-year) for year in range(1,period+1))
            net=row['investment']+(row['operating']-row['savings'])*factor
            unit=net/effect if effect is not None and effect>0 else None
        budget='not_set' if r['budget_million'] is None else 'unknown' if gross is None else 'pass' if gross<=r['budget_million'] else 'fail'
        target='not_set' if r['minimum_tonnes'] is None else 'unknown' if effect is None else 'pass' if effect>=r['minimum_tonnes'] else 'fail'
        score=effect if r['objective']=='max_reduction' else net if r['objective']=='min_cost' else unit
        status='fail' if 'fail' in (budget,target) else 'unknown' if 'unknown' in (budget,target) or score is None else 'pass'
        result.append(dict(id=row['id'],name=row['name'],policy=row['policy'],inventory_tpy=inventory,
            reduction_tonnes=effect,gross_cost_million=gross,net_present_cost_million=net,
            unit_cost_million_per_tonne=unit,budget_status=budget,target_status=target,status=status,
            economic_complete=complete,score=score))
    feasible=[x for x in result if x['status']=='pass']
    optimum=(max if r['objective']=='max_reduction' else min)((x['score'] for x in feasible),default=None)
    winners=[x['id'] for x in feasible if math.isclose(x['score'],optimum,rel_tol=1e-10,abs_tol=1e-12)] if feasible else []
    doc=dict(schema=1,kind='policy_demo_comparison',model='declared-sector-goals-v1',request=r,baseline=baseline,
        versions=deepcopy(versions or {}),candidates=result,best_ids=winners,limitation=LIMIT,
        health_benefit=None,ambient_pm25_change=None,policy_effect_validated=False,
        cost_basis='백만원·동일 가격연도 불변가격. 초기비용t0, 장기반복은 연말, 단기는 기간 내 합계. 예산은 절감액 차감 전 총지출.')
    doc['seal']=fingerprint(doc)
    return doc


def validate(doc):
    if not isinstance(doc,dict):raise ValueError('비교 기록을 확인하세요.')
    copied=deepcopy(doc);seal=copied.pop('seal',None)
    if fingerprint(copied)!=seal:raise ValueError('비교 기록의 해시가 다릅니다.')
    replay=assess(pd.DataFrame(doc['baseline'],columns=['sgg_code','year','sector','nox_tpy']),doc['request'],doc['versions'])
    if replay!=doc:raise ValueError('비교 기록이 계산 근거와 다릅니다.')
    return doc
