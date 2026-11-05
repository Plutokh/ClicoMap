import pytest
from portfolio_support import resources
from clicomap.planning.pathway_evidence import public_request
from clicomap.planning.policy_pathways import assess
from clicomap.planning.calendar_policy import unit_response
from calendar_support import request as calendar_request

def test_public_boiler_monthly_kernel_matches_existing_calendar_physics():
    res=resources();r=public_request(res,'11680','2027-01',[30000000],focus='boiler')
    r['mode']='evaluate';r['policies'][0]['orders']=[1]+[0]*11
    doc=assess(r)
    material=res['portfolio']|dict(profile=res['seasonal']['profile'])
    units,_=unit_response(material,calendar_request(start='2027-01-01',end='2027-12-31',lead_days=None,lead_months=1,bus_quantity=0,boiler_quantity=1))
    vals=[v['NOx'] for v in units['actions'][1]['effects_kg'].values()]
    assert doc['totals']['NOx']['low_kg']==pytest.approx(min(vals))
    assert doc['totals']['NOx']['high_kg']==pytest.approx(max(vals))
    assert doc['nominal_spend_krw']==600000 and doc['totals']['NH3']['low_kg'] is None

def test_public_bus_never_extrapolates_past_supported_lifetime():
    res=resources();r=public_request(res,'11680','2027-01',[30000000]*5,focus='bus');r['mode']='evaluate'
    r['policies'][0]['orders']=[1]+[0]*59;d=assess(r)
    assert all(m['effects']['NOx']['known_low_kg']==0 for m in d['monthly'][37:])
    assert '대용' in r['policies'][0]['effect_basis'] and '미검증' in r['policies'][0]['effect_basis']
