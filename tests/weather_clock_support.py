"""Synthetic hourly boundary cases and cached real question-flow inputs."""
from copy import deepcopy
from datetime import date,timedelta
from functools import lru_cache
from clicomap.planning.weather_clock import CONTRACT,FIELDS,fingerprint


def synthetic(stamp='2025-01-22',start=6,end=21):
    event=dict(id='synthetic',date=stamp,start_hour=start,end_hour=end)
    when=date.fromisoformat(stamp);rows=[]
    for n in range(-6,7):
        day=when+timedelta(days=n);month=day.strftime('%Y-%m')
        values={f:[float(h) if f!='temperature_2m_c' else float(h-20) for h in range(24)] for f in FIELDS}
        rows.append(dict(region='11680',utc_date=day.isoformat(),source_id='era5_'+month,source_time_offset=(day.day-1)*24,values=values))
    source=dict(contract=deepcopy(CONTRACT),region='11680',base_weather_sha256='b'*64,
        verified_sources=[dict(id='era5_'+month,month=month) for month in sorted({r['utc_date'][:7] for r in rows})],
        region_day_sha256={r['utc_date']:fingerprint(r) for r in rows})
    material=dict(version=1,region='11680',rows=rows,source_version=source)
    windows=[dict(id='requested',start=stamp,end=stamp,expected_days=1)]
    parent=[dict(window='requested',date=stamp)]
    return material,windows,event,parent,dict(sha256='b'*64)


@lru_cache(maxsize=4)
def real_inputs(region='11680',event_id='airkorea_762'):
    from clicomap.data_access.question_history import load_history
    from clicomap.planning.question_history import assess
    material=load_history(region,event_id=event_id)
    event=material['selected_case'];start=(date.fromisoformat(event['date'])-timedelta(days=7)).isoformat()
    request=dict(question='실제 공고와 과거 시계열·비용·건강 검수',region=region,region_name=region,start=start,days=15,
        event_id=event_id,requested_targets=['observations','public_cost','health'])
    return material,request,assess(material,request)
