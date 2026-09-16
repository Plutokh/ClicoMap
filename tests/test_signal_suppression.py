import joblib
import numpy as np
import pandas as pd
import pytest
from threadpoolctl import threadpool_limits
from scripts.diagnose_signal_suppression import path_decomposition,feature_order,DATA,OUT

pytestmark=pytest.mark.skipif(
    not (OUT/'cases.parquet').exists() or not (DATA/'models/transport_cqr_v1/model_2025.joblib').exists(),
    reason='Local frozen model and diagnostic artifacts are required')


def test_actual_model_cannot_distinguish_cutoff_above_largest_split():
    bundle=joblib.load(DATA/'models/transport_cqr_v1/model_2025.joblib')['point']
    model,cols=bundle['estimator'],bundle['columns']
    frame=pd.read_parquet(OUT/'cases.parquet').query("case_id == '2025-03-27_47170'")[cols].copy()
    index=feature_order(model,cols).index('pm_mean_01_20')
    splits=np.concatenate([p[0].nodes['num_threshold'][(p[0].nodes['is_leaf']==0)&(p[0].nodes['feature_idx']==index)] for p in model._predictors])
    edge=np.max(splits[np.isfinite(splits)])
    variants=pd.concat([frame]*4,ignore_index=True)
    variants['pm_mean_01_20']=[np.nextafter(edge,np.inf),100,255.4,1000]
    with threadpool_limits(limits=2):
        predicted=model.predict(variants)
    np.testing.assert_array_equal(predicted,np.repeat(predicted[0],4))


def test_actual_tree_path_decomposition_handles_missing_and_category_routes():
    bundle=joblib.load(DATA/'models/transport_cqr_v1/model_2025.joblib')['point']
    frame=pd.read_parquet(OUT/'cases.parquet').loc[lambda x:x.date.dt.year.eq(2025)].copy()
    frame.loc[frame.index[0],['region_id','pm_mean_01_20','no2_mean_01_20']]=np.nan
    with threadpool_limits(limits=2):
        base,contribution,_=path_decomposition(bundle['estimator'],frame,bundle['columns'])
        prediction=bundle['estimator'].predict(frame[bundle['columns']])
    np.testing.assert_allclose(np.exp(base+contribution.sum(axis=1)),prediction,atol=1e-10,rtol=0)
