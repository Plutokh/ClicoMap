"""Evaluate frozen v4 and frozen revision on newly acquired spring targets.

No fitting, model selection, threshold tuning or canonical input writes occur.
The protocol is pinned before parsing the newly available March/April targets.
"""
import argparse
from datetime import datetime,timezone
import hashlib
import io
import json
from pathlib import Path
import sys
import zipfile
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
import geopandas as gpd
import joblib
import numpy as np
import pandas as pd
import shapely
from threadpoolctl import threadpool_limits
from clicomap.pipeline.common import RegionMapper,validate_keys,WEATHER_COLUMNS
from clicomap.pipeline.observations import normalize_pm
from clicomap.pipeline.intraday_features import normalize_hourly_state,COLS
from clicomap.pipeline.improvement_features import build_features,geometry_table
from clicomap.pipeline.firms_features import parse_detections
from clicomap.research_validation.v4_calibration import rolling_calibration
from clicomap.research_validation.v4_revision import point_metrics,range_metrics,groups


def digest(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def save(path,value):path.write_text(json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf-8')


def fire_features(raw,start,end):
    mask_path=ROOT/'clicomap/data/raw/model_improvement_2026-09-12/boundaries/ne_10m_admin_0_countries.zip'
    countries=gpd.read_file('zip://'+str(mask_path.resolve()))
    chosen=countries.loc[countries.ADM0_A3.isin(['CHN','PRK','KOR'])]
    if len(chosen)!=3:raise ValueError('Original country mask unavailable')
    mask=chosen.geometry.union_all();frames=[];coverage=set();inputs={}
    for path in sorted(raw.glob('VIIRS_SNPP_SP_*.csv')):
        meta=json.loads(path.with_suffix('.source.json').read_text())
        if digest(path)!=meta['sha256'] or meta['product']!='VIIRS_SNPP_SP' or meta['area']!='110,25,135,45':raise ValueError('FIRMS provenance mismatch')
        dates=set(pd.date_range(meta['start'],meta['end']))
        if dates&coverage:raise ValueError('Overlapping FIRMS source days')
        coverage.update(dates);inputs[str(path.relative_to(ROOT))]=digest(path)
        raw_frame=pd.read_csv(path)
        if raw_frame.empty:
            if not {'latitude','longitude','acq_date','acq_time','confidence','frp','type'}<=set(raw_frame):
                raise ValueError('Empty FIRMS response lacks expected header')
            continue  # Valid empty catalog; its UTC coverage and SHA remain recorded.
        detections=parse_detections(raw_frame)
        if not detections.empty:
            box=detections.latitude.between(25,45)&detections.longitude.between(110,135)
            inside=shapely.contains_xy(mask,detections.longitude.to_numpy(),detections.latitude.to_numpy())
            frames.append(detections.loc[box&inside,['latitude','longitude','date','frp','acq_date','acq_time']])
    needed=set(pd.date_range(pd.Timestamp(start)-pd.Timedelta(days=2),pd.Timestamp(end)-pd.Timedelta(days=1)))
    if not needed<=coverage:raise ValueError('Incomplete UTC FIRMS coverage')
    events=pd.concat(frames,ignore_index=True) if frames else pd.DataFrame(columns=['latitude','longitude','date','frp','acq_date','acq_time'])
    if events.duplicated(['latitude','longitude','acq_date','acq_time','frp']).any():raise ValueError('Repeated FIRMS detections')
    geo=geometry_table();days={d:g for d,g in events.groupby('date')};out=[]
    for day in pd.date_range(start,end):
        row=geo[['sgg_code']].copy();row['date']=day;row['fire_catalog_available_lag1']=1
        for field in ['fire_local_frp_lag1','fire_regional_frp_lag1','fire_regional_count_lag1']:row[field]=0.
        ev=days.get(day-pd.Timedelta(days=1))
        if ev is not None and len(ev):
            north=(geo.latitude.to_numpy()[:,None]-ev.latitude.to_numpy()[None,:])*111.2
            east=(geo.longitude.to_numpy()[:,None]-ev.longitude.to_numpy()[None,:])*111.2*np.cos(np.deg2rad(geo.latitude.to_numpy()[:,None]))
            distance=np.hypot(north,east)
            row['fire_local_frp_lag1']=(distance<=100)@ev.frp.to_numpy()
            row['fire_regional_frp_lag1']=(np.exp(-distance/300)*(distance<=1000))@ev.frp.to_numpy()
            row['fire_regional_count_lag1']=(distance<=1000).sum(axis=1)
        out.append(row)
    inputs[str(mask_path.relative_to(ROOT))]=digest(mask_path)
    return pd.concat(out,ignore_index=True),inputs


def main(work,output):
    work,output=Path(work).resolve(),Path(output).resolve();output.mkdir(parents=True,exist_ok=True)
    processed=ROOT/'clicomap/data/processed';improved=processed/'model_improvement'
    protocol=json.loads((output/'protocol.json').read_text(encoding='utf-8'))
    start,end=protocol['target_start'],protocol['target_end']
    baseline_path=ROOT/'clicomap/data/models/improvement_v4/benchmark_model_2025.joblib'
    revision_path=ROOT/'data/pm_v4_revision/2026-10-15/trained_model/model_2025.joblib'
    for key,path in [('v4',baseline_path),('revision',revision_path)]:
        if digest(path)!=protocol['models'][key]['sha256']:raise ValueError('Frozen model differs')
    baseline,revision=joblib.load(baseline_path),joblib.load(revision_path)
    if baseline['columns']!=revision['columns'] or len(baseline['columns'])!=55:raise ValueError('55-input contracts differ')
    old_weather_path=processed/'era5_validation_2026/era5_sgg_daily_kst_2026-01_2026-02.csv'
    weather_path=work/'spring-weather/era5_sgg_daily_kst_2026-03_2026-04.csv'
    weather=pd.concat([pd.read_csv(p,dtype={'sgg_code':str},parse_dates=['date']) for p in [old_weather_path,weather_path]],ignore_index=True)
    validate_keys(weather)
    if len(weather)!=250*120 or not weather.quality_flag.eq('reanalysis').all() or not weather.valid_hours.eq(24).all() or not np.isfinite(weather[WEATHER_COLUMNS]).all().all():raise ValueError('Incomplete quality-qualified weather')
    fire,fire_inputs=fire_features(work/'sources/firms',start,end)
    archive=work/'sources/airkorea-2026-reviewed.zip'
    if digest(archive)!=protocol['inputs']['official_zip_sha256']:raise ValueError('Observed archive changed')
    input_paths=[archive,old_weather_path,weather_path,improved/'historic_features.parquet',
        improved/'intraday_historic_lagged.parquet',improved/'firms_harmonized_sgg_lagged.parquet',
        processed/'station_boundary_crosswalk.parquet',ROOT/'data/pm_v4_revision/2026-10-15/predictions.parquet']
    hashes={str(p.relative_to(ROOT)):digest(p) for p in input_paths}|fire_inputs
    marker=output/'first_target_access.json'
    if not marker.exists():save(marker,dict(at=datetime.now(timezone.utc).isoformat(),protocol_sha256=digest(output/'protocol.json'),
        input_hashes=hashes,note='First parse of new spring targets, after frozen model/input quality gates.'))
    mapper=RegionMapper(station_crosswalk=pd.read_parquet(processed/'station_boundary_crosswalk.parquet'))
    observations=[];states=[];quality=[]
    with zipfile.ZipFile(archive) as z:
        for member in z.namelist():
            if not member.endswith('.xlsx'):continue
            print('Parse declared archive member',member,flush=True)
            raw=pd.read_excel(io.BytesIO(z.read(member)),engine='calamine',usecols=COLS)
            daily,unmatched,_=normalize_pm(raw,mapper)
            state,state_unmatched=normalize_hourly_state(raw,mapper)
            observations.append(daily);states.append(state)
            quality.append(dict(member=member,raw_rows=len(raw),unmatched_locations=len(unmatched),unmatched_state_locations=len(state_unmatched)))
    obs=pd.concat(observations,ignore_index=True);state=pd.concat(states,ignore_index=True);validate_keys(obs);validate_keys(state)
    panel=weather.merge(obs[['sgg_code','date','pm25','is_real']],on=['sgg_code','date'],how='left',validate='one_to_one')
    panel['pm_eligible']=panel.pm25.notna()&panel.pm25.ge(0)&panel.is_real.eq(True);panel['training_eligible']=panel.pm_eligible
    historical=pd.read_parquet(improved/'historic_features.parquet',filters=[('date','>=',pd.Timestamp('2025-12-25'))])
    history=historical[['sgg_code','date','pm25','training_eligible',*WEATHER_COLUMNS,'wind_speed_mean_ms']].copy()
    history['pm_eligible']=history.training_eligible
    # Padding preserves exactly seven prior calendar days without changing canonical inputs.
    features=build_features(pd.concat([history,panel],ignore_index=True))
    oldstate=pd.read_parquet(improved/'intraday_historic_lagged.parquet',filters=[('date','==',pd.Timestamp('2026-01-01'))])
    state=pd.concat([oldstate,state],ignore_index=True);validate_keys(state)
    oldfire=pd.read_parquet(improved/'firms_harmonized_sgg_lagged.parquet',filters=[('date','>=',pd.Timestamp('2026-01-01'))])
    oldfire=oldfire.loc[oldfire.date.lt(start)];fire=pd.concat([oldfire,fire],ignore_index=True);validate_keys(fire)
    features=features.loc[features.date.ge('2026-01-01')].merge(state,on=['sgg_code','date'],how='left',validate='one_to_one').merge(fire,on=['sgg_code','date'],how='left',validate='one_to_one')
    missing=set(baseline['columns'])-set(features)
    if missing:raise ValueError('Model input columns unavailable: '+str(sorted(missing)))
    use=features.loc[features.training_eligible].copy();use['test_year']=2026
    use['train_end']=pd.Timestamp(baseline['train_end'])
    if pd.Timestamp(revision['train_end'])!=pd.Timestamp(baseline['train_end']):raise ValueError('Training cutoffs differ')
    with threadpool_limits(limits=1):
        use['v4']=baseline['estimator'].predict(use[baseline['columns']]);use['revision']=revision['estimator'].predict(use[revision['columns']])
    use['selected']=use.revision
    fields=['sgg_code','date','pm25','v4','revision','selected','pm_lag1','state_pm_late6_lag1','train_end','test_year']
    use=use[fields]
    old=pd.read_parquet(ROOT/'data/pm_v4_revision/2026-10-15/predictions.parquet');old=old.loc[old.test_year.eq(2025),fields]
    previous=pd.concat([old,use.loc[use.date.lt(start)]],ignore_index=True);query=use.loc[use.date.between(start,end)].copy()
    for point in ['v4','revision']:
        print('Calibrate past-only',point,flush=True)
        calibrated=rolling_calibration(previous,query,point)
        keys=['sgg_code','date','context_lower','context_upper','calibration_start','calibration_end','calibration_n','calibration_group']
        query=query.merge(calibrated[keys].rename(columns={k:point+'_'+k for k in keys if k not in ['sgg_code','date']}),on=['sgg_code','date'],validate='one_to_one')
    query.to_parquet(output/'predictions.parquet',index=False)
    masks=dict(all=pd.Series(True,index=query.index),high_35=query.pm25.ge(35),abrupt_10=(query.pm25-query.pm_lag1).ge(10),
        high_abrupt=query.pm25.ge(35)&(query.pm25-query.pm_lag1).ge(10))
    scores=[];regional=[]
    for group,mask in masks.items():
        for model in ['v4','revision']:
            scores.append(dict(group=group,model=model)|point_metrics(query.loc[mask],model)|range_metrics(query.loc[mask],model,model+'_context_lower',model+'_context_upper'))
    for region,frame in query.groupby('sgg_code'):
        for model in ['v4','revision']:regional.append(dict(sgg_code=region,model=model)|point_metrics(frame,model)|range_metrics(frame,model,model+'_context_lower',model+'_context_upper'))
    pd.DataFrame(scores).to_csv(output/'metrics.csv',index=False,lineterminator='\n');pd.DataFrame(regional).to_csv(output/'regional_metrics.csv',index=False,lineterminator='\n')
    rng=np.random.default_rng(1926);uncertainty=[];dates=pd.date_range(start,end)
    for group,mask in masks.items():
        frame=query.loc[mask].copy();frame['delta']=(frame.pm25-frame.revision).abs()-(frame.pm25-frame.v4).abs()
        daily=frame.groupby('date').delta.agg(['sum','count']).reindex(dates,fill_value=0);values=[]
        for _ in range(1000):
            begins=rng.integers(0,len(dates),size=int(np.ceil(len(dates)/14)))
            idx=((begins[:,None]+np.arange(14))%len(dates)).ravel()[:len(dates)];sample=daily.iloc[idx]
            if sample['count'].sum():values.append(float(sample['sum'].sum()/sample['count'].sum()))
        lo,hi=np.quantile(values,[.025,.975]) if values else (None,None)
        uncertainty.append(dict(group=group,delta_mae=float(daily['sum'].sum()/daily['count'].sum()) if daily['count'].sum() else None,
            low_95=lo,high_95=hi,block_days=14,replicates=1000))
    pd.DataFrame(uncertainty).to_csv(output/'paired_uncertainty.csv',index=False,lineterminator='\n')
    save(output/'evaluation.json',dict(version=1,protocol_sha256=digest(output/'protocol.json'),input_hashes=hashes,quality=quality,
        requested_region_days=250*61,eligible_region_days=len(query),point_models_retrained=False,policy_effect_validated=False,
        producing_code={str(Path(__file__).relative_to(ROOT)):digest(__file__)},
        outputs={p.name:digest(p) for p in output.iterdir() if p.is_file() and p.name!='evaluation.json'},
        limitations=['Fresh temporal targets acquired after selection; two spring months only, no all-season or operational forecast validation.',
            'Both fixed point models trained2019-2024; existing2025 residuals and now availableJan-Feb2026 warmup calibrate ranges. No refit or spring model selection.',
            'Finalized/provisional gas and actual same-day ERA5 release vintages are unverified. Satellite catalogs are retrospectively collected.',
            'No added dust/import/facility variable: this validates the previously selected deeper-control improvement rather than claiming a new causal feature repair.',
            'Whole-date circular14-day bootstrap includes cross-region dependence, not training/selection uncertainty; short61-day window limits confidence.',
            'FIRMS catalog zero detections do not establish no fire; cloud/overpass/outage missingness remains.',
            'Missing targets are excluded from both models together; target count and regional denominators are reported.']))
    if any(digest(ROOT/p)!=sha for p,sha in hashes.items()):raise ValueError('Input changed during spring evaluation')
    print(pd.DataFrame(scores).to_string(index=False),flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser(__doc__);parser.add_argument('--work',type=Path,required=True);parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();main(args.work,args.output)
