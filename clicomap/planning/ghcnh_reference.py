"""Pure, separately versioned reference from qualified GHCNh SYNOP reports."""
from copy import deepcopy
from datetime import date,datetime,timedelta,timezone
import gzip
from hashlib import sha256
import json
from math import fsum,isfinite
import re

KST=timezone(timedelta(hours=9))
FIELDS=dict(temperature_c=('기온','°C','temperature','temperature_2m_c'),
            wind_speed_ms=('보고 풍속','m/s','wind_speed','wind_speed_mean_ms'))
METHODS=dict(hourly='전체 정시 SYNOP',three_hour='공통3시간 SYNOP')
CONTRACT=dict(version=1,origin='NOAA GHCNh v1.1.0 PSV',columns=329,timezone='UTC',
    reviewed_source_codes=['223'],accepted_quality_codes=['1'],accepted_report_types=['FM12'],
    values_already_in_physical_units=True,interpolation=False,automatic_numeric_policy_input=False)
REVIEWED_STATIONS={
    'KSI0000RKSL':'2f55d62e22683393a184719a4af0589b2c4d8041bba9c4f6319c9d191f8b87fb',
    'KSI0000RKTF':'da1479e83e8031840755390ce147aabed180a5a5c7b01e5007736edae712f205',
}
LIMITATIONS=[
    'GHCNh 원천223의 적격 SYNOP 보고 참고입니다. 품질코드Good가 독립 현장 검증이나 기상청 품질부호와 같다는 뜻은 아닙니다.',
    '계산표시4·제거표시5·다른 품질·다른 보고형은 평균에 넣지 않습니다. 정시 외 보고도 정시 표본으로 바꾸지 않습니다.',
    '공통3시간 격자의5개 표본평균은15시간의 연속 평균이 아닙니다. 선택 시각과 분모를 방법별로 따로 표시합니다.',
    '원문 좌표를 현재 국내 지점 좌표로 고치지 않습니다. 현재 장비높이·관측소 계열 식별은 과거 센서·높이·위치·평균시간의 동일성 확인을 대신하지 않습니다.',
    '광역의 지점 참고이며 시군구 평균·도로·시설 현장 관측이 아닙니다. ERA5는 별도 공간 대용이고 풍속 높이·시간 평균을 같다고 가정하지 않습니다.',
    'ISD와 GHCNh는 별도 제품·원천 버전입니다. 같은 시각의 수치 차이를 보존하며 정확도 우열·차이 원인·측정 오차로 단정하지 않습니다.',
    '기상보정·정책 인과효과·배출감축·비용·건강·미래 예보의 검증이 아닙니다. 지상 강수와 혼합높이는 이 참고에 연결하지 않았습니다.',
]


def fingerprint(value):
    return sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()


def decode(attributes,field,expected_station):
    if field not in FIELDS or not isinstance(attributes,dict):raise ValueError('후속 보고 변수·원문 속성을 확인하세요.')
    expected={'raw','qc','measurement','source','source_station','report'}
    if set(attributes)!=expected or any(not isinstance(v,str) for v in attributes.values()):raise ValueError('후속 보고의 원문 속성 형식이 다릅니다.')
    raw=attributes['raw'];number=None
    if raw:
        if not re.fullmatch(r'[+-]?\d+(?:\.\d+)?',raw):raise ValueError('후속 보고의 수치 원문 형식이 다릅니다.')
        number=float(raw)
        if not isfinite(number):raise ValueError('후속 보고값은 유한해야 합니다.')
    if number is None:status='value_missing'
    elif attributes['source']!='223':status='source_unreviewed'
    elif attributes['source_station']!=expected_station:status='station_unreviewed'
    elif attributes['qc']=='4':status='calculated_excluded'
    elif attributes['qc']=='5':status='removed_excluded'
    elif attributes['qc']!='1':status='quality_excluded'
    elif attributes['report']!='FM12':status='report_type_excluded'
    elif attributes['measurement'] not in ([''] if field=='temperature_c' else ['N','C']):status='measurement_unreviewed'
    elif field=='wind_speed_ms' and (number<0 or attributes['measurement']=='C' and number!=0):status='inconsistent_wind'
    else:status='accepted'
    return dict(**attributes,source_value=number,status=status,value=number if status=='accepted' else None)


