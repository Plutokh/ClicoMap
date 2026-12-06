"""Screen two complete port investments without combining masses of different pollutants."""

from decimal import Decimal, ROUND_HALF_UP
from itertools import combinations
from math import fsum, isclose, isfinite

from .shore_vessel_reference import NOX_BY_TIER


PROJECTS = {'shore':'육상전력','wind':'방풍망'}
SEASONS = {'winter':'겨울','rest':'겨울 외'}
PROFILES = {'coal_pile':('AP-42 무피각 석탄 더미',1.12),
            'coal_dust':('AP-42 콘크리트 위 미세 석탄분진',0.54)}
PM10_FRACTION = .5
IMPACTS = ('NOx','PM10')
BUDGET_SCOPES = {'install':'공공 설치비 예산','program':'기간 전체 공공예산'}
MODES = {'compare','wind','evidence'}
SPECS = {
    'budget':('공공 예산','원',1e13),
    'years':('평가 기간','년',50),
    'shore_capex':('육상전력 전체 설치비','원',1e13),
    'shore_public':('육상전력 공공 설치비','원',1e13),
    'shore_private':('육상전력 선사 설치부담','원',1e13),
    'shore_pct':('육상전력 선사 설치부담률','%',100),
    'shore_opex':('육상전력 연간 공공 운영비','원/년',1e13),
    'wind_capex':('방풍망 전체 설치비','원',1e13),
    'wind_public':('방풍망 공공 설치비','원',1e13),
    'wind_private':('방풍망 민간 설치부담','원',1e13),
    'wind_pct':('방풍망 민간 설치부담률','%',100),
    'wind_opex':('방풍망 연간 공공 운영비','원/년',1e13),
    'energy':('육상전력 연간 대체 전력량','kWh/년',1e12),
    'ship_factor':('선내 전기생산 NOx 계수','g/kWh',1e5),
    'efficiency':('선내 발전효율','%',100),
    'grid_factor':('소비단 전력 NOx 계수','g/kWh',1e5),
    'area':('야적장 노출 표면적','m²',1e9),
    'threshold':('임계 마찰속도','m/s',10),
    'minimum_nox':('연간 NOx 최소 목표','kg/년',1e10),
    'minimum_pm10':('연간 직접 PM10 최소 목표','kg/년',1e10),
}
for season,title in SEASONS.items():
    SPECS.update({season+'_events':(title+' 독립 교란 구간','회',1e6),
                  season+'_before':(title+' 설치 전 표면 마찰속도','m/s',10),
                  season+'_after':(title+' 설치 후 표면 마찰속도','m/s',10)})
INTEGERS = frozenset({'years','winter_events','rest_events',*(key for key,(_,unit,_) in SPECS.items() if unit in ('원','원/년'))})


def erosion(speed, threshold):
    excess = max(speed-threshold,0)
    return 58*excess**2 + 25*excess


def _cost(fields, key):
    capex = fields.get(key+'_capex')
    public = fields.get(key+'_public')
    private = fields.get(key+'_private')
    share = fields.get(key+'_pct')
    if private is not None and share is not None:
        raise ValueError(PROJECTS[key]+'의 민간 부담은 금액과 비율 중 한 가지로 알려주세요.')
    if capex is None and public is None:
        return dict(initial=None,private=None,annual=fields.get(key+'_opex'),applied=None)
    if share is not None and capex is not None:
        private = int((Decimal(str(capex))*Decimal(str(share))/100).quantize(Decimal(1),rounding=ROUND_HALF_UP))
    if capex is not None and private is not None and private>capex:
        raise ValueError(PROJECTS[key]+'의 민간 설치부담이 전체 설치비보다 큽니다.')
    derived = capex-private if capex is not None and private is not None else None
    if public is not None and capex is not None and (public>capex or derived is not None and public!=derived):
        raise ValueError(PROJECTS[key]+'의 직접 입력한 공공 설치비가 전체 설치비와 민간 부담에 맞지 않습니다. 같은 설치 범위의 금액을 확인해 주세요.')
    initial = public if public is not None else derived
    annual = fields.get(key+'_opex')
    applied = None
    if fields.get('scope')=='install':
        applied = initial
    if fields.get('scope')=='program' and None not in (initial,annual,fields.get('years')):
        applied = initial+annual*fields['years']
    return dict(initial=initial,private=private,annual=annual,applied=applied)


