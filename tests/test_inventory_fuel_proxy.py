from copy import deepcopy
from pathlib import Path
import hashlib,json
import pytest
from clicomap.planning.inventory_fuel_proxy import add_to_units,validate_applicability,PERMISSIONS
from clicomap.planning.calendar_policy import unit_response
from clicomap.data_access.inventory_fuel_proxy import load_inventory_fuel_proxy,FOLDER
from inventory_proxy_support import material,request


def original():
    m=material();r=request();r.pop('inventory_fuel_permissions');r.pop('policy_fund_caps_krw');r.pop('policy_focus')
    u,_=unit_response(m,r);return m,u


def test_explicit_proxy_adds_only_three_species_and_keeps_lab_pm_increase():
    m,u=original();before=deepcopy(u)
    v,rows=add_to_units(u,m['inventory_fuel_facts'],{key:True for key in PERMISSIONS})
    assert u==before and v['actions'][0]==u['actions'][0]
    assert len(rows)==6 and {x['pollutant'] for x in rows}=={'SOx','VOC','NH3'}
    assert all(x['control_efficiency_assumed']==0 and not x['field_verified'] and not x['technology_response_verified'] for x in rows)
    for case,values in u['actions'][1]['effects_kg'].items():
        assert all(v['actions'][1]['effects_kg'][case][s]==values[s] for s in ('NOx','CO','PM10','PM2.5','TSP','BC'))
        assert v['actions'][1]['effects_kg'][case]['PM2.5']<0


@pytest.mark.parametrize('key',sorted(PERMISSIONS))
def test_each_assumption_is_required_and_is_not_general_scenario_consent(key):
    m,u=original()
    with pytest.raises(ValueError):add_to_units(u,m['inventory_fuel_facts'],{k:k!=key for k in PERMISSIONS})
    with pytest.raises(ValueError):add_to_units(u,m['inventory_fuel_facts'],{'confirmed':True})


def test_existing_zero_effect_is_never_overwritten_or_double_counted():
    m,u=original();next(iter(u['actions'][1]['effects_kg'].values()))['SOx']=0
    with pytest.raises(ValueError,match='덮어'):add_to_units(u,m['inventory_fuel_facts'],{k:True for k in PERMISSIONS})


def test_scope_pin_rejects_another_fuel_or_changed_lab_factors():
    m,u=original();validate_applicability(m['catalog']['boiler'])
    for key in ('id','source_id','reference_kg_per_1000m3'):
        b=deepcopy(m['catalog']['boiler']);b[key]={} if isinstance(b[key],dict) else 'other'
        with pytest.raises(ValueError):validate_applicability(b)


def test_minimal_fact_packet_needs_no_original_pdf_and_rehashed_factors_still_fail(tmp_path):
    repository=Path(__file__).resolve().parents[1];folder=tmp_path/FOLDER;folder.mkdir(parents=True)
    for name in ('facts.json','manifest.json'):(folder/name).write_bytes((repository/FOLDER/name).read_bytes())
    packet=load_inventory_fuel_proxy(tmp_path);assert not packet['versions']['raw_originals_required_for_runtime']
    facts=json.loads((folder/'facts.json').read_text('utf-8'));facts['factors_kg_per_1000m3']['SOx']=0
    raw=json.dumps(facts,ensure_ascii=False).encode('utf-8');(folder/'facts.json').write_bytes(raw)
    manifest=json.loads((folder/'manifest.json').read_text('utf-8'));manifest['facts_sha256']=hashlib.sha256(raw).hexdigest()
    (folder/'manifest.json').write_text(json.dumps(manifest),'utf-8')
    with pytest.raises(ValueError):load_inventory_fuel_proxy(tmp_path)
