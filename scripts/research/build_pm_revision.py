"""Time-separated PM revision, factor-group ablations and paired error audit."""
import argparse
import json
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
import geopandas as gpd
import numpy as np
import pandas as pd
import sklearn
from threadpoolctl import threadpool_limits

from clicomap.data_access.paths import DataPaths, REPOSITORY
from clicomap.data_access.replay_predictions import digest, code_digest, DATA as OLD_REPLAY
from clicomap.data_access.replay_copollutants import MANIFEST as GAS_MANIFEST
from clicomap.research_validation.policy_reliability import checked_panel, background_forecast, Ridge, interval_radius, metrics
from clicomap.research_validation.input_dynamics import associations, conditional_pm_coefficients
from clicomap.research_validation.pm_revision import (
    VERSION,CANDIDATES,expanded_inputs,time_masks,pooled_candidate,baseline_validation,
    select_before_test,paired_summary,date_block_interval)


def baseline(frame, raw_panel, year):
    results=[];folds=[]
    for code,local in frame.groupby('sgg_code',sort=True):
        local=local.copy()
        source=raw_panel.loc[raw_panel.sgg_code.eq(code)].sort_values('date')
        try:
            report,scores,forecast=background_forecast(source,test_year=year)
        except ValueError as exc:
            if 'Insufficient chronological' not in str(exc):
                raise
            folds.append(dict(region=code,test_year=year,eligible=False,reason=str(exc)))
            continue
        masks=time_masks(local,year)
        chosen=report['selection'];columns=baseline_validation(local,chosen)
        query=masks['select']|masks['calibrate']|masks['test']
        output=local.loc[query,['sgg_code','date','observed']].copy()
        if chosen['model']=='persistence':
            output['baseline']=local.loc[query,'pm_lag_1'].to_numpy()
        else:
            model=Ridge.fit(local.loc[masks['fit'],columns],local.loc[masks['fit'],'observed'],chosen['alpha'])
            output['baseline']=np.maximum(0.,model.predict(local.loc[query,columns]))
        # Calibration and test use the same refit-through-H1 model as the
        # original benchmark; validation uses fit only, never its own targets.
        refit=masks['fit']|masks['select'];later=masks['calibrate']|masks['test']
        if chosen['model']!='persistence':
            model=Ridge.fit(local.loc[refit,columns],local.loc[refit,'observed'],chosen['alpha'])
            output.loc[local.index[later],'baseline']=np.maximum(0.,model.predict(local.loc[later,columns]))
        archived=forecast.set_index('date')
        testdates=output.date.dt.year.eq(year)
        now=output.loc[testdates,'date']
        delta=np.abs(output.loc[testdates,'baseline'].to_numpy()-archived.reindex(now).selected_pretest.to_numpy())
        if delta.max()>1e-9:
            raise ValueError(f'Frozen baseline reconstruction differs: {code} {year} {delta.max()}')
        output.loc[testdates,'baseline']=archived.reindex(now).selected_pretest.to_numpy()
        q=interval_radius(output.loc[output.date.dt.year.eq(year-1)&output.date.dt.month.ge(7),'observed']-
                          output.loc[output.date.dt.year.eq(year-1)&output.date.dt.month.ge(7),'baseline'])
        output['baseline_lower']=np.maximum(0.,output.baseline-q);output['baseline_upper']=output.baseline+q
        # Keep exact original bounds on evaluated dates too.
        output.loc[testdates,'baseline_lower']=archived.reindex(now).selected_pretest_lower.to_numpy()
        output.loc[testdates,'baseline_upper']=archived.reindex(now).selected_pretest_upper.to_numpy()
        output['training_p80']=float(local.loc[masks['fit'],'observed'].quantile(.8))
        output['old_radius']=q
        results.append(output)
        folds.append(dict(region=code,test_year=year,eligible=True,old_selection=chosen,
            fit_days=report['fit_days'],selection_days=report['selection_days'],calibration_days=report['calibration_days'],
            old_test_days=report['test_days']))
    return pd.concat(results,ignore_index=True),folds