def verify_source(source,*,require_code=False):
    if not isinstance(source,dict):raise ValueError('후속 지상 출처가 없습니다.')
    base={k:v for k,v in source.items() if k!='code_sha256'}
    if source.get('contract')!=CONTRACT or fingerprint(base)!=REVIEWED_STATIONS.get(source.get('station')):
        raise ValueError('검수한 후속 지상 출처 스냅샷과 다릅니다.')
    codes=source.get('code_sha256');keys={f'clicomap/{part}/ghcnh_reference.py' for part in ('data_access','planning','reporting')}
    if ((require_code and codes is None) or (codes is not None and
        (not isinstance(codes,dict) or set(codes)!=keys or any(not isinstance(v,str) or not re.fullmatch('[a-f0-9]{64}',v) for v in codes.values())))):
        raise ValueError('후속 지상 코드 지문을 확인하세요.')


def _dates(window):
    first=date.fromisoformat(window['start']);last=date.fromisoformat(window['end']);count=(last-first).days+1
    if not 1<=count<=366:raise ValueError('후속 지상 날짜 범위를 확인하세요.')
    return [(first+timedelta(days=i)).isoformat() for i in range(count)]


def _hours(event,method):
    a,b=event['start_hour'],event['end_hour']
    if type(a) is not int or type(b) is not int or not 0<=a<b<=24:raise ValueError('후속 지상 공고 시각이 다릅니다.')
    return [h for h in range(a,b) if method=='hourly' or h%3==0]


def _times(stamp,hours):
    base=datetime.combine(date.fromisoformat(stamp),datetime.min.time(),tzinfo=KST)
    return [(h,(base+timedelta(hours=h)).astimezone(timezone.utc).strftime('%Y-%m-%dT%H:%M:%S')) for h in hours]


def needed_days(windows,event):
    return {utc[:10] for w in windows for day in _dates(w) for _,utc in _times(day,_hours(event,'hourly'))}


def _sample(rows,stamp,hour,field,source):
    utc=_times(stamp,[hour])[0][1];row=rows.get(utc)
    if row is None:
        profile=next((p for p in source['profiles'] if p['year']==int(utc[:4])),None)
        status=('archive_year_missing' if profile is None else
                'outside_archive_file_period' if not profile['first']<=utc<=profile['last'] else 'no_report')
        return dict(kst_hour=hour,utc=utc,value=None,source_value=None,status=status,raw=None,qc=None,
                    measurement=None,source=None,source_station=None,report=None,source_id=None,record=None)
    return dict(kst_hour=hour,utc=utc,**decode(row['variables'][field],field,source['original_station_id']),
                source_id=row['source_id'],record=row['record'])


def _anchor(event,window,requested):
    shift=date.fromisoformat(window['start']).year-date.fromisoformat(requested['start']).year
    original=date.fromisoformat(event['date'])
    try:return original.replace(year=original.year+shift)
    except ValueError:return original.replace(year=original.year+shift,day=28)


def _daily(rows,stamp,hours,field,source,weather,legacy):
    samples=[_sample(rows,stamp,h,field,source) for h in hours];valid=[s['value'] for s in samples if s['value'] is not None]
    value=fsum(valid)/len(hours) if hours and len(valid)==len(hours) else None
    background={s['utc'][:19]:s['value'] for s in weather.get('variables',{}).get(FIELDS[field][3],{}).get('samples',[])}
    era=[dict(utc=s['utc'],value=background.get(s['utc'])) for s in samples];era_values=[s['value'] for s in era if s['value'] is not None]
    old={s['utc']:s['value'] for s in legacy.get('variables',{}).get(field,{}).get('samples',[])}
    pairs=[dict(utc=s['utc'],ghcnh=s['value'],isd=old.get(s['utc']),difference=None if s['value'] is None or old.get(s['utc']) is None else s['value']-old[s['utc']]) for s in samples]
    legacy_values=[p['isd'] for p in pairs if p['isd'] is not None]
    old_mean=fsum(legacy_values)/len(hours) if hours and len(legacy_values)==len(hours) else None
    return dict(value=value,valid_samples=len(valid),row_samples=sum(s['source_id'] is not None for s in samples),
        reported_samples=sum(s['raw'] not in (None,'') for s in samples),expected_samples=len(hours),samples=samples,
        era5_value=fsum(era_values)/len(hours) if hours and len(era_values)==len(hours) else None,
        era5_valid_samples=len(era_values),era5_samples=era,isd_value=old_mean,source_comparison=pairs,
        ghcnh_minus_isd=value-old_mean if value is not None and old_mean is not None else None)


