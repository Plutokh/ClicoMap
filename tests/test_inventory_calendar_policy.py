from copy import deepcopy
import itertools,math
import json
from pathlib import Path
import pandas as pd
import pytest
from clicomap.planning.inventory_calendar_policy import assess,validate,unit_response
from clicomap.planning.documents import fingerprint
from inventory_proxy_support import material,request,selected


def test_existing_funded_calendar_records_keep_full_pre_extension_fingerprints():
    from clicomap.planning.funded_calendar_policy import assess as legacy_assess
    path=Path(__file__).resolve().parents[1]/'data/evaluations/2026-10-29/inventory-proxy-review/legacy-funded-calendar-before.json'
    baseline=json.loads(path.read_text('utf-8'))
    assert len(baseline['records'])==18
    for case in baseline['records']:
        assert fingerprint(legacy_assess(baseline['source_snapshot'],case['request']))==case['record_fingerprint']


def test_joint_target_keeps_unassessed_bus_scope_and_native_replay():
    d=assess(material(),request());p=selected(d)
    assert p['quantities']==[0,112] and p['public_cost_krw']==67_200_000
    assert p['minimum_reductions']['NOx']>=.2 and p['minimum_reductions']['SOx']>0
    assert not d['complete_menu_optimal'] and d['unassessed_actions'][0]['species']==['SOx']
    assert not d['actual_field_effect_verified'] and not d['ambient_secondary_pm_assessed']
    assert validate(d)==d
    extra=assess(material(),request(minimum_tonnes={'NOx':.2,'SOx':0,'PM2.5':0}))
    assert extra['best_id'] is None


def test_monthly_process_identifies_the_inventory_proxy_in_each_activity_shape():
    from clicomap.reporting.calendar_process import build

    doc=assess(material(),request())
    plan=selected(doc)
    for case in doc['unit_response']['scenarios']:
        trace=build(doc,plan,case,'SOx')
        assert trace['boiler_proxy'] and trace['boiler_factors'][0]==trace['boiler_factors'][1]
        assert math.fsum(row['reduction_kg'] for row in trace['rows'])==pytest.approx(plan['scenario_effects_kg'][case['id']]['SOx'])


@pytest.mark.parametrize('change',['source','factor','permission','effect'])
def test_resealing_a_changed_source_or_assumption_does_not_validate(change):
    d=assess(material(),request())
    if change=='source':d['source_snapshot']['inventory_fuel_facts']['source']['scc']='02020100'
    elif change=='factor':d['source_snapshot']['inventory_fuel_facts']['factors_kg_per_1000m3']['SOx']=0
    elif change=='permission':d['request']['inventory_fuel_permissions']['control_factor_zero_assumed']=False
    else:selected(d)['minimum_reductions']['SOx']=0
    d.pop('seal');d['seal']=fingerprint(d)
    with pytest.raises(ValueError):validate(d)


@pytest.mark.parametrize('months,efficiency,targets,cash',list(itertools.product(
    (1,6,12),(.7,.98),({'NOx':.001,'SOx':0},{'NOx':.001,'PM2.5':0}),(0,1_200_000,17_000_000))))
def test_real_parameter_joint_optimizer_matches_independent_bounded_enumeration(months,efficiency,targets,cash):
    r=request(mode='max_reduction',end=(pd.Timestamp('2026-11-01')+pd.DateOffset(months=months)-pd.Timedelta(days=1)).date().isoformat(),
        reference_efficiency=efficiency,minimum_tonnes=targets,budget_krw=cash,bus_capacity=2,boiler_capacity=4,
        policy_fund_caps_krw={'vehicle':16_000_000,'boiler':1_800_000})
    d=assess(material(),r);u,_=unit_response(material(),r);actions=u['actions'];feasible=[]
    for q in itertools.product(range(3),range(5)):
        cost=sum(a['public_cost_krw']*n for a,n in zip(actions,q))
        if cost>cash or q[0]*actions[0]['public_cost_krw']>16_000_000 or q[1]*actions[1]['public_cost_krw']>1_800_000:continue
        if any(n>a['capacity'] for a,n in zip(actions,q)):continue
        active=[(a,n) for a,n in zip(actions,q) if n]
        if any(a['effects_kg'][c].get(s) is None for a,n in active for c in u['actions'][0]['effects_kg'] for s in {'NOx',*targets}):continue
        effects={s:min(math.fsum(n*a['effects_kg'][c][s] for a,n in active) for c in u['actions'][0]['effects_kg']) for s in {'NOx',*targets}}
        if any(effects[s]<v*1000-1e-10 for s,v in targets.items()):continue
        feasible.append(effects['NOx'])
    best=None if d['best_id'] is None else selected(d)
    assert bool(feasible)==bool(best)
    if best:assert best['minimum_reductions']['NOx']*1000==pytest.approx(max(feasible),abs=1e-9)
