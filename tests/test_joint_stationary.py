"""Independent arithmetic, sign changes, source precision and partial boundaries."""
from copy import deepcopy
import json
import pytest

from clicomap.planning.joint_stationary import assess,validate,matrix_rows
from clicomap.planning.documents import fingerprint,dumps


@pytest.fixture(scope='module')
def data():
    from clicomap.data_access.combustion import load_combustion
    from clicomap.data_access.site_energy import load_site_energy
    from clicomap.data_access.power_boundary import load_power_boundary
    from clicomap.data_access.power_actuals import load_power_actuals
    from clicomap.data_access.joint_stationary import load_joint_stationary
    return load_combustion(),load_site_energy(),load_power_boundary(),load_power_actuals(),load_joint_stationary()


def request(**changes):
    r=dict(case_id='sejin_ir_drying',profile_ids=['kei21_coal_0','kei21_lng_cc_6'],confirmed=True,
        classification_confirmed=True,volume_basis_confirmed=True,grid_transfer_confirmed=True,
        control_efficiencies={'NOx':0.,'PM2.5':0.},fine_particle_boundary_confirmed=True,
        joint_control_efficiencies={s:0. for s in ['SOx','VOC','NH3','CO','PM10','TSP']})
    r.update(changes);return r


def row(doc,species,profile='kei21_coal_0'):
    return next(r for r in doc['species_ledger'] if r['pollutant']==species and r['scenario_id']==profile)


def test_domestic_source_has_eight_species_and_legacy_factor_pair_matches(data):
    catalog=data[-1]['catalog']
    assert len(catalog['fuel_factors'])==3 and len(catalog['grid_factors'])==12
    for factor in data[0]['catalog']['factors']:
        if factor['id'] in catalog['fuel_factors']:
            joint=catalog['fuel_factors'][factor['id']]['coefficients']
            assert joint['NOx']==factor['nox'] and joint['PM2.5']==factor['pm25']
            assert len(joint)==8
    assert all(not key.startswith('kei21_lng_chp') for key in catalog['grid_factors'])


def test_same_actual_electrification_reduces_nox_but_increases_sox_under_coal(data):
    doc=assess(*data,request())
    # Source LNG74,378Nm3/year; extra132,000kWh/year; supply ratio.94 once.
    expected=.01*74378/1000-.317*132000/1000/.94
    assert row(doc,'SOx')['reduction_kg']==pytest.approx(expected)
    assert row(doc,'SOx')['direction']=='increase_within_bounds'
    assert row(doc,'NOx')['reduction_kg']==pytest.approx(3.7*74.378-.462*132/.94)
    assert row(doc,'NOx')['direction']=='reduction_within_bounds'
    assert row(doc,'SOx','kei21_lng_cc_6')['direction']=='reduction_within_bounds'
    assert doc['costs']['policy_cost_count']==1 and doc['costs']['reported_investment_krw']==291000000
    assert doc['coverage']==dict(point_estimates=15,finite_bounds=18,total=18)
    assert len(matrix_rows(doc))==9


def test_rounded_zero_is_not_physical_zero_and_bc_has_only_subset_range(data):
    doc=assess(*data,request())
    nh3=row(doc,'NH3')
    assert nh3['upstream_change_kg'] is None and nh3['reduction_kg'] is None
    assert nh3['upstream_change_bounds_kg']==pytest.approx([0.,.0005*132/.94])
    assert nh3['reduction_bounds_kg']==pytest.approx([.051*74.378-.0005*132/.94,.051*74.378])
    bc=row(doc,'BC')
    assert bc['reduction_kg'] is None
    assert bc['reduction_bounds_kg']==pytest.approx([-(.011+.0005)*132/.94,.03*74.378])
    assert bc['direction']=='direction_unresolved'
    assert doc['assumptions']['intervals_are_confidence_intervals'] is False


