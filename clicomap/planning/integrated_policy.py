"""Joint policy accounting: one action/cost, a signed vector of nine emissions.

Activity/factor flows and declared sector-rate scenarios are distinct methods.
No species total or scalar emission-to-concentration coefficient is invented.
"""
from copy import deepcopy
from datetime import date, timedelta
import math
import pandas as pd

from clicomap.scenarios.emission_inventory import SPECIES
from clicomap.scenarios.regional import POLICY_SECTORS
from .policy_demo import SERVICES, number, _text
from .documents import fingerprint

VERSION = 'integrated_policy_vector_v1'
SHORT_DAY_LIMIT = 30
DATED_DAY_LIMIT = 366
CONDITIONS = [
    '9종은 정책 하나의 공동 결과입니다. 비용은 정책별로 한 번만 계산합니다.',
    '서로 다른 물질의 톤수와 중첩 입경(TSP·PM10·PM2.5·BC)을 더해 종합 감축량을 만들지 않습니다.',
    '물질별 근거가 없으면 미평가입니다. NOx 감축률을 다른 물질에 자동 복사하지 않습니다.',
    '부문 비율 계산은 명시한 순감축률 또는 모든 물질에 공통인 활동 감소 가정입니다. 실제 집행 효과·대기화학의 추정이 아닙니다.',
    '활동량×배출계수는 명시한 기간·경계의 물질수지입니다. 상류 배출 증가도 차감하며 실제 계수 전용의 타당성은 별도 확인이 필요합니다.',
    '농도·노출·건강·후생은 공동 배출 경로에 대응하는 반응 자료가 필요합니다. 독립 물질 효과를 단순 합산하지 않습니다.',
]


def window(request):
    start = date.fromisoformat(request['start'])
    end = start+timedelta(days=request['days']-1) if request['group']=='short' else date(start.year+request['years']-1, 12, 31)
    return start, end


def operating_dates(request, candidate):
    if request.get('schedule_version'):
        return pd.DatetimeIndex(candidate['active_dates'])
    start, end = window(request)
    if request['group']=='short':
        end = start + timedelta(days=candidate['active_days']-1)
    return pd.date_range(start, end)


def annual_day_fraction(dates):
    return math.fsum(1/(366 if day.is_leap_year else 365) for day in dates)


def _cost(row, request):
    short = request['group']=='short'
    count = row['active_days'] if short else request['years']
    for key in ('investment', 'operating', 'savings'):
        number(row.get(key), key, optional=True)
    gross = row['investment']+row['operating']*count if all(row.get(k) is not None for k in ('investment','operating')) else None
    net = None
    if all(row.get(k) is not None for k in ('investment','operating','savings')):
        factor = count if short else math.fsum((1+request['discount_pct']/100)**(-i) for i in range(1,count+1))
        net = row['investment']+(row['operating']-row['savings'])*factor
    return gross, net


def _inventory(frame, region, year, sectors, column):
    part = frame.loc[frame.sgg_code.astype(str).eq(region)&frame.year.eq(year)&frame.sector.isin(sectors)]
    if part.duplicated(['sgg_code','year','sector']).any():
        raise ValueError('대상 배출자료의 지역·연도·부문이 중복됐습니다.')
    if len(part)!=len(sectors) or column not in part or part[column].isna().any():
        return None
    values = [number(float(x), '공개 배출 소계') for x in part[column]]
    return math.fsum(values)


