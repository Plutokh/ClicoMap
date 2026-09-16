"""Exploratory error/label audit of frozen 2023-2025 cutoff replays.

Never trains, changes labels, or opens new-season outcomes. Reanalysis variables
are post-event diagnostic context, not operational predictors or causal proof.
"""
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import numpy as np
import pandas as pd
from scipy.spatial.distance import cdist

from clicomap.pipeline.common import ROOT, DATA, PROCESSED, RegionMapper, boundaries, fingerprint, write_json, write_frame
from clicomap.pipeline import season_validation as sv

OUT = DATA / 'models/error_audit_v1'
SAVED = DATA / 'models/season_calibration_v1'
KEY = ['sgg_code', 'date']


def metrics(x):
    x = x.loc[x.pm25.notna()]
    if not len(x):
        return {'n': 0}
    e = x.prediction - x.pm25
    return {'n': len(x), 'rmse': float(np.sqrt(np.mean(e**2))), 'mae': float(e.abs().mean()),
            'bias': float(e.mean()), 'coverage95': float(x.pm25.between(x.lower_95,x.upper_95).mean()),
            'large_error_rate': float(e.abs().ge(20).mean()), 'sse': float((e**2).sum())}


def episode_labels(rows, adjacency):
    """Connected extreme-error rows on touching districts and same/next date."""
    nodes = list(rows[KEY].itertuples(index=False,name=None))
    index = {key:i for i,key in enumerate(nodes)}
    parent = list(range(len(nodes)))
    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    for i,(code,day) in enumerate(nodes):
        for other in [code,*adjacency[code]]:
            for delta in [0,-1]:
                j = index.get((other,day+pd.Timedelta(days=delta)))
                if j is not None:
                    parent[root(i)] = root(j)
    roots = [root(i) for i in range(len(nodes))]
    ids = {r:f'E{i+1:04d}' for i,r in enumerate(sorted(set(roots)))}
    return [ids[r] for r in roots]


def station_cache_audit(predictions):
    parts=[]; provenance=[]
    for year in [2023,2024,2025]:
        for month in range(1,13):
            path=PROCESSED/'pm_partitions'/f'{year}_{year}년 {month}월_stations.parquet'
            station=pd.read_parquet(path)
            assert not station.duplicated(['sgg_code','station_code','date']).any()
            assert not (station.valid_hours.lt(18) & station.pm25.notna()).any()
            parts.append(station); provenance.append(fingerprint(path))
    station=pd.concat(parts,ignore_index=True)
    region=station.groupby(KEY).agg(recomputed=('pm25','mean'), station_n=('pm25','count'),
        station_min=('pm25','min'),station_max=('pm25','max'),station_sd=('pm25','std'),
        valid_hours_min=('valid_hours','min'),reporting_n=('station_code','size')).reset_index()
    region['station_range']=region.station_max-region.station_min
    x=predictions.merge(region,on=KEY,how='left',validate='one_to_one')
    assert np.array_equal(x.pm25.isna(),x.recomputed.isna())
    np.testing.assert_allclose(x.pm25,x.recomputed,rtol=0,atol=1e-10,equal_nan=True)
    return x,station,provenance


def longest_true(values):
    best=current=0
    for value in values:
        current=current+1 if value else 0
        best=max(best,current)
    return best