def test_missing_control_is_bounded_without_assigning_an_average_or_zero(data):
    doc=assess(*data,request(joint_control_efficiencies={}))
    co=row(doc,'CO')
    assert co['control_efficiency'] is None and co['onsite_outlet_replaced_kg'] is None
    assert co['onsite_outlet_bounds_kg']==pytest.approx([0,1.344*74.378])
    assert co['reduction_kg'] is None and co['direction']=='direction_unresolved'
    assert co['reduction_bounds_kg']==pytest.approx([-(.101+.0005)*132/.94,1.344*74.378-(.101-.0005)*132/.94])
    assert all(r['reduction_bounds_kg'] is not None for r in doc['species_ledger'])


def test_joint_particle_constraints_tighten_unknowns_and_reject_impossible_controls(data):
    # Equal published LNG PM factors, known PM2.5 outlet and nesting can identify
    # the other particle outlets without inventing their removal efficiencies.
    doc=assess(*data,request(joint_control_efficiencies={}))
    assert row(doc,'PM10')['control_efficiency'] is None
    assert row(doc,'PM10')['onsite_outlet_bounds_kg']==pytest.approx([.03*74.378]*2)
    assert row(doc,'TSP')['onsite_outlet_replaced_kg']==pytest.approx(.03*74.378)
    req=request();req['joint_control_efficiencies']['TSP']=1.
    with pytest.raises(ValueError,match='충돌'):assess(*data,req)
    # The nesting assumption is explicit and can be disabled for unmatched
    # measurement boundaries rather than silently forcing incompatible values.
    req['fine_particle_boundary_confirmed']=False
    assert row(assess(*data,req),'TSP')['onsite_outlet_replaced_kg']==0.


def test_latest_particle_gap_uses_tsp_upper_bound_only_after_explicit_boundary(data):
    doc=assess(*data,request(profile_ids=['komipo25_0']))
    pm=row(doc,'PM2.5','komipo25_0')
    assert pm['upstream_change_kg'] is None and pm['reduction_kg'] is None
    assert pm['upstream_change_bounds_kg']==pytest.approx([0,.0075*132/.94])
    assert row(doc,'SOx','komipo25_0')['reduction_kg']==pytest.approx(.74378-.115*132/.94)
    unconfirmed=assess(*data,request(profile_ids=['komipo25_0'],fine_particle_boundary_confirmed=False))
    assert row(unconfirmed,'PM2.5','komipo25_0')['reduction_bounds_kg'] is None
    assert row(unconfirmed,'BC','komipo25_0')['reduction_bounds_kg'] is None
    assert row(doc,'CO','komipo25_0')['reduction_bounds_kg'] is None


@pytest.mark.parametrize('delta',[0.,-5000.,5000.])
def test_zero_and_signed_auxiliary_power_preserve_interval_direction(data,delta):
    doc=assess(*data,request(case_id='cp_heat_recovery',cp_auxiliary_delta_kwh=delta))
    bc=row(doc,'BC');nh3=row(doc,'NH3')
    assert bc['reduction_bounds_kg'][0]<=bc['reduction_bounds_kg'][1]
    if delta<=0:assert bc['reduction_bounds_kg'][0]>=0
    if delta==0:
        assert bc['direction']=='nonnegative_within_bounds'
        assert nh3['upstream_change_kg']==0
        assert nh3['reduction_kg']==pytest.approx(.051*70.6948)


def test_zero_bc_is_only_identified_after_zero_particle_outlet_and_no_power_change(data):
    req=request(case_id='cp_heat_recovery',cp_auxiliary_delta_kwh=0.,control_efficiencies={'NOx':0.,'PM2.5':1.})
    doc=assess(*data,req)
    assert row(doc,'BC')['reduction_kg']==0.
    assert row(doc,'BC')['onsite_outlet_replaced_kg']==0.
    assert row(doc,'BC')['reduction_bounds_kg']==[0.,0.]
    assert row(doc,'BC')['direction']=='zero_within_boundary'


