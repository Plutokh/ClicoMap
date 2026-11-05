import numpy as np
import pandas as pd
import pytest

from scripts.research.compare_quantile_forecasts import padding,summarize


def test_calibration_rejects_nonfinite_and_keeps_nonnegative_padding():
    assert padding(np.array([1.,2.,3.]),np.zeros(3),np.full(3,5.))==0
    assert padding(np.arange(9.),np.zeros(9),np.zeros(9))==8
    with pytest.raises(ValueError):padding(np.array([np.nan]),np.zeros(1),np.ones(1))


def test_warning_frequency_exposes_cost_of_broad_intervals():
    d=pd.DataFrame(dict(period=['test']*4,model=['wide']*4,region=['11680']*4,
        observed=[1.,2.,3.,10.],predicted=[2.]*4,training_p80=[5.]*4,lower=[0.]*4,upper=[12.]*4))
    _,summary=summarize(d)
    s=summary['test']['wide']
    assert s['coverage']==1 and s['high_coverage']==1
    assert s['alert_share']==1 and s['alert_recall']==1 and s['alert_precision']==.25
