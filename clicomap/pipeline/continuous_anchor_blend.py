"""Development-selected partial continuous correction; original runs stay frozen."""
import argparse
import json
from pathlib import Path
import joblib
import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from threadpoolctl import threadpool_limits
from . import continuous_anchor as ca
from .common import ROOT,DATA,write_frame,write_json,fingerprint
from .prediction_intervals import corrected_quantile

OUT=DATA/'models/continuous_anchor_blend_v1'
PROTOCOL=ROOT/'examples/continuous_anchor_blend_protocol_v1.json'
CANDIDATES={f'{family}_{round(weight*100)}':(family,weight) for family in ca.FAMILIES for weight in [.25,.5,.75]}


def point(bundle,x):
    new,anchor=ca.predict_point(bundle['component'],x)
    reference=bundle['reference']['point']
    if pd.Timestamp(x.date.min())<=pd.Timestamp(reference['train_end']):raise ValueError('Reference training overlap')
    with threadpool_limits(limits=4):old=reference['estimator'].predict(x[reference['columns']])
    weight=bundle['weight']
    if not 0<weight<1:raise ValueError('Invalid blend weight')
    return (1-weight)*old+weight*new,anchor


def calibrate(component,reference,weight,cal):
    cal=cal.loc[cal.pm25.notna()];x=cal.drop(columns='pm25');y=cal.pm25.to_numpy()
    bundle={'component':component,'reference':reference,'weight':weight}
    predicted,_=point(bundle,x);q=ca.shifted_quantiles(reference,x,predicted)
    bundle['offsets']={name:corrected_quantile(np.maximum.reduce([q[:,i]-y,y-q[:,j],np.zeros(len(y))]),level)
        for name,level,i,j in [('90',.9,1,2),('95',.95,0,3)]}
    bundle['probability']=LogisticRegression(C=1.,random_state=1926).fit(predicted.reshape(-1,1),y>=35)
    bundle.update(calibration_start=str(cal.date.min().date()),calibration_end=str(cal.date.max().date()),
        calibration_n=len(cal),scope=ca.mt.mr.SCOPE,deployment_approved=False)
    return bundle


def predict(bundle,x):
    ca.prepare(x)
    issue=pd.Timestamp(x.date.min()).tz_localize('Asia/Seoul')-pd.Timedelta(hours=3)
    released=pd.Timestamp(bundle['calibration_end']).tz_localize('Asia/Seoul')+pd.Timedelta(days=1,hours=18)
    if released>issue:raise ValueError('Calibration outcome not available at first issue')
    predicted,anchor=point(bundle,x);q=ca.shifted_quantiles(bundle['reference'],x,predicted)
    out=x[['sgg_code','date','pm_mean_01_20']].reset_index(drop=True).copy()
    out['prediction']=predicted;out['continuous_anchor']=anchor
    out['high_pm_probability']=bundle['probability'].predict_proba(predicted.reshape(-1,1))[:,1]
    for name,i,j in [('90',1,2),('95',0,3)]:
        out['lower_'+name]=np.maximum(0,q[:,i]-bundle['offsets'][name])
        out['upper_'+name]=q[:,j]+bundle['offsets'][name]
    out['lower_95']=np.minimum(out.lower_95,out.lower_90)
    out['upper_95']=np.maximum(out.upper_95,out.upper_90)
    return out


