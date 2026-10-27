"""Current monthly catalog fixtures; source observations are real, not generated effects."""
from copy import deepcopy
from datetime import date,timedelta
from clicomap.data_access.question_history import load_history
from clicomap.planning.question_history import assess


def actual_inputs(region='11680',event='airkorea_762',start='2023-01-30'):
    data=load_history(region,event_id=event)
    request=dict(question='실제 공고 전후의 월 경계 관측과 비용·건강 검토',region=region,region_name=region,start=start,days=15,event_id=event,
        requested_targets=['observations','public_cost','health'])
    return data,request,assess(data,request)


def synthetic_boundary():
    """Explicit synthetic leap-year fixture; published zeros must survive the month split."""
    from pm_history_support import synthetic_history
    from pm_clock_support import row,refresh
    from clicomap.planning.pm_clock import MONTH_CATALOG_CONTRACT
    material,_,event,_,source=synthetic_history();rows=[];windows=[]
    for year in (2024,2023):
        start=date(year,2,23);last=start+timedelta(days=14)
        windows.append(dict(id='requested' if year==2024 else 'prior-2023',start=start.isoformat(),end=last.isoformat(),expected_days=15))
        for n in range(15):
            stamp=(start+timedelta(days=n)).isoformat();r=row(stamp,values=[0]*24 if stamp=='2024-02-29' else None,address='서울 강남구 합성로 10')
            r.update(source_id='synthetic_'+stamp[:7].replace('-',''),source_file='synthetic/'+stamp[:7]+'.xlsx');rows.append(r)
    material['rows']=rows;v=material['source_version'];months=sorted({r['date'][:7] for r in rows})
    v['verified_sources']=[dict(id='synthetic_'+m.replace('-',''),month=m,sha256='b'*64,path='synthetic/'+m+'.xlsx') for m in months]
    v['source_row_limits']={s['id']:10000 for s in v['verified_sources']}
    v['month_catalog']=dict(contract=deepcopy(MONTH_CATALOG_CONTRACT),manifest_sha256='c'*64,validation_sha256='e'*64,catalogued_months=months)
    event.update(date='2024-03-01');parent=refresh(material,windows)
    return material,windows,event,parent,source
