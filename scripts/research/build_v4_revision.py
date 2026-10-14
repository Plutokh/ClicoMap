"""Controlled v4 lag/peak revision. Never overwrites frozen sources or caches."""
import argparse
import json
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
import joblib
import numpy as np
import pandas as pd
from threadpoolctl import threadpool_limits
from clicomap.data_access.paths import DataPaths,REPOSITORY
from clicomap.data_access.replay_predictions import digest,code_digest
from clicomap.research_validation.v4_revision import CONFIGS,add_inputs,fit_point,choose,point_metrics,groups,rolling_ranges,range_metrics


def main():
    parser=argparse.ArgumentParser(__doc__)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--resume',action='store_true')
    args=parser.parse_args();args.output.mkdir(parents=True,exist_ok=True)
    data=DataPaths.from_environment().data_root;root=data/'models/improvement_v4';processed=data/'processed/model_improvement'
    inputs={'v4_freeze':root/'freeze.json','v4_model_2025':root/'benchmark_model_2025.joblib',
        'features':processed/'historic_features.parquet','feature_receipt':processed/'historic_features.json',
        'intraday':processed/'intraday_historic_lagged.parquet','fire':processed/'firms_harmonized_sgg_lagged.parquet',
        **{f'v4_{year}':root/(f'evening_pm_gases_fire_{year}_predictions.parquet' if year<2025 else 'benchmark_2025_predictions.parquet') for year in [2023,2024,2025]}}
    input_hashes={key:dict(path=p.relative_to(data).as_posix(),sha256=digest(p)) for key,p in inputs.items()}
    codes={p.relative_to(REPOSITORY).as_posix():code_digest(p) for p in [Path(__file__),REPOSITORY/'clicomap/research_validation/v4_revision.py']}
    frozen=json.loads(inputs['v4_freeze'].read_text(encoding='utf-8'))
    baseline=joblib.load(inputs['v4_model_2025']);original_columns=baseline['columns']
    frame=pd.read_parquet(inputs['features']).merge(pd.read_parquet(inputs['intraday']),on=['sgg_code','date'],how='left',validate='one_to_one').merge(pd.read_parquet(inputs['fire']),on=['sgg_code','date'],how='left',validate='one_to_one')
    frame=frame.loc[:,list(dict.fromkeys(['sgg_code','date','pm25','training_eligible',*original_columns]))]
    frame,extra=add_inputs(frame)
    columns=original_columns+extra
    protocol=dict(version='v4_revision_v1',created_at=pd.Timestamp.now(tz='UTC').isoformat(),input_hashes=input_hashes,
        source_code_sha256=codes,selected_v4=frozen['selected'],baseline_columns=original_columns,extra_columns=extra,
        candidates=list(CONFIGS),development_years=[2023,2024],evaluation_year=2025,
        selection='Mean development score=.35 all MAE ratio+.35 PM>=35 MAE ratio+.30 rise>=10 MAE ratio, each year overall MAE/RMSE<=1.02 control; baseline retained as candidate.',
        learner='Identical v4 Poisson HGB lr .07/220 iterations/31 leaves/min80/L2=5/no early stopping/seed1926. Peak candidate separately weights observed train PM>=35 or rise>=10 by1.5.',
        calibration='365-calendar-day strictly past out-of-sample rolling residuals. Every region of a date predicted before labels appended. Static per-region absolute90th percentile vs signed 5/95 quantiles by prior-input regime, hierarchical minimum counts60/120/200.',
        interval_regimes='max(v4 prediction,prior evening PM) split at35/75 and prior evening-minus-daily>=10; same regimes across point models. Thresholds/counts are declared analysis design, not physical coefficients.',
        information='Target-day realized ERA5, as in v4; PM/gas/fire are past. Historical finalized sources, availability at issue time unverified.',
        production_enabled=False,policy_effect_validated=False,input_availability_verified=False,
        limitations=['Development2023/2024, previously reviewed2025, not untouched or issued forecasts.',
          'v4 originally has no calibrated ranges; baseline ranges are newly constructed under the matched procedure.',
          'Rolling residuals from past-year models and refitting may shift calibration; conditional or nominal coverage is not guaranteed.',
          'Correlated predictors and residual associations are not causal/source contribution percentages.'])
    protocol_path=args.output/'protocol.json'
    if args.resume and protocol_path.exists():
        prior=json.loads(protocol_path.read_text(encoding='utf-8'))
        if prior['source_code_sha256']!=codes or prior['input_hashes']!=input_hashes:raise ValueError('Changed producing sources')
        protocol=prior
    else:protocol_path.write_text(json.dumps(protocol,ensure_ascii=False,indent=2),encoding='utf-8')
    ledgers={}
    for year in [2023,2024,2025]:
        old=pd.read_parquet(inputs[f'v4_{year}']).rename(columns={'prediction':'v4'})
        use=frame.loc[frame.training_eligible&frame.date.dt.year.eq(year)]
        matched=use[['sgg_code','date','pm25']].merge(old[['sgg_code','date','pm25','v4']],on=['sgg_code','date'],validate='one_to_one',suffixes=('','_archived'))
        if len(matched)!=len(use) or not np.isclose(matched.pm25,matched.pm25_archived,rtol=0,atol=1e-10).all():raise ValueError('Archived targets/eligible rows differ')
        if year==2025:
            with threadpool_limits(limits=4):replayed=baseline['estimator'].predict(use[original_columns])
            np.testing.assert_allclose(replayed,matched.v4,atol=1e-10,rtol=0)
            protocol['v4_replay_max_abs_difference']=float(np.max(np.abs(replayed-matched.v4)))
        ledgers[year]=matched.drop(columns='pm25_archived').merge(use[['sgg_code','date','pm_lag1','state_pm_late6_lag1']],on=['sgg_code','date'],validate='one_to_one')
        ledgers[year]['test_year']=year;ledgers[year]['train_end']=pd.Timestamp(f'{year-1}-12-31')
        train=frame.loc[frame.training_eligible&frame.date.dt.year.between(year-6,year-1)]
        p80=train.groupby('sgg_code').pm25.quantile(.8)
        ledgers[year]['training_p80']=ledgers[year].sgg_code.map(p80)
        if year==2025:continue
        for name in CONFIGS:
            file=args.output/f'{name}_{year}.parquet';meta=file.with_suffix('.json')
            if args.resume and file.exists() and meta.exists() and json.loads(meta.read_text())['sha256']==digest(file):
                predicted=pd.read_parquet(file)
                ledgers[year]=ledgers[year].merge(predicted,on=['sgg_code','date'],validate='one_to_one')
                print(f'Resume {name}/{year}',flush=True);continue
            print(f'Fit {name}/{year} rows={len(train)} columns={len(columns)}',flush=True)
            model=fit_point(train,columns,name)
            with threadpool_limits(limits=4):point=model.predict(use[columns])
            result=use[['sgg_code','date']].copy();result[name]=point;result.to_parquet(file,index=False)
            meta.write_text(json.dumps(dict(sha256=digest(file))),encoding='utf-8')
            ledgers[year]=ledgers[year].merge(result,on=['sgg_code','date'],validate='one_to_one')
            print(json.dumps(dict(year=year,model=name,metrics=point_metrics(ledgers[year],name))),flush=True)
    development=pd.concat([ledgers[2023],ledgers[2024]],ignore_index=True)
    selected,selection=choose(development)
    protocol['selected']=selected;protocol['development_selection']=selection
    (args.output/'selection_before_2025.json').write_text(json.dumps(protocol,ensure_ascii=False,indent=2),encoding='utf-8')
    print('Frozen before2025: '+selected,flush=True)
    year=2025;use=frame.loc[frame.training_eligible&frame.date.dt.year.eq(year)]
    file=args.output/'selected_2025.parquet';meta=file.with_suffix('.json')
    if args.resume and file.exists() and meta.exists() and json.loads(meta.read_text())['sha256']==digest(file):
        result=pd.read_parquet(file)
    elif selected=='v4':
        result=ledgers[2025][['sgg_code','date','v4']].rename(columns={'v4':'revision'})
        result.to_parquet(file,index=False);meta.write_text(json.dumps(dict(sha256=digest(file))),encoding='utf-8')
    else:
        train=frame.loc[frame.training_eligible&frame.date.dt.year.between(2019,2024)]
        model=fit_point(train,columns,selected)
        with threadpool_limits(limits=4):point=model.predict(use[columns])
        result=use[['sgg_code','date']].copy();result['revision']=point
        result.to_parquet(file,index=False);meta.write_text(json.dumps(dict(sha256=digest(file))),encoding='utf-8')
        joblib.dump(dict(estimator=model,columns=columns,selected=selected,train_end='2024-12-31'),args.output/'model_2025.joblib',compress=3)
    ledgers[2025]=ledgers[2025].merge(result,on=['sgg_code','date'],validate='one_to_one')
    for year in [2023,2024]:ledgers[year]['revision']=ledgers[year][selected]
    # Ranges are assessed on 2024 (development) and 2025 (reused benchmark).
    ranged=[];metrics=[]
    for year in [2024,2025]:
        query=ledgers[year].copy()
        for point in ['v4','revision']:
            ranges=rolling_ranges(ledgers[year-1],query,point)
            columns_to_merge=['sgg_code','date','static_lower','static_upper','context_lower','context_upper','calibration_start','calibration_end','calibration_group','calibration_n']
            renamed={c:point+'_'+c for c in columns_to_merge if c not in ['sgg_code','date']}
            query=query.merge(ranges[columns_to_merge].rename(columns=renamed),on=['sgg_code','date'],validate='one_to_one')
        ranged.append(query)
        for group,mask in groups(query).items():
            for point in ['v4','revision']:
                for method in ['static','context']:
                    metrics.append(dict(test_year=year,group=group,model=point,interval_method=method)|
                        point_metrics(query.loc[mask],point)|range_metrics(query.loc[mask],point,point+'_'+method+'_lower',point+'_'+method+'_upper'))
    predictions=pd.concat(ranged,ignore_index=True)
    predictions.to_parquet(args.output/'predictions.parquet',index=False)
    development.to_parquet(args.output/'development_predictions.parquet',index=False)
    pd.DataFrame(metrics).to_csv(args.output/'metrics.csv',index=False,encoding='utf-8-sig',lineterminator='\n')
    print(pd.DataFrame(metrics).query("test_year==2025 and group in ['all','high_35','abrupt_10','high_abrupt']").to_string(index=False),flush=True)
    if any(digest(inputs[k])!=v['sha256'] for k,v in input_hashes.items()):raise ValueError('Inputs changed during study')
    if any(code_digest(REPOSITORY/name)!=expected for name,expected in codes.items()):raise ValueError('Producing code changed')
    report=dict(protocol,outputs={p.name:dict(sha256=digest(p),bytes=p.stat().st_size) for p in args.output.iterdir() if p.is_file() and p.name!='evaluation.json'})
    (args.output/'evaluation.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')


if __name__=='__main__':main()