def _effect(entry, stock, share, start, end):
    method = entry.get('method', 'unassessed')
    if method=='unassessed':
        return dict(method=method, reference_tonnes=None, scenario_tonnes=None, reduction_tonnes=None,
                    basis='물질 효과 미평가', source=entry.get('source',''))
    _text(entry.get('source'), '물질 효과의 출처·가정')
    if method in ('rate','shared_activity','unaffected'):
        pct = 0. if method=='unaffected' else number(entry.get('reduction_pct'),'물질 순감축률',-1000,100)
        ref = None if stock is None else stock*share
        alt = None if ref is None else ref*(1-pct/100)
        change = 0. if method=='unaffected' else None if ref is None else ref*pct/100
        return dict(method=method, reference_tonnes=ref, scenario_tonnes=alt, reduction_tonnes=change,
            basis='명시적 영향 없음' if method=='unaffected' else '공통 활동 감소 가정' if method=='shared_activity' else '물질별 순감축률 가정',
            source=entry['source'])
    if method!='activity_factors':
        raise ValueError('지원하지 않는 물질수지 방법입니다.')
    flows = entry.get('flows')
    if not isinstance(flows,list) or not 1<=len(flows)<=20:
        raise ValueError('활동·계수 물질수지는 1~20개 현장/상류 흐름이 필요합니다.')
    totals = [[],[]]
    identities = set()
    for flow in flows:
        for key in ('id','source','activity_unit','location'):
            _text(flow.get(key),key)
        if flow['id'] in identities or flow.get('scope') not in ('onsite','upstream'):
            raise ValueError('물질수지 흐름 식별·경계가 중복되거나 불명확합니다.')
        identities.add(flow['id'])
        if flow.get('period') != [start.isoformat(),end.isoformat()]:
            raise ValueError('모든 활동량은 같은 평가기간 합계여야 합니다.')
        for i,prefix in enumerate(('reference','scenario')):
            q = number(flow.get(prefix+'_activity'),'기간 활동량',optional=True)
            ef = number(flow.get(prefix+'_ef_kg_per_unit'),'단위 활동당 kg 배출계수',optional=True)
            totals[i].append(None if q is None or ef is None else q*ef/1000)
    sums = [None if any(x is None for x in values) else math.fsum(values) for values in totals]
    return dict(method=method, reference_tonnes=sums[0], scenario_tonnes=sums[1],
        reduction_tonnes=None if None in sums else sums[0]-sums[1],
        basis='입력한 활동·계수의 현장+상류 물질수지',source=entry['source'])


