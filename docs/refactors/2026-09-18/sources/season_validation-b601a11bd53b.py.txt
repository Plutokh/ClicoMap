"""Frozen first-access spring evaluation. Missing sources never become a test."""
import argparse
import json
from pathlib import Path
import re
import zipfile
import io

import joblib
import numpy as np
import pandas as pd

from . import season_calibration as sc
from . import season_sources as ss
from .common import DATA, PROCESSED, ROOT, RegionMapper, boundaries, fingerprint, validate_keys, write_frame, write_json
from .improvement_features import exact_lag, geometry_table
from .intraday_features import COLS
from .issue_time_features import cutoff_state
from .observations import normalize_pm

OUT=DATA/'models/spring_validation_v1'
ARCHIVE=ss.RAW/'airkorea_2026.zip'
CHALLENGE_PROTOCOL=ROOT/'examples/spring_challenger_protocol_v1.json'


def prepare_challenger():
    """Secondary development-informed hypothesis, frozen before any spring targets."""
    verify_freeze()
    destination=sc.OUT/'spring_challenger.json'
    if destination.exists():
        frozen=json.loads(destination.read_text(encoding='utf-8'))
        for stamp in frozen['sources'].values():
            if fingerprint(ROOT/stamp['source_file'])['sha256']!=stamp['sha256']:
                raise ValueError('Frozen challenger sources changed')
        return frozen
    folds=[json.loads((sc.OUT/f'results_{y}.json').read_text(encoding='utf-8')) for y in [2023,2024]]
    eligible=[]
    for name in sc.METHODS[1:]:
        current=[f[name]['intervals']['95'] for f in folds]
        static=[f['static']['intervals']['95'] for f in folds]
        ok=all(i['overall']['coverage']>=.94 and all(s['coverage']>=.93 for s in i['seasons'].values()) for i in current)
        ok &= np.mean([i['overall']['mean_width'] for i in current])<=1.15*np.mean([i['overall']['mean_width'] for i in static])
        ok &= np.mean([i['overall']['mean_interval_score'] for i in current])<=np.mean([i['overall']['mean_interval_score'] for i in static])
        if ok:
            eligible.append(name)
    selected=min(eligible,key=lambda n:np.mean([f[n]['intervals']['95']['overall']['mean_interval_score'] for f in folds])) if eligible else None
    report={'challenger':selected,'eligible':eligible,'baseline':'static','original_selection_unchanged':True,
        'new_season_targets_read':False,'development_informed_not_pre_development_preregistered':True,
        'rules':json.loads(CHALLENGE_PROTOCOL.read_text(encoding='utf-8')),
        'sources':{n:fingerprint(p) for n,p in [('protocol',CHALLENGE_PROTOCOL),('evaluator',Path(__file__)),
            ('model_freeze',sc.OUT/'freeze_before_new_season.json'),('development2023',sc.OUT/'results_2023.json'),
            ('development2024',sc.OUT/'results_2024.json')]},'deployment_approved':False}
    write_json(destination,report)
    return report


def inventory(archive):
    with zipfile.ZipFile(archive) as z:
        found={}
        for name in z.namelist():
            match=re.fullmatch(r'2026년\s+0?(\d{1,2})월\.xlsx',Path(name).name)
            if match:
                month=int(match[1])
                if month in found:
                    raise ValueError('Ambiguous duplicate month in source')
                found[month]=name
    return found


def verify_freeze():
    path=sc.OUT/'freeze_before_new_season.json'
    frozen=json.loads(path.read_text(encoding='utf-8'))
    for stamp in frozen['files'].values():
        if fingerprint(ROOT/stamp['source_file'])['sha256']!=stamp['sha256']:
            raise ValueError('Frozen seasonal model or procedure changed')
    protocol=json.loads((sc.OUT/'protocol.json').read_text(encoding='utf-8'))
    for stamp in protocol['sources'].values():
        if fingerprint(ROOT/stamp['source_file'])['sha256']!=stamp['sha256']:
            raise ValueError('Frozen methodology/source changed')
    sc.verify_prior()
    return frozen


