"""Calendar conservation, date semantics and reviewed-source integrity."""
from copy import deepcopy
from datetime import date,timedelta
import json
import math
import random
import pytest
from clicomap.planning.calendar_activity import activity,validate_profile
from clicomap.data_access.seasonal_activity import load_seasonal_activity


@pytest.mark.parametrize('year',[2025,2026,2027,2028])
def test_each_full_calendar_year_conserves_annual_gas_even_in_a_leap_year(year):
    profile=load_seasonal_activity()['profile'];shares=validate_profile(profile)
    a=activity(f'{year}-01-01',f'{year}-12-31',annual_gas_m3=1234,monthly_shares=shares,daily_km=100,warranty_km=1e9)
    assert a['seasonal_gas_m3']==pytest.approx(1234)
    assert a['uniform_gas_m3']==pytest.approx(1234)
    assert a['vkt_km']==(date(year+1,1,1)-date(year,1,1)).days*100
    assert profile['monthly_sum_tj']==445500 and profile['reported_annual_tj']==445499
    assert profile['monthly_minus_reported_annual_tj']==1


def test_month_weighting_is_additive_across_arbitrary_window_splits():
    shares=validate_profile(load_seasonal_activity()['profile']);rng=random.Random(5303)
    start=date(2026,1,1)
    for _ in range(40):
        first=start+timedelta(days=rng.randrange(600));length=rng.randrange(2,300);split=rng.randrange(1,length);last=first+timedelta(days=length-1)
        def calc(a,b):return activity(a.isoformat(),b.isoformat(),annual_gas_m3=1000,monthly_shares=shares,daily_km=0)
        whole=calc(first,last);left=calc(first,first+timedelta(days=split-1));right=calc(first+timedelta(days=split),last)
        for key in ('seasonal_gas_m3','uniform_gas_m3'):assert whole[key]==pytest.approx(left[key]+right[key])


def test_installation_lag_has_no_early_benefit_and_distance_warranty_is_global():
    shares=validate_profile(load_seasonal_activity()['profile'])
    late=activity('2026-11-01','2027-04-30',annual_gas_m3=1000,monthly_shares=shares,lead_days=300,daily_km=100)
    assert late['seasonal_gas_m3']==late['uniform_gas_m3']==late['vkt_km']==0
    capped=activity('2026-11-01','2029-10-31',annual_gas_m3=1000,monthly_shares=shares,daily_km=1000,warranty_km=160000)
    assert capped['vkt_km']==160000 and math.fsum(row['reference_vkt_km'] for row in capped['rows'])==160000


@pytest.mark.parametrize('mutation',['order','missing','negative','bool','share','annual'])
def test_profile_cannot_silently_change_order_unit_or_rounding(mutation):
    p=deepcopy(load_seasonal_activity()['profile'])
    if mutation=='order':p['rows'].reverse()
    if mutation=='missing':p['rows'].pop()
    if mutation=='negative':p['rows'][0]['residential_tj']=-1
    if mutation=='bool':p['rows'][0]['residential_tj']=True
    if mutation=='share':p['rows'][0]['share_of_12_month_sum']=float('nan')
    if mutation=='annual':p['reported_annual_tj']=p['monthly_sum_tj']
    with pytest.raises(ValueError):validate_profile(p)
