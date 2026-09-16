import numpy as np
import pandas as pd
import pytest

from clicomap.pipeline import season_calibration as sc


def sample():
    dates=pd.date_range('2022-11-01','2023-01-10')
    x=pd.MultiIndex.from_product([dates,['11110','11140','11170','11200']],names=['date','sgg_code']).to_frame(index=False)
    x['prediction']=15.; x['high_pm_probability']=.1
    for name,value in zip(sc.QCOLS,[5.,10.,20.,25.]):
        x[name]=value
    for c in sc.mr.STATE_COLS:
        x[c]=1.
    y=x[['sgg_code','date']].copy(); y['pm25']=15.; y['available_at']=sc.release_times(y.date)
    return x,y


def test_future_outcomes_do_not_change_past_intervals_or_state():
    x,y=sample()
    a,ta=sc.stream(x,y,'2023-01-01','2023-01-05','aci90')
    changed=y.copy(); changed.loc[changed.date.ge('2023-01-04'),'pm25']=99999.
    b,tb=sc.stream(x,changed,'2023-01-01','2023-01-05','aci90')
    pd.testing.assert_frame_equal(a,b); assert ta==tb
    assert ta[-1]['latest_used_outcome_date']=='2023-01-03'


def test_feedback_once_per_day_after_release_and_nesting():
    x,y=sample(); y.loc[y.date.ge('2023-01-01'),'pm25']=100.
    out,trace=sc.stream(x,y,'2023-01-01','2023-01-04','aci90')
    assert trace[0]['alpha95']==.05 and trace[1]['alpha95']==.05
    assert trace[2]['alpha95']==pytest.approx(.05+.02*(.05-1))
    assert trace[2]['feedback_days_released']==1
    assert (out.lower_95<=out.lower_90).all() and (out.upper_95>=out.upper_90).all()


def test_actual_late_release_is_respected_and_naive_time_rejected():
    x,y=sample(); y.loc[y.date.eq('2023-01-01'),'available_at']=pd.Timestamp('2023-01-05 22:00',tz='Asia/Seoul')
    y.loc[y.date.eq('2023-01-01'),'pm25']=99999.
    _,t=sc.stream(x,y,'2023-01-01','2023-01-04','aci90')
    assert t[2]['feedback_days_released']==0
    with pytest.raises(ValueError,match='timezone'):
        sc.stream(x,y.assign(available_at=y.available_at.dt.tz_localize(None)),'2023-01-01','2023-01-04','aci90')


def test_static_bank_excludes_unreleased_year_end_and_never_updates():
    x,y=sample(); y.loc[y.date.eq('2022-12-31'),'pm25']=10000.
    a,t=sc.stream(x,y,'2023-01-01','2023-01-05','static')
    assert all(z['latest_used_outcome_date']=='2022-12-30' for z in t)
    assert a.upper_95.nunique()==1
    with pytest.raises(ValueError,match='must not contain'):
        sc.stream(x.assign(pm25=10),y,'2023-01-01','2023-01-02','static')


def test_selection_rejects_season_loss_even_with_better_score():
    def record(score,coverage=.95):
        return {'intervals':{'95':{'overall':{'coverage':coverage,'mean_width':20.,'mean_interval_score':score},
            'high_pm':{'coverage':.8},'seasons':{'autumn':{'coverage':coverage}}}}}
    fold={name:record(30 if name=='static' else 25) for name in sc.METHODS}
    for name in sc.METHODS[1:]:
        fold[name]['intervals']['95']['seasons']['autumn']['coverage']=.91
    assert sc.choose({'2023':fold,'2024':fold})['selected']=='static'
    fold['rolling90']['intervals']['95']['seasons']['autumn']['coverage']=.95
    assert sc.choose({'2023':fold,'2024':fold})['selected']=='rolling90'
