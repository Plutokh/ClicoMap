"""Synthetic arithmetic fixtures, never evidence of measured policy effectiveness."""
import pandas as pd
from clicomap.assistant.conversation import new_state,respond
from clicomap.scenarios.regional import POLICY_SECTORS
from clicomap.scenarios.emission_inventory import SPECIES
from clicomap.planning.municipal_context import build


def resources():
    sectors=set(POLICY_SECTORS['vehicle_restriction'])|set(POLICY_SECTORS['industrial_control'])
    return dict(regions=[dict(code='11680',name='서울특별시 강남구')],versions={'fixture':'synthetic'},
        capss=pd.DataFrame([dict(sgg_code='11680',year=2023,sector=s,**{c:365. for c in SPECIES.values()}) for s in sorted(sectors)]))


def comparison():
    r=resources()
    s=respond(new_state(),'서울 강남구에서 이틀 동안 예산 2천만원으로 차량 운행제한과 사업장 가동조정을 비교해줘',r,today='2026-10-28')
    return respond(s,'설명용 목표·비용 가정 사용',r,today='2026-10-28'),r


def daily():
    return pd.DataFrame([
        dict(sgg_code='11680',date=d,pm25=p,is_real=real,is_interpolated=fill,station_count=1,reporting_stations=1,valid_hours=24,
             source_file='synthetic.xlsx',source_sha256='a'*64)
        for d,p,real,fill in [('2023-01-01',0.,True,False),('2023-01-02',20.,True,False),
            ('2023-01-03',None,True,False),('2023-02-01',50.,False,False),
            ('2024-01-01',90.,True,True),('2025-01-01',30.,True,False)]])


def context():
    return build(daily(),'11680',dict(dataset='synthetic.parquet',sha256='b'*64,basis='Synthetic test only'))
