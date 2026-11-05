"""Clock/unit/grid contracts for archived forecasts, never future observations."""
from datetime import datetime,timedelta,timezone
import math

UTC=timezone.utc
KST=timezone(timedelta(hours=9))
FIELDS={
    'pressure_hpa':dict(variable='PRMSL',level='mean sea level',category=3,numbers=[1],surface=101,height=0,units=['Pa'],factor=.01,offset=0.,bounds=[300.,1100.]),
    'temperature_c':dict(variable='TMP',level='2 m above ground',category=0,numbers=[0],surface=103,height=2,units=['K'],factor=1.,offset=-273.15,bounds=[-80.,60.]),
    'dewpoint_c':dict(variable='DPT',level='2 m above ground',category=0,numbers=[6],surface=103,height=2,units=['K'],factor=1.,offset=-273.15,bounds=[-100.,60.]),
    'u10_ms':dict(variable='UGRD',level='10 m above ground',category=2,numbers=[2],surface=103,height=10,units=['m s**-1','m s-1'],factor=1.,offset=0.,bounds=[-150.,150.]),
    'v10_ms':dict(variable='VGRD',level='10 m above ground',category=2,numbers=[3],surface=103,height=10,units=['m s**-1','m s-1'],factor=1.,offset=0.,bounds=[-150.,150.]),
    'pblh_m':dict(variable='HPBL',level='surface',category=3,numbers=[18,196],surface=1,height=0,units=['m'],factor=1.,offset=0.,bounds=[0.,12000.]),
}


def utc(value):
    result=datetime.fromisoformat(value.replace('Z','+00:00'))
    if result.tzinfo is None:raise ValueError('An explicit UTC offset is required')
    return result.astimezone(UTC)


def target_window(day):
    start=datetime.strptime(day,'%Y-%m-%d').replace(tzinfo=KST).astimezone(UTC)
    return start,start+timedelta(days=1)


def inventory_ranges(text,*,origin,hour,total_bytes,max_message_bytes):
    rows=[]
    for line in text.splitlines():
        parts=line.split(':')
        if len(parts)<6 or not parts[1].isdigit():raise ValueError('Malformed GFS byte inventory')
        rows.append(dict(record=parts[0],offset=int(parts[1]),stamp=parts[2],variable=parts[3],level=parts[4],step=parts[5]))
    offsets=[row['offset'] for row in rows]
    if not rows or offsets[0]!=0 or offsets!=sorted(offsets) or offsets[-1]>=total_bytes:raise ValueError('GFS byte offsets differ')
    stamp='d='+utc(origin).strftime('%Y%m%d%H');selected={}
    for field,spec in FIELDS.items():
        matches=[row for row in rows if (row['variable'],row['level'])==(spec['variable'],spec['level'])]
        if len(matches)!=1:raise ValueError('Missing or duplicate GFS variable: '+field)
        row=matches[0]
        if row['stamp']!=stamp or row['step']!=f'{hour} hour fcst':raise ValueError('Index initialization/forecast lead differs')
        if offsets.count(row['offset'])!=1:raise ValueError('Shared-message fields require explicit multifield decoding')
        end=min((offset for offset in offsets if offset>row['offset']),default=total_bytes)-1
        length=end-row['offset']+1
        if length<=0 or length>max_message_bytes:raise ValueError('GFS message exceeds registered cap')
        selected[field]=dict(**row,end=end,bytes=length)
    return selected


def validate_range(status,content_range,content_length,*,start,end,total):
    if status!=206 or content_range!=f'bytes {start}-{end}/{total}' or int(content_length)!=end-start+1:
        raise ValueError('Server did not return exactly the requested byte range')


def validate_grib_message(data):
    if len(data)<20 or data[:4]!=b'GRIB' or data[7]!=2 or data[-4:]!=b'7777' or int.from_bytes(data[8:16],'big')!=len(data):
        raise ValueError('Not one complete GRIB2 message')


def native_unit(field,metadata):
    """Resolve only the documented NCEP local0.3.196 unit, retaining decoder output."""
    if field=='pblh_m' and metadata['units']=='unknown' and tuple(metadata[key] for key in ('edition','centre','discipline','parameterCategory','parameterNumber'))==(2,7,0,3,196):
        return 'm','NCEP official Table4.2-0-3 local196:HPBL(m); decoder unit unknown'
    return metadata['units'],'ecCodes decoded native unit'


