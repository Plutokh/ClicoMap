from copy import deepcopy
import json
import math
import pytest

from clicomap.data_access.policy_portfolio import load_portfolio
from clicomap.planning.fixed_policy import assess,validate
from clicomap.planning.documents import fingerprint


def request(**updates):
    return dict(question='지정한 버스3대와 보일러60대의 효과',region='11680',region_name='서울특별시 강남구',
        start='2026-10-28',years=3,budget_krw=None,goal='all',mode='fixed_effect',minimum_tonnes={},
        allow_mix=True,bus_capacity=None,boiler_capacity=None,bus_quantity=3,boiler_quantity=60,
        daily_km=None,speed_kmh=None,vehicle_month=None,annual_gas_m3=None,
        reference_efficiency=None,lead_days=30,confirmed=True,budget_scope='public_support_reserve')|updates


def test_fixed_effect_no_budget_retains_exact_quantities_and_source_material():
    material=load_portfolio();original=deepcopy(material);r=request();before=deepcopy(r)
    doc=assess(material,r);p=doc['candidates'][0]
    assert material==original and r==before
    assert doc['kind']=='fixed_policy_effects' and doc['best_ids']==[]
    assert doc['requested_plan_id']==p['id'] and p['quantities']==[3,60]
    assert p['public_cost_krw']==83_325_000 and p['remaining_budget_krw'] is None
    assert p['constraint_statuses']['budget']['status']=='not_set'
    assert p['constraint_statuses']['quantity']['status']=='not_set'
    assert all('계산용' in a['capacity_basis'] for a in doc['unit_response']['actions'])
    assert doc['policy_effect_validated'] is False and doc['social_benefit_cost_ratio'] is None
    assert validate(json.loads(json.dumps(doc)))==doc


def test_original_boiler_plan_replays_with_shared_activity_and_its_own_budget_gate():
    doc=assess(load_portfolio(),request(bus_quantity=0,boiler_quantity=0,boiler_planned_quantity=100,
                                      annual_gas_m3=1_200,budget_krw=30_000_000))
    current,original,baseline=doc['candidates']
    assert original['quantities']==[0,100] and current['quantities']==baseline['quantities']==[0,0]
    assert original['constraint_statuses']['budget']['status']=='fail'
    assert current['constraint_statuses']['budget']['status']=='pass'
    assert doc['unit_response']['resolved']['annual_reference_gas_m3']==1200
    gas=sum(row['reference_gas_m3'] for row in doc['unit_response']['yearly_unit_activity'])
    expected=100*gas/1e6*(.81-.243*.8/.923)
    comparison=doc['uptake_comparison']
    assert comparison['minimum_reductions_change']['NOx']==pytest.approx(-expected)
    assert comparison['minimum_reductions_change']['PM2.5']>0
    assert comparison['minimum_reductions_change']['NH3'] is None
    assert validate(json.loads(json.dumps(doc)))==doc
    comparison['public_cost_change_krw']=0
    doc.pop('seal');doc['seal']=fingerprint(doc)
    with pytest.raises(ValueError,match='재계산'):validate(doc)


def test_over_budget_plan_is_calculated_unchanged_not_scaled_or_optimized():
    d=assess(load_portfolio(),request(budget_krw=50_000_000));p=d['candidates'][0]
    assert p['quantities']==[3,60] and p['public_cost_krw']==83_325_000
    assert p['remaining_budget_krw']==-33_325_000
    assert p['constraint_statuses']['budget']['overrun_krw']==33_325_000
    assert p['constraint_status']=='fail' and p['feasible'] is False
    assert p['minimum_reductions']['NOx']==pytest.approx(3.7629098180953715)
    assert p['minimum_reductions']['PM2.5']==pytest.approx(.029656320002468584)
    # Independent unit physics at the declared slow/fast speed cases.
    u=d['unit_response'];vkt=sum(row['vehicle_km'] for row in u['yearly_unit_activity'])
    gas=sum(row['reference_gas_m3'] for row in u['yearly_unit_activity'])
    expected=3*vkt*30.587*40**(-.3548)*1.2*.8/1000+60*gas/1000*(.81-.243*.8/.923)
    assert p['minimum_reductions']['NOx']==pytest.approx(expected/1000)


