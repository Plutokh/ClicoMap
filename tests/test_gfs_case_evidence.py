from hashlib import sha256
import json
import shutil
import subprocess

import pytest
from clicomap.data_access.paths import REPOSITORY
from clicomap.research_validation.gfs_case_evidence import load

DIRECTORY=REPOSITORY/'data/gfs_forecast_case/2026-11-04'
DECODER=REPOSITORY/'tmp/planning/gfs72/env/Scripts/python.exe'


def reseal(directory,name):
    path=directory/'collection.json';receipt=json.loads(path.read_text(encoding='utf-8'));receipt['files'][name]=sha256((directory/name).read_bytes()).hexdigest();path.write_text(json.dumps(receipt),encoding='utf-8')


def test_actual_archive_headers_values_and_coarse_proxy_are_not_pm_skill_evidence():
    result=load(DIRECTORY);a=result['audit'];fields=a['daily_forecast']['fields']
    assert a['samples']==60 and a['grib_bytes']==9069071 and a['native_unit_fallback_samples']==10
    assert a['independent_binary_headers_replayed'] and a['archive_objects_modified_before_cutoff']
    assert not a['operational_availability_certified'] and not a['pm_prediction_skill_evaluated'] and a['no_model_promotion']
    assert a['grid_distances_km']['1p00']>48 and a['grid_distances_km']['0p25']<8
    assert fields['pblh_m']['minimum']>0 and fields['pblh_m']['maximum']>fields['pblh_m']['mean']
    assert not a['daily_forecast']['observed']


def test_resealed_converted_forecast_is_rejected_against_native_metadata(tmp_path):
    target=tmp_path/'forecast';shutil.copytree(DIRECTORY,target)
    path=target/'decoded.json';data=json.loads(path.read_text(encoding='utf-8'));data['records'][0]['value']+=1;path.write_text(json.dumps(data),encoding='utf-8');reseal(target,'decoded.json')
    with pytest.raises(ValueError,match='physical conversion replay'):load(target)


def test_resealed_decoded_parameter_is_rejected_by_independent_raw_binary_header(tmp_path):
    target=tmp_path/'forecast';shutil.copytree(DIRECTORY,target)
    path=target/'decoded.json';data=json.loads(path.read_text(encoding='utf-8'));data['records'][0]['metadata']['parameterNumber']=2;path.write_text(json.dumps(data),encoding='utf-8');reseal(target,'decoded.json')
    with pytest.raises(ValueError,match='Independent binary'):load(target)


@pytest.mark.skipif(not DECODER.exists(),reason='Optional full numerical GRIB replay requires the isolated ecCodes research environment')
def test_full_raw_grib_values_replay_with_pinned_official_decoder():
    result=subprocess.run([str(DECODER),'scripts/research/collect_gfs_forecast_case.py','verify'],cwd=REPOSITORY,text=True,encoding='utf-8',capture_output=True,timeout=30)
    assert result.returncode==0,result.stderr
    assert 'PASS 60' in result.stdout