def _wind(fields, threshold):
    area = fields.get('area')
    rows = {}
    for season in SEASONS:
        count,before,after = (fields.get(season+'_'+key) for key in ('events','before','after'))
        if count==0:
            rows[season] = dict(count=count,before_u=before,after_u=after,before=None,after=None,kg=0)
        elif None not in (count,before,after,threshold,area):
            first,last = erosion(before,threshold),erosion(after,threshold)
            rows[season] = dict(count=count,before_u=before,after_u=after,before=first,after=last,
                                kg=count*area*PM10_FRACTION*(first-last)/1000)
        else:
            rows[season] = dict(count=count,before_u=before,after_u=after,before=None,after=None,kg=None)
    return rows


def _plans(fields, costs, impacts):
    plans = []
    for size in (0,1,2):
        for actions in combinations(PROJECTS,size):
            amounts = [costs[key]['applied'] for key in actions]
            cost = sum(amounts) if None not in amounts else None
            totals = {name:impacts[name] if key in actions else 0 for key,name in zip(PROJECTS,IMPACTS,strict=True)}
            remaining = fields['budget']-cost if cost is not None and 'budget' in fields else None
            plans.append(dict(actions=list(actions),cost=cost,remaining=remaining,
                              eligible=remaining>=0 if remaining is not None else None,totals=totals))
    return plans


def _targets(fields):
    return {s:fields[key] for s,key in zip(IMPACTS,('minimum_nox','minimum_pm10'),strict=True) if key in fields}


def _effect_scope(fields, possible):
    """Exclude known misses before asking for unneeded effect data."""
    if fields.get('decision_policy')!='requested_impacts':
        return possible,IMPACTS
    targets = _targets(fields)
    objective = fields.get('objective')
    needed = set(targets) | ({objective} if objective else set())
    candidates = [row for row in possible if all(row['totals'][key] is None or row['totals'][key]+1e-9>=target
                                                 for key,target in targets.items())]
    return candidates,needed or IMPACTS


def _recommend(fields, plans):
    if any(row['eligible'] is None for row in plans):
        return dict(status='cost_missing')
    possible = [row for row in plans if row['eligible']]
    if not any(row['actions'] for row in possible):
        return dict(status='over_budget')
    targets = _targets(fields)
    possible,needed = _effect_scope(fields,possible)
    if any(row['totals'][species] is None for row in possible for species in needed):
        return dict(status='effect_missing')
    objective = fields.get('objective')
    if targets:
        possible = [row for row in possible if all(row['totals'][key]+1e-9>=value for key,value in targets.items())]
        if not possible:
            return dict(status='target_unmet',targets=targets)
    if objective:
        winning_value = max(row['totals'][objective] for row in possible)
        possible = [row for row in possible if isclose(row['totals'][objective],winning_value,rel_tol=1e-12,abs_tol=1e-9)]
    if targets or objective:
        cheapest = min(row['cost'] for row in possible)
        best = [row['actions'] for row in possible if isclose(row['cost'],cheapest,rel_tol=0,abs_tol=1e-7)]
        return dict(status='ranked',best=best,targets=targets)
    efficient = []
    for row in possible:
        dominates = any(other['cost']<=row['cost'] and
                        all(other['totals'][s]>=row['totals'][s] for s in IMPACTS) and
                        (other['cost']<row['cost'] or any(other['totals'][s]>row['totals'][s] for s in IMPACTS))
                        for other in possible)
        if not dominates:
            efficient.append(row['actions'])
    return dict(status='tradeoff',frontier=efficient)


def assess(fields):
    for key,(name,_,limit) in SPECS.items():
        if key not in fields:
            continue
        value = fields[key]
        if (type(value) not in (int,float) or not isfinite(value) or not 0<=value<=limit
                or key=='years' and value<1 or key=='efficiency' and value<=0
                or key in INTEGERS and int(value)!=value):
            raise ValueError(name+'의 값과 단위를 확인해 주세요.')
    if fields.get('mode') not in MODES or fields.get('scope') not in (None,*BUDGET_SCOPES):
        raise ValueError('검토할 사업과 공공예산의 적용 범위를 확인해 주세요.')
    if fields.get('objective') not in (None,*IMPACTS) or fields.get('nox_basis','direct') not in ('direct','net'):
        raise ValueError('NOx 또는 직접 PM10 중 우선 물질을 알려주세요.')
    if fields.get('profile') not in (None,*PROFILES) or 'profile' in fields and 'threshold' in fields:
        raise ValueError('현장 임계 마찰속도와 공개 대용값 중 하나를 선택해 주세요.')
    tier = fields.get('ship_tier')
    if tier not in (None,*NOX_BY_TIER):
        raise ValueError('EPA 참고계수를 적용할 보조엔진 인증 등급을 확인해 주세요.')
    profile = PROFILES.get(fields.get('profile'))
    threshold = profile[1] if profile else fields.get('threshold')
    rows = _wind(fields,threshold)
    pm10 = fsum(row['kg'] for row in rows.values()) if all(row['kg'] is not None for row in rows.values()) else None
    ship_factor = fields.get('ship_factor')
    ship_reference = None
    if ship_factor is None and tier and 'efficiency' in fields:
        ship_reference = NOX_BY_TIER[tier]
        ship_factor = ship_reference/(fields['efficiency']/100)
    energy = fields.get('energy')
    direct = energy*ship_factor/1000 if None not in (energy,ship_factor) else None
    net = energy*(ship_factor-fields['grid_factor'])/1000 if direct is not None and 'grid_factor' in fields else None
    impacts = {'NOx':net if fields.get('nox_basis')=='net' else direct,'PM10':pm10}
    costs = {key:_cost(fields,key) for key in PROJECTS}
    plans = _plans(fields,costs,impacts)
    return dict(costs=costs,plans=plans,impacts=impacts,seasons=rows,direct_nox=direct,net_nox=net,
                threshold=threshold,decision=_recommend(fields,plans),
                **({'ship_factor':ship_factor,'ship_factor_shaft':ship_reference} if tier else {}))


