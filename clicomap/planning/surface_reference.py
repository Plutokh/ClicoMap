"""Pure descriptive reference from archived station reports, never policy inputs."""
from copy import deepcopy
from datetime import date,datetime,timedelta,timezone
import gzip
from hashlib import sha256
import json
from math import fsum
import re

KST=timezone(timedelta(hours=9))
CONTRACT=dict(version=1,origin='NOAA ISD archived SYNOP',timezone='UTC',
              accepted_qc=['1','5'],temperature_divisor=10,wind_divisor=10,
              interpolation=False,automatic_numeric_policy_input=False)
FIELDS=dict(temperature_c=('기온','°C','temperature_2m_c'),wind_speed_ms=('보고 풍속','m/s','wind_speed_mean_ms'))
METHODS=dict(hourly='전체 정시 보고',three_hour='공통3시간 격자 보고')
# Filled from the reviewed archive builder; code receipts remain frozen metadata.
REVIEWED_STATIONS={
    '47108099999':'ec4b37ec8f739333398eab66d06912262dbf7708a5b7d48ab2d65d781fbb06b9',
    '47159099999':'102c25d40b3d856ea4729cb5b03eb3a1d984486df0ee9419345cd03f7db4c3c9',
}
LIMITATIONS=[
    'NOAA 보관 지상 보고의 지점 참고입니다. 시군구 평균·도로/시설 현장 관측과 구분합니다.',
    '공통3시간 격자의 표본평균은 공고 전체 시간의 연속 평균이 아닙니다. 두 집계 방법의 표본 수를 따로 표시합니다.',
    '현재 국내 지점 좌표·풍속계 높이는 과거 보고의 동일 센서·유효기간 확인을 대신하지 않습니다.',
    '보고 풍속의 평균시간과 높이를 ERA5 정시10m 순간값과 같다고 가정하지 않습니다. 재분석은 별도 공간 대용입니다.',
    '강수·혼합높이는 이 지상 참고에 연결하지 않았습니다. 다른 도시나 재분석으로 지상 결측을 채우지 않습니다.',
    '자료 지원 범위와 배경 비교이며 기상보정·정책 인과효과·감축량·비용·건강·신뢰도 점수의 검증이 아닙니다.',
]


def fingerprint(value):
    return sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()


def decode(raw,field):
    parts=raw.split(',')
    if field=='temperature_c':
        if len(parts)!=2 or not re.fullmatch(r'[+-]\d{4}',parts[0]):raise ValueError('기온 원문 형식이 다릅니다.')
        token,qc=parts;missing=token=='+9999';number=int(token)/10;inside=-93.2<=number<=61.8;kind=None
    elif field=='wind_speed_ms':
        if len(parts)!=5 or not re.fullmatch(r'\d{3}',parts[0]) or not re.fullmatch(r'\d{4}',parts[3]):raise ValueError('풍속 원문 형식이 다릅니다.')
        token,qc=parts[3:];missing=token=='9999';number=int(token)/10;inside=0<=number<=90;kind=parts[2]
    else:raise ValueError('지원하지 않는 지상 변수입니다.')
    if qc not in ('0','1','2','3','4','5','6','7','9','A','C','I','M','P','R','U'):raise ValueError('지상 품질부호가 다릅니다.')
    status='sentinel' if missing else 'outside_source_range' if not inside else 'accepted' if qc in CONTRACT['accepted_qc'] else 'qc_excluded'
    return dict(raw=raw,qc=qc,wind_type=kind,status=status,value=number if status=='accepted' else None)


def verify_source(source,*,require_code=False):
    if not isinstance(source,dict):raise ValueError('지상 출처 스냅샷이 없습니다.')
    base={k:v for k,v in source.items() if k!='code_sha256'}
    if source.get('contract')!=CONTRACT or fingerprint(base)!=REVIEWED_STATIONS.get(source.get('station')):
        raise ValueError('검수한 지상 출처 스냅샷과 다릅니다.')
    codes=source.get('code_sha256')
    expected={f'clicomap/{part}/surface_reference.py' for part in ('data_access','planning','reporting')}
    if ((require_code and codes is None) or (codes is not None and
        (not isinstance(codes,dict) or set(codes)!=expected or any(not isinstance(v,str) or not re.fullmatch('[a-f0-9]{64}',v) for v in codes.values())))):
        raise ValueError('지상 코드 지문 형식이 다릅니다.')


def _hours(event,method):
    first,last=event['start_hour'],event['end_hour']
    if type(first) is not int or type(last) is not int or not 0<=first<last<=24:raise ValueError('공고 정시 범위를 확인하세요.')
    return [h for h in range(first,last) if method=='hourly' or h%3==0]


def _times(stamp,hours):
    base=datetime.combine(date.fromisoformat(stamp),datetime.min.time(),tzinfo=KST)
    return [(h,(base+timedelta(hours=h)).astimezone(timezone.utc).strftime('%Y-%m-%dT%H:%M:%S')) for h in hours]


def _dates(window):
    first=date.fromisoformat(window['start']);last=date.fromisoformat(window['end'])
    count=(last-first).days+1
    if not 1<=count<=366:raise ValueError('지상 비교 날짜 범위가 다릅니다.')
    return [(first+timedelta(days=i)).isoformat() for i in range(count)]


def needed_days(windows,event):
    return {utc[:10] for w in windows for day in _dates(w) for _,utc in _times(day,_hours(event,'hourly'))}