def raw_month_audit(path, dates, mapper, selected_keys, all_predictions):
    """Independently parse, clean and aggregate raw hourly observations."""
    stamp=fingerprint(path)
    meta_path=PROCESSED/'pm_partitions'/f'{path.parent.name}_{path.stem}.json'
    meta=json.loads(meta_path.read_text(encoding='utf-8'))
    assert stamp['sha256']==meta['sha256'], 'Raw workbook changed since labels were produced'
    raw=pd.read_excel(path,engine='calamine')
    raw['station_code']=raw['측정소코드'].astype(str).str.removesuffix('.0')
    stamps=raw['측정일시'].astype(str).str.removesuffix('.0')
    assert stamps.str.fullmatch(r'\d{10}').all()
    raw['date']=pd.to_datetime(stamps.str[:8],format='%Y%m%d')
    raw['hour']=stamps.str[-2:].astype(int)
    assert raw.hour.between(1,24).all()
    duplicate_all=int(raw.duplicated(['station_code','date','hour'],keep=False).sum())
    urban=raw.loc[raw['망'].eq('도시대기')].copy()
    duplicate_urban=int(urban.duplicated(['station_code','date','hour'],keep=False).sum())
    assert duplicate_urban==0
    locations=urban[['지역','주소','station_code']].drop_duplicates()
    lookup={tuple(v):mapper.resolve(*v) for v in locations.itertuples(index=False,name=None)}
    urban['sgg_code']=[lookup[v] for v in urban[['지역','주소','station_code']].itertuples(index=False,name=None)]
    unmatched=int(urban.sgg_code.isna().sum())
    assert unmatched==0
    native=RegionMapper()
    fallback={tuple(v):native.resolve(*v) is None for v in locations.itertuples(index=False,name=None)}
    urban['reference_used']=[fallback[v] for v in urban[['지역','주소','station_code']].itertuples(index=False,name=None)]
    numeric=pd.to_numeric(urban.PM25,errors='coerce')
    invalid=int((numeric.notna() & (~np.isfinite(numeric)|numeric.lt(0))).sum())
    urban['pm25']=numeric.where(np.isfinite(numeric)&numeric.ge(0))
    pm10=pd.to_numeric(urban.PM10,errors='coerce')
    urban['pm10']=pm10.where(np.isfinite(pm10)&pm10.ge(0))
    changed=urban.groupby(['station_code','date']).sgg_code.transform('nunique').gt(1)
    moved_rows=int(changed.sum()); urban=urban.loc[~changed].copy()
    keys=['sgg_code','station_code','date']
    stats=urban.groupby(keys).agg(pm25=('pm25','mean'),valid_hours=('pm25','count'),
        pm10=('pm10','mean'),hourly_max=('pm25','max'),hourly_median=('pm25','median'),
        hours_ge100=('pm25',lambda s:int(s.ge(100).sum())),
        hours_ge150=('pm25',lambda s:int(s.ge(150).sum())),reference_used=('reference_used','max')).reset_index()
    stats['eligible']=stats.valid_hours.ge(18)
    stats.loc[~stats.eligible,'pm25']=np.nan
    regional=stats.groupby(KEY).agg(raw_pm25=('pm25','mean'),raw_station_count=('pm25','count')).reset_index()
    expected=all_predictions.loc[all_predictions.date.dt.year.eq(int(path.parent.name)) & all_predictions.date.dt.month.eq(int(path.stem.split('년 ')[1].split('월')[0]))]
    compare=expected.merge(regional,on=KEY,how='left',validate='one_to_one')
    assert np.array_equal(compare.pm25.isna(),compare.raw_pm25.isna())
    np.testing.assert_allclose(compare.pm25,compare.raw_pm25,rtol=0,atol=1e-10,equal_nan=True)
    chosen=urban.loc[urban.date.isin(dates)].copy()
    chosen['in_extreme_event']=[(a,b) in selected_keys for a,b in chosen[KEY].itertuples(index=False,name=None)]
    # Retain all districts on these dates, enabling independent spatial context.
    kept=['sgg_code','station_code','date','hour','pm25','pm10','reference_used','in_extreme_event']
    write_frame(OUT/'hourly'/f'{path.parent.name}-{int(path.stem.split("년 ")[1].split("월")[0]):02d}.parquet',chosen[kept])
    selected_stats=stats.loc[stats.date.isin(dates)].copy()
    selected_stats['in_extreme_event']=[(a,b) in selected_keys for a,b in selected_stats[KEY].itertuples(index=False,name=None)]
    event_hourly=chosen.loc[chosen.in_extreme_event].sort_values(['station_code','date','hour'])
    runs=[]
    for (code,station,day),g in event_hourly.groupby(keys):
        # Reindex to 24 hours: missing hours break runs.
        full=g.set_index('hour').reindex(range(1,25))
        runs.append({'sgg_code':code,'station_code':station,'date':day,
            'consecutive_hours_ge100':longest_true(full.pm25.ge(100)),
            'consecutive_hours_ge150':longest_true(full.pm25.ge(150)),
            'pm25_gt_pm10_hours':int((full.pm25>full.pm10).sum()),
            'pm25_pm10_paired_hours':int((full.pm25.notna()&full.pm10.notna()).sum())})
    selected_stats=selected_stats.merge(pd.DataFrame(runs),on=keys,how='left',validate='one_to_one')
    # Sensitivity is diagnostic only. It never replaces the fixed label.
    eligible=chosen.merge(stats[keys+['eligible']],on=keys,validate='many_to_one').query('eligible')
    pooled=eligible.groupby(KEY).pm25.mean().rename('pooled_hour_mean')
    median=stats.loc[stats.date.isin(dates)].groupby(KEY).pm25.median().rename('median_station_mean')
    regional=regional.loc[regional.date.isin(dates)].merge(pooled,on=KEY,how='left').merge(median,on=KEY,how='left')
    high=chosen.loc[chosen.in_extreme_event]
    result={'source':stamp,'raw_rows':len(raw),'urban_rows':len(urban),'cross_network_duplicate_rows':duplicate_all,
        'urban_duplicate_rows':duplicate_urban,'unmapped_urban_rows':unmatched,'within_day_move_rows':moved_rows,
        'invalid_pm25_values':invalid,'missing_pm25_values':int(urban.pm25.isna().sum()),
        'compared_region_days':len(compare),'max_abs_label_difference':float((compare.pm25-compare.raw_pm25).abs().max()),
        'station_days_below_18_hours':int((~stats.eligible).sum()),
        'selected_event_station_days':int(selected_stats.in_extreme_event.sum()),
        'selected_event_pm25_gt_pm10_hours':int((high.pm25>high.pm10).sum()),
        'selected_event_paired_pm_hours':int((high.pm25.notna()&high.pm10.notna()).sum())}
    return result,selected_stats,regional


