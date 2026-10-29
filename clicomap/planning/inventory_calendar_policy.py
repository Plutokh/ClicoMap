"""Versioned opt-in inventory proxy over the existing calendar and fiscal kernel."""
from copy import deepcopy
from clicomap.planning.documents import fingerprint
from clicomap.planning.funded_calendar_policy import KEYS as FUNDED_KEYS,_prepare,_assess_prepared
from .inventory_fuel_proxy import add_to_units,validate_applicability,VERSION as PROXY_VERSION

VERSION='inventory_calendar_policy_v1'
KEYS=FUNDED_KEYS|{'inventory_fuel_permissions'}


def _prepared(material,request):
    if not isinstance(request,dict) or set(request)!=KEYS:raise ValueError('공동 연료 대용 시나리오의 입력 항목이 다릅니다.')
    legacy=deepcopy(request);permissions=legacy.pop('inventory_fuel_permissions')
    validate_applicability(material['catalog']['boiler'])
    r,units,unused,limits=_prepare(material,legacy)
    units,rows=add_to_units(units,material['inventory_fuel_facts'],permissions)
    return legacy,(r,units,unused,limits),rows


def unit_response(material,request):
    _,(_,units,unused,_),_=_prepared(material,request)
    return units,unused


def assess(material,request):
    legacy,prepared,rows=_prepared(material,request)
    doc=_assess_prepared(material,legacy,prepared)
    doc.update(model=VERSION,request=deepcopy(request),inventory_proxy_components=rows,
        actual_field_effect_verified=False,ambient_secondary_pm_assessed=False)
    doc['model_versions'].update(inventory_proxy=PROXY_VERSION,reference_units='calendar_inventory_fuel_units_v1')
    doc['conditions'].extend(deepcopy(material['inventory_fuel_facts']['required_scenario_assumptions']))
    doc.pop('seal');doc['seal']=fingerprint(doc);return doc


def validate(doc):
    unsigned=deepcopy(doc);seal=unsigned.pop('seal',None)
    if seal!=fingerprint(unsigned) or doc.get('model')!=VERSION:
        raise ValueError('공동 연료 대용 시나리오의 입력·원문·재계산 결과가 다릅니다.')
    from .inventory_fuel_proxy import replay_material
    if assess(replay_material(doc),doc['request'])!=doc:
        raise ValueError('공동 연료 대용 시나리오의 입력·원문·재계산 결과가 다릅니다.')
    return doc
