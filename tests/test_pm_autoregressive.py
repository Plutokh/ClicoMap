import numpy as np
import pandas as pd
import pytest
from clicomap.research_validation.pm_autoregressive import features,padding,summarize,date_block_comparison


def test_target_and_future_changes_cannot_alter_issued_features_and_gaps_are_not_filled():
    y=pd.Series(np.arange(140,dtype=float),index=pd.date_range('2024-01-01',periods=140));y.iloc[71]=np.nan
    before=features(y);y.iloc[100:]=99999;after=features(y)
    pd.testing.assert_frame_equal(before.iloc[:101],after.iloc[:101])
    assert np.isnan(before.iloc[72].lag_1) and before.iloc[72].missing_lags>=1
    assert before.iloc[100].lag_1==99 and before.iloc[100].mean_3==98
    with pytest.raises(ValueError,match='Reindex'):features(y.drop(y.index[30]))


def test_calibration_uses_finite_sample_rank_and_rejects_short_or_unpaired_data():
    y=np.arange(1,101);lo=np.zeros(100);hi=np.zeros(100)
    assert padding(y,lo,hi)==91
    assert padding(y,y-1,y+1)==0
    with pytest.raises(ValueError):padding(y[:59],lo[:59],hi[:59])
    with pytest.raises(ValueError):padding(y,lo,hi[:60])


def ledger():
    rows=[]
    for model in ('one','two'):
        for day in range(30):
            for region in ('a','b'):
                y=10 if day%3 else 40
                rows.append(dict(model=model,period='test',region=region,date=pd.Timestamp('2026-01-01')+pd.Timedelta(days=day),observed=y,training_p80=30,predicted=15,lower=5,upper=45 if model=='one' else 25))
    return pd.DataFrame(rows)


def test_spatial_rows_are_not_distinct_high_event_dates_and_pairs_must_match():
    _,summary=summarize(ledger());one=summary['test']['one']
    assert one['n']==60 and one['high_n']==20 and one['high_event_dates']==10 and one['high_hits']==20
    assert one['coverage']==1
    with pytest.raises(ValueError,match='Different paired'):summarize(ledger().iloc[:-1])


def test_date_block_comparison_pairs_all_regions_and_handles_absent_events():
    data=ledger();result=date_block_comparison(data,'one','two',repeats=100)
    assert result['metrics']['mae']['point']==0 and result['metrics']['high_coverage']['point']==1
    assert result['metrics']['high_coverage']['ci95']==[1.,1.]
    data['training_p80']=100;result=date_block_comparison(data,'one','two',repeats=100)
    assert result['metrics']['high_coverage']['point'] is None and result['metrics']['high_coverage']['valid_resamples']==0
    data.loc[0,'observed']+=1
    with pytest.raises(ValueError,match='identical paired'):date_block_comparison(data,'one','two',repeats=100)