def test_unknown_requested_species_keeps_action_and_known_components():
    d=assess(load_portfolio(),request(goal='CO',minimum_tonnes={'CO':0}));p=d['candidates'][0]
    assert p['quantities']==[3,60] and p['minimum_reductions']['CO'] is None
    e=p['component_evidence']['CO']
    assert e['unknown_actions']==['bus_pm_nox'] and e['known_actions']==['lng_boiler']
    assert min(e['known_by_case_kg'].values())==pytest.approx(212.05100105374078)
    assert p['constraint_statuses']['species']['items']['CO']['status']=='unknown'
    assert p['constraint_status']=='unknown' and p['feasible'] is None
    assert d['candidates'][1]['minimum_reductions']['CO']==0
    assert d['candidates'][1]['constraint_statuses']['species']['items']['CO']['status']=='pass'


def test_fixed_plan_explicit_caps_mix_and_species_constraints_do_not_change_counts():
    p=assess(load_portfolio(),request(bus_capacity=2,boiler_capacity=50,allow_mix=False,
        minimum_tonnes={'NOx':0,'PM2.5':.1}))['candidates'][0]
    assert p['quantities']==[3,60]
    statuses=p['constraint_statuses']
    assert statuses['quantity']['status']=='fail' and statuses['mix']['status']=='fail'
    assert statuses['species']['items']['NOx']['status']=='pass'
    assert statuses['species']['items']['PM2.5']['status']=='fail'
    assert p['feasible'] is False


def test_unknown_target_does_not_override_a_known_budget_failure():
    p=assess(load_portfolio(),request(budget_krw=0,minimum_tonnes={'NH3':0}))['candidates'][0]
    assert p['constraint_statuses']['species']['status']=='unknown'
    assert p['constraint_statuses']['budget']['status']=='fail'
    assert p['constraint_status']=='fail' and p['feasible'] is False


def test_boiler_only_can_ignore_unsupported_unselected_vehicle_cohort_with_explicit_note():
    d=assess(load_portfolio(),request(bus_quantity=0,vehicle_month='2020-06'))
    p=d['candidates'][0]
    assert p['quantities']==[0,60] and p['minimum_reductions']['NOx']==pytest.approx(.10493298208640676)
    assert p['minimum_reductions']['CO']==pytest.approx(.21205100105374078)
    assert p['minimum_reductions']['PM2.5']<0 and p['minimum_reductions']['PM10']<0
    assert d['request']['vehicle_month']=='2020-06'
    assert d['unused_inputs']==[dict(field='vehicle_month',value='2020-06',reason='지정 차량 실행량0대이므로 해당 차량 입력은 효과에 사용하지 않음')]
    assert d['unit_response']['actions'][0]['active_for_requested_plan'] is False


def test_zero_plan_is_an_explicit_zero_increment_not_imputed_missing_effects():
    d=assess(load_portfolio(),request(bus_quantity=0,boiler_quantity=0));p=d['candidates'][0]
    assert p['public_cost_krw']==0 and p['kind']=='baseline'
    assert set(p['minimum_reductions'].values())=={0.}
    assert all(not e['known_actions'] and not e['unknown_actions'] for e in p['component_evidence'].values())
    assert d['candidates'][0]['id']!=d['candidates'][1]['id']


@pytest.mark.parametrize('updates',[
    {'bus_quantity':-1},{'boiler_quantity':.5},{'bus_quantity':True},
    {'budget_krw':-1},{'budget_krw':1.5},{'bus_capacity':False},
    {'minimum_tonnes':{'NOx':float('nan')}},{'years':4},{'speed_kmh':float('inf')},
    {'reference_efficiency':0},{'vehicle_month':'2005-13'},
    {'goal':['NOx']},{'start':None},
])
def test_fixed_request_validation(updates):
    with pytest.raises(ValueError):assess(load_portfolio(),request(**updates))