def _sample(rows,stamp,hour,field,source):
    utc=_times(stamp,[hour])[0][1];row=rows.get(utc)
    if row is None:
        profile=next((p for p in source['profiles'] if p['year']==int(utc[:4])),None)
        status=('archive_year_missing' if profile is None else
                'outside_archive_file_period' if not profile['first']<=utc[:10]<=profile['last'] else 'no_report')
        return dict(kst_hour=hour,utc=utc,value=None,status=status,raw=None,qc=None,wind_type=None,source_id=None,record=None)
    raw=row['tmp' if field=='temperature_c' else 'wnd'];parsed=decode(raw,field)
    return dict(kst_hour=hour,utc=utc,**parsed,source_id=row['source_id'],record=row['record'])


def _anchor(event,window,requested):
    shift=date.fromisoformat(window['start']).year-date.fromisoformat(requested['start']).year
    original=date.fromisoformat(event['date'])
    try:return original.replace(year=original.year+shift)
    except ValueError:return original.replace(year=original.year+shift,day=28)


def _daily(rows,stamp,hours,field,reanalysis,source):
    samples=[_sample(rows,stamp,h,field,source) for h in hours]
    valid=[s['value'] for s in samples if s['value'] is not None]
    full=fsum(valid)/len(hours) if hours and len(valid)==len(hours) else None
    era5_field=FIELDS[field][2];background={s['utc'][:19]:s['value'] for s in reanalysis.get('variables',{}).get(era5_field,{}).get('samples',[])}
    selected=[dict(utc=s['utc'],value=background.get(s['utc'])) for s in samples]
    era_values=[s['value'] for s in selected if s['value'] is not None]
    return dict(value=full,valid_samples=len(valid),reported_samples=sum(s['source_id'] is not None for s in samples),
        expected_samples=len(hours),samples=samples,era5_value=fsum(era_values)/len(hours) if hours and len(era_values)==len(hours) else None,
        era5_valid_samples=len(era_values),era5_samples=selected)


def from_groups(source,groups,windows,event,region,weather=None):
    verify_source(source,require_code=True)
    if not str(region).startswith(source['region_prefix']):raise ValueError('지상 참고 지점의 지역 연결이 다릅니다.')
    if weather and (weather.get('region')!=region or weather.get('reference_announcement')!=event):
        raise ValueError('지상·재분석 비교의 지역·공고 시각이 다릅니다.')
    wanted=needed_days(windows,event);expected=wanted&set(source['utc_day_sha256'])
    if set(groups)!=expected:raise ValueError('선택한 지상 UTC일의 원문 묶음이 다릅니다.')
    rows={};source_ids={s['id'] for s in source['source_files']}
    for day,group in groups.items():
        if fingerprint(group)!=source['utc_day_sha256'][day]:raise ValueError('지상 원문 행의 검수 지문이 다릅니다.')
        for row in group:
            if row['utc'][:10]!=day or row['utc'] in rows or row['source_id'] not in source_ids:raise ValueError('지상 원문 시각·식별자가 다릅니다.')
            rows[row['utc']]=row
    weather_rows={(r['window'],r['date']):r for r in (weather or {}).get('daily',[])}
    daily=[];periods=[]
    requested=next(w for w in windows if w['id']=='requested')
    for w in windows:
        anchor=_anchor(event,w,requested)
        for method in METHODS:
            hours=_hours(event,method);selected=[]
            for stamp in _dates(w):
                item=dict(window=w['id'],date=stamp,method=method,relative_day=(date.fromisoformat(stamp)-anchor).days,
                          variables={f:_daily(rows,stamp,hours,f,weather_rows.get((w['id'],stamp),{}),source) for f in FIELDS})
                daily.append(item);selected.append(item)
            variables={}
            for field in FIELDS:
                vals=[r['variables'][field]['value'] for r in selected];era=[r['variables'][field]['era5_value'] for r in selected]
                variables[field]=dict(valid_days=sum(v is not None for v in vals),
                    full_value=fsum(vals)/len(vals) if vals and all(v is not None for v in vals) else None,
                    era5_valid_days=sum(v is not None for v in era),
                    era5_full_value=fsum(era)/len(era) if era and all(v is not None for v in era) else None,
                    valid_samples=sum(r['variables'][field]['valid_samples'] for r in selected),
                    reported_samples=sum(r['variables'][field]['reported_samples'] for r in selected),
                    expected_samples=len(selected)*len(hours))
            periods.append(dict(window=w['id'],method=method,start=w['start'],end=w['end'],expected_days=len(selected),
                                hours=hours,variables=variables))
    return dict(version=1,region=region,station=source['station'],reference_announcement=deepcopy(event),source_version=deepcopy(source),
        source_rows=deepcopy(groups),daily=daily,windows=periods,limitations=list(LIMITATIONS),
        automatic_numeric_policy_input=False,policy_effect_validated=False)


def compare(material,windows,event,weather=None):
    source=material['source_version'];verify_source(source,require_code=True);payload=material['archive']
    if sha256(payload).hexdigest()!=source['packet_sha256']:raise ValueError('지상 보고 보관 묶음이 다릅니다.')
    packet=json.loads(gzip.decompress(payload))
    if packet['station']!=source['station']:raise ValueError('지상 보관 관측소가 다릅니다.')
    wanted=needed_days(windows,event)
    groups={day:rows for day,rows in packet['days'].items() if day in wanted}
    return from_groups(source,groups,windows,event,material['region'],weather)


def checked_context(context,windows,event,region,source,weather=None):
    if not isinstance(context,dict) or context.get('source_version')!=source:raise ValueError('지상 참고의 출처가 다릅니다.')
    expected=from_groups(source,context['source_rows'],windows,event,region,weather)
    if expected!=context:raise ValueError('지상 참고의 시각·표본·산술·해석 범위가 다릅니다.')
    return context