def evaluate_year(design,raw_panel,groups,year):
    masks=time_masks(design,year);query=masks['select']|masks['calibrate']|masks['test']
    base,folds=baseline(design,raw_panel,year)
    values=design.loc[query,['sgg_code','date','observed']].merge(base,on=['sgg_code','date','observed'],how='left',validate='one_to_one')
    validation=values.date.dt.year.eq(year-1)&values.date.dt.month.le(6)
    later=~validation
    for name,(group,leaves) in CANDIDATES.items():
        print(f'Fit {year} {name} on past years',flush=True)
        val_values,_=pooled_candidate(design,groups[group],masks['fit'],query,leaves)
        values[name]=val_values
        # Freeze specification and refit only through validation H1.
        pred,_=pooled_candidate(design,groups[group],masks['fit']|masks['select'],query,leaves)
        values.loc[later,name]=pred[later.to_numpy()]
    selections=[];evaluated=[]
    for fold in folds:
        if not fold['eligible']:
            selections.append(fold);continue
        code=fold['region'];local=values.loc[values.sgg_code.eq(code)&values.baseline.notna()].copy()
        val=local.loc[local.date.dt.year.eq(year-1)&local.date.dt.month.le(6)]
        chosen,losses=select_before_test(val,['baseline',*CANDIDATES])
        cal=local.loc[local.date.dt.year.eq(year-1)&local.date.dt.month.ge(7)]
        if len(cal)<90:
            raise ValueError('Insufficient regional calibration')
        q=interval_radius(cal.observed-cal[chosen])
        test=local.loc[local.date.dt.year.eq(year)].copy()
        test['revision']=test[chosen]
        test['revision_lower']=np.maximum(0.,test.revision-q);test['revision_upper']=test.revision+q
        if chosen=='baseline':
            test['revision_lower']=test.baseline_lower;test['revision_upper']=test.baseline_upper
        test['selected_model']=chosen;test['test_year']=year
        test['input_date']=test.date-pd.Timedelta(days=1)
        test['train_end']=pd.Timestamp(year-1,6,30);test['calibration_end']=pd.Timestamp(year-1,12,31)
        evaluated.append(test)
        selections.append(dict(fold,selected_model=chosen,validation_mae=losses,validation_days=len(val),
            calibration_days=len(cal),revision_radius=q,train_end=f'{year-1}-06-30',calibration_end=f'{year-1}-12-31'))
    return pd.concat(evaluated,ignore_index=True),selections


def scores_table(predictions):
    rows=[]
    for (code,year),local in predictions.groupby(['sgg_code','test_year']):
        groups={'all':pd.Series(True,index=local.index),'high_training_p80':local.observed.gt(local.training_p80),
                'old_large_error':(local.observed-local.baseline).abs().gt(local.old_radius),
                'winter':local.date.dt.month.isin([12,1,2]),'summer':local.date.dt.month.isin([6,7,8])}
        for group,mask in groups.items():
            for name in ['baseline',*CANDIDATES,'revision']:
                subset=local.loc[mask]
                lower=subset[name+'_lower'] if name in ('baseline','revision') else None
                upper=subset[name+'_upper'] if name in ('baseline','revision') else None
                rows.append(dict(region=code,test_year=int(year),group=group,model=name,
                    **metrics(subset.observed,subset[name],lower,upper)))
    return pd.DataFrame(rows)


def summarize(predictions):
    result=[];tables=[]
    for year,local in predictions.groupby('test_year'):
        all_score,regional=paired_summary(local)
        intervals=[date_block_interval(local,block=k) for k in (7,14,28)]
        high=local.loc[local.observed.gt(local.training_p80)]
        high_score,_=paired_summary(high)
        result.append(dict(test_year=int(year),**all_score,high_training_p80=high_score,paired_gain_intervals=intervals,
            old_interval_coverage=float(local.observed.between(local.baseline_lower,local.baseline_upper).mean()),
            new_interval_coverage=float(local.observed.between(local.revision_lower,local.revision_upper).mean()),
            selected_counts=local.drop_duplicates('sgg_code').selected_model.value_counts().to_dict()))
        tables.append(regional.assign(test_year=int(year)))
    return result,pd.concat(tables,ignore_index=True)