def assess(inventory, request, versions=None):
    r = deepcopy(request)
    if r.get('confirmed') is not True:
        raise ValueError('정책·물질별 근거와 비용 범위를 확인하세요.')
    for key in ('question','region','region_name','source_note','boundary_note'):
        _text(r.get(key),key)
    if r.get('group') not in ('short','long') or r.get('objective') not in ('max_reduction','min_cost','min_unit_cost'):
        raise ValueError('평가기간과 판단 기준을 확인하세요.')
    schedule=r.get('schedule_version')
    if schedule not in (None,'explicit_active_dates_v1'):raise ValueError('시행 일정 버전을 확인하세요.')
    if schedule and r['group']!='short':raise ValueError('날짜별 시행 일정은 단기 정책만 지원합니다.')
    for key,limit in [('days',DATED_DAY_LIMIT if schedule else SHORT_DAY_LIMIT),('years',5)]:
        if type(r.get(key)) is not int or not 1<=r[key]<=limit:
            raise ValueError(f'단기 1~{limit}일의 시행 기간을 확인하세요.' if key=='days' else '장기 1~5년의 평가 기간을 확인하세요.')
    number(r.get('discount_pct'),'할인율',0,100)
    number(r.get('budget_million'),'총지출 예산',optional=True)
    if type(r.get('base_year')) is not int or not 2000<=r['base_year']<=2100:
        raise ValueError('배출 기준연도를 확인하세요.')
    if type(r.get('price_year')) is not int or not 2000<=r['price_year']<=2100:
        raise ValueError('동일 가격 기준연도가 필요합니다.')
    start,end = window(r)
    if r['group']=='long' and (start.month!=1 or start.day!=1 or not r['base_year']<start.year<=end.year<=r['base_year']+5):
        raise ValueError('장기는 재고 다음 해부터5년 이내의 온전한 연도를 평가합니다.')
    primary = r.get('primary_pollutant','NOx')
    thresholds = r.get('minimum_tonnes_by_pollutant',{})
    if primary not in SPECIES or not isinstance(thresholds,dict) or set(thresholds)-set(SPECIES):
        raise ValueError('평가 물질·물질별 목표를 확인하세요.')
    for value in thresholds.values():
        number(value,'물질별 최소 감축량')
    decision_species = r.get('decision_species',[])
    if (not isinstance(decision_species,list) or any(not isinstance(s,str) or s not in SPECIES for s in decision_species)
            or len(set(decision_species))!=len(decision_species)):
        raise ValueError('비교에 필요한 물질을 확인하세요.')
    candidates = r.get('candidates')
    if not isinstance(candidates,list) or not 2<=len(candidates)<=8:
        raise ValueError('같은 경계의 후보2~8개가 필요합니다.')
    ids = set(); needed = set()
    for row in candidates:
        for key in ('id','name','source'):
            _text(row.get(key),key)
        if row['id'] in ids:
            raise ValueError('정책 후보 ID가 중복됐습니다.')
        ids.add(row['id'])
        service = SERVICES.get(row.get('policy'))
        if not service or service['group']!=r['group']:
            raise ValueError('같은 단기/장기 그룹의 정책을 비교하세요.')
        if type(row.get('active_days')) is not int or not 1<=row['active_days']<=r['days']:
            raise ValueError('후보 시행일수가 평가기간을 벗어났습니다.')
        if schedule:
            dates=row.get('active_dates')
            if not isinstance(dates,list) or len(dates)!=row['active_days'] or dates!=sorted(set(dates)):
                raise ValueError('중복 없는 실제 시행 날짜와 시행일수가 필요합니다.')
            for value in dates:
                day=date.fromisoformat(value)
                if day.isoformat()!=value or not start<=day<=end:raise ValueError('시행 날짜가 평가기간을 벗어났습니다.')
        elif 'active_dates' in row:raise ValueError('시행 날짜에는 명시적 일정 버전이 필요합니다.')
        effects = row.get('effects',{})
        if not isinstance(effects,dict) or set(effects)-set(SPECIES):
            raise ValueError('CAPSS 9종의 물질별 근거를 확인하세요.')
        needed.update(POLICY_SECTORS[service['engine']])
    required = {'sgg_code','year','sector'}
    if not required<=set(inventory):
        raise ValueError('지역·연도·부문별 배출 재고가 필요합니다.')
    selected = inventory.loc[inventory.sgg_code.astype(str).eq(r['region'])&inventory.year.eq(r['base_year'])&inventory.sector.isin(needed)].copy()
    for column in SPECIES.values():
        if column not in selected:
            selected[column] = float('nan')
    keep = ['sgg_code','year','sector',*SPECIES.values(),*[c for c in selected if c.endswith(('_blank_cells','_reported_cells','_zero_cells')) or c in ('source_file','source_sha256','source_region','source_rows')]]
    baseline = json_records(selected[keep].sort_values('sector'))
    selected = pd.DataFrame(baseline,columns=keep)
    result = []; ledger = []
    for row in candidates:
        sectors = POLICY_SECTORS[SERVICES[row['policy']]['engine']]
        share = annual_day_fraction(operating_dates(r, row))
        vector = {}
        for species,column in SPECIES.items():
            stock = _inventory(selected,r['region'],r['base_year'],sectors,column)
            value = _effect(row.get('effects',{}).get(species,{}),stock,share,start,end)
            value.update(candidate_id=row['id'],name=row['name'],pollutant=species,inventory_tpy=stock)
            ledger.append(value); vector[species] = value['reduction_tonnes']
        gross,net = _cost(row,r)
        effect = vector[primary]
        unit = net/effect if net is not None and effect is not None and effect>0 else None
        target_status = {s:'unknown' if vector[s] is None else 'pass' if vector[s]>=v else 'fail' for s,v in thresholds.items()}
        budget = 'not_set' if r['budget_million'] is None else 'unknown' if gross is None else 'pass' if gross<=r['budget_million'] else 'fail'
        score = effect if r['objective']=='max_reduction' else net if r['objective']=='min_cost' else unit
        checks = [budget,*target_status.values()]
        if decision_species and any(vector[s] is None for s in decision_species):
            checks.append('unknown')
        status = 'fail' if 'fail' in checks else 'unknown' if 'unknown' in checks or score is None else 'pass'
        result.append(dict(id=row['id'],name=row['name'],policy=row['policy'],reductions=vector,
            reduction_tonnes=effect,unit_cost_million_per_tonne=unit,
            gross_cost_million=gross,net_present_cost_million=net,primary_unit_cost_million_per_tonne=unit,
            budget_status=budget,target_status=target_status,status=status,score=score,
            assessed_species=[s for s,v in vector.items() if v is not None],
            increases=[s for s,v in vector.items() if v is not None and v<0]))
    feasible = [x for x in result if x['status']=='pass']
    optimum = (max if r['objective']=='max_reduction' else min)((x['score'] for x in feasible),default=None)
    best = [x['id'] for x in feasible if math.isclose(x['score'],optimum,rel_tol=1e-10,abs_tol=1e-12)]
    if decision_species and any(row['id']!='baseline' and row['status']!='fail'
                                and any(row['reductions'][s] is None for s in decision_species) for row in result):
        best=[]
    for row in result:
        complete = len(row['assessed_species'])==len(SPECIES) and row['net_present_cost_million'] is not None
        others = [x for x in result if x['id']!=row['id']]
        if not complete or any(len(x['assessed_species'])<len(SPECIES) or x['net_present_cost_million'] is None for x in others):
            row['pareto_status'] = 'undetermined_missing_inputs'
        else:
            dominates = lambda x: (x['net_present_cost_million']<=row['net_present_cost_million'] and all(x['reductions'][s]>=row['reductions'][s] for s in SPECIES)
                and (x['net_present_cost_million']<row['net_present_cost_million'] or any(x['reductions'][s]>row['reductions'][s] for s in SPECIES)))
            row['pareto_status'] = 'dominated' if any(dominates(x) for x in others) else 'nondominated'
    stages = [dict(stage='emissions',status='conditional_complete' if all(len(x['assessed_species'])==len(SPECIES) for x in result) else 'partial',reason='물질별 근거에 따른 공동 배출 원장')]
    stages += [dict(stage=s,status='missing',reason=reason) for s,reason in [
        ('concentration','정확한 공동 배출 경로·기상·경계에 대응하는 CTM/비선형 축약모형 결과 필요'),
        ('exposure','수용 지역·기간·연령별 인구와 노출 자료 필요'),
        ('health','같은 농도·기간·연령에 적용되는 역학계수와 기저 발생률 필요'),
        ('welfare','기간별 비용·건강 결과·가격연도·중복 제외를 맞춘 가치평가 필요')]]
    doc = dict(schema=1,kind='integrated_policy_comparison',model=VERSION,request=r,baseline=baseline,
        versions=deepcopy(versions or {}),candidates=result,species_ledger=ledger,best_ids=best,
        primary_pollutant=primary,stages=stages,conditions=list(CONDITIONS),
        ambient_concentration=None,health_benefit=None,policy_effect_validated=False)
    doc['seal'] = fingerprint(doc)
    return doc