def admitted_value(field,metadata,*,origin,hour,target,spacing,object_modified,point):
    spec=FIELDS[field];issued=utc(origin);start,end=target_window(target);valid=issued+timedelta(hours=hour)
    if issued>=start or not issued<=utc(object_modified)<=start:raise ValueError('Forecast was updated after the prediction cutoff')
    if not start<=valid<=end:raise ValueError('Forecast valid time is outside the target KST day')
    if (metadata['edition'],metadata['centre'],metadata['discipline'],metadata['parameterCategory'])!=(2,7,0,spec['category']) or metadata['parameterNumber'] not in spec['numbers']:
        raise ValueError('Wrong forecast physical variable')
    unit,basis=native_unit(field,metadata)
    if (metadata['typeOfFirstFixedSurface'],metadata['level'])!=(spec['surface'],spec['height']) or unit not in spec['units']:
        raise ValueError('Wrong forecast level or native units')
    if (metadata['dataDate'],metadata['dataTime'])!=(int(issued.strftime('%Y%m%d')),issued.hour*100) or metadata['indicatorOfUnitOfTimeRange']!=1 or metadata['forecastTime']!=hour or metadata['stepType']!='instant':
        raise ValueError('GRIB initialization/lead/type differs')
    if (metadata['validityDate'],metadata['validityTime'])!=(int(valid.strftime('%Y%m%d')),valid.hour*100+valid.minute):raise ValueError('GRIB valid clock differs')
    if metadata['gridType']!='regular_ll' or metadata['Ni']!=round(360/spacing) or metadata['Nj']!=round(180/spacing)+1 or metadata['uvRelativeToGrid']!=0:
        raise ValueError('Forecast grid or wind orientation differs')
    if not math.isclose(metadata['iDirectionIncrementInDegrees'],spacing,abs_tol=1e-9) or not math.isclose(metadata['jDirectionIncrementInDegrees'],spacing,abs_tol=1e-9):raise ValueError('Grid spacing differs')
    if any(metadata[key]!=0 for key in ('iScansNegatively','jScansPositively','jPointsAreConsecutive','alternativeRowScanning')) or metadata['latitudeOfFirstGridPointInDegrees']!=90 or metadata['longitudeOfFirstGridPointInDegrees']!=0:
        raise ValueError('Unexpected forecast grid scan direction')
    lat=round(point['latitude']/spacing)*spacing;lon=round(point['longitude']/spacing)*spacing%360
    index=round((90-lat)/spacing)*metadata['Ni']+round(lon/spacing)
    if not math.isclose(metadata['latitude'],lat,abs_tol=1e-9) or not math.isclose(metadata['longitude'],lon,abs_tol=1e-9) or metadata['index']!=index:raise ValueError('Forecast does not sample the declared nearest grid cell')
    value=float(metadata['native_value'])*spec['factor']+spec['offset']
    if not math.isfinite(value) or not spec['bounds'][0]<=value<=spec['bounds'][1]:raise ValueError('Invalid forecast physical value')
    return dict(value=value,valid_utc=valid.isoformat(),valid_kst=valid.astimezone(KST).isoformat(),source_kind='archived_forecast',observed=False,resolved_native_unit=unit,unit_basis=basis)


def daily_summary(records,*,target,origin,hours):
    """Nine3-hour forecast samples approximate a KST daily mean, not an observation."""
    start,end=target_window(target);fields={};grids=set()
    for field in FIELDS:
        rows=sorted((r for r in records if r['field']==field),key=lambda r:r['hour'])
        if [r['hour'] for r in rows]!=hours:raise ValueError('Missing or duplicate forecast samples')
        if any(r['origin_utc']!=origin or r['source_kind']!='archived_forecast' or r['observed'] is not False for r in rows):raise ValueError('Mixed forecast origins or observations')
        clock=[utc(r['valid_utc']) for r in rows]
        if clock!=[start+timedelta(hours=3*i) for i in range(9)] or clock[-1]!=end:raise ValueError('Incomplete KST24-hour forecast span')
        fields[field]=[r['value'] for r in rows];grids.update((r['latitude'],r['longitude'],r['spacing_degrees']) for r in rows)
    if len(grids)!=1:raise ValueError('Forecast variables sample different grid cells')
    fields['wind_speed_ms']=[math.hypot(u,v) for u,v in zip(fields['u10_ms'],fields['v10_ms'])]
    summaries={name:dict(mean=math.fsum((a+b)*.5*3 for a,b in zip(values,values[1:]))/24.,minimum=min(values),maximum=max(values)) for name,values in fields.items()}
    return dict(target_date_kst=target,origin_utc=origin,start_utc=start.isoformat(),end_utc=end.isoformat(),samples=9,fields=summaries,
        grid=dict(zip(['latitude','longitude','spacing_degrees'],next(iter(grids)))),
        method='3-hour forecast trapezoidal24h approximation; endpoint included for integration, not future observation',
        observed=False,policy_causality_validated=False,no_model_promotion=True)
