"""Replay only chronologically evaluated, source-verified model records."""
import json

import numpy as np
import pandas as pd
import pytest

from clicomap.data_access.replay_predictions import (
    REPOSITORY, DATA, MANIFEST, digest, code_digest, validate_ledger, load_prediction_replay,
    attach_predictions, comparison_summary,
)


@pytest.fixture
def ledger():
    return pd.DataFrame(dict(sgg_code=['11110']*3,date=pd.date_range('2025-01-21',periods=3),
        pm25_prediction=[0.,10.,np.nan],pm25_prediction_lower=[0.,8.,np.nan],
        pm25_prediction_upper=[2.,12.,np.nan],prediction_observed_ref=[0.,14.,np.nan],
        prediction_input_date=pd.date_range('2025-01-20',periods=3),
        prediction_train_end='2024-06-30',prediction_calibration_end='2024-12-31',
        prediction_test_year=2025,prediction_model='ridge_original_features',
        prediction_status=['evaluated','evaluated','target_or_previous_pm_missing'],
        prediction_inputs_imputed=[False,True,None]))


@pytest.mark.parametrize('column,value',[
    ('prediction_input_date','2025-01-21'),('prediction_train_end','2024-07-01'),
    ('prediction_calibration_end','2025-01-01'),('prediction_test_year',2024),
    ('pm25_prediction_lower',1.),('pm25_prediction_upper',-1.),
    ('prediction_observed_ref',None),('prediction_model','best_after_test'),
    ('prediction_inputs_imputed',None),('prediction_status','unknown'),
])
def test_invalid_time_separation_bounds_and_evaluation_are_rejected(ledger,column,value):
    ledger.loc[0,column]=value
    with pytest.raises(ValueError):
        validate_ledger(ledger)


def test_zero_missing_duplicates_and_inputs_are_preserved(ledger):
    original=ledger.copy(deep=True)
    valid=validate_ledger(ledger)
    assert valid.pm25_prediction.iloc[0]==0
    assert pd.isna(valid.pm25_prediction.iloc[2])
    pd.testing.assert_frame_equal(original,ledger)
    with pytest.raises(ValueError,match='중복'):
        validate_ledger(pd.concat([ledger,ledger.iloc[:1]]))


def test_alignment_and_observed_minus_model_metrics_exclude_mismatched_targets(ledger):
    daily=pd.DataFrame(dict(region=['11110']*3,date=ledger.date,pm25=[0.,14.,7.]))
    result=attach_predictions(daily,ledger.sample(frac=1,random_state=1))
    assert result.prediction_error.iloc[:2].tolist()==[0.,4.]
    assert pd.isna(result.pm25_prediction.iloc[2])
    q=comparison_summary(result)
    assert q['matched_days']==2 and q['expected_days']==3 and q['mae']==2
    assert q['rmse']==pytest.approx(np.sqrt(8)) and q['bias']==2
    assert q['underpredicted_days']==1 and q['overpredicted_days']==0
    assert q['interval_coverage']==.5 and q['imputed_days']==1
    daily.loc[1,'pm25']=13.
    excluded=attach_predictions(daily,ledger)
    assert excluded.prediction_status.iloc[1]=='observed_reference_mismatch'
    assert pd.isna(excluded.pm25_prediction.iloc[1]) and pd.isna(excluded.prediction_error.iloc[1])
    missing=attach_predictions(daily)
    assert comparison_summary(missing)['matched_days']==0
    assert comparison_summary(missing)['mae'] is None


def test_loader_checks_originals_ledger_and_code_before_filtering(tmp_path,ledger):
    data=tmp_path/'predictions.csv';ledger.to_csv(data,index=False)
    source=tmp_path/'observed.bin';source.write_bytes(b'unchanged original')
    code='clicomap/research_validation/normal_context.py'
    metadata=dict(version=1,production_enabled=False,policy_effect_validated=False,
        ledger_sha256=digest(data),inputs={'observed':dict(path=source.name,sha256=digest(source))},
        source_code_sha256={code:code_digest(REPOSITORY/code)},
        folds=[dict(region='11110',test_year=2025),dict(region='11140',test_year=2025)],exclusions=[])
    manifest=tmp_path/'prediction_sources.json';manifest.write_text(json.dumps(metadata),encoding='utf-8')
    def load():
        return load_prediction_replay(tmp_path,['11110'],'2025-01-22','2025-01-23',data_path=data,manifest_path=manifest)
    selected,details=load()
    assert len(selected)==2 and len(details['folds'])==1
    assert selected.pm25_prediction.iloc[0]==10
    source.write_bytes(b'new original')
    with pytest.raises(ValueError,match='현재 관측'):
        load()
    source.write_bytes(b'unchanged original')
    metadata['source_code_sha256'][code]='invalid';manifest.write_text(json.dumps(metadata),encoding='utf-8')
    with pytest.raises(ValueError,match='코드'):
        load()
    metadata['source_code_sha256'][code]=code_digest(REPOSITORY/code);manifest.write_text(json.dumps(metadata),encoding='utf-8')
    data.write_text('changed ledger',encoding='utf-8')
    with pytest.raises(ValueError,match='원장이'):
        load()


def test_packaged_ledger_matches_reviewed_receipt_and_preselected_models():
    metadata=json.loads(MANIFEST.read_text(encoding='utf-8'))
    assert digest(DATA)==metadata['ledger_sha256']
    frame=validate_ledger(pd.read_csv(DATA,dtype={'sgg_code':str},float_precision='round_trip'))
    assert len(frame)==metadata['rows']==11250
    assert frame.pm25_prediction.notna().sum()==metadata['prediction_rows']==10970
    for name,expected in metadata['source_code_sha256'].items():
        assert code_digest(REPOSITORY/name)==expected
    selected=pd.DataFrame([dict(sgg_code=f['region'],prediction_test_year=f['test_year'],
                               chosen=f['selected']['model']) for f in metadata['folds']])
    matched=frame.loc[frame.pm25_prediction.notna()].merge(selected,on=['sgg_code','prediction_test_year'],validate='many_to_one')
    assert matched.prediction_model.eq(matched.chosen).all()
    assert metadata['original_2025_comparison']['matched_days']==3697
    assert max(metadata['original_2025_comparison']['max_abs_difference'].values())==0
