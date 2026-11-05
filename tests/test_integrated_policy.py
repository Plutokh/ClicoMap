"""Independent mass/cash checks, not empirical atmospheric-policy validation."""
from copy import deepcopy
import json
import math
import pandas as pd
import pytest

from clicomap.scenarios.emission_inventory import SPECIES
from clicomap.planning.integrated_policy import assess,validate,joint_model_request
from clicomap.planning.documents import fingerprint


def material():
    return pd.DataFrame([dict(sgg_code='11680',year=2023,sector='도로이동오염원',
        **{column:1000.+i*100 for i,column in enumerate(SPECIES.values())})])


def request():
    candidates=[]
    for name,pct in [('A',10),('B',20)]:
        candidates.append(dict(id=name,name=name,policy='vehicle_restriction',active_days=2,
            investment=5.,operating=1.,savings=0.,source='explicit hypothetical policy',
            effects={'NOx':dict(method='rate',reduction_pct=pct,source='NOx-specific assumed net rate')}))
    return dict(question='synthetic comparison',region='11680',region_name='test region',base_year=2023,
        start='2024-02-28',days=2,years=1,discount_pct=3.,price_year=2024,budget_million=20.,
        primary_pollutant='NOx',minimum_tonnes_by_pollutant={},objective='max_reduction',group='short',
        confirmed=True,candidates=candidates,source_note='synthetic source',boundary_note='same regional period')


def test_joint_emissions_keep_missing_species_and_one_cost_per_action():
    result=assess(material(),request())
    a=result['candidates'][0]
    assert a['reductions']['NOx']==pytest.approx(1000*.1*2/366)
    assert a['reductions']['SOx'] is None
    assert len(result['species_ledger'])==18 and len(result['candidates'])==2
    assert a['gross_cost_million']==7 and a['net_present_cost_million']==7
    assert result['best_ids']==['B']
    assert a['pareto_status']=='undetermined_missing_inputs'
    assert result['stages'][0]['status']=='partial'
    assert result['health_benefit'] is None and not result['policy_effect_validated']


def test_sox_constraint_changes_winner_without_summing_species_or_costs():
    r=request()
    r['candidates'][0]['effects']['SOx']=dict(method='rate',reduction_pct=30.,source='separate SOx assumption')
    r['candidates'][1]['effects']['SOx']=dict(method='rate',reduction_pct=-5.,source='SOx increase assumption')
    r['minimum_tonnes_by_pollutant']={'SOx':0.}
    result=assess(material(),r)
    assert result['best_ids']==['A']
    assert result['candidates'][1]['increases']==['SOx']
    assert result['candidates'][1]['target_status']['SOx']=='fail'
    assert result['candidates'][0]['reductions']['SOx']==pytest.approx(1100*.3*2/366)
    assert result['candidates'][0]['gross_cost_million']==7


def test_unknown_required_secondary_species_never_passes_as_zero():
    r=request();r['minimum_tonnes_by_pollutant']={'SOx':0}
    result=assess(material(),r)
    assert result['best_ids']==[] and all(x['status']=='unknown' for x in result['candidates'])
    r['candidates'][0]['effects']['SOx']=dict(method='unaffected',source='explicit no-effect scope assumption')
    assert assess(material(),r)['best_ids']==['A']


def test_common_activity_is_explicit_and_full_vector_can_have_a_pareto_front():
    r=request()
    for row,pct in zip(r['candidates'],[10,20]):
        row['effects']={s:dict(method='shared_activity',reduction_pct=pct,source='all-source activity cut; fixed EF and no displacement assumption') for s in SPECIES}
    result=assess(material(),r)
    assert result['stages'][0]['status']=='conditional_complete'
    assert result['candidates'][0]['pareto_status']=='dominated'
    assert result['candidates'][1]['pareto_status']=='nondominated'
    assert result['candidates'][0]['reductions']['PM10']==pytest.approx(1600*.1*2/366)


