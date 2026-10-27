"""Thermal balance, missing inputs, source metric boundaries and signed comparisons."""
from copy import deepcopy
from hashlib import sha256
import csv
import io
import json

import pytest

from clicomap.data_access.heating_certificates import BUNDLE,ROOT,load_heating_certificates
from clicomap.planning.heating_certificates import assess
from clicomap.reporting.heating_certificates import html_report,csv_report
from scripts.research.build_heating_certificates import efficiency
from scripts.research.export_heating_certificates import example_request


@pytest.fixture
def data():return load_heating_certificates()


def test_registry_grain_and_incomplete_coverage(data):
    records=data['records']
    assert len(records['heatpumps'])==11 and len(records['boilers'])==499
    assert sum(b['comparison_eligible'] for b in records['boilers'])==13
    assert records['coverage']['boiler_list_count']==500
    assert records['coverage']['boiler_coverage_complete'] is False
    assert all(not any(k in b for k in ('address','phone','email')) for b in records['boilers'])
    hp=next(r for r in records['heatpumps'] if r['id']=='hp-26-5')
    assert hp['reported_rated_heating_capacity_w']==70000
    assert hp['condition_capacities_w']['heating1']==70324
    assert hp['condition_capacities_w']['low_temperature']==51959
    assert hp['condition_performance']['low_temperature']['reported_effective_power_w']==21793
    assert hp['cooling_eer']==3.08 and hp['heating_cop']['heating1']==3.59
    for s in data['manifest']['sources']:
        p=ROOT/s['path']
        if p.exists():assert sha256(p.read_bytes()).hexdigest()==s['sha256']
    assert data['audit']['quality']['condition_performance_records']==44
    assert data['audit']['quality']['capacity_role_ambiguous']==1
    assert data['audit']['quality']['cop_usual_rounding_not_matched']==1
    prior=ROOT/data['audit']['prior_revision']['path']
    for n,digest in data['audit']['prior_revision']['outputs'].items():
        assert sha256((prior/n).read_bytes()).hexdigest()==digest


def test_source_detail_ambiguity_and_cop_pairing_are_not_silently_repaired(data):
    r=example_request();r.update(heatpump_id='hp-26-11',condition_id='heating1')
    d=assess(data,r);p=d['condition_performance_snapshot']
    assert p['reported_capacity_w']==66565 and p['capacity_role_ambiguous'] is True
    assert p['reported_rated_capacity_w'] is None
    r['condition_id']='defrost';d=assess(data,r);p=d['condition_performance_snapshot']
    assert p['reported_capacity_w']==49426 and p['reported_effective_power_w']==17863
    assert p['reported_cop']==2.76 and p['derived_capacity_power_ratio']==pytest.approx(2.766948440911381)
    assert p['usual_2dp_rounding_overlap'] is False
    assert d['result']['heatpump_main_kwh']==pytest.approx(100000/2.76)
    assert d['result']['capacity_feasible'] is None


@pytest.mark.parametrize('label,expected',[
    ('열효율(총발열량기준)[%] : 88.7 입열율(정격출력기준)[%] : 0',.887),
    ('열효율(총발열량기준)[%] : 입열율(정격출력기준)[%] : 130.3',None),
    ('열효율(총발열량기준)[%] : 0 입열율(정격출력기준)[%] : 120.4',None),
    ('90.3%(총발열량 기준)',.903),('90.5%(HEB-1000SG 모델기준)',None),
])
def test_hhv_efficiency_is_not_heat_input_rate(label,expected):
    assert efficiency(label)==expected


def test_energy_conservation_under_reported_hhv_and_cop(data):
    d=assess(data,example_request()); x=d['result']
    assert x['gas_nm3']==pytest.approx(9504.975590694627)
    assert x['heatpump_main_kwh']==pytest.approx(27855.15320334262)
    assert x['gas_nm3']*42.7*.887/3.6==pytest.approx(100000)
    assert x['heatpump_main_kwh']*3.59==pytest.approx(100000)
    assert x['heatpump_total_kwh'] is None and x['additional_power_kwh'] is None
    assert x['assumed_energy_cost_saving_krw'] is None
    assert x['assumed_net_nox_reduction_kg'] is None and x['health_benefit_krw'] is None
    assert x['seasonal_cop'] is None and x['capacity_feasible'] is None
    assert d['validated_seasonal_or_weather_model'] is False


def test_test_conditions_do_not_turn_into_weather_curve(data):
    r=example_request(); d=assess(data,r)
    c=d['condition_snapshot'];assert (c['air_dry_c'],c['inlet_water_c'],c['outlet_water_c'])==(7,40,45)
    r['condition_id']='heating2'; hot=assess(data,r)
    assert hot['condition_snapshot']['outlet_water_c']==55
    assert hot['result']['heatpump_main_kwh']==pytest.approx(100000/2.98)
    r['condition_id']='low_temperature'; cold=assess(data,r)
    assert cold['condition_snapshot']['air_dry_c']==-15
    assert cold['result']['heatpump_main_kwh']==pytest.approx(42016.80672268908)
    r['condition_id']='defrost'; frost=assess(data,r)
    assert frost['condition_snapshot']['outlet_water_c'] is None
    assert frost['result']['heatpump_main_kwh']==pytest.approx(100000/2.76)