def fold(data,year,names):
    cal=data.loc[data.date.dt.year.eq(year-1)&data.date.le(f'{year-1}-12-30')]
    test=data.loc[data.date.dt.year.eq(year)];x=test.drop(columns='pm25')
    baseline=pd.read_parquet(ca.sc.OUT/f'static_{year}.parquet')
    reports={'static':ca.report(baseline)}
    for name in names:
        family,weight=CANDIDATES[name]
        parent=joblib.load(ca.OUT/f'{family}_{year}.joblib')
        bundle=calibrate(parent['point'],parent['reference'],weight,cal)
        path=OUT/f'{name}_{year}.joblib';joblib.dump(bundle,path,compress=3)
        rows=predict(bundle,x)
        pd.testing.assert_frame_equal(rows[['sgg_code','date']],baseline[['sgg_code','date']])
        rows['pm25']=test.pm25.to_numpy();rows['cutoff_control_prediction']=baseline.prediction.to_numpy()
        write_frame(OUT/f'{name}_{year}.parquet',rows)
        reports[name]=ca.report(rows)
        reports[name]['rmse_difference_week95']=ca.mt.paired_week_bootstrap(rows.loc[rows.pm25.notna()],'cutoff_control_prediction')
        print(json.dumps({'year':year,'candidate':name,'rmse':reports[name]['point']['rmse'],
                         'fall_rmse':reports[name]['rapid_fall']['rmse']}),flush=True)
    write_json(OUT/f'results_{year}.json',reports)
    return reports


def choose(folds):
    # Reuse identical acceptance rules separately for each named blend.
    eligible=[];checks={}
    for name in CANDIDATES:
        alias={y:{'static':f['static'],'additive':f[name],'ratio':f[name]} for y,f in folds.items()}
        result=ca.choose(alias);checks[name]=result['checks']['additive']
        if all(checks[name].values()):eligible.append(name)
    selected=min(eligible,key=lambda n:tuple(np.mean([f[n]['point'][k] for f in folds.values()]) for k in ['rmse','mae'])) if eligible else 'static'
    return {'selected':selected,'eligible':eligible,'checks':checks,
            'rejected_conditions':{n:[k for k,v in c.items() if not v] for n,c in checks.items()}}


def run():
    if OUT.exists():raise FileExistsError('Preserve prior blend experiment')
    ca.sv.verify_freeze()
    write_json(OUT/'protocol.json',{'rules':json.loads(PROTOCOL.read_text(encoding='utf-8')),
        'sources':[fingerprint(PROTOCOL),fingerprint(Path(__file__).resolve()),fingerprint(ca.OUT/'selection_before_2025.json'),
                   fingerprint(ca.OUT/'results_2023.json'),fingerprint(ca.OUT/'results_2024.json')],
        'started_at':pd.Timestamp.now(tz='UTC').isoformat()})
    data=ca.mt.load_frame()
    folds={str(y):fold(data,y,CANDIDATES) for y in [2023,2024]}
    selected=choose(folds);write_json(OUT/'selection_before_2025.json',selected)
    print('Blend selection '+json.dumps(selected),flush=True)
    name=selected['selected']
    if name!='static':
        diagnostic=fold(data,2025,[name])
        family,weight=CANDIDATES[name]
        train=data.loc[data.date.dt.year.le(2024)&data.pm25.notna()]
        cal=data.loc[data.date.dt.year.eq(2025)&data.date.le('2025-12-30')]
        component=ca.fit_point(train.drop(columns='pm25'),train.pm25,family)
        bundle=calibrate(component,joblib.load(ca.sc.OUT/'model_2026.joblib'),weight,cal)
        joblib.dump(bundle,OUT/'model_2026.joblib',compress=3)
        write_json(OUT/'research_model.json',{'selected':name,'model':fingerprint(OUT/'model_2026.joblib'),
            'first_target_date':'2026-01-01','independent_validation_pending':True,'original_spring_protocol_unchanged':True,
            'deployment_approved':False})
    else:diagnostic=None
    ca.sv.verify_freeze()
    write_json(OUT/'result.json',{'selection':selected,'diagnostic_2025':diagnostic,'unseen_season_evaluated':False,
        'original_frozen_models_unchanged':True,'deployment_approved':False})
    write_json(OUT/'freeze.json',{'files':{p.name:fingerprint(p) for p in OUT.iterdir() if p.is_file()},
                               'completed_at':pd.Timestamp.now(tz='UTC').isoformat()})


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--model',type=Path);parser.add_argument('--input',type=Path);parser.add_argument('--output',type=Path)
    args=parser.parse_args()
    if args.model:
        if not args.input or not args.output:parser.error('--model requires --input and --output')
        write_frame(args.output,predict(joblib.load(args.model),pd.read_parquet(args.input)))
    else:run()


if __name__=='__main__':main()
