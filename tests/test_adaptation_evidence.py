from hashlib import sha256
import json
from pathlib import Path
import shutil

import pandas as pd
import pytest

from clicomap.data_access.paths import REPOSITORY
from clicomap.research_validation.adaptation_evidence import load

SOURCE=REPOSITORY/'data/timestral_adaptation/2026-11-04'


@pytest.fixture
def bundle(tmp_path):
    target=tmp_path/'adaptation';shutil.copytree(SOURCE,target);return target


def save(path,value):path.write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf-8')
def read(path):return json.loads(path.read_text(encoding='utf-8'))


def test_actual_fit_selection_derived_ranges_and_full_inference_cost_replay():
    result=load(SOURCE)
    assert result['training']['recipes']['natural']['selected_step']==400
    assert result['training']['recipes']['high3']['selected_step']==0
    assert result['study']['no_model_promotion']
    assert all(m['requests']==216 for m in result['runtime']['models'].values())
    tail=next(r for r in result['tails']['metrics'] if r['model']=='fixed_natural' and r['threshold']=='35' and r['period']=='2026_May_Oct')
    assert (tail['event_cases'],tail['event_dates'],tail['interval_hits'])==(25,1,0)


def test_forged_score_claim_cannot_be_displayed(bundle):
    study=read(bundle/'study.json');study['metrics']['2025']['fixed_natural']['high_hits']+=100
    save(bundle/'study.json',study)
    with pytest.raises(ValueError,match='scores differ'):load(bundle)


def test_rehashing_a_wrong_calibration_still_fails_numerical_replay(bundle):
    path=bundle/'calibration.csv';rows=pd.read_csv(path,dtype={'region':str});rows.loc[0,'padding']+=5;rows.to_csv(path,index=False)
    study=read(bundle/'study.json');study['files']['calibration.csv']=sha256(path.read_bytes()).hexdigest();save(bundle/'study.json',study)
    with pytest.raises(ValueError,match='Calibration padding'):load(bundle)


def test_runtime_hash_update_cannot_hide_wrong_full_model_outputs(bundle):
    path=bundle/'runtime_runs.json';runs=read(path);runs[0]['samples'][0]['forecast'][0]+=50;save(path,runs)
    runtime=read(bundle/'runtime.json');runtime['files']['runtime_runs.json']=sha256(path.read_bytes()).hexdigest();save(bundle/'runtime.json',runtime)
    with pytest.raises(ValueError,match='Full inference replay'):load(bundle)


def test_event_counts_are_recomputed_from_dates_not_only_trusted_from_json(bundle):
    tails=read(bundle/'tail_diagnostics.json');tails['metrics'][0]['event_dates']+=5;save(bundle/'tail_diagnostics.json',tails)
    with pytest.raises(ValueError,match='High-event diagnostics'):load(bundle)


def test_missed_citywide_rise_matches_original_pm25_response_and_prior_day():
    from scripts.research.collect_seoul_daily_holdout import normalize
    source=REPOSITORY/'data/seoul_daily_holdout/2026-11-04'
    receipt=read(source/'2026-05.receipt.json');content=(source/'2026-05.raw.json').read_bytes()
    assert sha256(content).hexdigest()==receipt['sha256'] and receipt['request']['pollutantType']=='pm25'
    mapping=read(source/'collection.json')['station_map'];raw=pd.DataFrame(normalize(json.loads(content),2026,5,mapping))
    target=raw.loc[raw.date.eq('2026-05-02'),['sgg_code','pm25']].set_index('sgg_code').pm25
    previous=raw.loc[raw.date.eq('2026-05-01'),['sgg_code','pm25']].set_index('sgg_code').pm25
    query=pd.read_parquet(SOURCE/'raw_quantiles.parquet')
    event=query.loc[query.split.eq('query')&query.recipe.eq('original')&query.date.eq('2026-05-02')].set_index('region')
    assert len(event)==25 and event.observed.eq(target.reindex(event.index)).all()
    assert event.previous.eq(previous.reindex(event.index)).all()
