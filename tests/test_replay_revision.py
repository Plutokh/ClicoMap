"""A revised trace must match the current observation AND frozen old forecast."""
import numpy as np
import pandas as pd
import pytest
import json
from clicomap.data_access.replay_revision import validate_events,attach_revision,revision_summary


@pytest.fixture
def events():
    return pd.DataFrame(dict(sgg_code=['11110']*2,date=pd.date_range('2025-01-21',periods=2),
        observed=[10.,20.],baseline=[8.,25.],revision=[9.,22.],revision_lower=[5.,15.],revision_upper=[13.,29.],
        selected_model=['local_ridge','pooled_poisson'],input_date=pd.date_range('2025-01-20',periods=2),
        train_end='2024-06-30',calibration_end='2024-12-31',state_pm_late6_lag1=[7.,21.],
        state_pm_early6_lag1=[6.,10.],pm_lag_1=[6.,18.],**{'neighbor_pm25@1':[7.,19.],'late6_minus_prior_daily':[1.,3.]}))


@pytest.mark.parametrize('column,value',[
    ('input_date','2025-01-21'),('train_end','2024-07-01'),('calibration_end','2025-01-01'),
    ('revision_lower',10.),('revision_upper',-1.),('selected_model','after_test_best'),('observed',np.nan),
])
def test_temporal_and_reference_contracts_reject_invalid_revisions(events,column,value):
    events.loc[0,column]=value
    with pytest.raises(ValueError):validate_events(events)


def test_paired_summary_and_masking_preserve_missing_values_and_sources(events):
    daily=pd.DataFrame(dict(region=['11110']*2,date=events.date,pm25=[10.,20.],pm25_prediction=[8.,25.]))
    source=events.copy(deep=True)
    result=attach_revision(daily,events.iloc[::-1])
    assert result.revision_error.tolist()==[1.,-2.]
    assert result.revision_late6.tolist()==[7.,21.]
    q=revision_summary(result)
    assert q['matched_days']==2 and q['old_mae']==3.5 and q['new_mae']==1.5
    assert q['improvement_percent']==pytest.approx(100*2/3.5)
    daily.loc[0,'pm25_prediction']=7.
    wrong=attach_revision(daily,events)
    assert wrong.revision_status.iloc[0]=='reference_mismatch'
    assert pd.isna(wrong.pm25_revision.iloc[0]) and pd.isna(wrong.revision_error.iloc[0])
    assert revision_summary(wrong)['matched_days']==1
    pd.testing.assert_frame_equal(events,source)
    missing=attach_revision(daily)
    assert missing.pm25_revision.isna().all() and revision_summary(missing)['new_mae'] is None


def test_zero_is_a_real_prediction_and_duplicates_are_rejected(events):
    events.loc[0,['observed','baseline','revision','revision_lower']]=0.
    assert validate_events(events).revision.iloc[0]==0.
    with pytest.raises(ValueError,match='중복'):validate_events(pd.concat([events,events.iloc[:1]]))


@pytest.mark.parametrize('changed,reason',[
    ('output','결과'),('input','입력'),('code','코드'),
])
def test_bundle_tampering_invalidates_source_checks_and_cache(tmp_path,monkeypatch,changed,reason):
    from clicomap.data_access import replay_revision as module
    root=tmp_path/'bundle';root.mkdir()
    files={'output':root/'events.csv','input':tmp_path/'observed.bin','code':tmp_path/'analysis.py'}
    for path in files.values():path.write_text('original',encoding='utf-8')
    manifest=root/'evaluation.json'
    meta=dict(version='pm_revision_v1',production_enabled=False,policy_effect_validated=False,
        outputs={'events.csv':{'sha256':module.digest(files['output'])}},
        input_hashes={'observed':{'path':'observed.bin','sha256':module.digest(files['input'])}},
        source_code_sha256={'analysis.py':module.code_digest(files['code'])})
    manifest.write_text(json.dumps(meta),encoding='utf-8')
    monkeypatch.setattr(module,'ROOT',root)
    monkeypatch.setattr(module,'MANIFEST',manifest)
    monkeypatch.setattr(module,'REPOSITORY',tmp_path)
    original=module.revisions(tmp_path)
    assert module.load_bundle(tmp_path)==meta
    files[changed].write_text('changed content',encoding='utf-8')
    assert module.revisions(tmp_path)!=original
    with pytest.raises(ValueError,match=reason):module.load_bundle(tmp_path)


def test_packaged_revision_keeps_pretest_selection_and_exact_baseline():
    from clicomap.data_access import replay_revision as module
    from clicomap.data_access.paths import DataPaths
    meta=module.load_bundle(DataPaths.from_environment().data_root)
    events=validate_events(pd.read_csv(module.ROOT/'event_predictions.csv',dtype={'sgg_code':str},float_precision='round_trip'))
    assert len(events)==meta['event_rows']==11250
    assert events.revision.notna().sum()==meta['event_paired_days']==10970
    choices=[]
    for fold in meta['selections']:
        if not fold.get('eligible'):continue
        losses=fold['validation_mae'];selected=fold['selected_model']
        assert losses[selected]==min(losses.values())
        assert fold['validation_days']>=90 and fold['calibration_days']>=90
        choices.append(dict(sgg_code=fold['region'],test_year=fold['test_year'],chosen=selected))
    paired=events.loc[events.revision.notna()].merge(pd.DataFrame(choices),on=['sgg_code','test_year'],validate='many_to_one')
    assert paired.selected_model.eq(paired.chosen).all()
    assert meta['original_replay_comparison']['rows']==10970
    assert max(meta['original_replay_comparison']['max_abs_difference'].values())==0
