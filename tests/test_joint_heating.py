"""Peak service, shared operating bounds, robust integer sizing and replay."""
from copy import deepcopy
import json
import pytest

from clicomap.planning.heating_dispatch import example_request
from clicomap.planning.joint_heating import assess,size_units,validate,validate_sizing
from clicomap.planning.joint_stationary import MASS_SPECIES
from clicomap.planning.documents import fingerprint


@pytest.fixture(scope='module')
def data():
    from clicomap.data_access.heating_dispatch import load_heating_dispatch
    from clicomap.data_access.power_boundary import load_power_boundary
    from clicomap.data_access.power_actuals import load_power_actuals
    from clicomap.data_access.joint_stationary import load_joint_stationary
    return load_heating_dispatch(),load_power_boundary(),load_power_actuals(),load_joint_stationary()


def request(units=2,**changes):
    heat=example_request();heat['units']=units
    r=dict(heating=heat,grid_profile_ids=['kei21_coal_0','kei21_lng_cc_6'],fuel_factor_id='residential_lng_boiler',
        classification_confirmed=True,volume_basis_confirmed=True,grid_transfer_confirmed=True,
        fine_particle_boundary_confirmed=True,delivery_ratio=.94,
        control_efficiencies={s:0. for s in MASS_SPECIES},electric_boundary='thermal_units_only',
        boundary_note='같은140kWh 열수요. 시험점·같은 보일러 효율 전용·본체만 비교; 부대·대기 전력은 실제0이 아니라 제외.',confirmed=True)
    r.update(changes);return r


def prices(r,gas=1200.,electric=200.):
    r['heating'].update(gas_price_krw_nm3=gas,electric_price_krw_kwh=electric,
        cost_note='설명용 가상 단가, 기본요금·수요요금 제외. 실제 청구액 아님.')
    return r


def search(**changes):
    s=dict(unit_counts=[3,1,2],objective='minimum_units',minimum_reduction_kg={},maximum_energy_cost_krw=None)
    s.update(changes);return s


def row(doc,species,profile='kei21_coal_0'):
    return next(r for r in doc['species_ledger'] if r['pollutant']==species and r['scenario_id']==profile)


def test_peak_deficit_never_becomes_avoided_pollution_or_same_service_saving(data):
    doc=assess(*data,prices(request(1)))
    assert doc['native_heating']['result']['policy_unserved_kwh']==pytest.approx(29.676)
    assert doc['flows']['same_full_service'] is False
    assert all(r['reduction_kg'] is None and r['reduction_bounds_kg'] is None for r in doc['species_ledger'])
    assert doc['costs']['selected_boundary_policy_energy_cost_krw']>0
    assert doc['costs']['selected_boundary_energy_saving_krw'] is None


def test_same_service_uses_certified_power_capacity_pair_and_eight_factors(data):
    doc=assess(*data,request())
    gas=140*3.6/(42.7*.887)
    electric=140*19.6/70.324
    assert doc['flows']['gas_displaced_nm3']==pytest.approx(gas)
    assert doc['flows']['selected_boundary_electric_change_kwh']==pytest.approx(electric)
    assert row(doc,'NOx')['reduction_kg']==pytest.approx(gas/1000*3.7-electric/1000/.94*.462)
    assert row(doc,'SOx')['reduction_kg']==pytest.approx(gas/1000*.01-electric/1000/.94*.317)
    assert row(doc,'SOx')['direction']=='increase_within_bounds'
    assert doc['coverage']==dict(total=18,point_estimates=15,finite_bounds=18)
    assert doc['costs']['policy_cost_count']==1 and doc['costs']['net_present_cost_krw'] is None
    assert doc['native_heating']['result']['policy_core_kwh']!=pytest.approx(140/3.59,rel=1e-5)


def test_backup_capacity_and_existing_boiler_efficiency_change_the_joint_activity(data):
    r=request(1);r['heating'].update(backup_kind='gas_boiler',backup_capacity_kw=30.)
    doc=assess(*data,r)
    assert doc['flows']['same_full_service'] is True
    assert doc['native_heating']['result']['backup_heat_kwh']==pytest.approx(29.676)
    assert doc['flows']['gas_displaced_nm3']==pytest.approx((140-29.676)*3.6/(42.7*.887))
    r['heating']['backup_capacity_kw']=20.
    assert assess(*data,r)['flows']['same_full_service'] is False


