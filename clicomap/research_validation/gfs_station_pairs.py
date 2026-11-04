"""Qualified exact-clock weather reference pairs; no PM fitting or imputation."""
import csv
from datetime import datetime,timedelta,timezone
from math import fsum,sqrt

from clicomap.planning.ghcnh_reference import decode
from .gfs_forecast_inputs import utc

FIELDS={'temperature_c':'temperature','wind_speed_ms':'wind_speed'}


def observations(path,days,station='ICAO-RKSL'):
    wanted=set()
    for day in days:
        start=datetime.fromisoformat(day).replace(tzinfo=timezone(timedelta(hours=9))).astimezone(timezone.utc)
        wanted.update((start+timedelta(hours=3*i)).strftime('%Y-%m-%dT%H:%M:%S') for i in range(9))
    rows={}
    with path.open(encoding='utf-8-sig',newline='') as stream:
        for index,row in enumerate(csv.DictReader(stream,delimiter='|'),2):
            if row['DATE'] not in wanted:continue
            if row['STATION']!='KSI0000RKSL':raise ValueError('Observation station differs')
            stamp=row['DATE'];bucket=rows.setdefault(stamp,[]);values={}
            for field,prefix in FIELDS.items():
                attributes=dict(raw=row[prefix],qc=row[prefix+'_Quality_Code'],measurement=row[prefix+'_Measurement_Code'],
                    source=row[prefix+'_Source_Code'],source_station=row[prefix+'_Source_Station_ID'],report=row[prefix+'_Report_Type'])
                values[field]=decode(attributes,field,station)
            bucket.append(dict(record=index,utc=stamp,latitude=float(row['LATITUDE']),longitude=float(row['LONGITUDE']),elevation_m=float(row['ELEVATION']),variables=values))
    return rows


def sample(rows,stamp,field):
    stamp=utc(stamp).strftime('%Y-%m-%dT%H:%M:%S');candidates=rows.get(stamp,[])
    good=[r for r in candidates if r['variables'][field]['status']=='accepted']
    if len(good)==1:
        row=good[0];return dict(status='accepted',observed=row['variables'][field]['value'],record=row['record'],
            latitude=row['latitude'],longitude=row['longitude'],elevation_m=row['elevation_m'],attributes=row['variables'][field])
    return dict(status='duplicate_qualified_reports' if len(good)>1 else 'no_report' if not candidates else 'quality_or_source_excluded',observed=None,
        excluded=[dict(record=r['record'],**r['variables'][field]) for r in candidates])


def pair_records(records,rows,target):
    pairs=[]
    for record in records:
        field=record['field'];derived=field=='u10_ms'
        if field not in ('temperature_c','u10_ms'):continue
        prediction=record['value']
        if derived:
            other=[r for r in records if r['resolution']==record['resolution'] and r['hour']==record['hour'] and r['field']=='v10_ms']
            if len(other)!=1:raise ValueError('One simultaneous northward wind component required')
            other=other[0]
            if (other['valid_utc'],other['latitude'],other['longitude'])!=(record['valid_utc'],record['latitude'],record['longitude']):raise ValueError('Wind component time/grid differs')
            prediction=(prediction**2+other['value']**2)**.5;field='wind_speed_ms'
        observed=sample(rows,record['valid_utc'],field)
        pairs.append(dict(date=target,resolution=record['resolution'],hour=record['hour'],field=field,valid_utc=record['valid_utc'],valid_kst=record['valid_kst'],
            forecast=prediction,observed=observed['observed'],difference=None if observed['observed'] is None else prediction-observed['observed'],
            status=observed['status'],reference=observed,grid_latitude=record['latitude'],grid_longitude=record['longitude'],grid_distance_km=record['metadata']['distance_km']))
    return pairs


def daily_pairs(pairs):
    dates=sorted({p['date'] for p in pairs});out=[]
    for day in dates:
        for field in FIELDS:
            rows=sorted((p for p in pairs if p['date']==day and p['field']==field and p['resolution']=='1p00'),key=lambda p:p['hour'])
            if [r['hour'] for r in rows]!=list(range(9,34,3)):raise ValueError('Daily comparison requires all9 forecast endpoints')
            mean=lambda values:fsum((a+b)*.5*3 for a,b in zip(values,values[1:]))/24
            forecast=mean([r['forecast'] for r in rows]);valid=sum(r['status']=='accepted' for r in rows)
            observed=mean([r['observed'] for r in rows]) if valid==9 else None
            out.append(dict(date=day,field=field,forecast=forecast,observed=observed,difference=None if observed is None else forecast-observed,
                valid_reference_samples=valid,expected_samples=9,clock='KST00 to next00,9exact3hour endpoints',reference_method='Trapezoidal approximation from9qualified reports; not a continuous or24hour-complete observation'))
    return out


def metrics(rows):
    qualified=[r for r in rows if r['observed'] is not None];errors=[r['difference'] for r in qualified];n=len(errors)
    return dict(n=n,dates=len({r['date'] for r in qualified}),missing=len(rows)-n,
        bias=fsum(errors)/n if n else None,mae=fsum(abs(x) for x in errors)/n if n else None,rmse=sqrt(fsum(x*x for x in errors)/n) if n else None)


def summarize(pairs,daily):
    out=[]
    for field in FIELDS:
        for name,take in [('coarse_all_samples',lambda r:r['resolution']=='1p00'),('coarse_09KST',lambda r:r['resolution']=='1p00' and r['hour']==18),('fine_09KST',lambda r:r['resolution']=='0p25')]:
            out.append(dict(field=field,comparison=name,**metrics([r for r in pairs if r['field']==field and take(r)])))
        out.append(dict(field=field,comparison='coarse_daily_9sample_proxy',**metrics([r for r in daily if r['field']==field])))
    return out
