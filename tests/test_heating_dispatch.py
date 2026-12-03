"""Independent physical bounds, service comparability and reproducible source snapshots."""
from copy import deepcopy
from hashlib import sha256
import csv
import io
import json

import pytest

from clicomap.data_access.heating_dispatch import BUNDLE, ROOT, load_heating_dispatch
from clicomap.planning.heating_dispatch import assess, example_request
from clicomap.reporting.heating_dispatch import html_report, csv_report, summary


@pytest.fixture
def data():
    return load_heating_dispatch()


def one_peak():
    r = example_request()
    r['segments'] = [r['segments'][1]]
    return r


def costs(r):
    r.update(base_aux_kwh=0.,policy_aux_kwh=0.,gas_price_krw_nm3=1200.,electric_price_krw_kwh=200.,
        aux_note='설명용 부대·대기·펌프전력 제외0 가정.',cost_note='설명용 가상 단가·세금포함, 기본/수요요금 제외.')
    return r


def test_reused_panel_unchanged_and_new_costs_are_not_paid(data):
    assert len(data['records']['heatpumps'])==11
    assert data['review']['condition_pairs']==44
    assert data['review']['capacity_role_ambiguous_pairs']==1
    reviews = data['review']['new_source_review']
    assert all(x['adopted_as_model_input'] is False for x in reviews)
    assert reviews[0]['installed_cost_krw_mw']==620000000
    assert reviews[0]['actual_installation_paid_krw'] is None
    assert reviews[0]['annual_om_fraction_assumed']==.015
    assert reviews[1]['literal_diagnostic']['cop']<0
    for s in data['manifest']['sources']:
        path = ROOT/s['path']
        if path.exists():
            assert sha256(path.read_bytes()).hexdigest()==s['sha256']


def test_one_hour_peak_respects_measured_capacity_and_power(data):
    d = assess(data,one_peak()); x = d['result']; row = d['rows'][0]
    assert x['demand_kwh']==100
    assert x['hp_heat_kwh']==pytest.approx(70.324)
    assert x['hp_main_kwh']==pytest.approx(19.6)
    assert x['policy_unserved_kwh']==pytest.approx(29.676)
    assert row['runtime_h_per_unit']==1
    assert row['heat_balance_residual_kwh']==pytest.approx(0,abs=1e-12)
    assert x['same_full_demand_met_assuming_inputs'] is False
    assert x['same_service_energy_cost_saving_krw'] is None
    assert d['heatpump_snapshot']['reported_rated_heating_capacity_w']==70000
    assert row['performance_snapshot']['reported_capacity_w']==70324


def test_averaging_load_hides_peak_deficit(data):
    r = example_request(); peak = assess(data,r)
    for s in r['segments']:
        s['load_kw']=70.
    averaged = assess(data,r)
    assert peak['result']['demand_kwh']==averaged['result']['demand_kwh']==140
    assert peak['result']['policy_unserved_kwh']==pytest.approx(29.676)
    assert averaged['result']['policy_unserved_kwh']==0
    assert averaged['result']['same_full_demand_met_assuming_inputs'] is True


def test_equal_duty_two_units_and_cop_are_distinct(data):
    r = one_peak(); r['units']=2
    d = assess(data,r); x = d['result']; row = d['rows'][0]
    assert x['hp_heat_kwh']==100 and x['policy_unserved_kwh']==0
    assert row['runtime_h_per_unit']==pytest.approx(100/140.648)
    assert x['hp_main_kwh']==pytest.approx(100*19600/70324)
    assert x['hp_main_kwh']!=pytest.approx(100/3.59,rel=1e-5)
    assert row['performance_snapshot']['reported_cop']==3.59
    assert x['actual_capacity_feasibility_verified'] is False


