import numpy as np
import pytest
from clicomap.data_access.paths import REPOSITORY
from clicomap.research_validation.covariate_input_audit import verify_prepared

DIRECTORY=REPOSITORY/'tmp/planning/covariates70'
pytestmark=pytest.mark.skipif(not (DIRECTORY/'preparation.json').exists(),reason='Optional full input replay requires locally prepared research arrays')


def test_all_actual_model_windows_match_independently_indexed_observation_days():
    result=verify_prepared(DIRECTORY,REPOSITORY)
    assert result['all_prepared_values_replayed'] and result['target_and_future_excluded']
    assert result['splits']['query']['rows']==16274
    assert result['splits']['query']['covariate_values']==32808384
    assert not result['publication_times_verified']


def test_wrong_covariate_value_is_rejected_independently_of_file_receipts(monkeypatch):
    original=np.load
    def changed(path,*args,**kwargs):
        values=original(path,*args,**kwargs)
        if path.name=='weather_cov.npy' and path.parent.name=='calibration':
            values=np.array(values,copy=True);values[0,0,-1]+=10
        return values
    monkeypatch.setattr(np,'load',changed)
    with pytest.raises(ValueError,match='source-day input audit'):verify_prepared(DIRECTORY,REPOSITORY)