def json_records(frame):
    import json
    return json.loads(frame.to_json(orient='records',double_precision=15))


def validate(doc):
    unsigned = deepcopy(doc); seal = unsigned.pop('seal',None)
    if fingerprint(unsigned)!=seal:
        raise ValueError('통합평가 계산 기록이 변경됐습니다.')
    frame=pd.DataFrame(doc['baseline'])
    if frame.empty:frame=pd.DataFrame(columns=['sgg_code','year','sector',*SPECIES.values()])
    if assess(frame,doc['request'],doc['versions'])!=doc:
        raise ValueError('통합평가 물질·비용·조건이 재계산과 다릅니다.')
    return doc


def joint_model_request(doc):
    validate(doc)
    result = dict(schema='joint_policy_concentration_request_v1',emission_unit='tonnes_over_evaluation_window',
        period=[x.isoformat() for x in window(doc['request'])],region=doc['request']['region'],
        timezone='Asia/Seoul',species=list(SPECIES),boundary_note=doc['request']['boundary_note'],
        policies=deepcopy(doc['request']['candidates']),emissions=deepcopy(doc['species_ledger']),
        inventory=deepcopy(doc['baseline']),versions=deepcopy(doc['versions']),
        runnable=False,blockers=['격자·화학종·시간 배분, 공통 기상·초기·경계, 영역 외 배출 및 독립 검증 미연결'],
        policy_effect_validated=False)
    result['request_hash'] = fingerprint(result)
    return result
