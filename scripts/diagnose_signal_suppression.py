"""Read-only diagnosis of frozen HGB signal responses, not a model trial."""
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import json
import joblib
import numpy as np
import pandas as pd
import sklearn
from threadpoolctl import threadpool_limits
from clicomap.pipeline import model_transport_replay as mt, season_validation as sv
from clicomap.pipeline.common import DATA,ROOT,fingerprint,write_json,write_frame

OUT=DATA/'models/signal_suppression_v1'
AUDIT=DATA/'models/error_audit_v1'
PM_STATE=['pm_mean_01_20','pm_max_01_20','pm_mean_01_06','pm_mean_15_20','pm_late_minus_early']
HISTORY=['pm_lag2','pm_lag3','pm_lag7','pm_prior_complete7_mean','pm_prior_complete7_max']
CASE_KEYS=[('2023-04-06','46870'),('2024-02-01','44790'),('2024-03-03','28140'),
    ('2025-03-26','47900'),('2025-03-26','47170'),('2025-03-27','47170'),('2025-12-07','11380')]


def feature_order(model,cols):
    cols=np.asarray(cols)
    if model._preprocessor is None:
        return list(cols)
    return list(np.r_[cols[model.is_categorical_],cols[~model.is_categorical_]])


def feature_group(name):
    if name=='cams_pm25_forecast':return 'cams'
    if name in PM_STATE:return 'recent_pm'
    if name in HISTORY:return 'older_pm'
    if name in ['no2_mean_01_20','co_mean_01_20','o3_mean_01_20']:return 'other_pollutants'
    if name in ['latitude','longitude','region_id','province_id']:return 'geography'
    if name in ['year','month','weekday','doy_cos','doy_sin']:return 'calendar'
    return 'data_completeness'


