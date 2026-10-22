"""Reviewed source bundles, never automatic district/fleet disaggregation."""
import hashlib
import json
from pathlib import Path

import pandas as pd

ROOT=Path(__file__).resolve().parents[2]
BUNDLE=ROOT/'data/road_expansion/2026-10-22'
PROFILE_LABELS={('passenger_small_mpi','gasoline'):'소형 승용 · 휘발유 MPI',
    ('passenger_small_gdi','gasoline'):'소형 승용 · 휘발유 GDI',
    ('passenger_small','diesel'):'소형 승용 · 경유',('passenger_small','lpg'):'소형 승용 · LPG',
    ('bus_large','diesel'):'대형 승합·버스 · 경유',('bus_city','cng'):'시내버스 · CNG'}
PROVINCES={'11':'SEOUL','26':'BUSAN','27':'DAEGU','28':'INCHEON','29':'GWANGJU','30':'DAEJEON','31':'ULSAN',
    '36':'SEJONG','41':'GYEONGGI','42':'GANGWON','51':'GANGWON','43':'CHUNGBUK','44':'CHUNGNAM',
    '45':'JEONBUK','52':'JEONBUK','46':'JEONNAM','47':'GYEONGBUK','48':'GYEONGNAM','50':'JEJU'}


def load_bundle(path=BUNDLE):
    path=Path(path)
    audit=json.loads((path/'audit.json').read_text(encoding='utf-8'))
    for name in ('reviewed_factors.json','regional_activity.csv'):
        if hashlib.sha256((path/name).read_bytes()).hexdigest()!=audit['outputs'][name]:
            raise ValueError('주행·배출계수 자료 해시가 변경됐습니다. 근거를 다시 검토해 주세요.')
    factors=json.loads((path/'reviewed_factors.json').read_text(encoding='utf-8'))
    activity=pd.read_csv(path/'regional_activity.csv',keep_default_na=False)
    return factors,activity,dict(bundle='road_expansion_2026-10-22',factors_sha256=audit['outputs']['reviewed_factors.json'],
                                 activity_sha256=audit['outputs']['regional_activity.csv'])


def province_proxy(activity, region, year, vehicle_type, fuel, use='전체'):
    province=PROVINCES.get(str(region)[:2])
    vehicle='승용차' if vehicle_type.startswith('passenger_small') else '승합차'
    source_fuel={'gasoline':'휘발유','diesel':'경유','lpg':'LPG'}.get(fuel)
    # 기타연료 mixes CNG/electric etc; never use it as a bus fuel-specific proxy.
    if province is None or source_fuel is None:
        return None
    selected=activity.loc[activity.region.eq(province)&activity.year.eq(year)&activity.use.eq(use)&
        activity.dimension.eq('fuel')&activity.vehicle_type.eq(vehicle)&activity.category.eq(source_fuel)&
        activity.unit.eq('km/vehicle/day')]
    if len(selected)!=1 or float(selected.value.iloc[0])<=0:
        return None
    row=selected.iloc[0]
    return dict(daily_km=float(row.value),source_file=row.source_file,source_row=int(row.source_row),
        region=province,year=year,use=use,vehicle_type=vehicle,fuel=source_fuel,
        basis=f'{year}년 {row.region_name} {use} {vehicle} {source_fuel} 시도 조사 평균 대용값. 대상 구·소형/연식 차량군 실측이 아님.',
        status='survey_proxy',url='https://tmacs.kotsa.or.kr/web/TG/TG200/TG2200/Tg1700_02.jsp?mid=S3080')
