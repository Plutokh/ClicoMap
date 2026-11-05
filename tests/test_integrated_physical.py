"""Actual Korean activity + explicit engineering/grid assumptions, not observed lift."""
from copy import deepcopy
import json
import pytest
from clicomap.planning.integrated_physical import assess_combustion_joint,validate,matrix_rows
from clicomap.planning.documents import fingerprint


@pytest.fixture(scope='module')
def sources():
    from clicomap.data_access.combustion import load_combustion
    from clicomap.data_access.site_energy import load_site_energy
    from clicomap.data_access.power_boundary import load_power_boundary
    from clicomap.data_access.power_actuals import load_power_actuals
    return load_combustion(),load_site_energy(),load_power_boundary(),load_power_actuals()


def request():
    return dict(case_id='sejin_ir_drying',profile_ids=['kei21_coal_0','komipo25_0'],confirmed=True,
        classification_confirmed=True,volume_basis_confirmed=True,grid_transfer_confirmed=True,
        control_efficiencies={'NOx':0.,'PM2.5':0.})


def test_actual_case_reuses_native_mass_balance_and_one_policy_cost(sources):
    doc=assess_combustion_joint(*sources,request())
    assert len(doc['species_ledger'])==18 and len(matrix_rows(doc))==9
    for native in doc['native_result']['rows']:
        row=next(r for r in doc['species_ledger'] if r['scenario_id']==native['profile_id'] and r['pollutant']==native['pollutant'])
        value=native['conditional_net_replaced_kg']
        assert row['reduction_tonnes']==(None if value is None else pytest.approx(value/1000))
    assert doc['costs']['policy_cost_count']==1 and doc['costs']['reported_investment_krw']>0
    assert doc['costs']['actual_annual_om_krw'] is None and doc['costs']['net_present_cost_krw'] is None
    assert doc['ambient_concentration'] is None and doc['health_benefit'] is None
    assert all(r['reduction_tonnes'] is None for r in doc['species_ledger'] if r['pollutant']=='SOx')


def test_missing2025_pm_is_not_filled_from2018_and_missing_control_is_not_zero(sources):
    doc=assess_combustion_joint(*sources,request())
    row=next(r for r in doc['species_ledger'] if r['scenario_id']=='komipo25_0' and r['pollutant']=='PM2.5')
    assert row['reduction_tonnes'] is None and row['status']=='missing_required_boundary'
    req=request();req['control_efficiencies']={'NOx':None,'PM2.5':None}
    incomplete=assess_combustion_joint(*sources,req)
    assert all(r['reduction_tonnes'] is None for r in incomplete['species_ledger'])


def test_source_model_and_projection_are_both_replayed_after_json_roundtrip(sources):
    doc=assess_combustion_joint(*sources,request())
    assert validate(json.loads(json.dumps(doc,sort_keys=True)))==doc
    forged=deepcopy(doc);forged['species_ledger'][0]['reduction_tonnes']=999.
    forged['seal']=fingerprint({k:v for k,v in forged.items() if k!='seal'})
    with pytest.raises(ValueError,match='물리모형'):
        validate(forged)


def test_existing_engineering_ui_exports_joint_unknowns_without_needing_loader_in_calculation():
    from streamlit.testing.v1 import AppTest
    app=AppTest.from_string('from clicomap.dashboard.combustion import render\nrender()',default_timeout=45).run()
    app.checkbox(key='cb_confirm').check().run()
    assert not app.exception
    assert app.get('download_button')[-1].key=='cb_joint_json'
    assert any(len(frame.value)==9 for frame in app.dataframe)
