import pandas as pd

from scripts.audit_prediction_errors import episode_labels, longest_true


def test_events_require_spatial_and_temporal_connection():
    rows=pd.DataFrame({'sgg_code':['A','B','C','B','A'],
        'date':pd.to_datetime(['2025-01-01','2025-01-02','2025-01-02','2025-01-04','2025-01-01'])})
    # Use a unique disconnected district for the fifth observation.
    rows.loc[4,'sgg_code']='D'
    labels=episode_labels(rows,{'A':['B'],'B':['A'],'C':[],'D':[]})
    assert labels[0]==labels[1]
    assert len(set(labels))==4


def test_same_district_links_consecutive_days_but_not_gaps():
    rows=pd.DataFrame({'sgg_code':['A']*3,
        'date':pd.to_datetime(['2025-01-01','2025-01-02','2025-01-04'])})
    labels=episode_labels(rows,{'A':[]})
    assert labels[0]==labels[1] and labels[1]!=labels[2]


def test_missing_hour_breaks_high_concentration_run():
    hourly=pd.Series([120,150,130],index=[1,2,4]).reindex(range(1,25))
    assert longest_true(hourly.ge(100))==2
    assert longest_true(hourly.ge(150))==1