def test_shortage_is_not_cost_saving_and_backup_is_not_unlimited(data):
    r = costs(one_peak()); d = assess(data,r)
    assert d['result']['policy_supply_energy_cost_krw']==pytest.approx(3920)
    assert d['result']['same_service_energy_cost_saving_krw'] is None
    r.update(backup_kind='gas_boiler',backup_capacity_kw=20.)
    d = assess(data,r); x=d['result']
    assert x['backup_heat_kwh']==20 and x['policy_unserved_kwh']==pytest.approx(9.676)
    assert x['same_service_energy_cost_saving_krw'] is None
    r['backup_capacity_kw']=30.
    d = assess(data,r); x=d['result']
    assert x['backup_heat_kwh']==pytest.approx(29.676) and x['policy_unserved_kwh']==0
    assert x['backup_gas_nm3']*42.7*.887/3.6==pytest.approx(29.676)
    assert x['same_full_demand_met_assuming_inputs'] is True
    assert x['same_service_energy_cost_saving_krw']==pytest.approx(x['base_supply_energy_cost_krw']-x['policy_supply_energy_cost_krw'])
    r['electric_price_krw_kwh']=10000.
    assert assess(data,r)['result']['same_service_energy_cost_saving_krw']<0


def test_baseline_shortage_also_blocks_equal_service_comparison(data):
    r = costs(one_peak()); r.update(units=2,base_capacity_kw=90.)
    x = assess(data,r)['result']
    assert x['base_unserved_kwh']==10 and x['policy_unserved_kwh']==0
    assert x['same_service_energy_cost_saving_krw'] is None
    assert x['base_gas_nm3']*42.7*.887/3.6==pytest.approx(90)


def test_electric_backup_losses_missing_aux_and_zero_load(data):
    r=costs(one_peak()); r.update(backup_kind='electric_resistance',backup_capacity_kw=40.,electric_backup_efficiency=.8)
    x=assess(data,r)['result']
    assert x['backup_electric_kwh']==pytest.approx(29.676/.8)
    assert x['backup_gas_nm3']==0
    r['policy_aux_kwh']=None
    x=assess(data,r)['result']
    assert x['policy_total_kwh'] is None and x['same_service_energy_cost_saving_krw'] is None
    r['segments'][0]['load_kw']=0
    d=assess(data,r)
    assert d['result']['demand_kwh']==d['result']['hp_main_kwh']==d['result']['backup_electric_kwh']==0
    assert d['rows'][0]['runtime_h_per_unit']==0


def test_discrete_conditions_and_incomplete_pair_not_zero_summed(data):
    r=example_request(); r['heatpump_id']='hp-26-11'
    r['segments'][1]['condition_id']='low_temperature'
    d=assess(data,r); x=d['result']
    assert x['complete'] is False and x['hp_heat_kwh'] is None and x['policy_unserved_kwh'] is None
    assert x['same_full_demand_met_assuming_inputs'] is None
    assert x['known_policy_hours']==1 and x['known_hp_heat_subtotal_kwh']==pytest.approx(40.333)
    assert '1/2h' in summary(d)
    assert d['rows'][0]['hp_heat_kwh'] is None and d['rows'][0]['issues']
    r=one_peak(); r['segments'][0]['condition_id']='low_temperature'
    x=assess(data,r)['result']
    assert x['hp_heat_kwh']==pytest.approx(51.959) and x['hp_main_kwh']==pytest.approx(21.793)


def test_source_cop_disagreement_preserved_not_repaired(data):
    r=one_peak(); r['heatpump_id']='hp-26-11'; r['segments'][0]['condition_id']='defrost'
    d=assess(data,r); row=d['rows'][0]
    assert row['issues'] and row['performance_snapshot']['reported_cop']==2.76
    assert d['result']['hp_heat_kwh']==pytest.approx(49.426)
    assert d['result']['hp_main_kwh']==pytest.approx(17.863)
    assert d['validated_weather_or_partload_model'] is False
    for k in ('actual_installation_paid_krw','actual_incremental_om_paid_krw','nox_reduction_kg','pm25_reduction_kg','health_benefit_krw','full_net_benefit_krw'):
        assert d['result'][k] is None


