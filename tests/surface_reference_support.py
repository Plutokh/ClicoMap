"""Real archived point references; synthetic hourly packet only for edge cases."""
from datetime import datetime,timedelta

from clicomap.data_access.surface_reference import load_reference
from clicomap.planning.surface_reference import compare

def real_case(label='gangnam-feb'):
    # This helper uses committed official cases and existing question loaders,
    # not previously generated local reports as a test fixture.
    from clicomap.data_access.question_history import load_history,load_policy_cases
    from clicomap.planning.question_history import assess
    from clicomap.data_access.paths import DataPaths
    region={'gangnam-feb':'11680','busan-jan':'26110','gunwi-jan':'47720','gangnam-jan25':'11680'}[label]
    catalog=load_policy_cases(region)
    event=next(e for e in catalog['events'] if e['date']==('2025-01-22' if label=='gangnam-jan25' else '2023-02-06' if label=='gangnam-feb' else '2023-01-07'))
    start=(datetime.fromisoformat(event['date'])-timedelta(days=7)).date().isoformat()
    data=load_history(region,DataPaths.from_environment(),event['id'])
    request=dict(question='실제 공고의 과거 관측 비교',region=region,region_name={'11680':'서울 강남구','26110':'부산 중구','47720':'경북 군위군'}[region],
                 start=start,days=15,event_id=event['id'],requested_targets=['observations','health','public_cost'])
    return data,request,assess(data,request)


def requested_context(region='11680',start='2023-01-30',end='2023-02-13',event_date='2023-02-06'):
    material=load_reference(region)
    event=dict(date=event_date,start_hour=6,end_hour=21)
    windows=[dict(id='requested',start=start,end=end)]
    return material,windows,event,compare(material,windows,event)