def test_explicit_electric_boundaries_do_not_fill_missing_auxiliary_power(data):
    r=request(electric_boundary='with_reported_aux')
    missing=assess(*data,r)
    assert missing['flows']['selected_boundary_electric_change_kwh'] is None
    assert missing['coverage']['finite_bounds']==0
    assert r['heating']['base_aux_kwh'] is None and r['heating']['policy_aux_kwh'] is None
    core=assess(*data,request())
    assert core['coverage']['finite_bounds']==18
    assert core['native_heating']['result']['policy_total_kwh'] is None
    r['heating'].update(base_aux_kwh=100.,policy_aux_kwh=0.,aux_note='설명용 양쪽 전체 부대전력 가정.')
    signed=assess(*data,r)
    assert signed['flows']['selected_boundary_electric_change_kwh']<0
    assert row(signed,'BC')['reduction_bounds_kg'][0]>=0


def test_no_control_or_classification_is_invented(data):
    unknown=assess(*data,request(control_efficiencies={}))
    assert unknown['coverage']['finite_bounds']==18
    assert row(unknown,'NOx')['reduction_kg'] is None
    assert row(unknown,'NOx')['control_efficiency'] is None
    not_matched=assess(*data,request(classification_confirmed=False))
    assert not_matched['flows']['gas_displaced_nm3']>0
    assert not_matched['coverage']['finite_bounds']==0


def test_integer_search_finds_two_units_and_never_averages_away_peak(data):
    doc=size_units(*data,request(),search())
    assert doc['enumeration_complete'] and doc['ranking_complete']
    assert doc['optimal_unit_counts']==[2] and doc['selected_units']==2
    assert [r['units'] for r in doc['candidates']]==[1,2,3]
    assert doc['candidates'][0]['status']=='fail' and doc['candidates'][0]['unserved_heat_kwh']>0
    assert doc['selected_assessment']['flows']['same_full_service'] is True
    changed=request()
    for segment in changed['heating']['segments']:segment['load_kw']=70.
    assert size_units(*data,changed,search())['selected_units']==1


def test_energy_cost_ties_are_not_fake_capital_or_partload_savings(data):
    r=prices(request());r['heating'].update(backup_kind='gas_boiler',backup_capacity_kw=30.)
    doc=size_units(*data,r,search(objective='minimum_energy_cost'))
    assert doc['optimal_unit_counts']==[2,3] and doc['selected_units']==2
    assert doc['selected_assessment']['costs']['actual_installation_paid_krw'] is None
    assert doc['selected_assessment']['costs']['actual_incremental_om_paid_krw'] is None
    r['heating']['electric_price_krw_kwh']=10000.
    assert size_units(*data,r,search(objective='minimum_energy_cost'))['selected_units']==1


def test_energy_frontier_and_price_threshold_help_without_fabricating_prices(data):
    r=request(1);r['heating'].update(backup_kind='gas_boiler',backup_capacity_kw=30.)
    sized=size_units(*data,r,search(objective='minimum_energy_cost'))
    assert sized['optimal_unit_counts']==[]
    assert sized['engineering_pareto_unit_counts']==[1,2]
    assert sized['engineering_frontier_complete']
    change=sized['engineering_transitions'][0]
    expected_gas=29.676*3.6/(42.7*.887)
    expected_electric=29.676*19.6/70.324
    assert change['energy_price_condition']['electric_to_gas_price_ratio_limit']==pytest.approx(expected_gas/expected_electric)
    assert all(x['policy_energy_cost_krw'] is None for x in sized['candidates'])
    d=assess(*data,request())
    condition=d['costs']['energy_price_condition']
    assert condition['electric_to_gas_price_ratio_limit']==pytest.approx((140*3.6/(42.7*.887))/(140*19.6/70.324))
    assert d['costs']['selected_boundary_energy_saving_krw'] is None


def test_real_low_temperature_test_pair_changes_capacity_and_energy_without_weather_fit(data):
    warm=request(1);warm['heating'].update(backup_kind='gas_boiler',backup_capacity_kw=30.)
    assert assess(*data,warm)['flows']['same_full_service'] is True
    cold=request(1);cold['heating'].update(backup_kind='gas_boiler',backup_capacity_kw=30.)
    cold['heating']['segments'][1]['condition_id']='low_temperature'
    cold['heating']['scope_note']='설명용7℃와-15℃ 시험점·출수45℃ 구간 전용. 실제 기상·계절 성능 아님.'
    d=assess(*data,cold)
    assert d['native_heating']['result']['policy_unserved_kwh']==pytest.approx(100-51.959-30)
    cold['heating']['units']=2
    d=assess(*data,cold)
    expected=40*19.6/70.324+100*21.793/51.959
    assert d['flows']['policy_electric_kwh']==pytest.approx(expected)
    assert expected>140*19.6/70.324


def test_an_unknown_competitor_prevents_claiming_global_optimality(data):
    r=prices(request(),gas=None);r['heating'].update(backup_kind='gas_boiler',backup_capacity_kw=30.)
    doc=size_units(*data,r,search(objective='minimum_energy_cost'))
    assert doc['enumeration_complete'] and not doc['ranking_complete']
    assert doc['candidates'][0]['policy_energy_cost_krw'] is None
    assert doc['candidates'][1]['policy_energy_cost_krw'] is not None
    assert doc['best_evaluable_unit_counts']==[2,3]
    assert doc['optimal_unit_counts']==[] and doc['selected_units'] is None
    assert doc['selected_assessment'] is None


