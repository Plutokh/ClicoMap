"""Expanded input relations and source-verified residual analysis artifacts."""
import argparse
import json
import shutil
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
import numpy as np
import pandas as pd
from threadpoolctl import threadpool_limits

from clicomap.data_access.paths import REPOSITORY,DataPaths
from clicomap.data_access.policy_history import load_catalog
from clicomap.data_access.replay_predictions import digest,code_digest
from clicomap.research_validation.input_dynamics import associations
from clicomap.research_validation.policy_reliability import checked_panel
from clicomap.research_validation.pm_error_diagnostics import conditional_lags,diagnostic_signals,error_contrasts,ablation_table


def association_phase(model_root,output):
    context_path=model_root/'context.parquet'
    before=digest(context_path)
    context=pd.read_parquet(context_path)
    paths=DataPaths.from_environment()
    raw_paths=[paths.processed/'pm25_sgg_daily.parquet',paths.processed/'weather_sgg_daily.parquet',
               paths.processed/'model_improvement/intraday_historic_lagged.parquet']
    raw_hashes={str(p.relative_to(paths.data_root)).replace('\\','/'):digest(p) for p in raw_paths}
    checked,_=checked_panel(pd.read_parquet(raw_paths[0]),pd.read_parquet(raw_paths[1]))
    context=context.merge(checked[['sgg_code','date','u10_ms','v10_ms']],on=['sgg_code','date'],validate='one_to_one')
    hourly=pd.read_parquet(raw_paths[2],columns=['sgg_code','date','state_pm_early6_lag1','state_pm_max_hour_lag1','state_pm_late_minus_early_lag1'])
    hourly['date']-=pd.Timedelta(days=1)
    hourly=hourly.rename(columns={'state_pm_early6_lag1':'early_pm25','state_pm_max_hour_lag1':'max_hour_pm25','state_pm_late_minus_early_lag1':'intraday_change'})
    for field in ['early_pm25','max_hour_pm25','intraday_change']:
        hourly[field]=pd.to_numeric(hourly[field],errors='coerce').where(lambda x:np.isfinite(x))
    context=context.merge(hourly,on=['sgg_code','date'],how='left',validate='one_to_one')
    tables=[];coefficients=[];quality=[]
    for i,(region,local) in enumerate(context.groupby('sgg_code',sort=True),1):
        values=local.set_index('date').drop(columns='sgg_code').loc[:'2023-12-31']
        tables.append(associations(values,fit_end='2023-12-31').assign(region=region))
        coeff,status=conditional_lags(values.drop(columns=['dewpoint_depression_c','intraday_change']),fit_end='2023-12-31',hac_days=14)
        quality.append(dict(region=region,**status))
        if not coeff.empty:coefficients.append(coeff.assign(region=region))
        if i%25==0:print(f'Expanded correlations and conditional lags {i}/250',flush=True)
    pd.concat(tables,ignore_index=True).to_parquet(output/'associations.parquet',index=False)
    pd.concat(coefficients,ignore_index=True).to_parquet(output/'conditional_lags.parquet',index=False)
    pd.DataFrame(quality).to_csv(output/'conditional_quality.csv',index=False,encoding='utf-8-sig',lineterminator='\n')
    if digest(context_path)!=before or raw_hashes!={str(p.relative_to(paths.data_root)).replace('\\','/'):digest(p) for p in raw_paths}:raise ValueError('Context changed during relation analysis')
    receipt=dict(context_sha256=before,raw_input_hashes=raw_hashes,fields=list(values),fit_end='2023-12-31',regions=len(quality),
        estimated_regions=sum(q['status']=='estimated' for q in quality),
        source_code_sha256={str(p.relative_to(REPOSITORY)).replace('\\','/'):code_digest(p) for p in (
            Path(__file__),REPOSITORY/'clicomap/research_validation/pm_error_diagnostics.py',REPOSITORY/'clicomap/research_validation/input_dynamics.py',
            REPOSITORY/'clicomap/research_validation/policy_reliability.py',REPOSITORY/'clicomap/data_access/policy_history.py')},
        outputs={p.name:dict(sha256=digest(p),bytes=p.stat().st_size) for p in output.iterdir() if p.is_file() and p.name in ['associations.parquet','conditional_lags.parquet','conditional_quality.csv']})
    (output/'association_receipt.json').write_text(json.dumps(receipt,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')


def compare_existing_v4(predictions):
    root=REPOSITORY/'clicomap/data/models/improvement_v4'
    path=root/'benchmark_2025_predictions.parquet'
    prior=pd.read_parquet(path)
    # Resolve the archived ledger's names explicitly; never assume they share
    # the current baseline's information window or interval calibration.
    observed='observed' if 'observed' in prior else 'pm25'
    point='predicted' if 'predicted' in prior else 'prediction'
    if point not in prior:
        raise ValueError('Unknown archived v4 prediction column: '+str(list(prior)))
    prior=prior.rename(columns={observed:'v4_observed',point:'v4_prediction'})
    paired=predictions.loc[predictions.test_year.eq(2025)].merge(prior[['sgg_code','date','v4_observed','v4_prediction']],on=['sgg_code','date'],validate='one_to_one')
    if not np.isclose(paired.observed,paired.v4_observed,rtol=0,atol=1e-10).all():
        raise ValueError('Archived v4 observations do not align')
    paired['old_error']=(paired.observed-paired.baseline).abs()
    paired['revision_error']=(paired.observed-paired.revision).abs()
    paired['v4_error']=(paired.observed-paired.v4_prediction).abs()
    means=paired.groupby('sgg_code')[['old_error','revision_error','v4_error']].mean().mean().to_dict()
    return dict(paired_days=len(paired),regions=paired.sgg_code.nunique(),equal_region_mae=means,
        source_sha256=digest(path),source_report_sha256=digest(root/'benchmark_2025.json'),
        interpretation='Additional archived-reference comparison; different training/refit protocol, not a controlled feature-only ablation.')


def package_phase(model_root,analysis_root,output):
    model=json.loads((model_root/'evaluation.json').read_text(encoding='utf-8'))
    relations=json.loads((analysis_root/'association_receipt.json').read_text(encoding='utf-8'))
    for name,item in model['outputs'].items():
        if digest(model_root/name)!=item['sha256']:raise ValueError('Model output differs')
    for name,expected in {**model['source_code_sha256'],**relations['source_code_sha256']}.items():
        if code_digest(REPOSITORY/name)!=expected:raise ValueError('Producing code changed: '+name)
    for name,item in relations['outputs'].items():
        if digest(analysis_root/name)!=item['sha256']:raise ValueError('Relation output differs')
    if digest(model_root/'context.parquet')!=relations['context_sha256']:raise ValueError('Relation source differs')
    predictions=pd.read_parquet(model_root/'predictions.parquet')
    design=pd.read_parquet(model_root/'feature_design.parquet')
    context=pd.read_parquet(model_root/'context.parquet')
    signals=diagnostic_signals(design,context)
    contrasts,thresholds=error_contrasts(predictions,signals)
    ablations=ablation_table(predictions)
    event_dates=sorted({date for event in load_catalog()['events'] for date in pd.date_range(
        pd.Timestamp(event['date'])-pd.Timedelta(days=7),pd.Timestamp(event['date'])+pd.Timedelta(days=7))})
    regions=model['regions']
    grid=pd.MultiIndex.from_product([regions,event_dates],names=['sgg_code','date']).to_frame(index=False)
    events=grid.merge(predictions,on=['sgg_code','date'],how='left',validate='one_to_one')
    event_signals=signals.drop(columns='observed')
    events=events.merge(event_signals,on=['sgg_code','date'],how='left',validate='one_to_one')
    events['old_error']=events.observed-events.baseline
    events['revision_error']=events.observed-events.revision
    output.mkdir(parents=True,exist_ok=True)
    events.to_csv(output/'event_predictions.csv',index=False,encoding='utf-8-sig',lineterminator='\n')
    contrasts.to_csv(output/'error_contrasts.csv',index=False,encoding='utf-8-sig',lineterminator='\n')
    thresholds.to_parquet(output/'signal_thresholds.parquet',index=False)
    ablations.to_csv(output/'ablations.csv',index=False,encoding='utf-8-sig',lineterminator='\n')
    largest=predictions.assign(old_absolute_error=(predictions.observed-predictions.baseline).abs())
    largest=largest.sort_values(['test_year','old_absolute_error'],ascending=[True,False]).groupby('test_year').head(30)
    largest.merge(event_signals,on=['sgg_code','date'],how='left',validate='one_to_one').to_csv(output/'largest_errors.csv',index=False,encoding='utf-8-sig',lineterminator='\n')
    for name in ['predictions.parquet','metrics.csv','paired_by_region.csv']:
        shutil.copyfile(model_root/name,output/name)
    for name in ['associations.parquet','conditional_lags.parquet','conditional_quality.csv']:
        shutil.copyfile(analysis_root/name,output/name)
    codes={**model['source_code_sha256'],**relations['source_code_sha256']}
    extra_reference=compare_existing_v4(predictions)
    report=dict(model,source_code_sha256=codes,relation_analysis=relations,archived_v4_reference=extra_reference,
        event_rows=len(events),event_paired_days=int(events.revision.notna().sum()),
        error_convention='Event error = observed - predicted. Whole-year metrics bias = predicted - observed.',
        outputs={p.name:dict(sha256=digest(p),bytes=p.stat().st_size) for p in output.iterdir() if p.is_file() and p.name!='evaluation.json'},
        references=[dict(title='South Korean PM diurnal patterns',url='https://acp.copernicus.org/articles/18/15125/2018/'),
            dict(title='KORUS-AQ physical-process limitations',url='https://acp.copernicus.org/articles/22/7933/2022/'),
            dict(title='Korean haze secondary chemistry observations',url='https://acp.copernicus.org/articles/22/7505/2022/'),
            dict(title='HGB time-series validation and missingness',url='https://sklearn.org/stable/auto_examples/ensemble/plot_hgbt_regression.html')])
    (output/'evaluation.json').write_text(json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf-8')
    print(json.dumps(dict(summaries=report['summaries'],v4_reference=extra_reference,event_rows=len(events)),ensure_ascii=False),flush=True)


def main():
    parser=argparse.ArgumentParser(__doc__)
    parser.add_argument('--model-output',type=Path,required=True)
    parser.add_argument('--analysis-output',type=Path,required=True)
    parser.add_argument('--output',type=Path,default=REPOSITORY/'data/pm_model_revision/2026-10-14')
    parser.add_argument('--phase',choices=['associations','package'],required=True)
    args=parser.parse_args()
    args.analysis_output.mkdir(parents=True,exist_ok=True)
    if args.phase=='associations':association_phase(args.model_output,args.analysis_output)
    else:package_phase(args.model_output,args.analysis_output,args.output)


if __name__=='__main__':
    with threadpool_limits(limits=4):main()
