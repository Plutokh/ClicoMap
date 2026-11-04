from hashlib import sha256
import json
import shutil

import pandas as pd
import pytest

from clicomap.data_access.paths import REPOSITORY
from clicomap.research_validation.covariate_evidence import load

DIRECTORY=REPOSITORY/'data/timestral_covariates/2026-11-04'


def test_collected_covariate_forecasts_replay_all_derived_intervals_and_metrics():
    result=load(DIRECTORY)
    assert result['study']['no_model_promotion'] and not result['study']['publication_times_verified']
    assert set(result['study']['metrics'])=={'2025','2026_Jan_Apr','2026_May_Oct'}
    for models in result['study']['metrics'].values():
        assert len(models)==20
        assert models['fixed_combined']['mae']==models['fixed_pm_only']['mae']
    assert all(value['requests']==216 for value in result['runtime']['models'].values())


def test_resealing_forecast_hash_does_not_admit_changed_derived_values(tmp_path):
    target=tmp_path/'covariates';shutil.copytree(DIRECTORY,target)
    path=target/'paired_forecasts.parquet';frame=pd.read_parquet(path);index=frame.index[frame.model.eq('fixed_combined')][0]
    frame.loc[index,'upper']+=.25;frame.to_parquet(path,index=False)
    study=json.loads((target/'study.json').read_text(encoding='utf-8'));study['files'][path.name]=sha256(path.read_bytes()).hexdigest()
    (target/'study.json').write_text(json.dumps(study),encoding='utf-8')
    with pytest.raises(ValueError,match='derived interval replay'):load(target)


def test_runtime_duration_cannot_change_with_only_a_new_receipt_hash(tmp_path):
    target=tmp_path/'covariates';shutil.copytree(DIRECTORY,target)
    path=target/'runtime_runs.json';runs=json.loads(path.read_text(encoding='utf-8'));runs[0]['samples'][0]['nanoseconds']*=100000
    path.write_text(json.dumps(runs),encoding='utf-8')
    path2=target/'runtime.json';runtime=json.loads(path2.read_text(encoding='utf-8'));runtime['runtime_runs_sha256']=sha256(path.read_bytes()).hexdigest();path2.write_text(json.dumps(runtime),encoding='utf-8')
    with pytest.raises(ValueError,match='runtime summary'):load(target)