def features(daily,state,cams,history):
    """Build only the frozen 26 predictors; no current/future PM or reanalysis."""
    geo=geometry_table().sort_values('sgg_code').reset_index(drop=True)
    grid=pd.MultiIndex.from_product([pd.date_range('2025-12-01','2026-05-31'),geo.sgg_code],names=['date','sgg_code']).to_frame(index=False)
    prior=history.loc[history.date.between('2025-12-01','2025-12-31'),['sgg_code','date','pm25']]
    observations=pd.concat([prior,daily[['sgg_code','date','pm25']]],ignore_index=True)
    validate_keys(observations)
    x=grid.merge(observations,on=['sgg_code','date'],how='left',validate='one_to_one')
    for name in ['latitude','longitude']:
        x[name]=x.sgg_code.map(geo.set_index('sgg_code')[name])
    x['region_id']=x.sgg_code.map(dict(zip(geo.sgg_code,range(len(geo)))))
    x['province_id']=x.sgg_code.str[:2].astype(int)
    x['year'],x['month'],x['weekday']=x.date.dt.year,x.date.dt.month,x.date.dt.dayofweek
    x['doy_sin']=np.sin(2*np.pi*x.date.dt.dayofyear/365.25)
    x['doy_cos']=np.cos(2*np.pi*x.date.dt.dayofyear/365.25)
    for days in [2,3,7]:
        x[f'pm_lag{days}']=exact_lag(x,['pm25'],days).pm25
    past=pd.concat([exact_lag(x,['pm25'],days).pm25 for days in range(2,9)],axis=1)
    x['pm_prior_complete7_mean'],x['pm_prior_complete7_max'],x['pm_prior_complete7_count']=past.mean(axis=1),past.max(axis=1),past.count(axis=1)
    x=x.loc[x.date.dt.year.eq(2026)].merge(state[['sgg_code','date',*sc.mr.STATE_COLS]],on=['sgg_code','date'],how='left',validate='one_to_one')
    x=x.merge(cams[['sgg_code','date','cams_pm25_forecast']],on=['sgg_code','date'],how='left',validate='one_to_one')
    if x.cams_pm25_forecast.isna().any() or len(x)!=37750:
        raise ValueError('Incomplete frozen forecast population')
    return x


def assess(reports,challenger):
    if challenger is None:
        return {'assessed':False,'reason':'No frozen challenger','deployment_approved':False}
    new,base=reports[challenger],reports['static']
    ni,bi=new['intervals']['95'],base['intervals']['95']
    checks={'overall_coverage':ni['overall']['coverage']>=.94,
        'each_month_coverage':all(v['coverage']>=.93 for v in new['months'].values()),
        'high_pm_coverage':ni['high_pm']['coverage']>=bi['high_pm']['coverage']-.01,
        'width_budget':ni['overall']['mean_width']<=1.15*bi['overall']['mean_width'],
        'interval_score':ni['overall']['mean_interval_score']<=bi['overall']['mean_interval_score']}
    return {'assessed':True,'checks':checks,'passed':all(checks.values()),'deployment_approved':False}


