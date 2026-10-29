"""Public factors and explicitly hypothetical local execution scenarios."""
from calendar_support import material as calendar_material,request as calendar_request
from fiscal_support import resources as fiscal_resources
from clicomap.data_access.inventory_fuel_proxy import load_inventory_fuel_proxy
from clicomap.planning.inventory_fuel_proxy import PERMISSIONS


def resources():
    r=fiscal_resources();r['inventory_fuel_proxy']=load_inventory_fuel_proxy();return r


def material():
    m=calendar_material();packet=load_inventory_fuel_proxy()
    return m|dict(inventory_fuel_facts=packet['facts'],inventory_fuel_versions=packet['versions'])


def request(**updates):
    return calendar_request(end='2029-10-31',mode='min_cost',goal='NOx',minimum_tonnes={'NOx':.2,'SOx':0},
        bus_quantity=None,boiler_quantity=None)|dict(policy_fund_caps_krw={},policy_focus=None,
            inventory_fuel_permissions={key:True for key in sorted(PERMISSIONS)})|updates


def selected(doc):return next((p for p in doc['candidates'] if p['id']==doc['display_plan_id']),None)
