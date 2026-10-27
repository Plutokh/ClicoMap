"""Current source-backed cases; no local generated reports used as fixtures."""
from datetime import date,timedelta
from clicomap.data_access.question_history import load_history,load_policy_cases
from clicomap.planning.question_history import assess


def attributes(raw='1.5',qc='1',report='FM12',measurement='N',source='223',station='ICAO-RKTF'):
    return dict(raw=raw,qc=qc,report=report,measurement=measurement,source=source,source_station=station)


def real_case(region='30140',stamp='2023-01-07',*,enabled=True):
    event=next(e for e in load_policy_cases(region)['events'] if e['date']==stamp)
    extra={'ghcnh_reference':True} if enabled else {}
    material=load_history(region,event_id=event['id'],**extra)
    request=dict(question='실제 공고와 후속 지상 보고를 검토해줘',region=region,
        region_name={'30140':'대전 중구','11680':'서울 강남구','47720':'경북 군위군'}[region],
        start=(date.fromisoformat(stamp)-timedelta(days=7)).isoformat(),days=15,event_id=event['id'],
        requested_targets=['observations','health','public_cost'],**extra)
    return material,request,assess(material,request)