def test_robust_pollutant_constraints_cover_every_grid_scenario(data):
    strict=size_units(*data,request(),search(minimum_reduction_kg={'SOx':0.}))
    assert strict['ranking_complete'] and strict['optimal_unit_counts']==[]
    assert strict['candidates'][1]['checks']['SOx']=='not_guaranteed'
    # A signed lower bound explicitly permits at most this much SOx increase.
    permitted=size_units(*data,request(),search(minimum_reduction_kg={'SOx':-.05}))
    assert permitted['selected_units']==2
    one_grid=request(grid_profile_ids=['kei21_lng_cc_6'])
    assert size_units(*data,one_grid,search(minimum_reduction_kg={'NOx':0.}))['selected_units']==2


def test_missing_test_condition_is_not_replaced_by_rated_capacity(data):
    r=request();r['heating']['heatpump_id']='hp-26-11'
    doc=assess(*data,r)
    assert doc['flows']['same_full_service'] is None and doc['coverage']['finite_bounds']==0
    sized=size_units(*data,r,search())
    assert not sized['ranking_complete'] and sized['selected_units'] is None
    assert all(x['status']=='unknown' for x in sized['candidates'])


def test_zero_heat_has_zero_energy_terms_but_no_installation_recommendation(data):
    r=request()
    for segment in r['heating']['segments']:segment['load_kw']=0.
    doc=assess(*data,r)
    assert doc['costs']['selected_boundary_policy_energy_cost_krw']==0.
    assert doc['costs']['selected_boundary_energy_saving_krw']==0.
    assert all(x['reduction_bounds_kg']==[0.,0.] for x in doc['species_ledger'])
    sized=size_units(*data,r,search())
    assert sized['selected_units'] is None and all(x['status']=='no_heat_demand' for x in sized['candidates'])


def test_full_snapshot_replay_catches_resealed_heat_and_sizing_tampering(data):
    before=deepcopy(data);r=request()
    doc=assess(*data,r)
    assert data==before and r==request()
    assert validate(json.loads(json.dumps(doc,sort_keys=True)))==doc
    corrupt=deepcopy(doc);corrupt['native_heating']['result']['policy_unserved_kwh']=999.
    corrupt['seal']=fingerprint({k:v for k,v in corrupt.items() if k!='seal'})
    with pytest.raises(ValueError,match='원래'):validate(corrupt)
    sized=size_units(*data,r,search())
    assert validate_sizing(json.loads(json.dumps(sized,sort_keys=True)))==sized
    sized['selected_units']=1;sized['seal']=fingerprint({k:v for k,v in sized.items() if k!='seal'})
    with pytest.raises(ValueError,match='원래'):validate_sizing(sized)


def test_single_validated_export_bundle_roundtrips_both_record_kinds(data):
    from clicomap.reporting.joint_heating import exports
    for doc in [assess(*data,prices(request())),
                size_units(*data,request(),search(minimum_reduction_kg={'SOx':-.05,'NOx':0.}))]:
        output=exports(doc);replayed=exports(json.loads(output['json']))
        assert output==replayed
        assert output['html'].startswith('<!doctype html>')
        assert '정책비 계산 횟수' in output['html']
        assert len(output['emissions'])==18
        if doc['kind']=='joint_heating_sizing':assert len(output['candidates'])==3
    missing=prices(request(),gas=None);missing['heating'].update(backup_kind='gas_boiler',backup_capacity_kw=30.)
    uncertain=exports(size_units(*data,missing,search(objective='minimum_energy_cost')))
    assert uncertain['emissions']==[]
    assert '최적 대수를 확정하지 않았습니다' in uncertain['summary']
    assert '단가 확인 필요' in uncertain['candidates'][0]['대안_에너지비_원']
    absent=exports(assess(*data,request()))
    assert all(x['값'] is not None for x in absent['costs']+absent['metrics'])
    assert absent['json'].count('null')>0  # Evidence stays missing in the machine record.


def test_report_escapes_user_text_and_csv_cells_cannot_execute_a_formula(data):
    import csv,io
    from clicomap.reporting.joint_heating import exports
    r=request();r['heating']['segments'][0]['label']='<script>alert(1)</script>'
    r['heating']['segments'][1]['label']='=HYPERLINK("bad")'
    output=exports(assess(*data,r))
    assert '<script>' not in output['html'] and '&lt;script&gt;' in output['html']
    cells=[cell for row in csv.reader(io.StringIO(output['csv'].decode('utf-8-sig'))) for cell in row]
    assert not any(cell.startswith('=HYPERLINK') for cell in cells)
    assert any('=HYPERLINK' in cell and cell.startswith('{') for cell in cells)


