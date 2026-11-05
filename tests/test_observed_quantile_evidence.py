import json
from hashlib import sha256
import shutil
import pandas as pd
import pytest

from clicomap.data_access.paths import REPOSITORY
from clicomap.research_validation.observed_quantile_evidence import load

DIRECTORY=REPOSITORY/'data/observed_quantile/2026-11-04'


def test_all_periods_keep_high_event_cases_even_when_mean_error_improves():
    result=load(DIRECTORY);metrics=result['study']['metrics']
    assert all(m['gases']['mae']<m['pm_only']['mae'] for m in metrics.values())
    assert metrics['2026_May_Oct']['gases_cqr']['high_hits']<metrics['2026_May_Oct']['pm_only_cqr']['high_hits']
    assert {m['gases']['high_n'] for m in metrics.values()}=={1379,901,82}
    assert result['study']['no_model_promotion'] and result['fit']['train_rows']==57845


def test_derived_range_cannot_be_resealed_as_a_new_valid_score(tmp_path):
    target=tmp_path/'quantiles';shutil.copytree(DIRECTORY,target)
    path=target/'paired_forecasts.parquet';frame=pd.read_parquet(path);frame.loc[0,'upper']+=1;frame.to_parquet(path,index=False)
    path2=target/'study.json';study=json.loads(path2.read_text(encoding='utf-8'));study['files'][path.name]=sha256(path.read_bytes()).hexdigest();path2.write_text(json.dumps(study),encoding='utf-8')
    with pytest.raises(ValueError,match='Derived observed quantile replay'):load(target)