def flow(name,scope,reference,scenario,factor=1.):
    return dict(id=name,scope=scope,location='explicit test boundary',source='hypothetical same-period factors',
        activity_unit='kWh',period=['2024-02-28','2024-02-29'],reference_activity=reference,scenario_activity=scenario,
        reference_ef_kg_per_unit=factor,scenario_ef_kg_per_unit=factor)


def test_physical_flows_account_for_upstream_increase_and_shared_period():
    r=request()
    r['candidates'][0]['effects']['NOx']=dict(method='activity_factors',source='onsite plus upstream scenario',
        flows=[flow('onsite','onsite',100,0,.2),flow('grid','upstream',0,1000,.03)])
    result=assess(material(),r)
    a=next(x for x in result['species_ledger'] if x['candidate_id']=='A' and x['pollutant']=='NOx')
    assert a['reference_tonnes']==.02 and a['scenario_tonnes']==.03
    assert a['reduction_tonnes']==pytest.approx(-.01)
    r['candidates'][0]['effects']['NOx']['flows'][1]['period']=['2024-01-01','2024-12-31']
    with pytest.raises(ValueError,match='같은 평가기간'):
        assess(material(),r)


def test_missing_physical_factor_is_unknown_and_cost_is_not_replicated():
    r=request();f=flow('unknown','upstream',0,100)
    f['scenario_ef_kg_per_unit']=None
    r['candidates'][0]['effects']['NOx']=dict(method='activity_factors',source='unavailable grid EF',flows=[f])
    result=assess(material(),r)
    assert result['candidates'][0]['reductions']['NOx'] is None
    assert result['candidates'][0]['gross_cost_million']==7


def test_primary_species_can_change_and_long_cash_is_discounted_once():
    r=request();r.update(group='long',start='2024-01-01',days=1,years=3,primary_pollutant='SOx')
    for row in r['candidates']:
        row.update(policy='ev_transition',active_days=1)
        row['effects']['SOx']=dict(method='rate',reduction_pct=5 if row['id']=='A' else 10,source='distinct SOx rate')
    result=assess(material(),r)
    assert result['best_ids']==['B']
    assert result['candidates'][0]['net_present_cost_million']==pytest.approx(5+sum(1/1.03**i for i in range(1,4)))
    assert result['candidates'][0]['reductions']['SOx']==pytest.approx(1100*.05*3)


def test_frozen_roundtrip_replays_all_species_and_request_hash_changes_with_secondary():
    doc=assess(material(),request())
    assert validate(json.loads(json.dumps(doc,sort_keys=True)))==doc
    first=joint_model_request(doc)
    assert not first['runnable'] and len(first['emissions'])==18
    r=request();r['candidates'][0]['effects']['SOx']=dict(method='rate',reduction_pct=5,source='secondary assumption')
    assert joint_model_request(assess(material(),r))['request_hash']!=first['request_hash']
    bad=deepcopy(doc);bad['candidates'][0]['reductions']['SOx']=0
    bad['seal']=fingerprint({k:v for k,v in bad.items() if k!='seal'})
    with pytest.raises(ValueError,match='재계산'):
        validate(bad)


def test_actual_public_nine_species_bundle_yields_joint_profile_with_explicit_assumption():
    from clicomap.data_access.integrated_inventory import load_integrated_inventory
    source=load_integrated_inventory();r=request()
    for row in r['candidates']:
        row['effects']={s:dict(method='shared_activity',reduction_pct=10,source='fixed per-activity emissions; no rebound assumption') for s in SPECIES}
    doc=assess(source['inventory'],r,{'integrated_inventory':source['version']})
    assert len(doc['candidates'][0]['assessed_species'])==9
    assert all(x['inventory_tpy'] is not None for x in doc['species_ledger'])
    assert validate(json.loads(json.dumps(doc,sort_keys=True)))==doc