def wind_inputs(fields, work):
    if all(row['kg'] is not None for row in work['seasons'].values()):
        return (), ''
    missing = tuple(key for key in ('area','threshold') if (
        work['threshold'] is None if key=='threshold' else key not in fields))
    if missing:
        return missing, '야적장 노출 표면적(m²)과 임계 마찰속도(m/s)를 알려주세요. 표면 종류가 맞는 AP-42 참고값도 선택할 수 있습니다.'
    for season,title in SEASONS.items():
        if work['seasons'][season]['kg'] is None:
            keys = tuple(season+'_'+suffix for suffix in ('events','before','after') if season+'_'+suffix not in fields)
            return keys, (title+'의 독립 교란 구간 수와 방풍망 설치 전·후 표면 마찰속도를 알려주세요. '
                          '같은 조건의 구간만 묶고, 일평균 풍속이나 강풍일 수는 별도로 구분해 주세요.')
    return (), ''


def missing(fields, work):
    if fields['mode']=='evidence':
        return (), ''
    if fields['mode']=='wind':
        return wind_inputs(fields,work)
    if 'budget' not in fields:
        return ('budget',),'두 사업에 쓸 수 있는 공공예산을 알려주세요.'
    if 'scope' not in fields:
        return ('scope',),'공공예산은 설치비 한도인가요, 평가기간의 운영비까지 포함하나요?'
    if fields['scope']=='program' and 'years' not in fields:
        return ('years',),'운영비까지 포함할 평가기간은 몇 년인가요?'
    cost_keys = []
    for key in PROJECTS:
        if key+'_public' not in fields:
            if key+'_capex' not in fields:
                cost_keys.append(key+'_capex')
            if not {key+'_private',key+'_pct'}&fields.keys():
                cost_keys.append(key+'_pct')
        if fields['scope']=='program' and key+'_opex' not in fields:
            cost_keys.append(key+'_opex')
    if cost_keys:
        return tuple(cost_keys), ('예산 안에서 단독·동시 시행이 가능한지 보려면 '+', '.join(SPECS[key][0] for key in cost_keys)
                                 +'을 알려주세요. 자부담이 없다면 0으로 입력할 수 있습니다.')
    if work['decision']['status'] in ('over_budget','target_unmet','ranked'):
        return (), ''
    viable, needed = _effect_scope(fields,[row for row in work['plans'] if row['eligible']])
    ship_key = 'efficiency' if 'ship_tier' in fields and 'ship_factor' not in fields else 'ship_factor'
    missing_ship = tuple(key for key in ('energy',ship_key,'grid_factor')
                         if key not in fields and (key!='grid_factor' or fields.get('nox_basis')=='net'))
    if 'NOx' in needed and missing_ship and any('shore' in row['actions'] for row in viable):
        prompt = ', '.join(SPECS[key][0]+'('+SPECS[key][1]+')' for key in missing_ship)+'를 알려주세요.'
        if 'ship_factor' in missing_ship:
            prompt += ' 현장 계수가 없으면 C3 중속 보조디젤·MGO/MDO의 인증 등급과 발전효율로 EPA 참고계수를 적용할 수 있습니다.'
        return missing_ship, prompt
    if 'PM10' in needed and any('wind' in row['actions'] for row in viable):
        keys,prompt = wind_inputs(fields,work)
        if keys:
            return keys,prompt
    if work['decision']['status']=='tradeoff' and len(work['decision']['frontier'])>1:
        return ('objective',),'NOx와 직접 PM10을 각각 비교했습니다. 먼저 줄일 물질이나 물질별 최소 목표를 알려주면 우선 조합을 계산합니다.'
    return (), ''
