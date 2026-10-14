import numpy as np
import pandas as pd
from threadpoolctl import threadpool_limits
from clicomap.research_validation.pm_revision import time_masks
from clicomap.research_validation.pm_revision_refinement import add_geographic_categories,regional_ridge,pooled_poisson


def test_region_categories_are_stable_and_regional_choice_ignores_test_targets():
    rng=np.random.default_rng(15);dates=pd.date_range('2018-01-01','2025-12-31')
    x=rng.uniform(1,10,len(dates))
    frame=pd.DataFrame(dict(sgg_code='11110',date=dates,observed=2*x+rng.normal(0,.1,len(dates)),pm_lag_1=x,x=x))
    masks=time_masks(frame,2025)
    altered=frame.copy();altered.loc[masks['test'],'observed']=999.
    with threadpool_limits(limits=1):
        before,best,_=regional_ridge(frame,['pm_lag_1','x'],masks)
        after,other,_=regional_ridge(altered,['pm_lag_1','x'],masks)
    assert best==other
    np.testing.assert_array_equal(before,after)
    encoded,mapping=add_geographic_categories(frame)
    reordered,other_mapping=add_geographic_categories(frame.iloc[::-1])
    assert mapping==other_mapping and encoded.region_id.eq(0).all() and reordered.province_id.eq(0).all()


def test_poisson_training_uses_past_targets_without_shuffled_validation():
    rng=np.random.default_rng(35);n=500
    x=rng.uniform(1,5,n)
    frame=pd.DataFrame(dict(sgg_code=['11110']*250+['11140']*250,observed=3*x,x=x))
    frame,_=add_geographic_categories(frame)
    fit=np.arange(n)%250<200;query=~fit
    changed=frame.copy();changed.loc[query,'observed']=999.
    with threadpool_limits(limits=1):
        before,model=pooled_poisson(frame,['x','region_id','province_id'],fit,query)
        after,_=pooled_poisson(changed,['x','region_id','province_id'],fit,query)
    assert model.early_stopping is False and model.loss=='poisson'
    assert np.isfinite(before).all() and (before>=0).all()
    np.testing.assert_array_equal(before,after)
