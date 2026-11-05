"""Reviewed public unit data with explicitly synthetic local execution limits."""
from calendar_support import material,request as calendar_request,resources as calendar_resources


def request(**updates):
    return calendar_request(mode='max_reduction',goal='NOx',budget_krw=50_000_000,bus_quantity=None,boiler_quantity=None)|dict(policy_fund_caps_krw={'vehicle':30_000_000,'boiler':20_000_000},policy_focus=None)|updates


def resources():
    r=calendar_resources();r['regions'].append(dict(code='41650',name='경기도 포천시'))
    return r


def selected(doc):return next((p for p in doc['candidates'] if p['id']==doc['display_plan_id']),None)
