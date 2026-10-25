"""Explicitly synthetic raw-hour inputs, independent of production calculators."""
from copy import deepcopy
from datetime import date,timedelta
import hashlib,json,math
from clicomap.planning.pm_clock import HOUR_DEFINITION,HOUR_EVIDENCE


def digest(value):return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()


def row(stamp,values=None,code='999001',name='합성 측정소',address='합성 주소A'):
    values=list(range(1,25)) if values is None else values
    year=stamp[:4];used=[];tokens=[];statuses=[]
    for value in values:
        tokens.append(None if value is None else str(value))
        if value is None:used.append(None);statuses.append('blank')
        elif type(value) is bool:used.append(None);statuses.append('invalid_boolean')
        elif isinstance(value,str):used.append(None);statuses.append('invalid_text')
        elif not math.isfinite(value):used.append(None);statuses.append('nonfinite')
        elif value<0:used.append(None);statuses.append('negative_or_sentinel')
        else:used.append(float(value));statuses.append('published_value')
    identity=['11680',code,name,address]
    key=hashlib.sha256(json.dumps(identity,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()
    valid=[v for v in used if v is not None]
    return dict(date=stamp,region='11680',station_code=code,station_name=name,address=address,station_key=key,
        valid_hours=len(valid),published_zero_hours=sum(v==0 for v in valid),day18_mean=sum(valid)/len(valid) if len(valid)>=18 else None,
        source_id='synthetic_'+year+'01',source_sha256=('a' if year=='2025' else 'b')*64,source_file='synthetic/'+year+'.xlsx',source_sheet='Data',
        hourly_pm25=used,hourly_raw_text=tokens,hourly_status=statuses,
        source_rows=[int(code[-1])*1000+(date.fromisoformat(stamp).day-1)*24+h+2 for h in range(24)])


def refresh(material,windows):
    """Prepare integrity metadata and ordinary 18-hour reference for chosen synthetic cells."""
    version=material['source_version'];rows=material['rows']
    version['region_day_sha256']={stamp:digest(sorted((r for r in rows if r['date']==stamp),key=lambda r:(r['source_id'],r['station_key']))) for stamp in sorted({r['date'] for r in rows})}
    parent=[]
    for window in windows:
        start=date.fromisoformat(window['start'])
        for n in range(window['expected_days']):
            stamp=(start+timedelta(days=n)).isoformat();part=[r for r in rows if r['date']==stamp]
            valid=[r['day18_mean'] for r in part if r['day18_mean'] is not None]
            parent.append(dict(window=window['id'],date=stamp,pm25=sum(valid)/len(valid) if valid else None,
                station_count=len(valid),source_sha256=('a' if stamp[:4]=='2025' else 'b')*64))
    return parent


def synthetic(values=None,start=6,end=21):
    windows=[dict(id='requested' if y==2025 else 'prior-2024',start=f'{y}-01-15',end=f'{y}-01-29',expected_days=15) for y in (2025,2024)]
    rows=[row((date(y,1,15)+timedelta(days=n)).isoformat(),deepcopy(values)) for y in (2025,2024) for n in range(15)]
    source=dict(version=1,region='11680',evidence_stage='published_urban_hourly_pm_not_policy_effect',
        hour_definition=deepcopy(HOUR_DEFINITION),hour_evidence=deepcopy(HOUR_EVIDENCE),timezone_basis='합성 테스트의 한국 현지 달력 해석',
        hourly_data_new_download=False,raw_hourly_instrument_flags_available=False,
        verified_dependencies=[dict(id='base_pm_daily',sha256='d'*64)],
        verified_sources=[dict(id='synthetic_'+str(y)+'01',month=f'{y}-01',sha256=('a' if y==2025 else 'b')*64,path=f'synthetic/{y}.xlsx') for y in (2025,2024)],
        source_row_limits={'synthetic_202501':10000,'synthetic_202401':10000},
        acquisition_note='합성 테스트 자료이며 실제 관측 아님',publication_note='합성 테스트 자료이며 실제 공개 버전 아님')
    material=dict(version=1,region='11680',rows=rows,source_version=source)
    parent=refresh(material,windows)
    event=dict(id='synthetic_notice',date='2025-01-22',start_hour=start,end_hour=end)
    return material,windows,event,parent,dict(file='synthetic-daily.parquet',sha256='d'*64)


def actual_inputs():
    from clicomap.planning.question_history import assess
    material=legacy_material('11680','airkorea_1026')
    request=dict(question='실제 공고 시간·과거 관측·비용·건강 검수',region='11680',region_name='서울 강남구',
        start='2025-01-15',days=15,event_id='airkorea_1026',requested_targets=['observations','public_cost','health'])
    return material,request,assess(material,request)


def legacy_material(region,event):
    """Explicit version1 fixture: retain the preceding two-month archive's contract."""
    from clicomap.data_access.question_history import load_history
    from clicomap.data_access.pm_clock import load_pm_clock
    material=load_history(region,event_id=event);old=load_pm_clock(region)
    material['pm_clock_data']=old;material['source']['pm_clock']=deepcopy(old['source_version'])
    material['source'].pop('pm_history_status',None)
    return material
