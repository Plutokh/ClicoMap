"""One declared refinement using v4 architecture and pre-target regional choices."""
import argparse
import json
import shutil
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
import numpy as np
import pandas as pd
from threadpoolctl import threadpool_limits
from clicomap.data_access.paths import REPOSITORY
from clicomap.data_access.replay_predictions import digest,code_digest
from clicomap.research_validation.pm_revision import time_masks
from clicomap.research_validation.policy_reliability import interval_radius,metrics
from clicomap.research_validation.pm_revision_refinement import (
    add_geographic_categories,pooled_poisson,old_validation_calibration,regional_ridge,EXTRA_MODELS)
from scripts.research.build_pm_revision import summarize,old_replay_check


def one_year(design,existing,folds,columns,year):
    masks=time_masks(design,year);query=masks['select']|masks['calibrate']|masks['test']
    values=design.loc[query,['sgg_code','date','observed']].copy()
    print(f'Refine {year}: past-fit reviewed Poisson structure',flush=True)
    val,_=pooled_poisson(design,columns+['region_id','province_id'],masks['fit'],query)
    pred,_=pooled_poisson(design,columns+['region_id','province_id'],masks['fit']|masks['select'],query)
    validation=values.date.dt.year.eq(year-1)&values.date.dt.month.le(6)
    values['pooled_poisson']=np.where(validation,val,pred)
    results=[];selections=[]
    for fold in folds:
        if fold['test_year']!=year:continue
        if not fold['eligible']:
            selections.append(fold);continue
        code=fold['region'];local=design.loc[design.sgg_code.eq(code)].copy();local_masks=time_masks(local,year)
        old=old_validation_calibration(local,local_masks,fold['old_selection'])
        old_val=old.loc[old.date.dt.month.le(6)]
        if abs(float((old_val.observed-old_val.baseline).abs().mean())-fold['validation_mae']['baseline'])>1e-9:
            raise ValueError('Baseline validation replay does not match first-stage receipt')
        regional,best,trials=regional_ridge(local,columns,local_masks)
        cal_test=local.loc[local_masks['calibrate']|local_masks['test'],['date','observed','state_pm_late6_lag1']].copy()
        cal_test['local_ridge']=regional
        poisson_val=values.loc[values.sgg_code.eq(code)&validation,'pooled_poisson'].to_numpy()
        if len(poisson_val)!=len(old_val):raise ValueError('Validation denominators differ')
        late_val=old_val.state_pm_late6_lag1.fillna(old_val.baseline)
        losses=dict(fold['validation_mae'],local_ridge=best['mae'],
            pooled_poisson=float(np.mean(np.abs(old_val.observed.to_numpy()-poisson_val))),
            late_persistence=float(np.mean(np.abs(old_val.observed-late_val))))
        chosen=min(losses,key=lambda key:(losses[key],key!='baseline',key))
        test=existing.loc[existing.sgg_code.eq(code)&existing.test_year.eq(year)].copy()
        test=test.merge(cal_test.loc[cal_test.date.dt.year.eq(year),['date','local_ridge']],on='date',validate='one_to_one')
        test=test.merge(values.loc[values.sgg_code.eq(code)&values.date.dt.year.eq(year),['date','pooled_poisson']],on='date',validate='one_to_one')
        late=local.loc[local_masks['test'],['date','state_pm_late6_lag1']]
        test=test.merge(late,on='date',validate='one_to_one')
        test['late_persistence']=test.state_pm_late6_lag1.fillna(test.baseline)
        if chosen in EXTRA_MODELS:
            cal=cal_test.loc[cal_test.date.dt.year.eq(year-1)].copy()
            if chosen=='pooled_poisson':
                cal=cal.merge(values.loc[values.sgg_code.eq(code)&values.date.dt.year.eq(year-1)&values.date.dt.month.ge(7),['date','pooled_poisson']],on='date',validate='one_to_one')
            if chosen=='late_persistence':
                cal=cal.merge(old.loc[old.date.dt.month.ge(7),['date','baseline']],on='date',validate='one_to_one')
                cal['late_persistence']=cal.state_pm_late6_lag1.fillna(cal.baseline)
            q=interval_radius(cal.observed-cal[chosen])
            test['revision']=test[chosen]
            test['revision_lower']=np.maximum(0.,test.revision-q);test['revision_upper']=test.revision+q
        else:
            if chosen!=fold['selected_model']:raise ValueError('Old-family choice changed unexpectedly')
            q=fold['revision_radius']
        test['selected_model']=chosen
        results.append(test.drop(columns='state_pm_late6_lag1'))
        selections.append(dict(fold,selected_model=chosen,validation_mae=losses,revision_radius=q,
            local_ridge_alpha=best['alpha'],local_ridge_trials=trials,
            first_stage_selected_model=fold['selected_model']))
    return pd.concat(results,ignore_index=True),selections