def run(archive=ARCHIVE):
    archive=Path(archive).resolve()
    months=inventory(archive)
    missing=[m for m in range(1,6) if m not in months]
    if missing:
        report={'status':'awaiting_official_hourly_sources','available_months':sorted(months),'missing_months':missing,
            'requested_test_start':'2026-03-01','requested_test_end':'2026-05-31','expected_test_days':92,
            'independent_test_executed':False,'new_target_values_read':False,'archive':fingerprint(archive),
            'reason':'Already-seen January/February cannot substitute for a new spring test',
            'model_frozen':(sc.OUT/'freeze_before_new_season.json').exists()}
        write_json(OUT/'source_gate.json',report)
        print(json.dumps(report),flush=True)
        return report
    frozen=verify_freeze()
    challenge=prepare_challenger()
    if (OUT/'first_target_access.json').exists():
        raise FileExistsError('New-season targets already accessed; inspect original run before any replay')
    forecast_meta=json.loads(ss.HISTORY.with_suffix('.json').read_text(encoding='utf-8'))
    for key in ['source','output','code','weights_code','boundary']:
        stamp=forecast_meta[key]
        if fingerprint(ROOT/stamp['source_file'])['sha256']!=stamp['sha256']:
            raise ValueError('New-season forecast source changed')
    write_json(OUT/'first_target_access.json',{'at':pd.Timestamp.now(tz='UTC').isoformat(),
        'freeze':fingerprint(sc.OUT/'freeze_before_new_season.json'),'archive':fingerprint(archive),
        'evaluator':fingerprint(__file__),'point_model':fingerprint(sc.OUT/'model_2026.joblib'),
        'challenge':fingerprint(sc.OUT/'spring_challenger.json'),
        'cutoff_code':fingerprint(ROOT/'clicomap/pipeline/issue_time_features.py'),
        'normalization_code':fingerprint(ROOT/'clicomap/pipeline/observations.py'),
        'method':frozen['selection']['selected'],'period':['2026-03-01','2026-05-31']})
    mapper=RegionMapper(station_crosswalk=pd.read_parquet(PROCESSED/'station_boundary_crosswalk.parquet'))
    days,states=[],[]
    with zipfile.ZipFile(archive) as z:
        for month in range(1,6):
            raw=pd.read_excel(io.BytesIO(z.read(months[month])),engine='calamine',usecols=COLS)
            stamps=raw['측정일시'].astype(str).str.removesuffix('.0').str[:8]
            dates=pd.DatetimeIndex(pd.to_datetime(stamps,format='%Y%m%d').unique())
            expected=pd.date_range(pd.Timestamp(2026,month,1),pd.Timestamp(2026,month,1)+pd.offsets.MonthEnd())
            if len(dates)!=len(expected) or len(expected.difference(dates)):
                raise ValueError('Source does not cover every date in its named month')
            daily,unmatched,_=normalize_pm(raw,mapper)
            if len(unmatched):
                raise ValueError('Unmapped new-season stations; do not silently exclude')
            days.append(daily); states.append(cutoff_state(raw,mapper))
    old_state=pd.read_parquet(sc.mr.HISTORY)
    states.append(old_state.loc[old_state.date.eq('2026-01-01')])
    state=pd.concat(states,ignore_index=True)
    daily=pd.concat(days,ignore_index=True)
    history=pd.read_parquet(sc.mr.CACHE,columns=['sgg_code','date','pm25'])
    x=features(daily,state,pd.read_parquet(ss.HISTORY),history)
    write_frame(OUT/'features.parquet',x.drop(columns='pm25'))
    bundle=joblib.load(sc.OUT/'model_2026.joblib')
    prediction=sc.prediction_rows(bundle,x)
    seed=pd.read_parquet(sc.OUT/'seed_predictions_2025.parquet')
    outcomes=x[['sgg_code','date','pm25']].copy(); outcomes['available_at']=sc.release_times(outcomes.date)
    all_outcomes=pd.concat([pd.read_parquet(sc.OUT/'seed_outcomes_2025.parquet'),outcomes],ignore_index=True)
    all_predictions=pd.concat([seed,prediction],ignore_index=True)
    write_frame(OUT/'event_predictions.parquet',all_predictions)
    write_frame(OUT/'outcomes.parquet',all_outcomes)
    reports={}
    for method in dict.fromkeys(['static',challenge['challenger'] or 'static']):
        rows,trace=sc.stream(all_predictions,all_outcomes,'2026-01-01','2026-05-31',method)
        rows=rows.merge(outcomes[['sgg_code','date','pm25']],on=['sgg_code','date'],validate='one_to_one')
        write_frame(OUT/f'{method}_with_warmup.parquet',rows)
        write_json(OUT/f'{method}.trace.json',trace)
        fresh=rows.loc[rows.date.ge('2026-03-01')]
        if len(fresh)!=23000 or fresh.date.nunique()!=92:
            raise ValueError('Spring target population changed')
        reports[method]=sc.report(fresh)
    result={'first_access_frozen_temporal_test':True,'independent_test_executed':True,'days':92,'requested_rows':23000,
        'selection':frozen['selection'],'challenger':challenge['challenger'],'results':reports,
        'assessment':assess(reports,challenge['challenger']),'warmup_already_seen':True,
        'earlier_test_outcomes_used_only_after_prespecified_release':True,'operational_forecast_validated':False,
        'deployment_approved':False}
    write_json(OUT/'result.json',result)
    write_json(OUT/'freeze.json',{'files':{p.name:fingerprint(p) for p in OUT.iterdir() if p.is_file()},'deployment_approved':False})
    print(json.dumps({'new_season_completed':True,'days':92}),flush=True)
    return result


if __name__=='__main__':
    parser=argparse.ArgumentParser(__doc__)
    parser.add_argument('--archive',type=Path,default=ARCHIVE)
    run(parser.parse_args().archive)