@pytest.mark.parametrize('bad',[
    {'grid_profile_ids':['kei21_coal_0','kei21_coal_0']},{'fuel_factor_id':'industrial_lng_furnace'},
    {'delivery_ratio':0},{'control_efficiencies':{'NOx':True}},
    {'classification_confirmed':'yes'},{'electric_boundary':'guess_aux_zero'},
])
def test_bad_assessment_inputs_are_rejected(data,bad):
    with pytest.raises(ValueError):assess(*data,request(**bad))


@pytest.mark.parametrize('counts',[[1,1],[True,2],[0,2],list(range(1,52))])
def test_count_search_is_bounded_and_rejects_ambiguous_counts(data,counts):
    with pytest.raises(ValueError):size_units(*data,request(),search(unit_counts=counts))


def test_ui_sizes_peak_then_invalidates_changed_criteria_and_new_question():
    from streamlit.testing.v1 import AppTest
    source='''
import streamlit as st
from clicomap.dashboard.heating_dispatch import render
q=st.text_input('질문',value='히트펌프의 NOx·SOx와 필요한 대수를 검토해줘',key='test_question')
render(q)
'''
    app=AppTest.from_string(source,default_timeout=60).run()
    app.selectbox(key='hd_hp').set_value('hp-26-5')
    app.selectbox(key='hd_boiler').set_value('boiler-26-20')
    app.selectbox(key='hd_heat_value').set_value('energy2022')
    app.button(key='hd_example').click().run()
    app.checkbox(key='hd_confirmed').check().run()
    app.button(key='hd_calculate').click().run()
    assert not app.exception
    app.checkbox(key='hd_joint_proxy').check().run()
    app.button(key='hd_joint_size_calculate').click().run()
    assert not app.exception
    assert any('최소 대수: 2대' in p.value for p in app.markdown)
    assert any('유한한 범위 18개' in c.value for c in app.caption)
    assert any(b.key=='hd_joint_sizing_json' for b in app.get('download_button'))
    app.radio(key='hd_joint_objective').set_value('minimum_energy_cost').run()
    assert not any(b.key=='hd_joint_sizing_json' for b in app.get('download_button'))
    app.button(key='hd_joint_size_calculate').click().run()
    assert any('최적 대수를 확정하지 않았습니다' in p.value for p in app.markdown)
    app.number_input(key='hd_joint_first').set_value(10)
    app.number_input(key='hd_joint_last').set_value(2).run()
    assert app.button(key='hd_joint_size_calculate').disabled
    assert not any(b.key=='hd_joint_sizing_json' for b in app.get('download_button'))
    app.text_input(key='test_question').set_value('새 건물의 히트펌프를 검토해줘').run()
    assert not app.exception
    assert not any(b.key.startswith('hd_joint_') for b in app.get('download_button'))


def test_parent_assistant_preserves_inputs_without_assigning_joint_action_buttons(monkeypatch):
    """The real parent reassigns persistent inputs before remounting each widget."""
    from streamlit.testing.v1 import AppTest
    from clicomap.dashboard import planning_data
    from clicomap.assistant import provider
    def missing():raise OSError('지역 자료 없이 난방 근거만 사용하는 경로')
    monkeypatch.setattr(planning_data,'load_inputs',missing)
    monkeypatch.setattr(provider,'configured',lambda:False)
    app=AppTest.from_string('from clicomap.dashboard.policy_assistant import render\nrender()',default_timeout=60).run()
    app.button(key='assistant_heating_example').click().run()
    app.selectbox(key='hc_analysis_mode').set_value('구간별 용량·보조열원 검토').run()
    app.selectbox(key='hd_hp').set_value('hp-26-5')
    app.selectbox(key='hd_boiler').set_value('boiler-26-20')
    app.selectbox(key='hd_heat_value').set_value('energy2022')
    app.button(key='hd_example').click().run()
    app.checkbox(key='hd_confirmed').check().run()
    app.button(key='hd_calculate').click().run()
    assert not app.exception
    app.checkbox(key='hd_joint_proxy').check().run()
    assert not app.exception  # Previously failed on this second mount in the real app.
    app.button(key='hd_joint_size_calculate').click().run()
    assert not app.exception
    assert app.session_state['hd_joint_sizing_record']['doc']['selected_units']==2
    app.number_input(key='hd_joint_last').set_value(4).run()
    assert not app.exception
    assert not any(b.key=='hd_joint_sizing_json' for b in app.get('download_button'))
    app.button(key='hd_joint_size_calculate').click().run()
    assert any(b.key=='hd_joint_sizing_json' for b in app.get('download_button'))
