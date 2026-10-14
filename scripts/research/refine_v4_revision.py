"""One declared capacity/focused-input refinement after development guard failure."""
import argparse
import json
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor
from threadpoolctl import threadpool_limits
from clicomap.data_access.paths import DataPaths,REPOSITORY
from clicomap.data_access.replay_predictions import digest,code_digest
from clicomap.research_validation.v4_revision import add_inputs,point_metrics,groups,rolling_ranges,range_metrics

CANDIDATES={'focused_lags':(220,31,True),'focused_lags_deeper':(320,63,True),'v4_deeper_control':(320,63,False)}


def select(development):
    if set(development.test_year.unique())!={2023,2024}:raise ValueError('Development years only')
    choices=[]
    for name in ['v4',*CANDIDATES]:
        allowed=True;scores=[]
        for year,frame in development.groupby('test_year'):
            base=point_metrics(frame,'v4');model=point_metrics(frame,name)
            allowed &= model['mae']<=base['mae']*1.02 and model['rmse']<=base['rmse']*1.02
            scores.append(sum(weight*point_metrics(frame.loc[groups(frame)[group]],name)['mae']/point_metrics(frame.loc[groups(frame)[group]],'v4')['mae']
                for group,weight in [('all',.35),('high_35',.35),('abrupt_10',.30)]))
        choices.append(dict(model=name,eligible=bool(allowed),development_score=float(np.mean(scores))))
    winner=min((c for c in choices if c['eligible']),key=lambda c:(c['development_score'],c['model']!='v4',c['model']))
    return winner['model'],choices


