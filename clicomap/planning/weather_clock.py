"""Descriptive same-clock reanalysis; never a weather-adjusted policy estimate."""
from copy import deepcopy
from datetime import date, datetime, timedelta
import hashlib
import json
import math

FIELDS = {
    'wind_speed_mean_ms': ('풍속', 'm/s', 'instant', 0., 213.),
    'pblh_m': ('혼합높이', 'm', 'instant', 0., 15000.),
    'temperature_2m_c': ('기온', '°C', 'instant', -90., 65.),
    'precipitation_mm': ('강수', 'mm', 'accum', 0., 2000.),
}
CONTRACT = dict(version=1, source='CDS/reanalysis-era5-single-levels', timezone='Asia/Seoul',
    grid_degrees=.25, spatial_aggregation='EPSG6933_polygon_native_cell_area_weights',
    instant_selection='KST_start_inclusive_end_exclusive_snapshot_samples',
    rain_selection='KST_start_exclusive_end_inclusive_preceding_one_hour_accumulations',
    wind_aggregation='native_hypot_then_area_mean', missing_cell_renormalization=False,
    variable_validity='independent_except_joint_u_v_for_scalar_wind',
    automatic_numeric_policy_input=False, policy_effect_validated=False)
LIMITATIONS = [
    'ERA5는 관측과 모형을 결합한 재분석의 공간 대용입니다. 현장 기상 관측·당시 예보·시군구 상세 예측으로 해석하지 않습니다.',
    '기온·풍속·혼합높이는 구간 안의 정시 순간값 표본평균입니다. 연속 시간평균을 관측한 값이 아닙니다.',
    '강수는 구간을 덮는 직전1시간 누적값의 합입니다. 결측을0으로 채우거나 누적값의 차분을 취하지 않습니다.',
    '동일 시각의 PM과 기상은 측정 위치와 공간 규모가 다릅니다. 동시 확보일 수는 기상보정·대조군 적합성·정책 인과효과를 검증하지 않습니다.',
    '고정 경계의 면적가중 재분석이며 인구가중 노출이 아닙니다. 규제 이행·외부유입·동시 정책·건강 편익·사업비는 별도 근거가 필요합니다.',
]


def fingerprint(value):
    return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()


def clock_times(stamp, start, end, kind):
    """Return exact UTC instants; accum validity is its preceding-hour end."""
    if type(start) is not int or type(end) is not int or not 0 <= start < end <= 24:
        raise ValueError('같은 날짜의 정시 범위를 확인하세요.')
    if kind not in ('instant','accum'):raise ValueError('기상 시각의 종류를 확인하세요.')
    base=datetime.combine(date.fromisoformat(stamp),datetime.min.time())-timedelta(hours=9)
    return [base+timedelta(hours=h) for h in range(start+(kind=='accum'),end+(kind=='accum'))]


def _sample(index, stamp, start, end, field):
    times=clock_times(stamp,start,end,FIELDS[field][2]);values=[];lineage=[]
    for at in times:
        row=index.get(at.date().isoformat());value=None if row is None else row['values'][field][at.hour]
        values.append(value)
        lineage.append(dict(utc=at.isoformat()+'Z',source_id=None if row is None else row['source_id'],
            source_time_index=None if row is None else row['source_time_offset']+at.hour,value=value))
    good=[v for v in values if v is not None];complete=len(good)==len(times)
    result=None if not complete else math.fsum(good)
    if result is not None and FIELDS[field][2]=='instant':result/=len(times)
    return dict(expected_samples=len(times),valid_samples=len(good),complete=complete,value=result,samples=lineage)


def _period(rows, key, start, end, pm_available):
    variables={}
    for field in FIELDS:
        selected=[r['variables'][field]['value'] for r in rows];valid=[v for v in selected if v is not None]
        complete=len(valid)==len(rows) and bool(rows)
        variables[field]=dict(valid_days=len(valid),full_value=(math.fsum(valid)/(1 if field=='precipitation_mm' else len(rows))) if complete else None,
            statistic='sum_of_daily_clock_accumulations' if field=='precipitation_mm' else 'mean_of_daily_snapshot_sample_means')
    return dict(period=key,start=start,end=end,expected_days=len(rows),weather_complete_days=sum(r['weather_complete'] for r in rows),
        pm_comparison_available=pm_available,pm_complete_days=sum(r['pm_complete'] is True for r in rows) if pm_available else None,
        joint_complete_days=sum(r['weather_complete'] and r['pm_complete'] is True for r in rows) if pm_available else None,variables=variables)


