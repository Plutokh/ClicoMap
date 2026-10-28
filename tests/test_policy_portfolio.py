from copy import deepcopy
from itertools import product
import json
import math
import random
import pytest

from clicomap.planning.portfolio_optimizer import solve
from clicomap.planning.portfolio_units import build
from clicomap.planning.policy_portfolio import assess,validate
from clicomap.planning.documents import fingerprint
from clicomap.data_access.policy_portfolio import load_portfolio,FOLDER
from clicomap.reporting.portfolio_evidence import components,diagnostics
from portfolio_support import request,resources


def test_milp_matches_independent_exhaustive_integer_oracle():
    rng=random.Random(50)
    for trial in range(24):
        cases=['a','b'];actions=[]
        for i in range(3):
            actions.append(dict(id=str(i),pool='same' if i<2 else 'other',capacity=rng.randint(1,4),public_cost_krw=rng.randint(2,9)*1_000_000,
                effects_kg={c:dict(NOx=rng.randint(1,10),PM=rng.randint(-3,6),NH3=None) for c in cases}))
        budget=rng.randint(0,35)*1_000_000;maxp=1 if trial%3==0 else 3
        minima={'PM':rng.randint(0,8)};mincost=trial%2==0
        choices=[]
        for q in product(*(range(a['capacity']+1) for a in actions)):
            cost=sum(n*a['public_cost_krw'] for n,a in zip(q,actions))
            effects={c:{s:sum(n*a['effects_kg'][c][s] for n,a in zip(q,actions)) for s in ('NOx','PM')} for c in cases}
            if cost>budget or sum(n>0 for n in q)>maxp or q[0]+q[1]>4:continue
            if any(e['PM']<minima['PM'] for e in effects.values()):continue
            worst=min(e['NOx'] for e in effects.values())
            choices.append((cost,-worst) if mincost else (-worst,cost))
        result=solve(actions,cases,budget_krw=budget,primary='NOx',minimum_kg=minima,pool_caps={'same':4},max_policies=maxp,minimize_cost=mincost)
        assert result['feasible']==bool(choices)
        if choices:
            key=(result['public_cost_krw'],-result['worst_primary_kg']) if mincost else (-result['worst_primary_kg'],result['public_cost_krw'])
            assert key==min(choices)
            assert result['effects_kg']['a']['NH3']==(None if any(result['quantities']) else 0.)


def test_missing_target_effect_excludes_action_even_for_zero_target():
    actions=[dict(id='a',capacity=5,public_cost_krw=10,effects_kg={'s':dict(NOx=2.,NH3=None)})]
    result=solve(actions,['s'],budget_krw=50,primary='NOx',minimum_kg={'NH3':0})
    assert result['quantities']==[0] and result['excluded'][0]['species']==['NH3']
    assert not solve(actions,['s'],budget_krw=50,primary='NOx',min_policies=1,minimum_kg={'NH3':0})['feasible']


def test_public_physics_equal_heat_nonlinear_speed_and_cost_boundary():
    c=load_portfolio()['catalog'];r=request();u=build(c,r)
    gas=sum(y['reference_gas_m3'] for y in u['yearly_unit_activity'])
    assert u['scenario_total_gas_m3']==pytest.approx(gas*.8/.923)
    rows={row['pollutant']:row for row in u['boiler_detail']}
    assert rows['NOx']['reduction_kg']==pytest.approx(gas/1000*(.81-.243*.8/.923))
    assert rows['CO']['reduction_kg']==pytest.approx(gas/1000*(2.26-1.21*.8/.923))
    assert rows['PM10']['reduction_kg']==pytest.approx(gas/1000*(.000214-.000351*.8/.923))
    assert rows['PM2.5']['reduction_kg']<0
    # Independent hot-tailpipe arithmetic, with saturated public deterioration.
    distance=sum(y['vehicle_km'] for y in u['yearly_unit_activity'])
    for speed in (20,30,40):
        assert u['actions'][0]['effects_kg']['speed_'+str(speed)]['NOx']==pytest.approx(distance*30.587*speed**(-.3548)*1.2*.8/1000)
        assert u['actions'][0]['effects_kg']['speed_'+str(speed)]['PM2.5']==pytest.approx(distance*.4657*speed**(-.5634)*.92*1.5*.8/1000)
    assert u['actions'][0]['public_cost_krw']==13_513_000+2_262_000
    assert u['actions'][1]['public_cost_krw']==600_000
    assert u['actions'][0]['effects_kg']['speed_20']['CO'] is None
    clipped=build(c,request(daily_km=2000))
    assert clipped['unit_vehicle_vkt_km']==160000 and clipped['driving_clipped_at_warranty']
    zero=build(c,request(years=1,lead_days=366))
    assert zero['unit_vehicle_vkt_km']==0 and zero['reference_total_gas_m3']==0
    assert build(c,request(region='31140'))['actions'][0]['public_cost_krw']==15_966_000


