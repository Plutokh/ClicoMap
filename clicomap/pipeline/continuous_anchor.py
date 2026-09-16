"""Continuous PM anchor outside trees, with chronological recalibration.

This is a research cutoff replay. Old frozen models and the spring protocol are
never overwritten; target-free inference is exposed separately below.
"""
from pathlib import Path
import argparse
import json
import joblib
import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from threadpoolctl import threadpool_limits
from . import model_transport_replay as mt, model_transport_intervals as mc
from . import season_calibration as sc, season_validation as sv
from .common import ROOT,DATA,fingerprint,validate_keys,write_frame,write_json
from .prediction_intervals import corrected_quantile

OUT=DATA/'models/continuous_anchor_v1'
PROTOCOL=ROOT/'examples/continuous_anchor_protocol_v1.json'
BASE_COLS=[*mt.mr.COLUMNS,'cams_pm25_forecast']
EXTRA=['anchor_log','cams_to_anchor','cutoff_to_anchor','late_to_anchor','trend_to_anchor']
COLS=BASE_COLS+EXTRA
FAMILIES=['additive','ratio']


def prepare(x):
    """Input-only anchor with explicit missing-state fallback; never zero-fill PM."""
    if 'pm25' in x:raise ValueError('Inference/feature inputs must not contain targets')
    validate_keys(x)
    if not set(BASE_COLS).issubset(x):raise ValueError('Missing required cutoff inputs')
    if np.isinf(x[BASE_COLS].to_numpy(dtype=float)).any():raise ValueError('Infinite input')
    cams=x.cams_pm25_forecast.to_numpy(dtype=float)
    if not np.isfinite(cams).all() or (cams<0).any():raise ValueError('Valid CAMS input required')
    recent=x[['pm_mean_01_20','pm_mean_15_20']].mean(axis=1).fillna(x.cams_pm25_forecast).to_numpy()
    if (recent<0).any():raise ValueError('Negative recent PM')
    anchor=np.maximum(1.,.75*recent+.25*cams)
    features=x[BASE_COLS].copy()
    features['anchor_log']=np.log(anchor)
    for feature,source in [('cams_to_anchor','cams_pm25_forecast'),('cutoff_to_anchor','pm_mean_01_20'),
                           ('late_to_anchor','pm_mean_15_20'),('trend_to_anchor','pm_late_minus_early')]:
        features[feature]=x[source].to_numpy()/anchor
    return features,anchor


def fit_point(x,y,family):
    if family not in FAMILIES:raise ValueError('Unknown anchor family')
    y=np.asarray(y,dtype=float)
    if len(y)!=len(x) or not np.isfinite(y).all() or (y<0).any():raise ValueError('Invalid fit targets')
    features,anchor=prepare(x)
    with threadpool_limits(limits=4):
        if family=='additive':
            model=mt.mr.estimator(loss='squared_error').fit(features,y-anchor)
        else:
            # a*D_Poisson(y/a,r) = D_Poisson(y,a*r), including y=0.
            model=mt.mr.estimator(loss='poisson').fit(features,y/anchor,sample_weight=anchor)
    return {'schema_version':1,'family':family,'estimator':model,'columns':COLS,
        'train_start':str(x.date.min().date()),'train_end':str(x.date.max().date())}


def predict_point(bundle,x):
    if pd.Timestamp(x.date.min())<=pd.Timestamp(bundle['train_end']):raise ValueError('Prediction overlaps point training')
    if bundle['columns']!=COLS:raise ValueError('Feature contract mismatch')
    features,anchor=prepare(x)
    with threadpool_limits(limits=4):correction=bundle['estimator'].predict(features)
    if bundle['family']=='additive':pred=anchor+correction
    elif bundle['family']=='ratio':pred=anchor*correction
    else:raise ValueError('Invalid saved family')
    if not np.isfinite(pred).all():raise ValueError('Nonfinite prediction')
    return np.maximum(0,pred),anchor


def shifted_quantiles(reference,x,point):
    if pd.Timestamp(x.date.min())<=pd.Timestamp(reference['point']['train_end']):raise ValueError('Quantile prediction overlaps fit')
    with threadpool_limits(limits=4):
        old=reference['point']['estimator'].predict(x[reference['point']['columns']])
    quantiles=mc.quantiles(reference,x)
    return np.maximum(0,quantiles+(point-old)[:,None])