def from_groups(source,groups,windows,event,region,weather=None,legacy=None):
    verify_source(source,require_code=True)
    if not str(region).startswith(source['region_prefix']):raise ValueError('후속 지상 참고 지점의 지역 연결이 다릅니다.')
    for context in (weather,legacy):
        if context and (context.get('region')!=region or context.get('reference_announcement')!=event):
            raise ValueError('후속 지상·재분석·ISD의 지역·공고 시각이 다릅니다.')
    wanted=needed_days(windows,event);expected=wanted&set(source['utc_day_sha256'])
    if set(groups)!=expected:raise ValueError('선택한 후속 지상 UTC일의 원문 묶음이 다릅니다.')
    rows={};sources={s['id'] for s in source['source_files']}
    for day,group in groups.items():
        if fingerprint(group)!=source['utc_day_sha256'][day]:raise ValueError('후속 지상 원문 행의 검수 지문이 다릅니다.')
        for row in group:
            if row['utc'][:10]!=day or row['utc'] in rows or row['source_id'] not in sources:raise ValueError('후속 지상 원문 시각·식별자가 다릅니다.')
            rows[row['utc']]=row
    met={(r['window'],r['date']):r for r in (weather or {}).get('daily',[])}
    old={(r['window'],r['method'],r['date']):r for r in (legacy or {}).get('daily',[])}
    local_rows={}
    for row in rows.values():
        t=datetime.fromisoformat(row['utc']).replace(tzinfo=timezone.utc).astimezone(KST)
        if event['start_hour']<=t.hour<event['end_hour']:
            local_rows.setdefault(t.date().isoformat(),[]).append(row)
    daily=[];periods=[];requested=next(w for w in windows if w['id']=='requested')
    for w in windows:
        anchor=_anchor(event,w,requested)
        for method in METHODS:
            hours=_hours(event,method);selected=[]
            for stamp in _dates(w):
                available=local_rows.get(stamp,[])
                item=dict(window=w['id'],date=stamp,method=method,relative_day=(date.fromisoformat(stamp)-anchor).days,
                    report_rows_in_period=len(available),off_clock_rows_in_period=sum(r['utc'][14:19]!='00:00' for r in available),
                    variables={f:_daily(rows,stamp,hours,f,source,met.get((w['id'],stamp),{}),old.get((w['id'],method,stamp),{})) for f in FIELDS})
                daily.append(item);selected.append(item)
            variables={}
            for field in FIELDS:
                vals=[r['variables'][field]['value'] for r in selected];era=[r['variables'][field]['era5_value'] for r in selected]
                differences=[r['variables'][field]['ghcnh_minus_isd'] for r in selected]
                variables[field]=dict(valid_days=sum(v is not None for v in vals),full_value=fsum(vals)/len(vals) if vals and all(v is not None for v in vals) else None,
                    era5_valid_days=sum(v is not None for v in era),era5_full_value=fsum(era)/len(era) if era and all(v is not None for v in era) else None,
                    source_comparison_days=sum(v is not None for v in differences),ghcnh_minus_isd=fsum(differences)/len(differences) if differences and all(v is not None for v in differences) else None,
                    valid_samples=sum(r['variables'][field]['valid_samples'] for r in selected),reported_samples=sum(r['variables'][field]['reported_samples'] for r in selected),
                    row_samples=sum(r['variables'][field]['row_samples'] for r in selected),expected_samples=len(selected)*len(hours))
            periods.append(dict(window=w['id'],method=method,start=w['start'],end=w['end'],expected_days=len(selected),hours=hours,variables=variables))
    return dict(version=1,region=region,station=source['station'],reference_announcement=deepcopy(event),source_version=deepcopy(source),
        legacy_source_version=deepcopy((legacy or {}).get('source_version')),source_rows=deepcopy(groups),daily=daily,windows=periods,
        limitations=list(LIMITATIONS),automatic_numeric_policy_input=False,policy_effect_validated=False)


def compare(material,windows,event,weather=None,legacy=None):
    source=material['source_version'];verify_source(source,require_code=True);payload=material['archive']
    if sha256(payload).hexdigest()!=source['packet_sha256']:raise ValueError('후속 지상 보고 보관 묶음이 다릅니다.')
    packet=json.loads(gzip.decompress(payload))
    if packet['station']!=source['station']:raise ValueError('후속 지상 보관 관측소가 다릅니다.')
    wanted=needed_days(windows,event);groups={d:r for d,r in packet['days'].items() if d in wanted}
    return from_groups(source,groups,windows,event,material['region'],weather,legacy)


def checked_context(context,windows,event,region,source,weather=None,legacy=None):
    if not isinstance(context,dict) or context.get('source_version')!=source:raise ValueError('후속 지상 출처가 다릅니다.')
    expected=from_groups(source,context['source_rows'],windows,event,region,weather,legacy)
    if expected!=context:raise ValueError('후속 지상 시각·표본·산술·해석 범위가 다릅니다.')
    return context