def path_decomposition(model, frame, cols):
    """Training-count-weighted path decomposition on log mean, NOT SHAP.

    Node expectations are reconstructed from final leaf values and training
    counts; leaf-minus-parent differences telescope exactly. This allocation is
    split-order dependent and is not causal for correlated predictors.
    """
    order=feature_order(model,cols)
    processed=model._preprocess_X(frame[cols],reset=False)
    binned=model._bin_mapper.transform(processed)
    missing=model._bin_mapper.missing_values_bin_idx_
    contribution=np.zeros((len(frame),len(cols)))
    base=float(model._baseline_prediction[0,0])
    leaf_sum=np.full(len(frame),base)
    for level in model._predictors:
        tree=level[0];nodes=tree.nodes
        expectation=np.zeros(len(nodes))
        for i in range(len(nodes)-1,-1,-1):
            n=nodes[i]
            if n['is_leaf']:
                expectation[i]=n['value']
            else:
                a,b=int(n['left']),int(n['right'])
                assert nodes[a]['count']+nodes[b]['count']==n['count']
                expectation[i]=(expectation[a]*nodes[a]['count']+expectation[b]*nodes[b]['count'])/n['count']
        base+=expectation[0]
        leaves=[]
        for row_idx,row in enumerate(binned):
            i=0
            while not nodes[i]['is_leaf']:
                n=nodes[i];j=int(n['feature_idx']);v=int(row[j])
                if v==missing:
                    left=bool(n['missing_go_to_left'])
                elif n['is_categorical']:
                    bitset=tree.binned_left_cat_bitsets[int(n['bitset_idx'])]
                    left=bool((int(bitset[v//32])>>(v%32))&1)
                else:
                    left=v<=int(n['bin_threshold'])
                child=int(n['left'] if left else n['right'])
                contribution[row_idx,j]+=expectation[child]-expectation[i]
                i=child
            leaves.append(nodes[i]['value'])
        np.testing.assert_allclose(leaves,tree.predict_binned(binned,missing,1),rtol=0,atol=1e-13)
        leaf_sum+=np.asarray(leaves)
    raw=model._raw_predict(frame[cols],n_threads=1).ravel()
    np.testing.assert_allclose(leaf_sum,raw,rtol=0,atol=1e-12)
    np.testing.assert_allclose(base+contribution.sum(axis=1),raw,rtol=0,atol=1e-12)
    np.testing.assert_allclose(np.exp(raw),model.predict(frame[cols]),rtol=0,atol=1e-10)
    return base,pd.DataFrame(contribution,columns=order),binned


def describe_cohort(rows):
    y=rows.pm25
    if not len(rows):return {'n':0}
    return {'n':len(rows),'dates':int(rows.date.nunique()),'regions':int(rows.sgg_code.nunique()),
        'actual_mean':float(y.mean()),'actual_median':float(y.median()),'actual_p90':float(y.quantile(.9)),
        'actual_max':float(y.max()),'actual_ge75_n':int(y.ge(75).sum()),'actual_ge150_n':int(y.ge(150).sum()),
        'cutoff_mean':float(rows.pm_mean_01_20.mean()),'cams_mean':float(rows.cams_pm25_forecast.mean())}


def predict(model,rows,cols):
    with threadpool_limits(limits=4):return model.predict(rows[cols])


def run():
    OUT.mkdir(parents=True,exist_ok=True)
    if (OUT/'complete.json').exists():raise FileExistsError('Completed diagnosis exists')
    sv.verify_freeze()
    data=mt.load_frame()
    audit=pd.read_parquet(AUDIT/'region_day_audit.parquet')
    sources=[fingerprint(ROOT/'scripts/diagnose_signal_suppression.py'),fingerprint(AUDIT/'region_day_audit.parquet')]
    write_json(OUT/'protocol.json',{'scope':'Read-only exploration of previously used 2023-2025; no refitting, deployment, or new-season access',
        'mechanisms':['point-output chain','numeric bin saturation','training support for conflicting signals','controlled model response','path decomposition'],
        'counterfactual_caveat':'Input replacements describe the fixed function only; altered combinations can be out of distribution. They are not valid forecast scores or causal effects.',
        'path_method':'Training-count-weighted tree path expectations; telescoping on log mean, split-order dependent, not SHAP or causal attribution',
        'input_cohorts':['prior>=100 & CAMS<50','prior<=20 & 40<=CAMS<80','CAMS-prior>=20','prior>=75'],
        'diagnostic_cases':CASE_KEYS,'sources':sources,'created_at':pd.Timestamp.now(tz='UTC').isoformat()})
    all_ranges=[];all_sweeps=[];all_path=[];all_cases=[];profiles={};cohort_records={};coverage=[]
    rng=np.random.default_rng(1926)
    for year in [2023,2024,2025]:
        bundle_path=DATA/f'models/transport_cqr_v1/model_{year}.joblib'
        bundle=joblib.load(bundle_path)['point'];model=bundle['estimator'];cols=bundle['columns']
        sources.append(fingerprint(bundle_path))
        train=data.loc[data.date.le(bundle['train_end'])&data.pm25.notna()].copy()
        test=data.loc[data.date.dt.year.eq(year)].copy()
        saved=audit.loc[audit.year.eq(year)].set_index(['sgg_code','date']).reindex(pd.MultiIndex.from_frame(test[['sgg_code','date']]))
        tp=predict(model,test,cols)
        np.testing.assert_array_equal(tp,saved.prediction)
        test['prediction']=tp
        observed=test.loc[test.pm25.notna()]
        # Interval variants do not change point predictions; verify all rows.
        for method in ['static','rolling90','rolling180_risk','aci90']:
            original=pd.read_parquet(DATA/f'models/season_calibration_v1/{method}_{year}.parquet')
            assert original[['sgg_code','date']].reset_index(drop=True).equals(test[['sgg_code','date']].reset_index(drop=True))
            np.testing.assert_array_equal(original.prediction,tp)
        order=feature_order(model,cols)
        numeric={name:i for i,name in enumerate(order) if name not in ['province_id','region_id']}
        model_ranges={}
        for name,i in numeric.items():
            thresholds=model._bin_mapper.bin_thresholds_[i]
            splits=np.concatenate([t[0].nodes['num_threshold'][(t[0].nodes['is_leaf']==0)&(t[0].nodes['feature_idx']==i)] for t in model._predictors])
            nonnull=train[name].dropna()
            record={'year':year,'feature':name,'train_min':float(nonnull.min()),'train_max':float(nonnull.max()),
                'train_q99':float(nonnull.quantile(.99)),'top_bin_start':float(thresholds[-1]),
                'largest_used_split':float(splits.max()) if len(splits) else None,
                'train_rows_top_bin':int(train[name].gt(thresholds[-1]).sum()),
                'test_rows_top_bin':int(test[name].gt(thresholds[-1]).sum()),'split_count':len(splits)}
            all_ranges.append(record);model_ranges[name]=record
        masks={'prior100_cams_lt50':train.pm_mean_01_20.ge(100)&train.cams_pm25_forecast.lt(50),
            'prior_le20_cams40_80':train.pm_mean_01_20.le(20)&train.cams_pm25_forecast.ge(40)&train.cams_pm25_forecast.lt(80),
            'cams_minus_prior_ge20':(train.cams_pm25_forecast-train.pm_mean_01_20).ge(20),
            'prior_ge75':train.pm_mean_01_20.ge(75),'actual_ge150':train.pm25.ge(150),'all':train.pm25.notna()}
        cohort_records[str(year)]={k:describe_cohort(train.loc[mask]) for k,mask in masks.items()}
        profiles[str(year)]={'params':model.get_params(),'sklearn_version':sklearn.__version__,'train_end':bundle['train_end'],
            'train_rows':len(train),'train_actual_max':float(train.pm25.max()),'train_actual_ge75':int(train.pm25.ge(75).sum()),
            'train_actual_ge150':int(train.pm25.ge(150).sum()),'point_reproduced_rows':len(test),
            'calibration_methods_same_point':True,'processed_feature_order':order}
        # Test all available input-defined high-signal groups, not only failures.
        for label,mask in {'prior_ge75':observed.pm_mean_01_20.ge(75),
            'prior100_cams_lt50':observed.pm_mean_01_20.ge(100)&observed.cams_pm25_forecast.lt(50),
            'prior_le20_cams40_80':observed.pm_mean_01_20.le(20)&observed.cams_pm25_forecast.ge(40)&observed.cams_pm25_forecast.lt(80),
            'cams_minus_prior_ge20':(observed.cams_pm25_forecast-observed.pm_mean_01_20).ge(20)}.items():
            g=observed.loc[mask]
            if not len(g):continue
            out={'year':year,'group':label,**describe_cohort(g)}
            for name,col in [('model','prediction'),('cams','cams_pm25_forecast'),('prior','pm_mean_01_20')]:
                error=g[col]-g.pm25
                out[name+'_rmse']=float(np.sqrt((error**2).mean()));out[name+'_bias']=float(error.mean())
            coverage.append(out)
        cases=[]
        for day,code in CASE_KEYS:
            if pd.Timestamp(day).year==year:
                row=test.loc[test.date.eq(day)&test.sgg_code.eq(code)]
                assert len(row)==1
                cases.append(row)
        # Matched counterexamples: identical broad input cohort, closest input
        # values to each case, among successful attenuation; outcomes select this
        # retrospective contrast, so no predictive-performance claim is made.
        fixed_cases=pd.concat(cases,ignore_index=True)
        contrasts=[]
        for original in fixed_cases.itertuples():
            candidate=observed.loc[(observed.prediction-observed.pm25).abs().le(5)&
                ((observed.cams_pm25_forecast-observed.pm25).abs()-(observed.prediction-observed.pm25).abs()).ge(20)].copy()
            if len(candidate):
                candidate['distance']=((candidate.pm_mean_01_20-original.pm_mean_01_20)/20)**2+((candidate.cams_pm25_forecast-original.cams_pm25_forecast)/20)**2
                candidate=candidate.dropna(subset=['distance']).nsmallest(1,'distance')
                contrasts.append(candidate.drop(columns='distance'))
        cases=pd.concat([fixed_cases,*contrasts],ignore_index=True).drop_duplicates(['sgg_code','date']).reset_index(drop=True)
        cases['case_id']=cases.date.dt.strftime('%Y-%m-%d')+'_'+cases.sgg_code
        fixed_keys=set(fixed_cases[['sgg_code','date']].itertuples(index=False,name=None))
        cases['selection']=['failure_case' if k in fixed_keys else 'successful_attenuation_contrast' for k in cases[['sgg_code','date']].itertuples(index=False,name=None)]
        # Use some randomly selected actual inputs to validate missing/category
        # traversal, including their original NaNs.
        sample=test.iloc[rng.choice(len(test),size=80,replace=False)]
        with threadpool_limits(limits=4):
            base,contrib,binned=path_decomposition(model,cases,cols)
            path_decomposition(model,sample,cols)
        for i,row in cases.iterrows():
            record=row[['case_id','selection','sgg_code','date','pm25','prediction',*cols]].to_dict()
            record['path_expected_log_base']=base
            record['top_bin_features']=[name for name in PM_STATE+HISTORY if row[name]>model_ranges[name]['top_bin_start']]
            all_cases.append(record)
            for name in order:
                all_path.append({'case_id':row.case_id,'year':year,'feature':name,'group':feature_group(name),
                    'value':row[name],'log_contribution':contrib.loc[i,name]})
            variants=[];labels=[]
            def add(label,changed):
                variants.append(changed);labels.append(label)
            for value in [10,20,40,60,80,100,150,250,350]:
                changed=row.copy();changed['cams_pm25_forecast']=value
                add(f'cams_only={value}',changed)
                changed=row.copy();changed['pm_mean_01_20']=value
                add(f'cutoff_mean_only={value}',changed)
                changed=row.copy()
                factor=value/row.pm_mean_01_20 if row.pm_mean_01_20>0 else 1
                for name in PM_STATE:changed[name]=row[name]*factor
                add(f'pm_state_scaled_to_mean={value}',changed)
            # Lower every saturated PM state/history input into the bottom of
            # its same highest bin. Exact equality proves information collapse.
            changed=row.copy()
            for name in PM_STATE+HISTORY:
                edge=model_ranges[name]['top_bin_start']
                if changed[name]>edge:changed[name]=np.nextafter(edge,np.inf)
            add('saturated_pm_to_top_bin_edge',changed)
            variants=pd.DataFrame(variants)
            pred=predict(model,variants,cols)
            np.testing.assert_allclose(pred[-1],row.prediction,rtol=0,atol=1e-10)
            for label,value in zip(labels,pred):
                all_sweeps.append({'case_id':row.case_id,'year':year,'variant':label,'prediction':value,'original_prediction':row.prediction})
        print(f'{year}: all {len(test)} points reproduced; bins, support, response, paths checked',flush=True)
    write_frame(OUT/'numeric_bins.parquet',pd.DataFrame(all_ranges))
    write_frame(OUT/'cases.parquet',pd.DataFrame(all_cases))
    write_frame(OUT/'response_sweeps.parquet',pd.DataFrame(all_sweeps))
    write_frame(OUT/'path_contributions.parquet',pd.DataFrame(all_path))
    write_frame(OUT/'input_cohorts_test.parquet',pd.DataFrame(coverage))
    write_json(OUT/'training_cohorts.json',cohort_records)
    write_json(OUT/'model_profiles.json',profiles)
    for stamp in sources:
        assert fingerprint(ROOT/stamp['source_file'])['sha256']==stamp['sha256']
    sv.verify_freeze()
    write_json(OUT/'complete.json',{'sources':sources,'point_rows_reproduced':274000,'methods_identical':4,
        'path_cases':len(all_cases),'additional_random_path_checks':240,'no_refitting':True,'new_season_accessed':False,
        'completed_at':pd.Timestamp.now(tz='UTC').isoformat()})


if __name__=='__main__':run()