def calibrate_bundle(point,reference,cal):
    cal=cal.loc[cal.pm25.notna()].copy()
    x=cal.drop(columns='pm25')
    prediction,_=predict_point(point,x)
    q=shifted_quantiles(reference,x,prediction)
    y=cal.pm25.to_numpy()
    offsets={}
    for name,level,i,j in [('90',.9,1,2),('95',.95,0,3)]:
        residual=np.maximum.reduce([q[:,i]-y,y-q[:,j],np.zeros(len(y))])
        offsets[name]=corrected_quantile(residual,level)
    probability=LogisticRegression(C=1.,random_state=1926).fit(prediction.reshape(-1,1),y>=35)
    return {'point':point,'reference':reference,'offsets':offsets,'probability':probability,
        'calibration_start':str(cal.date.min().date()),'calibration_end':str(cal.date.max().date()),
        'calibration_n':len(cal),'scope':mt.mr.SCOPE,'deployment_approved':False}


def predict(bundle,x):
    """Target-free point, probability, and shifted/recalibrated 90/95 bounds."""
    prepare(x)
    # Last calibration target must be available under the same t+1 18 KST
    # assumption as the original release-aware experiment.
    first_issue=pd.Timestamp(x.date.min()).tz_localize('Asia/Seoul')-pd.Timedelta(hours=3)
    released=pd.Timestamp(bundle['calibration_end']).tz_localize('Asia/Seoul')+pd.Timedelta(days=1,hours=18)
    if released>first_issue:raise ValueError('Calibration outcome not available at first issue')
    point,anchor=predict_point(bundle['point'],x)
    q=shifted_quantiles(bundle['reference'],x,point)
    out=x[['sgg_code','date','pm_mean_01_20']].reset_index(drop=True).copy()
    out['prediction']=point;out['continuous_anchor']=anchor
    out['high_pm_probability']=bundle['probability'].predict_proba(point.reshape(-1,1))[:,1]
    for name,i,j in [('90',1,2),('95',0,3)]:
        out['lower_'+name]=np.maximum(0,q[:,i]-bundle['offsets'][name])
        out['upper_'+name]=q[:,j]+bundle['offsets'][name]
    out['lower_95']=np.minimum(out.lower_95,out.lower_90)
    out['upper_95']=np.maximum(out.upper_95,out.upper_90)
    return out


def report(rows):
    valid=rows.loc[rows.pm25.notna()]
    result=mt.mr.report(valid)
    for name,mask in [('rapid_rise',(valid.pm25-valid.pm_mean_01_20)>=20),
                     ('rapid_fall',(valid.pm25-valid.pm_mean_01_20)<=-20),
                     ('prior_high',valid.pm_mean_01_20>=75)]:
        g=valid.loc[mask];e=g.prediction-g.pm25
        result[name]={'n':len(g),'rmse':float(np.sqrt(np.mean(e**2))),'bias':float(e.mean())}
    result['requested_rows']=len(rows)
    result['coverage95_week_bootstrap']=mt.mr.week_coverage_interval(valid,'95')
    return result


def fold(data,year,families=FAMILIES):
    train=data.loc[data.date.dt.year.lt(year-1)&data.pm25.notna()]
    cal=data.loc[data.date.dt.year.eq(year-1)&data.date.le(f'{year-1}-12-30')]
    test=data.loc[data.date.dt.year.eq(year)]
    reference=joblib.load(mc.OUT/f'model_{year}.joblib')
    assert pd.Timestamp(reference['point']['train_end'])==train.date.max()
    baseline=pd.read_parquet(sc.OUT/f'static_{year}.parquet')
    reports={'static':report(baseline)}
    for family in families:
        print(f'Fit {family} continuous anchor: train through {year-2}, evaluate {year}',flush=True)
        point=fit_point(train.drop(columns='pm25'),train.pm25,family)
        bundle=calibrate_bundle(point,reference,cal)
        path=OUT/f'{family}_{year}.joblib'
        joblib.dump(bundle,path,compress=3)
        rows=predict(bundle,test.drop(columns='pm25'))
        rows['pm25']=test.pm25.to_numpy()
        rows['cutoff_control_prediction']=baseline.prediction.to_numpy()
        assert rows[['sgg_code','date']].equals(baseline[['sgg_code','date']])
        write_frame(OUT/f'{family}_{year}.parquet',rows)
        reports[family]=report(rows)
        reports[family]['rmse_difference_week95']=mt.paired_week_bootstrap(rows.loc[rows.pm25.notna()],'cutoff_control_prediction')
        reloaded=predict(joblib.load(path),test.drop(columns='pm25'))
        for col in ['prediction','high_pm_probability','lower_90','upper_90','lower_95','upper_95']:
            np.testing.assert_array_equal(rows[col],reloaded[col])
        print(json.dumps({'year':year,'family':family,'point':reports[family]['point'],
            'high_rmse':reports[family]['high_point']['rmse'],'rise_rmse':reports[family]['rapid_rise']['rmse'],
            'fall_rmse':reports[family]['rapid_fall']['rmse'],'coverage95':reports[family]['intervals']['95']['overall']['coverage'],
            'width95':reports[family]['intervals']['95']['overall']['mean_width']}),flush=True)
    write_json(OUT/f'results_{year}.json',reports)
    return reports