def test_three_case_replay_exports_and_resealed_result_tampering(data):
    from clicomap.reporting.joint_stationary import html_report,csv_report,exports,rows
    for cid in ['sejin_ir_drying','cp_heat_recovery','gamjeon_geothermal_2021']:
        req=request(case_id=cid)
        if cid=='cp_heat_recovery':req['cp_auxiliary_delta_kwh']=0.
        if cid=='gamjeon_geothermal_2021':req.update(heat_value_id='energy2022',gas_energy_basis='gross',service_equivalent=True)
        doc=assess(*data,req)
        roundtrip=json.loads(json.dumps(doc,sort_keys=True))
        assert validate(roundtrip)==doc
        assert html_report(roundtrip)==html_report(doc) and csv_report(roundtrip)==csv_report(doc)
        combined=exports(roundtrip)
        assert combined['html']==html_report(doc) and combined['csv']==csv_report(doc)
        assert combined['json']==dumps(doc)
        assert combined['rows']==rows(doc)
        assert doc['coverage']['finite_bounds']==18
        assert doc['ambient_concentration'] is None and doc['health_benefit'] is None
    forged=deepcopy(doc);forged['species_ledger'][0]['reduction_kg']=999.
    forged['seal']=fingerprint({k:v for k,v in forged.items() if k!='seal'})
    with pytest.raises(ValueError,match='자료|물질수지'):validate(forged)


def test_nested_native_tampering_rejected_by_full_replay_even_with_new_seals(data):
    from clicomap.reporting.joint_stationary import exports
    doc=assess(*data,request())
    native=doc['native_joint']
    native['native_result']['rows'][0]['conditional_net_replaced_kg']=123456.
    native['seal']=fingerprint({k:v for k,v in native.items() if k!='seal'})
    doc['seal']=fingerprint({k:v for k,v in doc.items() if k!='seal'})
    with pytest.raises(ValueError,match='물질수지'):validate(doc)
    with pytest.raises(ValueError,match='물질수지'):exports(doc)


@pytest.mark.parametrize('change',[
    {'joint_control_efficiencies':{'SOx':-1}}, {'joint_control_efficiencies':{'SOx':True}},
    {'joint_control_efficiencies':{'NOx':0}}, {'joint_control_efficiencies':{'fake':0}},
    {'fine_particle_boundary_confirmed':'yes'},
])
def test_invalid_or_conflicting_new_inputs_are_rejected(data,change):
    with pytest.raises(ValueError):assess(*data,request(**change))


def test_source_loader_rejects_altered_numeric_table(tmp_path):
    from clicomap.data_access.joint_stationary import BUNDLE,load_joint_stationary
    changed=BUNDLE.read_bytes().replace(b'1.344',b'9.344',1)
    path=tmp_path/'factors.json';path.write_bytes(changed)
    with pytest.raises(ValueError,match='지문'):load_joint_stationary(path)


def test_ui_default_unknown_controls_show_finite_ranges_and_downloads():
    from streamlit.testing.v1 import AppTest
    app=AppTest.from_string('from clicomap.dashboard.combustion import render\nrender()',default_timeout=45).run()
    app.selectbox(key='cb_case').set_value('sejin_ir_drying')
    app.checkbox(key='cb_class').check()
    app.checkbox(key='cb_volume').check()
    app.checkbox(key='cb_transfer').check()
    app.checkbox(key='cb_confirm').check().run()
    assert not app.exception
    matrices=[frame.value for frame in app.dataframe if len(frame.value)==9]
    assert any('범위' in str(frame.iloc[0,1]) for frame in matrices)
    assert any(b.key=='cb_joint_bounds_json' for b in app.get('download_button'))
    assert app.checkbox(key='cb_joint_particles').value is True
    assert any('18개 물질·발전원 조합' in c.value and '유한한 범위 18개' in c.value for c in app.caption)
