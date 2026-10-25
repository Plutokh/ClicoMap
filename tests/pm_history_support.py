"""Explicitly synthetic address aliases plus actual version2 source fixtures."""
from copy import deepcopy
from pm_clock_support import synthetic,refresh,row
from clicomap.planning.pm_clock import IDENTITY_POLICY,ADDITIONAL_HOUR_EVIDENCE


def synthetic_history():
    material,windows,event,_,source=synthetic()
    material['rows']=[row(r['date'],address='서울 강남구 합성로 10' if r['date'].startswith('2024') else '서울특별시 강남구 합성로 10 (합성동)') for r in material['rows']]
    material['version']=2;version=material['source_version'];version['version']=2
    version.update(identity_policy=deepcopy(IDENTITY_POLICY),additional_hour_evidence=deepcopy(ADDITIONAL_HOUR_EVIDENCE),
        station_address_reference=[dict(station_code='999001',address_key='합성로10',sgg_code='11680',주소='서울특별시 강남구 합성로 10 (합성동)',source_file='synthetic/reference.xlsx',source_sha256='f'*64)],
        current_seoul_reference=[dict(stationId='999001',stationNm='합성 측정소',stationAdr='강남구 합성로 10 (합성 건물)',beginYear='2000')])
    return material,windows,event,refresh(material,windows),source


def actual_inputs(region='11680',event='airkorea_1026',start='2025-01-15'):
    from clicomap.data_access.question_history import load_history
    from clicomap.planning.question_history import assess
    data=load_history(region,event_id=event)
    # These tests retain the explicit four-January version2 contract.
    from clicomap.data_access.pm_clock_history import load_current_pm_clock
    previous=load_current_pm_clock(region)
    data['pm_clock_data']=previous;data['source']['pm_clock']=deepcopy(previous['source_version'])
    data['source'].pop('pm_catalog_status',None)
    request=dict(question='실제 과거 시간 원문과 비용·건강 검수',region=region,region_name=region,start=start,days=15,event_id=event,
        requested_targets=['observations','public_cost','health'])
    return data,request,assess(data,request)
