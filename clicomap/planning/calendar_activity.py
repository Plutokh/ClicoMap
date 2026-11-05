"""Calendar activity with an explicitly transferred national gas profile."""
from calendar import monthrange,isleap
from datetime import date,timedelta
import math

VERSION='monthly_calendar_activity_v1'


def validate_profile(profile):
    """Validate the reviewed derivative without loading any filesystem data."""
    if not isinstance(profile,dict) or profile.get('version')!='domestic_monthly_residential_gas_v1' or profile.get('unit')!='TJ':
        raise ValueError('국내 월별 가정용 도시가스 자료의 버전·단위가 다릅니다.')
    rows=profile.get('rows')
    if not isinstance(rows,list) or len(rows)!=12 or any(not isinstance(r,dict) for r in rows):
        raise ValueError('공표된12개월 자료가 필요합니다.')
    if [r.get('month') for r in rows]!=list(range(1,13)) or any(r.get('year')!=2025 or type(r.get('residential_tj')) is not int or r['residential_tj']<0 for r in rows):
        raise ValueError('2025년의1~12월 가정용 가스 에너지량을 확인하세요.')
    total=sum(r['residential_tj'] for r in rows)
    annual=profile.get('reported_annual_tj');difference=profile.get('monthly_minus_reported_annual_tj')
    if total<=0 or total!=profile.get('monthly_sum_tj') or type(annual) is not int or type(difference) is not int or total-annual!=difference:
        raise ValueError('연간 공표값과 월 합계의 반올림 차이를 보존해야 합니다.')
    for row in rows:
        share=row.get('share_of_12_month_sum')
        if type(share) not in (int,float) or not math.isfinite(share) or not math.isclose(share,row['residential_tj']/total,rel_tol=1e-12,abs_tol=1e-12):
            raise ValueError('공표된12개월 합으로 정규화한 비중이 다릅니다.')
    if not isinstance(profile.get('limits'),list) or not profile['limits'] or any(not isinstance(x,str) or not x.strip() for x in profile['limits']):
        raise ValueError('전국 가정용 비중을 전용하는 한계의 설명이 필요합니다.')
    return [r['residential_tj']/total for r in rows]


def activity(start,end,*,annual_gas_m3,monthly_shares,lead_days=0,daily_km=0,warranty_km=160000):
    first=date.fromisoformat(start);last=date.fromisoformat(end)
    if first>last:raise ValueError('End precedes start')
    if type(lead_days) is not int or lead_days<0:raise ValueError('Lead days must be a nonnegative integer')
    if len(monthly_shares)!=12 or any(type(v) not in (int,float) or not math.isfinite(v) or v<0 for v in monthly_shares) or not math.isclose(math.fsum(monthly_shares),1,rel_tol=0,abs_tol=1e-12):
        raise ValueError('All12 nonnegative monthly shares, summing to1, are required')
    for value in (annual_gas_m3,daily_km,warranty_km):
        if type(value) not in (int,float) or not math.isfinite(value) or value<0:raise ValueError('Finite nonnegative activity required')
    active=first+timedelta(days=lead_days);cursor=first.replace(day=1);rows=[];remaining=warranty_km
    while cursor<=last:
        length=monthrange(cursor.year,cursor.month)[1];month_end=cursor.replace(day=length)
        a=max(active,cursor);b=min(last,month_end);days=max(0,(b-a).days+1)
        distance=min(days*daily_km,remaining);remaining-=distance
        rows.append(dict(year=cursor.year,month=cursor.month,calendar_days=length,active_days=days,
            uniform_reference_gas_m3=annual_gas_m3*days/(366 if isleap(cursor.year) else 365),
            seasonal_reference_gas_m3=annual_gas_m3*monthly_shares[cursor.month-1]*days/length,
            reference_vkt_km=distance))
        cursor=(month_end+timedelta(days=1)).replace(day=1)
    return dict(start=start,end=end,active_start=active.isoformat(),rows=rows,
        seasonal_gas_m3=math.fsum(r['seasonal_reference_gas_m3'] for r in rows),
        uniform_gas_m3=math.fsum(r['uniform_reference_gas_m3'] for r in rows),
        vkt_km=math.fsum(r['reference_vkt_km'] for r in rows),
        source_scope='National household monthly gas profile, not municipal metering; uniform daily use inside each month is assumed')
