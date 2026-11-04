from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from clicomap.research_validation.weather_fusion import known_windows,snapshot_features
from clicomap.research_validation.gfs_forecast_inputs import FIELDS


def snapshots():
    rows=[];values=dict(temperature_c=10.,dewpoint_c=5.,pressure_hpa=1010.,u10_ms=3.,v10_ms=4.,pblh_m=200.)
    for grid in ('1p00','0p25'):
        for field in FIELDS:
            rows.append(dict(resolution=grid,field=field,value=values[field],observed=False,source_kind='archived_forecast',hour=18,
                valid_utc='2025-01-15T00:00:00+00:00',origin_utc='2025-01-14T06:00:00+00:00',object_modified='2025-01-14T09:00:00Z',latitude=38.,longitude=127.))
    return rows


def test_snapshot_features_keep_units_and_proxy_math_and_reject_observed_or_mixed_support():
    rows=snapshots();x=snapshot_features('2025-01-15',rows)
    assert len(x)==18 and x['1p00_wind_speed_ms']==5 and x['0p25_ventilation_10m_pblh_proxy']==1000
    assert x['1p00_dewpoint_depression_c']==5
    bad=deepcopy(rows);bad[0]['observed']=True
    with pytest.raises(ValueError,match='admitted forecast'):snapshot_features('2025-01-15',bad)
    bad=deepcopy(rows);bad[0]['latitude']=37.
    with pytest.raises(ValueError,match='share a grid'):snapshot_features('2025-01-15',bad)
    with pytest.raises(ValueError,match='Exactly'):snapshot_features('2025-01-15',rows[:-1])


def test_known_horizon_uses_forecast_not_future_truth_and_delay_masks_time_without_shifting():
    index=pd.date_range('2024-01-01','2025-01-16');history=pd.DataFrame(dict(temperature_c=np.arange(len(index),dtype=float),wind_speed_ms=5.),index=index)
    history.loc['2025-01-15']=[9999.,9999.]
    forecasts=pd.DataFrame([snapshot_features('2025-01-15',snapshots())],index=pd.to_datetime(['2025-01-15']))
    plain=known_windows(history,['2025-01-15'],forecasts,'both');delayed=known_windows(history,['2025-01-15'],forecasts,'both',delay_hours=48)
    assert plain.shape==(1,4,97) and plain[0,0,-1]==plain[0,2,-1]==10.
    assert plain[0,0,-2]==history.loc['2025-01-14','temperature_c'] and not (plain==9999.).any()
    np.testing.assert_array_equal(plain[:,:,:94],delayed[:,:,:94])
    assert np.isnan(delayed[:,:,94:96]).all() and np.isfinite(delayed[:,:,-1]).all()
    with pytest.raises(ValueError,match='exact target'):known_windows(history,['2025-01-16'],forecasts,'1p00')


def test_fixed_calendar_split_and_minimum_calibration_rule_were_registered_before_fit():
    from scripts.research.register_weather_fusion import DIRECTORY
    p=json.loads((DIRECTORY/'protocol.json').read_text(encoding='utf-8'))
    seen=set()
    for days in p['splits'].values():
        assert not seen.intersection(days);seen.update(days)
    assert not seen.intersection(p['diagnostic_previously_weather_inspected'])
    assert max(p['splits']['train'])<'2024-01-01' and len(p['splits']['calibration'])==92
    assert 'minimum60' in p['calibration']['rule'] and not p['new_blind_holdout']


