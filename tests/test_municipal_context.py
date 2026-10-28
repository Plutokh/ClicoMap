from copy import deepcopy
import math
import pandas as pd
import pytest

from clicomap.planning.municipal_context import build,validate,unavailable
from clicomap.planning.documents import fingerprint
from clicomap.data_access.municipal_context import load_context
from clicomap.data_access.paths import DataPaths
from municipal_support import daily,context


def test_monthly_context_keeps_real_zero_and_gaps_excludes_filled_or_nonobserved():
    doc=context();months={m['month']:m for m in doc['monthly']}
    assert months['2023-01']['pm25']==10 and months['2023-01']['valid_days']==2
    assert months['2023-01']['coverage']==pytest.approx(2/31)
    assert months['2023-02']['pm25'] is None and months['2024-01']['pm25'] is None
    assert months['2024-02']['expected_days']==29 and months['2024-02']['source_days']==0
    assert doc['snapshot'][0]['pm25']==0
    assert doc['policy_effect'] is False and validate(doc)==doc
    assert doc['source']['basis']=='Synthetic test only'


def test_invalid_values_flags_duplicate_dates_and_scope_are_not_silently_filled():
    frame=daily()
    for value in (math.inf,-1,True):
        changed=frame.copy();changed['pm25']=changed.pm25.astype(object);changed.loc[0,'pm25']=value
        result=build(changed,'11680',{})
        assert result['snapshot'][0]['pm25'] is None
    changed=frame.copy();changed['is_real']='True'
    assert build(changed,'11680',{})['available'] is False
    with pytest.raises(ValueError,match='중복'):build(pd.concat([frame,frame.iloc[:1]]),'11680',{})
    assert not build(frame,'31140',{})['available']
    assert not build(frame.drop(columns='is_real'),'11680',{})['available']
    assert validate(unavailable('11680','No file'))['monthly']==[]


def test_resealed_monthly_edit_and_cross_region_fail_semantic_replay():
    doc=deepcopy(context());doc['monthly'][0]['pm25']=1000
    doc.pop('seal');doc['seal']=fingerprint(doc)
    with pytest.raises(ValueError,match='집계'):validate(doc)
    with pytest.raises(ValueError,match='지역'):validate(context(),'31140')


def test_valid_station_count_is_distinct_from_all_reporting_stations():
    frame=daily();frame['reporting_stations']=2
    doc=build(frame,'11680',{})
    assert doc['monthly'][0]['station_min']==1 and doc['monthly'][0]['reporting_min']==2
    frame.loc[0,'station_count']=3
    with pytest.raises(ValueError,match='보고 측정소'):build(frame,'11680',{})


def test_loader_uses_explicit_read_only_paths_and_fails_closed_without_source_flags(tmp_path):
    data=tmp_path/'inputs';processed=data/'processed';processed.mkdir(parents=True)
    paths=DataPaths(data,tmp_path/'outputs')
    assert not load_context('11680',paths)['available']
    path=processed/'pm25_sgg_daily.parquet';daily().to_parquet(path,index=False)
    before=path.read_bytes()
    loaded=load_context('11680',paths)
    from hashlib import sha256
    assert loaded['source']['sha256']==sha256(before).hexdigest()
    assert loaded['monthly']==context()['monthly'] and path.read_bytes()==before
    assert not (tmp_path/'outputs').exists()
    daily().drop(columns='is_interpolated').to_parquet(path,index=False)
    assert not load_context('11680',paths)['available']