def cost_request():
    r=example_request();r.update(boiler_aux_kwh=1000.,heatpump_aux_kwh=2000.,gas_price_krw_nm3=1200.,
        electric_price_krw_kwh=200.,cost_note='설명용 동일기간·세금 포함 가상요금. 보조전력 가정.')
    return r


def test_auxiliary_power_and_signed_cost(data):
    r=cost_request();d=assess(data,r);x=d['result']
    assert x['heatpump_total_kwh']==pytest.approx(29855.15320334262)
    assert x['additional_power_kwh']==pytest.approx(28855.15320334262)
    assert x['assumed_energy_cost_saving_krw']==pytest.approx(5634940.068165028)
    r['electric_price_krw_kwh']=1000
    assert assess(data,r)['result']['assumed_energy_cost_saving_krw']<0
    r['heatpump_aux_kwh']=None
    assert assess(data,r)['result']['assumed_energy_cost_saving_krw'] is None
    r.update(heatpump_aux_kwh=0,boiler_aux_kwh=0,gas_price_krw_nm3=0,electric_price_krw_kwh=0)
    assert assess(data,r)['result']['assumed_energy_cost_saving_krw']==0


def test_power_proxy_nox_and_unknown_boiler_factor(data):
    r=cost_request();r.update(grid_id='komipo25_0',grid_proxy_confirmed=True)
    d=assess(data,r);x=d['result']
    assert x['assumed_additional_power_nox_kg']==pytest.approx(1.5581782729805015)
    assert x['assumed_net_nox_reduction_kg'] is None
    r.update(gas_nox_factor_kg_knm3=.1,emissions_note='설명용 제어반영 NOx 가상계수. 현장검증 없음.')
    d=assess(data,r)
    assert d['result']['assumed_net_nox_reduction_kg']<0
    assert d['result']['pm25_reduction_kg'] is None
    assert d['grid_snapshot']['rounding_quantum']==.001
    r['boiler_aux_kwh']=100000
    assert assess(data,r)['result']['assumed_additional_power_nox_kg']<0


@pytest.mark.parametrize('changes',[
    {'confirmed':False},{'confirmed':1},{'heatpump_id':None},{'boiler_id':'boiler-26-21'},
    {'boiler_id':'boiler-26-29'},{'condition_id':'cooling'},{'condition_id':'outside_0C'},
    {'scope_note':''},{'heat_value_id':None},{'useful_heat_kwh':0},{'useful_heat_kwh':True},
    {'useful_heat_kwh':float('nan')},{'useful_heat_kwh':1e308},{'boiler_aux_kwh':-1},
    {'heatpump_aux_kwh':float('inf')},{'gas_price_krw_nm3':1000},
    {'grid_id':'komipo25_0','grid_proxy_confirmed':False},{'gas_nox_factor_kg_knm3':0},
])
def test_boundary_validation(data,changes):
    r=example_request();r.update(changes)
    with pytest.raises(ValueError):assess(data,r)


def test_reports_are_isolated_escaped_reproducible_and_notebook_executes(data,tmp_path):
    r=example_request();d=assess(data,r)
    assert json.loads((BUNDLE/'heating-certificates-review.json').read_text(encoding='utf-8'))==d
    assert (BUNDLE/'heating-certificates-review.html').read_bytes()==html_report(d).encode()
    assert (BUNDLE/'heating-certificates-review.csv').read_bytes()==csv_report(d).encode()
    row=next(csv.DictReader(io.StringIO(csv_report(d).lstrip('\ufeff'))))
    assert json.loads(row['value_json'])==d
    r['question']='<script>1</script>';html=html_report(assess(data,r))
    assert '<script>1</script>' not in html and '&lt;script&gt;' in html
    data['records']['heatpumps'].clear()
    assert d['heatpump_snapshot']['model']=='KCHH020LDG3'
    note=json.loads((BUNDLE/'review.ipynb').read_text(encoding='utf-8'));scope={}
    for cell in note['cells']:
        if cell['cell_type']=='code':
            assert cell['execution_count'] and cell['outputs']
            exec(compile(''.join(cell['source']),'<trusted-heating-test>','exec'),scope)
    for name in ('records.json','source_manifest.json','audit.json'):
        (tmp_path/name).write_bytes((BUNDLE/name).read_bytes())
    (tmp_path/'records.json').write_text('{}',encoding='utf-8')
    with pytest.raises(ValueError,match='해시'):load_heating_certificates(tmp_path)