def test_ridge_training_does_not_open_selection_or_outer_target_files(monkeypatch,tmp_path):
    from scripts.research import fit_weather_fusion as fit
    from scripts.research.register_weather_fusion import DIRECTORY
    p=json.loads((DIRECTORY/'protocol.json').read_text(encoding='utf-8'));work=tmp_path/'work';directory=tmp_path/'experiment';directory.mkdir();work.mkdir()
    protocol=directory/'protocol.json';protocol.write_text(json.dumps(p),encoding='utf-8');files={};counts={};regions=['11110']
    for split in ('train','selection','outer_2025'):
        target=work/split;target.mkdir();pd.DataFrame(dict(lag_1=[2.,3.,4.],region_index=[0.,0.,0.])).to_parquet(target/'pm_features.parquet',index=False)
        pd.DataFrame(dict(observed=[4.,6.,8.] if split=='train' else [9999.]*3)).to_parquet(target/'keys.parquet',index=False)
        (target/'identity.json').write_text(json.dumps([dict(region='11110',date='2023-01-04')]*3),encoding='utf-8')
        for leaf in ('pm_features.parquet','keys.parquet'):files[split+'/'+leaf]=sha256((target/leaf).read_bytes()).hexdigest()
        counts[split]=dict(pairs=3)
    (work/'pm_preparation.json').write_text(json.dumps(dict(protocol_sha256=sha256(protocol.read_bytes()).hexdigest(),files=files,counts=counts,regions=regions)),encoding='utf-8')
    reader=pd.read_parquet;opened=[]
    def spy(path,*a,**k):
        path=Path(path);opened.append(path)
        if path.name=='keys.parquet' and path.parent.name!='train':raise AssertionError('Future targets cannot enter fitting/prediction')
        return reader(path,*a,**k)
    monkeypatch.setattr(fit,'WORK',work);monkeypatch.setattr(fit,'DIRECTORY',directory);monkeypatch.setattr(pd,'read_parquet',spy)
    fit.run('ridge_pm')
    assert [x.parent.name for x in opened if x.name=='keys.parquet']==['train']


def test_quantile_repair_and_scores_match_hand_calculation_without_claiming_empty_coverage():
    from clicomap.research_validation.weather_fusion_evaluation import repaired,metrics
    low,point,high=repaired(np.array([[30.,20.,10.],[2.,4.,8.]]),[.05,.5,.95])
    assert low.tolist()==[10.,2.] and point.tolist()==[20.,4.] and high.tolist()==[30.,8.]
    frame=pd.DataFrame(dict(date=pd.to_datetime(['2025-01-01','2025-01-02']),observed=[40.,5.],predicted=point,lower=low,upper=high))
    score=metrics(frame)
    assert score['mae']==10.5 and score['bias']==-10.5 and score['hits']==1
    assert score['width']==13. and score['interval_score']==113.
    assert metrics(frame.iloc[:0])['coverage'] is None


def test_selection_holds_joint_error_and_high_coverage_gates_and_keeps_date_denominator():
    from clicomap.research_validation.weather_fusion_evaluation import select
    p=dict(selection=dict(reference='base',quantile_candidates=['wide','better']))
    rows=[]
    for method in ('base','wide','better'):
        for i,day in enumerate(pd.date_range('2024-01-01',periods=3)):
            rows.append(dict(model=method,region='11110',date=day,observed=40.,predicted=30. if method!='better' else 39.,
                lower=0. if method=='wide' else 20.,upper=1000. if method=='wide' else 45.))
    result=select(pd.DataFrame(rows),p)
    assert result['model']=='better' and result['reference_over35']['dates']==3
    short=pd.DataFrame(rows);short['date']=pd.Timestamp('2024-01-01');short['region']=['11110','11140','11170']*3
    assert select(short,p)['model']=='base'


def test_scoring_normalizes_saved_iso_dates_before_calendar_block_resampling(monkeypatch,tmp_path):
    from scripts.research import score_weather_fusion as score
    from clicomap.research_validation.pm_autoregressive import date_block_comparison
    experiment=tmp_path/'experiment';work=tmp_path/'work';experiment.mkdir();(work/'outer_2025').mkdir(parents=True)
    protocol=experiment/'protocol.json';protocol.write_text(json.dumps(dict(models={'persistence':{}})),encoding='utf-8')
    keys=work/'outer_2025/keys.parquet';pd.DataFrame(dict(region=['11110']*2,date=['2025-01-01','2025-01-03'],observed=[20.,30.],previous=[15.,25.],training_p80=[25.,25.])).to_parquet(keys,index=False)
    (work/'pm_preparation.json').write_text(json.dumps(dict(protocol_sha256=sha256(protocol.read_bytes()).hexdigest(),files={'outer_2025/keys.parquet':sha256(keys.read_bytes()).hexdigest()})),encoding='utf-8')
    monkeypatch.setattr(score,'DIRECTORY',experiment);monkeypatch.setattr(score,'WORK',work)
    _,frame,_=score.ledger('outer_2025')
    assert pd.api.types.is_datetime64_any_dtype(frame.date)
    checked=date_block_comparison(frame,'persistence','persistence',repeats=100,block=2,seed=80)
    assert checked['metrics']['mae']['point']==0 and checked['metrics']['mae']['ci95']==[0.,0.]