def test_fixed_replay_rejects_resealed_effect_and_constraint_tampering():
    original=assess(load_portfolio(),request())
    for field,value in [('quantities',[2,60]),('constraint_status','fail')]:
        changed=deepcopy(original);changed['candidates'][0][field]=value
        changed.pop('seal');changed['seal']=fingerprint(changed)
        with pytest.raises(ValueError,match='재계산'):validate(changed)
    changed=deepcopy(original);changed['candidates'][0]['component_evidence']['CO']['known_by_case_kg']['speed_20']=9999
    changed.pop('seal');changed['seal']=fingerprint(changed)
    with pytest.raises(ValueError,match='재계산'):validate(changed)


def test_per_policy_contributions_preserve_requested_units_known_effects_and_cost_boundaries():
    material=load_portfolio();original=deepcopy(material)
    d=assess(material,request());rows={row['id']:row for row in d['policy_contributions']}
    assert set(rows)=={'bus_pm_nox','lng_boiler'} and material==original
    bus=rows['bus_pm_nox'];boiler=rows['lng_boiler']
    assert bus['policy']=='bus_pm_nox' and bus['quantity']==3 and bus['public_cost_krw']==47_325_000
    assert boiler['quantity']==60 and boiler['public_cost_krw']==36_000_000
    assert bus['minimum_reductions']['CO'] is None and 'CO' not in bus['assessed_species']
    assert boiler['minimum_reductions']['CO']==pytest.approx(.21205100105374078)
    assert set(bus['assessed_species'])=={'NOx','PM2.5'}
    assert set(boiler['assessed_species'])=={'NOx','CO','PM2.5','PM10'}
    assert set(boiler['increases'])=={'PM2.5','PM10'}
    assert bus['source_boundary']==material['catalog']['vehicle']['boundary']
    assert boiler['source_boundary']==material['catalog']['boiler']['boundary']
    assert all(row['physical_effect_validated'] is False and '산술 귀속' in row['accounting_basis'] for row in rows.values())
    assert validate(json.loads(json.dumps(d)))==d


def test_per_policy_scenario_sum_matches_combined_when_complete_and_keeps_unknowns():
    d=assess(load_portfolio(),request());p=d['candidates'][0];rows=d['policy_contributions']
    # Independent public-data physics, not copied combined-plan arithmetic.
    u=d['unit_response'];vkt=sum(r['vehicle_km'] for r in u['yearly_unit_activity'])
    gas=sum(r['reference_gas_m3'] for r in u['yearly_unit_activity'])
    bus,boiler=rows
    assert bus['scenario_effects_kg']['speed_40']['NOx']==pytest.approx(3*vkt*30.587*40**(-.3548)*1.2*.8/1000)
    assert boiler['scenario_effects_kg']['speed_40']['NOx']==pytest.approx(60*gas/1000*(.81-.243*.8/.923))
    assert boiler['scenario_effects_kg']['speed_40']['CO']==pytest.approx(60*gas/1000*(2.26-1.21*.8/.923))
    for case in p['scenario_effects_kg']:
        for s in ('NOx','PM2.5'):
            assert p['scenario_effects_kg'][case][s]==math.fsum(row['scenario_effects_kg'][case][s] for row in rows)
        assert p['scenario_effects_kg'][case]['CO'] is None
        assert bus['scenario_effects_kg'][case]['CO'] is None
        assert p['component_evidence']['CO']['known_by_case_kg'][case]==boiler['scenario_effects_kg'][case]['CO']
        assert p['scenario_effects_kg'][case]['NH3'] is None
    assert sum(row['public_cost_krw'] for row in rows)==p['public_cost_krw']


@pytest.mark.parametrize('bus_count,boiler_count,expected',[(0,60,['lng_boiler']),(3,0,['bus_pm_nox']),(0,0,[])])
def test_per_policy_contributions_omit_unexecuted_actions(bus_count,boiler_count,expected):
    d=assess(load_portfolio(),request(bus_quantity=bus_count,boiler_quantity=boiler_count))
    assert [row['id'] for row in d['policy_contributions']]==expected
    assert all(row['quantity']>0 for row in d['policy_contributions'])


def test_per_policy_contributions_cannot_be_resealed_to_change_attributed_effects():
    material=load_portfolio();original=deepcopy(material)
    d=assess(material,request());d['policy_contributions'][0]['scenario_effects_kg']['speed_20']['CO']=0.
    d.pop('seal');d['seal']=fingerprint(d)
    with pytest.raises(ValueError,match='재계산'):validate(d)
    assert material==original
