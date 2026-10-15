import numpy as np
import pandas as pd
import pytest
from clicomap.research_validation.v4_calibration import rolling_calibration,select_correction
from clicomap.research_validation.v4_revision import rolling_ranges
from clicomap.data_access.v4_replay import load_bundle,load_window,attach
from clicomap.data_access.paths import DataPaths


def sample():
    dates=pd.date_range('2023-01-01','2024-01-04')
    q=pd.DataFrame([(code,day,20.+i%4) for i,day in enumerate(dates) for code in ['11110','11140']],columns=['sgg_code','date','pm25'])
    q['v4']=18.;q['revision']=19.;q['pm_lag1']=18.;q['state_pm_late6_lag1']=19.
    q['train_end']=pd.to_datetime((q.date.dt.year-1).astype(str)+'-12-31');q['test_year']=q.date.dt.year
    return q.loc[q.test_year.eq(2023)].copy(),q.loc[q.test_year.eq(2024)].copy()


def test_calibration_matches_ranges_and_has_no_same_day_label_leak():
    past,test=sample();old=rolling_ranges(past,test,'v4');new=rolling_calibration(past,test,'v4')
    for col in ['context_lower','context_upper','static_lower','static_upper']:np.testing.assert_allclose(old[col],new[col])
    changed=test.copy();changed.loc[changed.date.eq(test.date.min()),'pm25']=1000.
    alternative=rolling_calibration(past,changed,'v4')
    np.testing.assert_allclose(new.loc[new.date.eq(test.date.min()),'adjusted'],alternative.loc[alternative.date.eq(test.date.min()),'adjusted'])
    assert (new.calibration_end<new.date).all()
    assert new.adjusted.between(new.context_lower,new.context_upper).all()
    with pytest.raises(ValueError,match='2024'):select_correction(pd.concat([past,test]))


def test_verified_package_and_exact_observation_match():
    paths=DataPaths.from_environment();meta=load_bundle(paths.data_root)
    frame,_=load_window(paths.data_root,['11110'],'2025-01-01','2025-01-05')
    assert len(frame)==5 and meta['point_stage']['selected']=='v4_deeper_control'
    daily=frame[['date','pm25']].copy();daily['region']='11110'
    result=attach(daily,frame,meta)
    np.testing.assert_allclose(result.pm25_prediction,frame.v4)
    np.testing.assert_allclose(result.pm25_revision,frame.selected)
    import json,joblib
    from threadpoolctl import threadpool_limits
    from clicomap.data_access.v4_replay import ROOT
    from clicomap.data_access.replay_predictions import digest
    folder=ROOT/'trained_model';receipt=json.loads((folder/'manifest.json').read_text())
    assert digest(folder/'model_2025.joblib')==receipt['sha256']
    model=joblib.load(folder/'model_2025.joblib');hashes=meta['point_stage']['input_hashes']
    filters=[('sgg_code','==','11110'),('date','>=',pd.Timestamp('2025-01-01')),('date','<=',pd.Timestamp('2025-01-05'))]
    inputs=pd.read_parquet(paths.data_root/hashes['features']['path'],filters=filters)
    for name in ['intraday','fire']:
        inputs=inputs.merge(pd.read_parquet(paths.data_root/hashes[name]['path'],filters=filters),on=['sgg_code','date'],validate='one_to_one')
    inputs=inputs.sort_values('date')
    with threadpool_limits(limits=4):replayed=model['estimator'].predict(inputs[model['columns']])
    np.testing.assert_allclose(replayed,frame.sort_values('date').selected,rtol=0,atol=1e-10)
    daily.loc[0,'pm25']+=1
    assert pd.isna(attach(daily,frame,meta).pm25_revision.iloc[0])
    frame.loc[0,'revision_calibration_end']=frame.date.iloc[0]
    with pytest.raises(ValueError,match='보정 시점'):attach(daily,frame,meta)


def test_real_official_event_replay_uses_v4_without_legacy_protocol_override():
    import json
    from clicomap.dashboard.history_playback import _load,EXTRA_EVENTS
    from clicomap.utils.file_revision import file_revision
    from clicomap.data_access.v4_replay import revisions
    from clicomap.data_access.policy_history import load_catalog
    paths=DataPaths.from_environment()
    event=next(row for row in load_catalog()['events'] if row['date'].startswith('2025'))
    payload,daily=_load(file_revision(paths.processed/'pm25_sgg_daily.parquet'),
        file_revision(paths.processed/'weather_sgg_daily.parquet'),file_revision(paths.boundary),file_revision(EXTRA_EVENTS),
        (),(),(),'11110',json.dumps(event),revisions(paths.data_root))
    assert payload['model_protocol']=='v4_matched'
    assert payload['prediction_source']['version']=='pm_v4_revision_v1'
    local=daily.loc[daily.region.eq('11110')]
    assert local.pm25_prediction.notna().all() and local.pm25_revision.notna().all()
    assert local.prediction_input_date.equals(local.date)
    assert local.revision_calibration_end.lt(local.date).all()
