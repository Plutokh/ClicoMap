"""Reviewed calendar evidence and small, explicitly declared test scenarios."""
from clicomap.data_access.seasonal_activity import load_seasonal_activity
from portfolio_support import resources as portfolio_resources,request as portfolio_request


def resources():
    out=portfolio_resources();out['seasonal']=load_seasonal_activity()
    out['regions'].append(dict(code='11620',name='서울특별시 관악구'))
    return out


def material():
    r=resources()
    return r['portfolio']|dict(profile=r['seasonal']['profile'],seasonal_versions=r['seasonal']['versions'])


def request(**updates):
    r=portfolio_request(start='2026-11-01',budget_krw=None,goal='all',mode='fixed_effect',bus_capacity=None,boiler_capacity=None,lead_days=0)
    r.pop('years');r.update(end='2027-04-30',lead_months=None,bus_quantity=0,boiler_quantity=100,gas_price_krw_m3=None)
    return r|updates
