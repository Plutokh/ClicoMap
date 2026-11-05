"""Synthetic arithmetic fixtures only; no empirical validation is claimed."""
from datetime import date,timedelta
import pytest
from clicomap.planning.chemistry_validation import metrics,temporal_station_validation


def pairs():
    return [dict(station='s1',region='SMA',date=(date(2022,1,1)+timedelta(days=i)).isoformat(),
                 observed=10.+i%11,modeled=11.+i%11,split='calibration' if i<30 else 'holdout') for i in range(100)]


def test_independent_metrics_and_baseline_scope():
    m=metrics([1.,2.,3.],[2.,3.,4.])
    assert m['rmse']==1 and m['mae']==1 and m['r']==pytest.approx(1)
    assert m['nmb_pct']==50
    r=temporal_station_validation(pairs(),unit='ug_m3',source='synthetic arithmetic fixture')
    assert r['regions'][0]['days']==70 and r['regions'][0]['screening_criteria_passed']
    assert not r['policy_effect_validated'] and not r['health_outcomes_validated']


@pytest.mark.parametrize('mode',['duplicate','leakage','missing','negative','unpaired'])
def test_bad_alignment_and_temporal_leakage_rejected(mode):
    rows=pairs()
    if mode=='duplicate':rows.append(dict(rows[0],split='holdout'))
    if mode=='leakage':rows[-1]['split']='calibration'
    if mode=='missing':rows[-1]['modeled']=None
    if mode=='negative':rows[-1]['observed']=-1
    if mode=='unpaired':rows[-1].pop('station')
    with pytest.raises(ValueError):temporal_station_validation(rows,unit='ug_m3',source='synthetic')


def test_low_sample_and_constant_data_do_not_pass():
    rows=pairs()[:50]
    r=temporal_station_validation(rows,unit='ug_m3',source='synthetic')
    assert not r['regions'][0]['screening_criteria_passed']
    for row in rows:row['observed']=0.;row['modeled']=0.
    r=temporal_station_validation(rows,unit='ug_m3',source='synthetic',minimum_days=2)
    assert r['regions'][0]['r'] is None and r['regions'][0]['nmb_pct'] is None
    assert not r['regions'][0]['screening_criteria_passed']