def main():
    parser=argparse.ArgumentParser(__doc__);parser.add_argument('--source',type=Path,required=True);parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();args.output.mkdir(parents=True,exist_ok=True)
    prior_path=args.source/'selection_before_2025.json';prior=json.loads(prior_path.read_text(encoding='utf-8'))
    data=DataPaths.from_environment().data_root
    for item in prior['input_hashes'].values():
        if digest(data/item['path'])!=item['sha256']:raise ValueError('Original inputs differ')
    for name,expected in prior['source_code_sha256'].items():
        if code_digest(REPOSITORY/name)!=expected:raise ValueError('First-stage sources differ')
    h=prior['input_hashes'];frame=pd.read_parquet(data/h['features']['path'])
    frame=frame.merge(pd.read_parquet(data/h['intraday']['path']),on=['sgg_code','date'],how='left',validate='one_to_one').merge(pd.read_parquet(data/h['fire']['path']),on=['sgg_code','date'],how='left',validate='one_to_one')
    original=prior['baseline_columns'];frame=frame.loc[:,list(dict.fromkeys(['sgg_code','date','pm25','training_eligible',*original]))]
    frame,extra=add_inputs(frame)
    focused=[c for c in extra if ('gap' in c or c.endswith('_change') or
        c.startswith('extra_state_') and c.endswith(('@3_4','@5_7')) or
        c.startswith(('extra_pm_lag1@','extra_pm_neighbor_lag1@','extra_pm_upwind_lag1@')) and c.endswith(('@2','@3_4')) or
        c in ('extra_pblh_m@3_4','extra_precipitation_mm@3_4'))]
    code_hashes={**prior['source_code_sha256'],Path(__file__).relative_to(REPOSITORY).as_posix():code_digest(Path(__file__))}
    protocol=dict(prior,version='v4_refinement_v1',first_stage_selection_sha256=digest(prior_path),
        focused_columns=focused,candidates={k:dict(iterations=v[0],leaves=v[1],extra_inputs=v[2]) for k,v in CANDIDATES.items()},source_code_sha256=code_hashes,
        refinement='One declared refinement on2023/2024: focused101->fewer inputs and identical deep-capacity ablation with/without extra inputs. Guard and score unchanged;2025 not used for choice.',
        capacity_caveat='focused_lags matches archived learner; deeper pair changes capacity but shares all other train/time/info settings. Do not attribute capacity gains to new inputs.')
    protocol_path=args.output/'protocol.json'
    if protocol_path.exists():
        cached=json.loads(protocol_path.read_text(encoding='utf-8'))
        if cached['source_code_sha256']!=code_hashes or cached['input_hashes']!=h:raise ValueError('Refinement producing source changed')
    else:protocol_path.write_text(json.dumps(protocol,ensure_ascii=False,indent=2),encoding='utf-8')
    ledgers={}
    for year in [2023,2024,2025]:
        archived=pd.read_parquet(data/h[f'v4_{year}']['path']).rename(columns={'prediction':'v4'})
        use=frame.loc[frame.training_eligible&frame.date.dt.year.eq(year)]
        q=use[['sgg_code','date','pm25','pm_lag1','state_pm_late6_lag1']].merge(archived[['sgg_code','date','pm25','v4']],on=['sgg_code','date'],validate='one_to_one',suffixes=('','_original'))
        if len(q)!=len(use) or not np.isclose(q.pm25,q.pm25_original,atol=1e-10,rtol=0).all():raise ValueError('Archived rows mismatch')
        q=q.drop(columns='pm25_original');q['test_year']=year;q['train_end']=pd.Timestamp(f'{year-1}-12-31')
        train=frame.loc[frame.training_eligible&frame.date.dt.year.between(year-6,year-1)]
        q['training_p80']=q.sgg_code.map(train.groupby('sgg_code').pm25.quantile(.8));ledgers[year]=q
        if year==2025:continue
        for name,(iterations,leaves,extras) in CANDIDATES.items():
            path=args.output/f'{name}_{year}.parquet';receipt=path.with_suffix('.json')
            if path.exists() and receipt.exists() and json.loads(receipt.read_text())['sha256']==digest(path):result=pd.read_parquet(path)
            else:
                print(f'Fit {name}/{year} cols={len(original)+(len(focused) if extras else 0)}',flush=True)
                columns=original+(focused if extras else [])
                model=HistGradientBoostingRegressor(loss='poisson',learning_rate=.07,max_iter=iterations,max_leaf_nodes=leaves,
                    min_samples_leaf=80,l2_regularization=5,early_stopping=False,categorical_features=['region_id','province_id'],random_state=1926)
                with threadpool_limits(limits=4):model.fit(train[columns],train.pm25);point=model.predict(use[columns])
                result=use[['sgg_code','date']].copy();result[name]=point
                result.to_parquet(path,index=False);receipt.write_text(json.dumps(dict(sha256=digest(path))),encoding='utf-8')
            ledgers[year]=ledgers[year].merge(result,on=['sgg_code','date'],validate='one_to_one')
            print(json.dumps(dict(year=year,model=name,metrics=point_metrics(ledgers[year],name))),flush=True)
    development=pd.concat([ledgers[2023],ledgers[2024]],ignore_index=True)
    selected,choices=select(development);protocol.update(selected=selected,development_selection=choices)
    (args.output/'selection_before_2025.json').write_text(json.dumps(protocol,ensure_ascii=False,indent=2),encoding='utf-8')
    print('Frozen before2025 '+selected+' '+json.dumps(choices),flush=True)
    path=args.output/'selected_2025.parquet';receipt=path.with_suffix('.json')
    if path.exists() and receipt.exists() and json.loads(receipt.read_text())['sha256']==digest(path):result=pd.read_parquet(path)
    elif selected=='v4':result=ledgers[2025][['sgg_code','date','v4']].rename(columns={'v4':'revision'})
    else:
        iterations,leaves,extras=CANDIDATES[selected];columns=original+(focused if extras else [])
        train=frame.loc[frame.training_eligible&frame.date.dt.year.between(2019,2024)];use=frame.loc[frame.training_eligible&frame.date.dt.year.eq(2025)]
        model=HistGradientBoostingRegressor(loss='poisson',learning_rate=.07,max_iter=iterations,max_leaf_nodes=leaves,
            min_samples_leaf=80,l2_regularization=5,early_stopping=False,categorical_features=['region_id','province_id'],random_state=1926)
        with threadpool_limits(limits=4):model.fit(train[columns],train.pm25);point=model.predict(use[columns])
        result=use[['sgg_code','date']].copy();result['revision']=point
        joblib.dump(dict(estimator=model,columns=columns,selected=selected,train_end='2024-12-31'),args.output/'model_2025.joblib',compress=3)
    result.to_parquet(path,index=False);receipt.write_text(json.dumps(dict(sha256=digest(path))),encoding='utf-8')
    ledgers[2025]=ledgers[2025].merge(result,on=['sgg_code','date'],validate='one_to_one')
    for year in [2023,2024]:ledgers[year]['revision']=ledgers[year][selected]
    # Save points before potentially longer range assessment, for audit/resume.
    pd.concat(ledgers.values(),ignore_index=True).to_parquet(args.output/'point_predictions.parquet',index=False)
    ranged=[];metrics=[]
    for year in [2024,2025]:
        q=ledgers[year].copy()
        for point in ['v4','revision']:
            print(f'Rolling ranges {year}/{point}',flush=True)
            ranges=rolling_ranges(ledgers[year-1],q,point)
            keys=['sgg_code','date','static_lower','static_upper','context_lower','context_upper','calibration_start','calibration_end','calibration_group','calibration_n']
            q=q.merge(ranges[keys].rename(columns={k:point+'_'+k for k in keys if k not in ['sgg_code','date']}),on=['sgg_code','date'],validate='one_to_one')
        ranged.append(q)
        for group,mask in groups(q).items():
            for point in ['v4','revision']:
                for method in ['static','context']:
                    metrics.append(dict(test_year=year,group=group,model=point,interval_method=method)|point_metrics(q.loc[mask],point)|
                        range_metrics(q.loc[mask],point,point+'_'+method+'_lower',point+'_'+method+'_upper'))
    predictions=pd.concat(ranged,ignore_index=True);predictions.to_parquet(args.output/'predictions.parquet',index=False)
    pd.DataFrame(metrics).to_csv(args.output/'metrics.csv',index=False,encoding='utf-8-sig',lineterminator='\n')
    print(pd.DataFrame(metrics).query("test_year==2025 and group in ['all','high_35','abrupt_10','high_abrupt']").to_string(index=False),flush=True)
    if any(digest(data/v['path'])!=v['sha256'] for v in h.values()) or any(code_digest(REPOSITORY/k)!=v for k,v in code_hashes.items()):raise ValueError('Source changed during refinement')
    protocol['outputs']={p.name:dict(sha256=digest(p),bytes=p.stat().st_size) for p in args.output.iterdir() if p.is_file() and p.name!='evaluation.json'}
    (args.output/'evaluation.json').write_text(json.dumps(protocol,ensure_ascii=False,indent=2),encoding='utf-8')


if __name__=='__main__':main()
