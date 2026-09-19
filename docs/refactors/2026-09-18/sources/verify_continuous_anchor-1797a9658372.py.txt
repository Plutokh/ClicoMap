"""Independent arithmetic, source lineage, saved-model replay and response checks."""
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import json
import joblib
import numpy as np
import pandas as pd
from threadpoolctl import threadpool_limits
from clicomap.pipeline import continuous_anchor as ca,continuous_anchor_blend as cb
from clicomap.pipeline.common import ROOT,DATA,fingerprint,write_frame,write_json

OUT=cb.OUT/'verification'


def independent(rows,stored):
    valid=rows.loc[rows.pm25.notna()];y=valid.pm25.to_numpy();p=valid.prediction.to_numpy();error=p-y
    assert len(rows)==stored['requested_rows'] and len(valid)==stored['point']['n']
    for key,value in [('rmse',np.sqrt(np.dot(error,error)/len(error))),('mae',np.abs(error).sum()/len(error)),('bias',error.sum()/len(error))]:
        np.testing.assert_allclose(value,stored['point'][key],rtol=1e-12,atol=1e-12)
    for name,mask in [('high_point',y>=35),('rapid_rise',y-valid.pm_mean_01_20.to_numpy()>=20),
                     ('rapid_fall',y-valid.pm_mean_01_20.to_numpy()<=-20)]:
        np.testing.assert_allclose(np.sqrt(np.mean(error[mask]**2)),stored[name]['rmse'],rtol=1e-12)
    for level in ['90','95']:
        lo=valid['lower_'+level].to_numpy();hi=valid['upper_'+level].to_numpy();alpha=1-int(level)/100
        for name,mask in [('overall',np.ones(len(y),dtype=bool)),('high_pm',y>=35)]:
            s=stored['intervals'][level][name]
            coverage=((lo<=y)&(y<=hi))[mask].mean();width=(hi-lo)[mask].mean()
            score=((hi-lo)+2/alpha*np.maximum(lo-y,0)+2/alpha*np.maximum(y-hi,0))[mask].mean()
            np.testing.assert_allclose([coverage,width,score],[s['coverage'],s['mean_width'],s['mean_interval_score']],rtol=1e-12)
    assert np.isfinite(rows[['prediction','lower_90','upper_90','lower_95','upper_95','high_pm_probability']]).all().all()
    assert rows.lower_95.le(rows.lower_90).all() and rows.upper_95.ge(rows.upper_90).all()
    assert rows.lower_95.ge(0).all() and rows.prediction.ge(0).all()
    return {'requested':len(rows),'scored':len(valid),'independent_metrics_match':True}


def calibration(bundle,cal):
    cal=cal.loc[cal.pm25.notna()];x=cal.drop(columns='pm25')
    p,_=cb.point(bundle,x);ref=bundle['reference']
    with threadpool_limits(limits=4):
        old=ref['point']['estimator'].predict(x[ref['point']['columns']])
        raw=np.column_stack([ref['quantiles'][q].predict(x[ref['point']['columns']]) for q in [.025,.05,.95,.975]])
    q=np.maximum(0,np.maximum(0,np.sort(raw,axis=1))+(p-old)[:,None]);y=cal.pm25.to_numpy()
    for name,i,j in [('90',1,2),('95',0,3)]:
        scores=np.sort(np.clip(np.maximum(q[:,i]-y,y-q[:,j]),0,None))
        rank=min(len(scores),int(np.ceil((len(scores)+1)*int(name)/100)))
        np.testing.assert_allclose(scores[rank-1],bundle['offsets'][name],rtol=0,atol=0)
    assert cal.date.max()==pd.Timestamp(bundle['calibration_end'])
    return {'n':len(cal),'end':bundle['calibration_end'],'offsets_independently_match':True}