def choose(folds):
    years=list(folds);eligible=[];checks={}
    def avg(name,path):
        return float(np.mean([at(folds[y][name],path) for y in years]))
    for name in FAMILIES:
        c={}
        for label,path,mult,strict in [('mean_rmse',['point','rmse'],1.,True),('mean_mae',['point','mae'],1.01,False),
            ('mean_interval_score',['intervals','95','overall','mean_interval_score'],1.02,False),
            ('mean_width',['intervals','95','overall','mean_width'],1.10,False)]:
            a,b=avg(name,path),mult*avg('static',path);c[label]=bool(a<b if strict else a<=b)
        for year in years:
            n,b=folds[year][name],folds[year]['static']
            for label,path,mult in [('rmse',['point','rmse'],1.02),('high_rmse',['high_point','rmse'],1.05),
                ('rise_rmse',['rapid_rise','rmse'],1.05),('fall_rmse',['rapid_fall','rmse'],1.05)]:
                c[f'{year}_{label}']=bool(at(n,path)<=mult*at(b,path))
            c[f'{year}_high_bias']=abs(n['high_point']['bias'])<=abs(b['high_point']['bias'])+1
            ni,bi=n['intervals']['95'],b['intervals']['95']
            c[f'{year}_high_coverage']=ni['high_pm']['coverage']>=bi['high_pm']['coverage']-.01
            for label,new,old in [('overall',ni['overall'],bi['overall']),*[(s,ni['seasons'][s],bi['seasons'][s]) for s in bi['seasons']]]:
                c[f'{year}_{label}_coverage']=new['coverage']>=min(old['coverage'],.95)-.01
        checks[name]=c
        if all(c.values()):eligible.append(name)
    selected=min(eligible,key=lambda n:(avg(n,['point','rmse']),avg(n,['point','mae']))) if eligible else 'static'
    return {'selected':selected,'eligible':eligible,'checks':checks,
        'rejected_conditions':{name:[k for k,v in c.items() if not v] for name,c in checks.items()}}


def at(record,path):
    for key in path:record=record[key]
    return record


def fit_2026(data,family):
    train=data.loc[data.date.dt.year.le(2024)&data.pm25.notna()]
    cal=data.loc[data.date.dt.year.eq(2025)&data.date.le('2025-12-30')]
    reference=joblib.load(sc.OUT/'model_2026.joblib')
    print(f'Fit separate 2026 {family} research bundle',flush=True)
    point=fit_point(train.drop(columns='pm25'),train.pm25,family)
    bundle=calibrate_bundle(point,reference,cal)
    joblib.dump(bundle,OUT/'model_2026.joblib',compress=3)
    write_json(OUT/'research_model.json',{'family':family,'model':fingerprint(OUT/'model_2026.joblib'),
        'first_target_date':'2026-01-01','original_spring_protocol_unchanged':True,'independent_validation_pending':True,
        'scope':mt.mr.SCOPE,'deployment_approved':False})


def run():
    if OUT.exists():raise FileExistsError('Preserve prior continuous-anchor experiments')
    sv.verify_freeze();data=mt.load_frame()
    write_json(OUT/'protocol.json',{'rules':json.loads(PROTOCOL.read_text(encoding='utf-8')),
        'sources':[fingerprint(PROTOCOL),fingerprint(Path(__file__).resolve()),fingerprint(sc.OUT/'freeze_before_new_season.json')],
        'started_at':pd.Timestamp.now(tz='UTC').isoformat()})
    development={str(y):fold(data,y) for y in [2023,2024]}
    selection=choose(development)
    write_json(OUT/'selection_before_2025.json',selection)
    print('Development selection '+json.dumps(selection),flush=True)
    diagnostic=fold(data,2025)
    if selection['selected']!='static':fit_2026(data,selection['selected'])
    sv.verify_freeze()
    write_json(OUT/'result.json',{'selection':selection,'diagnostic_2025':diagnostic,'unseen_season_evaluated':False,
        'original_frozen_models_unchanged':True,'deployment_approved':False})
    write_json(OUT/'freeze.json',{'files':{p.name:fingerprint(p) for p in OUT.iterdir() if p.is_file()},
        'selection':selection,'completed_at':pd.Timestamp.now(tz='UTC').isoformat()})


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--model',type=Path);parser.add_argument('--input',type=Path);parser.add_argument('--output',type=Path)
    args=parser.parse_args()
    if args.model:
        if not args.input or not args.output:parser.error('--model requires --input and --output')
        x=pd.read_parquet(args.input)
        write_frame(args.output,predict(joblib.load(args.model),x))
    else:run()


if __name__=='__main__':main()