def old_replay_check(predictions):
    old=pd.read_csv(OLD_REPLAY,dtype={'sgg_code':str},parse_dates=['date'],float_precision='round_trip')
    old=old.loc[old.pm25_prediction.notna()]
    joined=old.merge(predictions[['sgg_code','date','observed','baseline','baseline_lower','baseline_upper']],on=['sgg_code','date'],how='left',validate='one_to_one')
    if joined.baseline.isna().any():
        raise ValueError('New comparison lost an original evaluated event date')
    errors={}
    for a,b in [('prediction_observed_ref','observed'),('pm25_prediction','baseline'),('pm25_prediction_lower','baseline_lower'),('pm25_prediction_upper','baseline_upper')]:
        errors[a]=float((joined[a]-joined[b]).abs().max())
        if errors[a]>1e-9:
            raise ValueError('Archived replay baseline differs')
    return dict(rows=len(joined),max_abs_difference=errors,source_sha256=digest(OLD_REPLAY))


def main():
    parser=argparse.ArgumentParser(__doc__)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--years',nargs='+',type=int,default=[2022,2023,2024,2025])
    parser.add_argument('--regions',nargs='+')
    parser.add_argument('--skip-associations',action='store_true')
    parser.add_argument('--resume',action='store_true',help='Reuse exact-source year checkpoints only')
    args=parser.parse_args();paths=DataPaths.from_environment()
    if args.output.resolve().is_relative_to(paths.data_root):
        raise ValueError('Output cannot overwrite research inputs')
    args.output.mkdir(parents=True,exist_ok=True)
    inputs={key:path for key,path in [('pm',paths.processed/'pm25_sgg_daily.parquet'),('weather',paths.processed/'weather_sgg_daily.parquet'),
        ('intraday',paths.processed/'model_improvement/intraday_historic_lagged.parquet'),
        ('intraday_quality',paths.processed/'model_improvement/intraday_quality.json'),('boundary',paths.boundary)]}
    code=[Path(__file__),REPOSITORY/'clicomap/research_validation/pm_revision.py',REPOSITORY/'clicomap/research_validation/policy_reliability.py',
          REPOSITORY/'clicomap/research_validation/normal_context.py',REPOSITORY/'clicomap/research_validation/input_dynamics.py',
          REPOSITORY/'clicomap/data_access/policy_history.py']
    source_hashes={key:dict(path=str(path.relative_to(paths.data_root)).replace('\\','/'),sha256=digest(path)) for key,path in inputs.items()}
    code_hashes={path.relative_to(REPOSITORY).as_posix():code_digest(path) for path in code}
    quality_record=json.loads(inputs['intraday_quality'].read_text(encoding='utf-8'))
    gas_manifest=json.loads(GAS_MANIFEST.read_text(encoding='utf-8'))
    for name,key in [('daily','intraday'),('quality','intraday_quality')]:
        if source_hashes[key]['sha256']!=gas_manifest['inputs'][name]['sha256']:
            raise ValueError('Intraday ledger is not the previously reviewed source')
    if not quality_record['convention'].startswith('Prior KST day only;'):
        raise ValueError('Prior-day convention must be verified')
    panel,quality=checked_panel(pd.read_parquet(inputs['pm']),pd.read_parquet(inputs['weather']))
    print('Build calendar/neighbor/lag design',flush=True)
    design,context,groups,membership=expanded_inputs(panel,pd.read_parquet(inputs['intraday']),gpd.read_file(inputs['boundary']))
    if args.regions:
        if set(args.regions)-set(design.sgg_code):
            raise ValueError('Unknown requested region')
        design=design.loc[design.sgg_code.isin(args.regions)].reset_index(drop=True)
        context=context.loc[context.sgg_code.isin(args.regions)].reset_index(drop=True)
    design.to_parquet(args.output/'feature_design.parquet',index=False)
    context.to_parquet(args.output/'context.parquet',index=False)
    outputs=[];selections=[]
    for year in args.years:
        saved=args.output/f'checkpoint_{year}.json';table=args.output/f'predictions_{year}.parquet'
        checkpoint=json.loads(saved.read_text(encoding='utf-8')) if args.resume and saved.exists() else None
        expected=dict(source_code_sha256=code_hashes,input_hashes=source_hashes,regions=sorted(design.sgg_code.unique()))
        if checkpoint and all(checkpoint.get(k)==v for k,v in expected.items()) and digest(table)==checkpoint['predictions_sha256']:
            result=pd.read_parquet(table);selection=checkpoint['selections']
            print(f'Resume verified year {year}',flush=True)
        else:
            result,selection=evaluate_year(design,panel,groups,year)
            result.to_parquet(table,index=False)
            saved.write_text(json.dumps(dict(expected,predictions_sha256=digest(table),selections=selection),ensure_ascii=False,allow_nan=False),encoding='utf-8')
        outputs.append(result);selections.extend(selection)
        print(json.dumps(dict(year=year,comparison=paired_summary(result)[0]),ensure_ascii=False),flush=True)
    predictions=pd.concat(outputs,ignore_index=True)
    predictions.to_parquet(args.output/'predictions.parquet',index=False)
    scores_table(predictions).to_csv(args.output/'metrics.csv',index=False,encoding='utf-8-sig',lineterminator='\n')
    summaries,regional=summarize(predictions)
    regional.to_csv(args.output/'paired_by_region.csv',index=False,encoding='utf-8-sig',lineterminator='\n')
    original=old_replay_check(predictions) if not args.regions and set([2022,2023,2025])<=set(args.years) else None
    if not args.skip_associations:
        associations_all=[];conditional=[]
        for i,(region,local) in enumerate(context.groupby('sgg_code',sort=True),1):
            values=local.set_index('date').drop(columns='sgg_code').loc[:'2023-12-31']
            associations_all.append(associations(values,fit_end='2023-12-31').assign(region=region))
            # Dewpoint depression is exactly T-Td; exclude this duplicate from
            # the conditional design so its coefficients can be identified.
            conditional.append(conditional_pm_coefficients(values.drop(columns='dewpoint_depression_c'),fit_end='2023-12-31',hac_days=14).assign(region=region))
            if i%25==0:print(f'Associations/conditional lags {i}',flush=True)
        pd.concat(associations_all,ignore_index=True).to_parquet(args.output/'associations.parquet',index=False)
        pd.concat(conditional,ignore_index=True).to_parquet(args.output/'conditional_lags.parquet',index=False)
    if code_hashes!={path.relative_to(REPOSITORY).as_posix():code_digest(path) for path in code} or any(digest(inputs[key])!=value['sha256'] for key,value in source_hashes.items()):
        raise ValueError('Source changed during model revision')
    files={p.name:dict(sha256=digest(p),bytes=p.stat().st_size) for p in args.output.iterdir() if p.is_file() and p.name!='evaluation.json'}
    report=dict(version=VERSION,input_availability_verified=False,production_enabled=False,policy_effect_validated=False,
        input_hashes=source_hashes,source_code_sha256=code_hashes,source_code_hash_format='sha256_lf_normalized',
        sklearn_version=sklearn.__version__,quality=quality,years=args.years,regions=sorted(design.sgg_code.unique()),
        feature_groups=groups,neighbor_membership=membership,candidates=CANDIDATES,summaries=summaries,
        selections=selections,original_replay_comparison=original,outputs=files,
        protocol='Fit<=Y-2; select Y-1 H1 on paired regional MAE; pooled candidates refit<=Y-1 H1; calibrate Y-1 H2; test Y. Native missing branches. No shuffled early stopping.',
        limitations=['Finalized historical data, not forecasts actually issued at the time; source publication times unverified.',
            '2023/2025 and events were previously inspected; chronological repeated-data development benchmarks, not untouched prospective validation.',
            'Residual associations and nested input-group ablations are predictive diagnostics, not causal factor contributions or policy effects.',
            'Global tree candidates pool regions; regional performance selection uses pre-target H1 only. Spatial independence is not assumed.',
            'Input groups are correlated; separate coefficients, ablation gains and permutation effects cannot be added as source percentages.',
            'No verified next-day weather forecast, foreign transport, dust, wildfire, chemical composition or policy compliance intensities.',
            '7/14/28 day bootstrap preserves whole dates but relies on temporal stability; intervals are exploratory.',
            'Nominal 90% past-residual ranges do not guarantee future coverage; paired empirical coverage is reported.'])
    (args.output/'evaluation.json').write_text(json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf-8')
    print(json.dumps(summaries,ensure_ascii=False),flush=True)


if __name__=='__main__':
    with threadpool_limits(limits=4):
        main()