def compare(material, windows, event, daily, weather_source, pm=None):
    source=material['source_version']
    if material.get('version')!=1 or source.get('contract')!=CONTRACT or material['region']!=source['region']:
        raise ValueError('같은 시각 기상 계약·지역을 확인하세요.')
    first,last=event['start_hour'],event['end_hour'];clock_times(event['date'],first,last,'instant')
    if weather_source is None or source['base_weather_sha256']!=weather_source['sha256']:
        raise ValueError('기존 일별 기상과 시간 원장의 버전이 다릅니다.')
    expected={}
    for w in windows:
        a=date.fromisoformat(w['start']);b=date.fromisoformat(w['end'])
        if not 1<=(b-a).days+1<=366 or w['expected_days']!=(b-a).days+1:raise ValueError('기상 비교 창의 달력일 수가 다릅니다.')
        expected[w['id']]=[(a+timedelta(days=n)).isoformat() for n in range((b-a).days+1)]
    event_date=date.fromisoformat(event['date']);case_dates=[(event_date+timedelta(days=n)).isoformat() for n in range(-3,4)]
    requested=set(sum(expected.values(),[])+case_dates)
    needed={at.date().isoformat() for stamp in requested for kind in ('instant','accum') for at in clock_times(stamp,0,24,kind)}
    rows=sorted([deepcopy(r) for r in material['rows'] if r['utc_date'] in needed],key=lambda r:r['utc_date'])
    index={r['utc_date']:r for r in rows}
    if len(index)!=len(rows):raise ValueError('UTC 기상 날짜가 중복되었습니다.')
    if set(index)!=needed.intersection(source['region_day_sha256']):raise ValueError('확보한 UTC 기상 날짜가 원장에서 빠졌습니다.')
    source_map={s['id']:s for s in source['verified_sources'] if 'month' in s}
    for row in rows:
        stamp=date.fromisoformat(row['utc_date']);s=source_map.get(row['source_id'])
        if (row.get('region')!=material['region'] or s is None or stamp.strftime('%Y-%m')!=s['month'] or
            row['source_time_offset']!=(stamp.day-1)*24 or fingerprint(row)!=source['region_day_sha256'].get(row['utc_date'])):
            raise ValueError('UTC 기상 원장·출처 연결이 다릅니다.')
        if not set(FIELDS)<=set(row['values']):raise ValueError('기상 원장의 변수가 부족합니다.')
        for field,(_,_,_,low,high) in FIELDS.items():
            vector=row['values'][field]
            if len(vector)!=24 or any(v is not None and (type(v) not in (int,float) or not math.isfinite(v) or not low<=v<=high) for v in vector):
                raise ValueError('기상 시간값의 범위·결측을 확인하세요.')
    pm_rows={} if pm is None else {(r['window'],r['date']):r for r in pm['daily']}
    old={(r['window'],r['date']):r for r in daily};out=[]
    for key,stamps in expected.items():
        shift=date.fromisoformat(stamps[0]).year-date.fromisoformat(expected['requested'][0]).year
        try:reference=event_date.replace(year=event_date.year+shift)
        except ValueError:raise ValueError('과거 창에 공고와 같은 월일이 없어 공고일=0을 대응시킬 수 없습니다.') from None
        for stamp in stamps:
            variables={f:_sample(index,stamp,first,last,f) for f in FIELDS};parent=old.get((key,stamp),{})
            reconciliation={}
            for f in FIELDS:
                baseline=parent.get(f)
                # The legacy daily contract includes 24 snapshots, KST01..24.
                times=clock_times(stamp,0,24,'accum')
                values=[None if index.get(t.date().isoformat()) is None else index[t.date().isoformat()]['values'][f][t.hour] for t in times]
                number=(math.fsum(values)/(1 if f=='precipitation_mm' else 24)) if all(v is not None for v in values) else None
                quantized=None if number is None else float(f'{number:.8f}')
                provenance=parent.get('weather_provenance',{})
                comparable=(baseline is not None and quantized is not None and provenance.get('source')==CONTRACT['source'] and
                    provenance.get('aggregation')=='native_grid_polygon_area_weighted_mean' and provenance.get('valid_hours')==24 and provenance.get('is_interpolated') is False)
                reconciliation[f]=dict(existing_daily_value=baseline,recomputed_legacy_daily=quantized,comparable=comparable,
                    matches=None if not comparable else abs(baseline-quantized)<=1.01e-8)
                if reconciliation[f]['matches'] is False:raise ValueError('같은 원본의 기존 일별 기상과 재생 값이 다릅니다.')
            pm_row=pm_rows.get((key,stamp))
            relative=(date.fromisoformat(stamp)-reference).days
            out.append(dict(window=key,date=stamp,relative_day=relative,
                variables=variables,weather_complete=all(v['complete'] for v in variables.values()),
                pm_complete=None if pm is None else pm_row is not None and pm_row['clock_mean'] is not None,legacy_daily_reconciliation=reconciliation))
    periods=[]
    for key,stamps in expected.items():periods.append(_period([r for r in out if r['window']==key],key,stamps[0],stamps[-1],pm is not None))
    case=[]
    for label,a,b in [('직전3일',-3,-1),('공고일',0,0),('직후3일',1,3)]:
        selected=[]
        for n in range(a,b+1):
            stamp=(event_date+timedelta(days=n)).isoformat();variables={f:_sample(index,stamp,first,last,f) for f in FIELDS}
            pm_row=pm_rows.get(('requested',stamp))
            selected.append(dict(variables=variables,weather_complete=all(v['complete'] for v in variables.values()),pm_complete=None if pm is None else pm_row is not None and pm_row['clock_mean'] is not None))
        case.append(_period(selected,label,(event_date+timedelta(days=a)).isoformat(),(event_date+timedelta(days=b)).isoformat(),pm is not None))
    return dict(version=1,region=material['region'],reference_announcement=deepcopy(event),source_version=deepcopy(source),source_rows=rows,
        daily=out,windows=periods,case_comparison=case,policy_effect_validated=False,automatic_numeric_policy_input=False,limitations=deepcopy(LIMITATIONS))


def checked_context(context, windows, event, daily, weather_source, pm=None):
    from clicomap.data_access.weather_clock import verify_snapshot
    verify_snapshot(context['source_version'])
    material=dict(version=1,region=context['region'],rows=context['source_rows'],source_version=context['source_version'])
    if context!=compare(material,windows,event,daily,weather_source,pm):raise ValueError('같은 시각 기상 비교·완결성·해석이 원장과 다릅니다.')