def run():
    if OUT.exists():raise FileExistsError('Preserve verification')
    ca.sv.verify_freeze();stamps=[]
    for directory in [ca.OUT,cb.OUT]:
        freeze=json.loads((directory/'freeze.json').read_text(encoding='utf-8'))
        for stamp in freeze['files'].values():
            assert fingerprint(ROOT/stamp['source_file'])['sha256']==stamp['sha256']
        protocol=json.loads((directory/'protocol.json').read_text(encoding='utf-8'))
        for stamp in protocol['sources']:
            assert fingerprint(ROOT/stamp['source_file'])['sha256']==stamp['sha256']
        stamps.extend([fingerprint(directory/'freeze.json'),fingerprint(directory/'protocol.json')])
    data=ca.mt.load_frame();checks={};summary=[]
    for directory in [ca.OUT,cb.OUT]:
        for path in sorted(directory.glob('results_*.json')):
            year=int(path.stem.split('_')[-1]);results=json.loads(path.read_text(encoding='utf-8'))
            truth=data.loc[data.date.dt.year.eq(year),['sgg_code','date','pm25']].reset_index(drop=True)
            for name,record in results.items():
                file=(ca.sc.OUT if name=='static' else directory)/f'{name}_{year}.parquet'
                rows=pd.read_parquet(file)
                pd.testing.assert_frame_equal(rows[['sgg_code','date','pm25']],truth)
                checks[f'{directory.name}/{name}/{year}']=independent(rows,record)
                i=record['intervals']['95'];point=record['point']
                summary.append({'experiment':directory.name,'year':year,'model':name,**point,
                    'high_rmse':record['high_point']['rmse'],'high_bias':record['high_point']['bias'],
                    'rise_rmse':record['rapid_rise']['rmse'],'fall_rmse':record['rapid_fall']['rmse'],
                    'coverage95':i['overall']['coverage'],'high_coverage95':i['high_pm']['coverage'],
                    'width95':i['overall']['mean_width'],'score95':i['overall']['mean_interval_score']})
    selection=json.loads((cb.OUT/'selection_before_2025.json').read_text(encoding='utf-8'))
    dev={str(y):json.loads((cb.OUT/f'results_{y}.json').read_text(encoding='utf-8')) for y in [2023,2024]}
    assert cb.choose(dev)==selection
    name=selection['selected'];replays={};calchecks={}
    if name!='static':
        for year in [2023,2024,2025]:
            x=data.loc[data.date.dt.year.eq(year)].drop(columns='pm25')
            bundle=joblib.load(cb.OUT/f'{name}_{year}.joblib')
            actual=cb.predict(bundle,x);saved=pd.read_parquet(cb.OUT/f'{name}_{year}.parquet')
            pd.testing.assert_frame_equal(actual,saved[actual.columns],check_exact=True)
            replays[str(year)]=len(actual)
            cal=data.loc[data.date.dt.year.eq(year-1)&data.date.le(f'{year-1}-12-30')]
            calchecks[str(year)]=calibration(bundle,cal)
        bundle=joblib.load(cb.OUT/'model_2026.joblib')
        cal=data.loc[data.date.dt.year.eq(2025)&data.date.le('2025-12-30')]
        calchecks['2026']=calibration(bundle,cal)
        assert bundle['component']['train_end']=='2024-12-31'
        # Reused 2025 cases, joined by key; no outcome used to construct inputs.
        cases=pd.read_parquet(DATA/'models/signal_suppression_v1/cases.parquet')
        keys=cases.loc[cases.date.dt.year.eq(2025),['sgg_code','date']]
        x=keys.merge(data.drop(columns='pm25'),on=['sgg_code','date'],validate='one_to_one')
        bundle=joblib.load(cb.OUT/f'{name}_2025.joblib')
        new=cb.predict(bundle,x)
        comparison=cases.loc[cases.date.dt.year.eq(2025),['case_id','sgg_code','date','pm25','prediction']].rename(columns={'prediction':'old_prediction'})
        comparison=comparison.merge(new,on=['sgg_code','date'],validate='one_to_one')
        write_frame(OUT/'cases.parquet',comparison)
        variants=[]
        for value in [80.,100.,255.4,1000.]:
            row=x.loc[x.sgg_code.eq('47170')&x.date.eq('2025-03-27')].copy()
            row['pm_mean_01_20']=value
            result=cb.predict(bundle,row);result['cutoff_mean_variant']=value;variants.append(result)
        write_frame(OUT/'response.parquet',pd.concat(variants,ignore_index=True))
        # Reproducible real, target-free CLI input/output example (reused 2025 data).
        write_frame(OUT/'inference_example_2025.parquet',x)
        write_frame(OUT/'inference_expected_2025.parquet',new)
    write_frame(OUT/'metric_summary.parquet',pd.DataFrame(summary))
    write_json(OUT/'checks.json',{'sources':stamps+[fingerprint(Path(__file__).resolve())],
        'metrics':checks,'full_saved_replay_rows':replays,'calibration':calchecks,
        'development_selection_reproduced':True,'new_season_targets_read':False,'original_freeze_unchanged':True,
        'failed_initial_run':'Parent initial run stopped on RangeIndex comparison only; preserved in continuous_anchor_v1_failed_index; clean rerun reset output index before key comparison'})
    print(json.dumps({'selected':name,'metric_tables':len(checks),'replays':replays,'calibration':calchecks}),flush=True)


if __name__=='__main__':run()
