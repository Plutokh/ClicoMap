from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import shutil

import numpy as np
import pandas as pd
import pytest

from clicomap.research_validation.forecast_runtime import statistical_forecast,summarize,validate_replay,load


@pytest.mark.parametrize('tail',[False,True])
def test_full_history_ewma_retains_gap_weights_and_is_not_truncated_to_96(tail):
    values=np.arange(140,dtype=float);values[3::4]=np.nan
    if tail:values[-1]=np.nan
    expected=pd.Series(values).ewm(alpha=.3,min_periods=1).mean().iloc[-1]
    actual=statistical_forecast('ewma',values,10)
    assert actual[1]==pytest.approx(expected)
    np.testing.assert_allclose(actual,[max(0,expected-10),expected,expected+10])


def test_statistical_weekly_missing_falls_back_to_prior_and_lower_clips_at_zero():
    values=np.arange(100,dtype=float);values[-7]=np.nan;values[-1]=2
    np.testing.assert_array_equal(statistical_forecast('weekly',values,8),[0,2,10])
    np.testing.assert_array_equal(statistical_forecast('persistence',values,8),[0,2,10])


def fixture():
    protocol=dict(version='pm_single_query_runtime_v1',performance_only=True,no_model_promotion=True,
        execution_order=['stats','28m','5m']*3,queries=2,repeats=2,fresh_processes_per_family=3,
        source_study_sha256='source',models={k:dict(weights_sha=k,config_sha=k,model_revision=k) for k in ('28m','5m')})
    runs=[]
    for pid,family in enumerate(protocol['execution_order']):
        names=['persistence','weekly','ewma'] if family=='stats' else ['timestral_'+family]
        runs.append(dict(family=family,run=pid//3,pid=pid,protocol_sha256='protocol',source_study_sha256='source',
            dependency_setup_seconds=1.,process_wall_seconds=10.,model_load_seconds=None if family=='stats' else .2,
            metadata={} if family=='stats' else dict(weights_sha256=family,config_sha256=family,weights_revision=family,weights_bytes=100),
            cold=[dict(model=k,nanoseconds=100,forecast=[1.,2.,3.]) for k in names],samples=[dict(model=k,query=i,repeat=j,nanoseconds=100+i+j,forecast=[1.,2.,3.]) for k in names for i in range(2) for j in range(2)]))
    return protocol,runs


def test_cost_summary_replays_all_processes_and_paired_samples():
    p,r=fixture();out=summarize(p,r,'protocol')
    assert len(out)==5 and out['timestral_28m']['requests']==12
    assert out['ewma']['model_load_seconds']==[None]*3
    assert out['weekly']['median_ms']==pytest.approx(.000101)


@pytest.mark.parametrize('problem',['duplicate_request','missing_process','wrong_weights','zero_timer','same_process','changed_protocol','bad_first'])
def test_incomplete_or_mutated_runtime_evidence_is_rejected(problem):
    p,r=fixture()
    if problem=='duplicate_request':r[0]['samples'][1]=deepcopy(r[0]['samples'][0])
    elif problem=='missing_process':r.pop()
    elif problem=='wrong_weights':r[1]['metadata']['weights_sha256']='other'
    elif problem=='zero_timer':r[0]['samples'][0]['nanoseconds']=0
    elif problem=='same_process':r[1]['pid']=r[0]['pid']
    elif problem=='changed_protocol':r[0]['protocol_sha256']='other'
    else:r[0]['cold'][0]['nanoseconds']=0
    with pytest.raises(ValueError):summarize(p,r,'protocol')


def test_runtime_quantiles_are_checked_against_frozen_forecasts_not_only_flags():
    _,runs=fixture();queries=[dict(region='11110',date='2026-05-01'),dict(region='11110',date='2026-05-02')]
    ledger=pd.DataFrame([dict(region=q['region'],date=pd.Timestamp(q['date']),model=m,lower=1.,predicted=2.,upper=3.) for q in queries for m in ['persistence','weekly','ewma','timestral_28m','timestral_5m']])
    assert validate_replay(runs,queries,ledger)['replayed']
    runs[0]['samples'][0]['forecast'][1]=2.5
    with pytest.raises(ValueError):validate_replay(runs,queries,ledger)


def test_real_receipt_replays_and_rehashed_forecast_corruption_still_fails(tmp_path):
    root=Path(__file__).resolve().parents[1]
    directory=root/'data/forecast_runtime/2026-11-04'
    source=root/'data/pm_only_seasons/2026-11-04'
    study_hash=sha256((source/'study.json').read_bytes()).hexdigest()
    ledger=pd.read_parquet(source/'paired_forecasts.parquet')
    assert load(directory,study_hash,ledger)['result']['replay']['replayed']
    for path in directory.glob('*.json'):shutil.copyfile(path,tmp_path/path.name)
    shutil.copytree(directory/'inputs',tmp_path/'inputs')
    runs=json.loads((tmp_path/'runs.json').read_text('utf-8'))
    runs[0]['samples'][0]['forecast'][1]+=.1
    (tmp_path/'runs.json').write_text(json.dumps(runs),encoding='utf-8')
    result=json.loads((tmp_path/'benchmark.json').read_text('utf-8'))
    result['files']['runs.json']=sha256((tmp_path/'runs.json').read_bytes()).hexdigest()
    (tmp_path/'benchmark.json').write_text(json.dumps(result),encoding='utf-8')
    with pytest.raises(ValueError,match='outputs differ'):load(tmp_path,study_hash,ledger)


def test_portable_input_snapshot_reproduces_all_statistical_queries_and_context_suffixes():
    root=Path(__file__).resolve().parents[1]
    directory=root/'data/forecast_runtime/2026-11-04'
    ledger=pd.read_parquet(root/'data/pm_only_seasons/2026-11-04/paired_forecasts.parquet').set_index(['region','date','model'])
    queries=json.loads((directory/'inputs/queries.json').read_text('utf-8'))
    contexts=np.load(directory/'inputs/contexts.npy');radii=np.load(directory/'inputs/radii.npy')
    with np.load(directory/'inputs/prefixes.npz') as archive:
        for i,q in enumerate(queries):
            prefix=archive['q'+str(i)]
            np.testing.assert_allclose(prefix[-96:],contexts[i],rtol=1e-6,equal_nan=True)
            for j,model in enumerate(('persistence','weekly','ewma')):
                expected=ledger.loc[(q['region'],pd.Timestamp(q['date']),model),['lower','predicted','upper']].to_numpy(float)
                np.testing.assert_allclose(statistical_forecast(model,prefix,radii[i,j]),expected,rtol=1e-12,atol=1e-12)


def test_first_prediction_is_replayed_too():
    _,runs=fixture();queries=[dict(region='11110',date='2026-05-01'),dict(region='11110',date='2026-05-02')]
    ledger=pd.DataFrame([dict(region=q['region'],date=pd.Timestamp(q['date']),model=m,lower=1.,predicted=2.,upper=3.) for q in queries for m in ['persistence','weekly','ewma','timestral_28m','timestral_5m']])
    runs[1]['cold'][0]['forecast'][1]=2.5
    with pytest.raises(ValueError,match='outputs differ'):validate_replay(runs,queries,ledger)