def metrics_table(predictions):
    models=['baseline','daily_hgb','momentum_hgb','extended_hgb','extended_hgb_deeper',*EXTRA_MODELS,'revision']
    rows=[]
    for (region,year),local in predictions.groupby(['sgg_code','test_year']):
        groups={'all':pd.Series(True,index=local.index),'high_training_p80':local.observed.gt(local.training_p80),
            'old_large_error':(local.observed-local.baseline).abs().gt(local.old_radius),
            'winter':local.date.dt.month.isin([12,1,2]),'summer':local.date.dt.month.isin([6,7,8])}
        for group,mask in groups.items():
            sample=local.loc[mask]
            for name in models:
                low=sample[name+'_lower'] if name in ('baseline','revision') else None
                high=sample[name+'_upper'] if name in ('baseline','revision') else None
                rows.append(dict(region=region,test_year=int(year),group=group,model=name,**metrics(sample.observed,sample[name],low,high)))
    return pd.DataFrame(rows)


def main():
    parser=argparse.ArgumentParser(__doc__);parser.add_argument('--source',type=Path,required=True);parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();args.output.mkdir(parents=True,exist_ok=True)
    source=json.loads((args.source/'evaluation.json').read_text(encoding='utf-8'))
    for name,item in source['outputs'].items():
        if digest(args.source/name)!=item['sha256']:raise ValueError('First-stage output changed')
    for name,expected in source['source_code_sha256'].items():
        if code_digest(REPOSITORY/name)!=expected:raise ValueError('First-stage producing code changed')
    files=[Path(__file__),REPOSITORY/'clicomap/research_validation/pm_revision_refinement.py',REPOSITORY/'clicomap/pipeline/model_state.py']
    codes=dict(source['source_code_sha256'],**{p.relative_to(REPOSITORY).as_posix():code_digest(p) for p in files})
    design,encoder=add_geographic_categories(pd.read_parquet(args.source/'feature_design.parquet'))
    existing=pd.read_parquet(args.source/'predictions.parquet')
    protocol=dict(candidates=list(EXTRA_MODELS),alphas=[.1,1.,10.,100.],poisson=dict(loss='poisson',learning_rate=.07,max_iter=220,max_leaf_nodes=31,min_samples_leaf=80,l2_regularization=5.,early_stopping=False,random_state=1926),
        geographic_encoder=encoder,selection='Prior H1 regional paired MAE only; all target years are previously reviewed development benchmarks.',source_code_sha256=codes,
        first_stage_receipt_sha256=digest(args.source/'evaluation.json'))
    (args.output/'candidate_protocol.json').write_text(json.dumps(protocol,ensure_ascii=False,indent=2),encoding='utf-8')
    all_results=[];all_selections=[]
    for year in source['years']:
        saved=args.output/f'checkpoint_{year}.json';table=args.output/f'predictions_{year}.parquet'
        cached=json.loads(saved.read_text(encoding='utf-8')) if saved.exists() else None
        if cached and cached['source_code_sha256']==codes and cached['first_stage_receipt_sha256']==protocol['first_stage_receipt_sha256'] and digest(table)==cached['table_sha256']:
            result=pd.read_parquet(table);selection=cached['selections'];print(f'Resume refined {year}',flush=True)
        else:
            result,selection=one_year(design,existing,source['selections'],source['feature_groups']['extended'],year)
            result.to_parquet(table,index=False)
            saved.write_text(json.dumps(dict(source_code_sha256=codes,first_stage_receipt_sha256=protocol['first_stage_receipt_sha256'],table_sha256=digest(table),selections=selection),ensure_ascii=False,allow_nan=False),encoding='utf-8')
        all_results.append(result);all_selections.extend(selection)
        print(json.dumps(dict(year=year,selected=result.drop_duplicates('sgg_code').selected_model.value_counts().to_dict()),ensure_ascii=False),flush=True)
    predictions=pd.concat(all_results,ignore_index=True)
    predictions.to_parquet(args.output/'predictions.parquet',index=False)
    metrics_table(predictions).to_csv(args.output/'metrics.csv',index=False,encoding='utf-8-sig',lineterminator='\n')
    summaries,regional=summarize(predictions)
    regional.to_csv(args.output/'paired_by_region.csv',index=False,encoding='utf-8-sig',lineterminator='\n')
    for name in ['feature_design.parquet','context.parquet']:shutil.copyfile(args.source/name,args.output/name)
    if any(code_digest(REPOSITORY/name)!=expected for name,expected in codes.items()):raise ValueError('Source changed during refinement')
    report=dict(source,source_code_sha256=codes,selections=all_selections,summaries=summaries,
        refinement=protocol,original_replay_comparison=old_replay_check(predictions),
        outputs={p.name:dict(sha256=digest(p),bytes=p.stat().st_size) for p in args.output.iterdir() if p.is_file() and p.name!='evaluation.json'})
    (args.output/'evaluation.json').write_text(json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf-8')
    print(json.dumps(summaries,ensure_ascii=False),flush=True)


if __name__=='__main__':
    with threadpool_limits(limits=4):main()