def test_no_silent_factor_or_activity_fallback():
    c=load_portfolio()['catalog']
    with pytest.raises(ValueError,match='미지원'):build(c,request(vehicle_month='2020-06'))
    c['vehicle']['daily_distance']=[]
    with pytest.raises(ValueError,match='주행거리'):build(c,request())
    assert build(c,request(daily_km=30))['resolved']['daily_km']==30


def test_real_catalog_single_and_combination_with_partial_joint_evidence():
    d=assess(load_portfolio(),request());assert validate(json.loads(json.dumps(d)))==d
    best=next(p for p in d['candidates'] if p['id'] in d['best_ids'])
    assert best['quantities']==[3,60] and best['kind']=='combination'
    assert best['public_cost_krw']==83_325_000
    assert best['minimum_reductions']['NOx']==pytest.approx(3.7629098180953715)
    assert best['minimum_reductions']['PM2.5']==pytest.approx(.029656320002468584)
    assert best['minimum_reductions']['CO'] is None
    co=best['component_evidence']['CO'];assert co['known_actions']==['lng_boiler'] and co['unknown_actions']==['bus_pm_nox']
    assert min(co['known_by_case_kg'].values())>0
    assert any(row['완결성']=='일부만 산정' for row in components(d)) and len(diagnostics(d))==5
    native=assess(load_portfolio(),request(allow_mix=False));b=next(p for p in native['candidates'] if p['id'] in native['best_ids'])
    assert b['quantities']==[3,0] and b['kind']=='single'


@pytest.mark.parametrize('updates,expected',[
    ({'budget_krw':1_000_000},[0,1]),
    ({'budget_krw':1_000_000,'goal':'PM2.5'},[0,0]),
    ({'bus_capacity':0,'boiler_capacity':0},[0,0]),
    ({'goal':'CO'},[0,60]),
    ({'mode':'min_cost','minimum_tonnes':{'NOx':.1}},[1,0]),
    ({'mode':'min_cost','minimum_tonnes':{'NOx':.1},'bus_capacity':0},[0,58]),
])
def test_budget_goal_capacity_and_minimum_cost_cases(updates,expected):
    d=assess(load_portfolio(),request(**updates));best=next(p for p in d['candidates'] if p['id'] in d['best_ids'])
    assert best['quantities']==expected


def test_infeasible_and_unknown_constraints_never_claim_success():
    d=assess(load_portfolio(),request(minimum_tonnes={'NOx':1000}))
    assert not d['best_ids'] and all(not p['feasible'] for p in d['candidates'])
    with pytest.raises(ValueError,match='근거'):assess(load_portfolio(),request(minimum_tonnes={'NH3':0}))
    d=assess(load_portfolio(),request(goal='tradeoffs'))
    assert not d['best_ids'] and len(d['representative_nondominated_ids'])>=2


def test_semantic_replay_detects_resealed_effect_and_missing_component_changes():
    d=assess(load_portfolio(),request());d['candidates'][0]['public_cost_krw']+=1
    d.pop('seal');d['seal']=fingerprint(d)
    with pytest.raises(ValueError,match='再|再計|재계산'):validate(d)


def test_standalone_catalog_and_digest_integrity(tmp_path):
    from clicomap.data_access.paths import REPOSITORY
    target=tmp_path/FOLDER;target.mkdir(parents=True)
    for name in ('catalog.json','manifest.json'):(target/name).write_bytes((REPOSITORY/FOLDER/name).read_bytes())
    material=load_portfolio(tmp_path)
    assert material['versions']['raw_originals_required_for_runtime'] is False
    assert len(material['versions']['reused_derivatives_absent'])==5
    assert assess(material,request())['best_ids']
    for name in ('catalog.json','manifest.json'):
        path=target/name;path.write_bytes(path.read_bytes().replace(b'\r\n',b'\n').replace(b'\n',b'\r\n'))
    assert load_portfolio(tmp_path)==material
    (target/'catalog.json').write_bytes((target/'catalog.json').read_bytes()+b' ')
    with pytest.raises(ValueError,match='해시'):load_portfolio(tmp_path)


def test_reused_derived_json_allows_verified_line_endings_but_rejects_content_change(tmp_path):
    from clicomap.data_access.paths import REPOSITORY
    target=tmp_path/FOLDER;target.mkdir(parents=True)
    for name in ('catalog.json','manifest.json'):(target/name).write_bytes((REPOSITORY/FOLDER/name).read_bytes())
    item=next(i for i in load_portfolio()['catalog']['reused'] if 'vehicle_activity' in i['path'])
    path=tmp_path/item['path'];path.parent.mkdir(parents=True)
    raw=(REPOSITORY/item['path']).read_bytes().replace(b'\r\n',b'\n')
    path.write_bytes(raw);assert len(load_portfolio(tmp_path)['versions']['reused_derivatives_absent'])==4
    path.write_bytes(raw.replace(b'\n',b'\r\n'));assert load_portfolio(tmp_path)['catalog']
    path.write_bytes(raw+b' ')
    with pytest.raises(ValueError,match='변경'):load_portfolio(tmp_path)