def run():
    OUT.mkdir(parents=True,exist_ok=True)
    if (OUT/'audit_complete.json').exists():
        raise FileExistsError('Completed audit exists; read it rather than overwriting')
    sv.verify_freeze()
    source_paths=[SAVED/f'static_{y}.parquet' for y in [2023,2024,2025]]
    source_paths += [PROCESSED/'model_improvement/historic_features.parquet',
        PROCESSED/'forecast_readiness_v1/cams_history/cams_forecast_history.parquet',
        PROCESSED/'station_boundary_crosswalk.parquet',DATA/'static/sgg.geojson']
    write_json(OUT/'protocol.json',{'scope':'Exploratory diagnosis of previously used 2023-2025; no new-season outcomes or training',
        'large_error_abs_ug_m3':20,'sensitivity_thresholds':[10,20,30],
        'event_definition':'Connected components of abs(error)>=20 region-days; same/touching district, same/consecutive date',
        'raw_audit_selection':'Top 3 events per year by summed squared error; all national raw rows in their months reaggregated; hourly context saved for event dates +/-1 day',
        'neighbor_definition':'Five nearest fixed-district polygon centroids, distance in EPSG:5179; not nearest measurement stations',
        'rapid_rise_diagnostic':'Actual daily PM2.5 minus prior-day 01-20 state >=20; outcome-defined retrospective stratum only',
        'weather_context':'Target-day ERA5 reanalysis for diagnosis only; low-ventilation flag wind<2m/s and pblh<500m is heuristic, not cause attribution',
        'source_files':[fingerprint(p) for p in source_paths], 'code':fingerprint(__file__),
        'created_at':pd.Timestamp.now(tz='UTC').isoformat()})
    predictions=pd.concat([pd.read_parquet(p) for p in source_paths[:3]],ignore_index=True)
    assert not predictions.duplicated(KEY).any()
    x,station,station_sources=station_cache_audit(predictions)
    print('All 36 station caches reproduce frozen regional labels',flush=True)
    geo=boundaries().to_crs(5179)
    names=geo.set_index('sgg_code').apply(lambda r:f'{r.sido_name} {r.sgg_short_name}',axis=1)
    x['region']=x.sgg_code.map(names)
    centroid=geo.geometry.centroid
    distance=cdist(np.c_[centroid.x,centroid.y],np.c_[centroid.x,centroid.y])
    np.fill_diagonal(distance,np.inf)
    neighbor={code:geo.sgg_code.iloc[np.argsort(distance[i])[:5]].tolist() for i,code in enumerate(geo.sgg_code)}
    adjacency={code:geo.loc[geo.geometry.intersects(g),'sgg_code'].loc[lambda s:s.ne(code)].tolist() for code,g in zip(geo.sgg_code,geo.geometry)}
    pivot=x.pivot(index='date',columns='sgg_code',values='pm25')
    spatial=[]
    for i,code in enumerate(geo.sgg_code):
        nearby=pivot.reindex(columns=neighbor[code])
        spatial.append(pd.DataFrame({'date':pivot.index,'sgg_code':code,'neighbor_pm25_median':nearby.median(axis=1),
            'neighbor_ge35_count':nearby.ge(35).sum(axis=1),'neighbor_valid_count':nearby.count(axis=1),
            'fifth_neighbor_km':np.sort(distance[i])[4]/1000}))
    x=x.merge(pd.concat(spatial,ignore_index=True),on=KEY,validate='one_to_one')
    weather=pd.read_parquet(source_paths[3],columns=KEY+['wind_speed_mean_ms','pblh_m','precipitation_mm'])
    cams=pd.read_parquet(source_paths[4],columns=KEY+['cams_pm25_forecast'])
    x=x.merge(weather,on=KEY,validate='one_to_one').merge(cams,on=KEY,validate='one_to_one')
    x['error']=x.prediction-x.pm25; x['abs_error']=x.error.abs();x['squared_error']=x.error**2
    x['year']=x.date.dt.year
    x['rise_from_cutoff']=x.pm25-x.pm_mean_01_20
    x['low_ventilation_context']=x.wind_speed_mean_ms.lt(2)&x.pblh_m.lt(500)
    x['coverage95']=x.pm25.between(x.lower_95,x.upper_95).where(x.pm25.notna())
    large=x.loc[x.abs_error.ge(20)].copy().sort_values(['date','sgg_code']).reset_index(drop=True)
    large['event_id']=episode_labels(large,adjacency)
    total_sse=x.groupby('year').squared_error.sum()
    events=large.groupby('event_id').agg(start=('date','min'),end=('date','max'),year=('year','first'),
        extreme_region_days=('sgg_code','size'),regions=('sgg_code','nunique'),days=('date','nunique'),
        sse=('squared_error','sum'),max_abs_error=('abs_error','max'),max_actual=('pm25','max'),
        mean_error=('error','mean')).reset_index()
    events['year_sse_share']=events.sse/events.year.map(total_sse)
    events=events.sort_values('sse',ascending=False)
    chosen=events.sort_values(['year','sse'],ascending=[True,False]).groupby('year').head(3)
    chosen_ids=set(chosen.event_id)
    write_frame(OUT/'events.parquet',events)
    write_frame(OUT/'large_errors.parquet',large)
    write_frame(OUT/'region_day_audit.parquet',x)
    write_frame(OUT/'selected_events.parquet',chosen)
    write_frame(OUT/'top_errors.parquet',x.nlargest(100,'abs_error'))
    selected=large.loc[large.event_id.isin(chosen_ids)]
    selected_keys=set(selected[KEY].itertuples(index=False,name=None))
    dates=set()
    for d in selected.date.unique():
        dates.update(pd.date_range(pd.Timestamp(d)-pd.Timedelta(days=1),pd.Timestamp(d)+pd.Timedelta(days=1)))
    dates=sorted(d for d in dates if 2023<=d.year<=2025)
    selected_months=sorted(set((d.year,d.month) for d in dates))
    summary={'years':{},'strata':{},'selected_event_ids':sorted(chosen_ids),'raw_months':selected_months,
        'station_cache_label_max_abs_difference':float((x.pm25-x.recomputed).abs().max()),
        'station_cache_sources':station_sources}
    for year,g in x.groupby('year'):
        valid=g.loc[g.pm25.notna()]
        high=valid.loc[valid.abs_error.ge(20)]
        summary['years'][str(year)]={**metrics(g),'requested_rows':len(g),'missing_outcome_rows':int(g.pm25.isna().sum()),
            'threshold_sensitivity':{str(t):{'rows':int(valid.abs_error.ge(t).sum()),
                'sse_share':float(valid.loc[valid.abs_error.ge(t),'squared_error'].sum()/valid.squared_error.sum())} for t in [10,20,30]},
            'large_underprediction_rows':int(high.error.le(-20).sum()),'large_overprediction_rows':int(high.error.ge(20).sum()),
            'top10_rows_sse_share':float(valid.nlargest(10,'squared_error').squared_error.sum()/valid.squared_error.sum())}
        for label,mask in {'all':g.pm25.notna(),'high_pm':g.pm25.ge(35),'single_station':g.station_n.eq(1),
            'multiple_stations':g.station_n.ge(2),'rapid_rise':g.rise_from_cutoff.ge(20),
            'large_fall':g.rise_from_cutoff.le(-20),'missing_cutoff':g.pm_mean_01_20.isna(),
            'low_ventilation_context':g.low_ventilation_context,'other_weather':~g.low_ventilation_context,
            'large_error_single_station':g.abs_error.ge(20)&g.station_n.eq(1),
            'large_error_multi_station':g.abs_error.ge(20)&g.station_n.ge(2)}.items():
            summary['strata'][f'{year}_{label}']=metrics(g.loc[mask])
    write_json(OUT/'summary.json',summary)
    print(chosen[['event_id','start','end','extreme_region_days','regions','year_sse_share']].to_string(index=False),flush=True)
    mapper=RegionMapper(station_crosswalk=pd.read_parquet(PROCESSED/'station_boundary_crosswalk.parquet'))
    raw_checks=[];raw_stations=[];raw_region=[]
    for year,month in selected_months:
        path=ROOT/'airkorea'/str(year)/f'{year}년 {month}월.xlsx'
        print(f'Raw hourly audit {year}-{month:02d}',flush=True)
        check,s,r=raw_month_audit(path,dates,mapper,selected_keys,predictions)
        raw_checks.append(check);raw_stations.append(s);raw_region.append(r)
        write_json(OUT/'raw_checks.json',raw_checks)
    raw_station=pd.concat(raw_stations,ignore_index=True)
    raw_regional=pd.concat(raw_region,ignore_index=True)
    write_frame(OUT/'raw_station_days.parquet',raw_station)
    write_frame(OUT/'raw_region_sensitivity.parquet',raw_regional)
    detail=selected.merge(raw_regional,on=KEY,validate='one_to_one')
    assert detail.raw_pm25.notna().all()
    detail['pooled_minus_fixed']=detail.pooled_hour_mean-detail.pm25
    detail['station_median_minus_fixed']=detail.median_station_mean-detail.pm25
    # Influence of dropping the largest contributing station, only where >=2.
    detail['without_highest_station']=(detail.pm25*detail.station_n-detail.station_max)/(detail.station_n-1)
    detail.loc[detail.station_n.lt(2),'without_highest_station']=np.nan
    detail['highest_station_influence']=detail.pm25-detail.without_highest_station
    write_frame(OUT/'selected_event_detail.parquet',detail)
    source_stamps=json.loads((OUT/'protocol.json').read_text(encoding='utf-8'))['source_files']
    for s in source_stamps:
        assert fingerprint(ROOT/s['source_file'])['sha256']==s['sha256']
    sv.verify_freeze()
    write_json(OUT/'audit_complete.json',{'finished_at':pd.Timestamp.now(tz='UTC').isoformat(),
        'raw_month_count':len(raw_checks),'raw_rows_audited':sum(r['raw_rows'] for r in raw_checks),
        'raw_region_days_recomputed':sum(r['compared_region_days'] for r in raw_checks),
        'max_raw_label_difference':max(r['max_abs_label_difference'] for r in raw_checks),
        'selected_extreme_region_days':len(detail),'selected_event_station_days':int(raw_station.in_extreme_event.sum()),
        'urban_duplicate_rows':sum(r['urban_duplicate_rows'] for r in raw_checks),
        'unmapped_urban_rows':sum(r['unmapped_urban_rows'] for r in raw_checks),
        'frozen_sources_unchanged':True,'new_season_accessed':False,'code':fingerprint(__file__)})
    print('Audit complete; frozen inputs and models unchanged',flush=True)


if __name__=='__main__':
    run()