@pytest.mark.parametrize('changes',[
    {'confirmed':False},{'confirmed':1},{'units':0},{'units':1.5},{'units':True},
    {'base_capacity_kw':None},{'base_capacity_kw':float('nan')},{'base_capacity_kw':1e308},
    {'backup_kind':'unlimited'},{'backup_kind':[]},{'backup_capacity_kw':1},
    {'backup_kind':'gas_boiler','backup_capacity_kw':None},
    {'backup_kind':'gas_boiler','backup_capacity_kw':30.,'electric_backup_efficiency':1},
    {'backup_kind':'electric_resistance','backup_capacity_kw':30.,'electric_backup_efficiency':0},
    {'backup_kind':'electric_resistance','backup_capacity_kw':30.,'electric_backup_efficiency':1.1},
    {'base_aux_kwh':0},{'gas_price_krw_nm3':1000},{'segments':[]},
    {'scope_note':''},{'question':'x'*4001},{'heatpump_id':None},{'boiler_id':'boiler-26-21'},
])
def test_invalid_or_unstated_inputs(data,changes):
    r=example_request();r.update(changes)
    with pytest.raises(ValueError):
        assess(data,r)


@pytest.mark.parametrize('changes',[
    {'hours':0},{'hours':True},{'hours':float('inf')},{'load_kw':-1},{'load_kw':None},
    {'condition_id':'outside_0C'},{'condition_id':[]},{'evidence':'실측확정'},{'note':''},
])
def test_segment_bounds(data,changes):
    r=example_request();r['segments'][0].update(changes)
    with pytest.raises(ValueError):
        assess(data,r)


def test_period_cannot_exceed_one_year(data):
    r=example_request()
    for s in r['segments']:
        s['hours']=5000
    with pytest.raises(ValueError,match='8,760'):
        assess(data,r)


def test_export_replay_json_key_order_escaping_and_copy_isolation(data,tmp_path):
    r=example_request(); d=assess(data,r)
    archived=json.loads((BUNDLE/'heating-dispatch-review.json').read_text('utf-8'))
    replay_data=deepcopy(data)
    # A fresh calculation identifies the running code. Reproduce the sealed report
    # with its recorded code IDs while comparing every source version and value.
    for name in ('planning/heating_dispatch.py','reporting/heating_dispatch.py'):
        assert d['data_versions'][name]==sha256((ROOT/'clicomap'/name).read_bytes()).hexdigest()
        replay_data['versions'][name]=archived['data_versions'][name]
    assert assess(replay_data,r)==archived
    assert (BUNDLE/'heating-dispatch-review.html').read_bytes()==html_report(archived).encode()
    assert (BUNDLE/'heating-dispatch-review.csv').read_bytes()==csv_report(archived).encode()
    reopened=json.loads(json.dumps(d,sort_keys=True))
    assert html_report(reopened)==html_report(d) and csv_report(reopened)==csv_report(d)
    exported=list(csv.DictReader(io.StringIO(csv_report(d).lstrip('\ufeff'))))
    assert json.loads(exported[0]['value_json'])==d
    r['question']='<script>bad</script>';r['segments'][0]['label']='=SUM(A1)'
    malicious=assess(data,r);html=html_report(malicious)
    assert '<script>bad</script>' not in html and '&lt;script&gt;' in html
    assert all(not cell.startswith(('=','+','-','@')) for row in csv.reader(io.StringIO(csv_report(malicious).lstrip('\ufeff'))) for cell in row)
    data['records']['heatpumps'].clear();r['segments'].clear()
    assert d['heatpump_snapshot']['model']=='KCHH020LDG3' and len(d['request']['segments'])==2
    for name in ('source_review.json','source_manifest.json','audit.json'):
        (tmp_path/name).write_bytes((BUNDLE/name).read_bytes())
    (tmp_path/'source_review.json').write_text('{}',encoding='utf-8')
    with pytest.raises(ValueError,match='해시'):
        load_heating_dispatch(tmp_path)
