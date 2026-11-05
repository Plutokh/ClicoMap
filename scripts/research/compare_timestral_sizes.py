"""Paired size comparison, keeping the same validated input windows and weights."""
import argparse
import json
from pathlib import Path
import sys

import numpy as np

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from scripts.research.compare_timestral_pm25 import infer,digest,interval_score,verify

WORK=ROOT/'tmp/planning/size60'


def inference():
    infer(WORK,ROOT/'tmp/planning/candidates59/model-5m',6,128,
        weights_sha='7ace108c4987e7f2a99a75a445240019d1d31c2117139d1bd05ffdfd25aca738',
        config_sha='b5f27f61513f8fd1a3aa996f3720d3679cb40bce5bcb08eb3dc320ce726e7c2f',
        model_revision='bdd20cfc15a3fea0e4cb5ccef37f8d3ca7aa335f')


def score():
    import pandas as pd
    from scripts.research.validate_timestral_hybrid import combine
    run=json.loads((WORK/'run.json').read_text(encoding='utf-8'))
    for name,key in [('forecasts.npy','forecast_sha256'),('pairs.parquet','keys_sha256'),('contexts.npy','input_sha256')]:
        verify(WORK/name,run[key])
    query=pd.read_parquet(WORK/'pairs.parquet')
    q=np.load(WORK/'forecasts.npy')
    query[['q05','q50','q95']]=q
    native=pd.read_parquet(ROOT/'data/timestral_hybrid/2026-11-03/forecast_days.parquet')
    pd.testing.assert_frame_equal(query[['region','date','center']],native[['region','date','center']])
    query['lower_5m'],query['upper_5m']=combine(query.center,q)
    query['lower_28m'],query['upper_28m']=native.hybrid_lower,native.hybrid_upper
    test=query.loc[query.observed.notna() & query.date.lt('2026-05-01')]
    rows=[]
    for model in ['5m','28m']:
        for region,part in test.groupby('region'):
            high=part.observed.gt(part.training_p80)
            lo,hi=part['lower_'+model],part['upper_'+model]
            hit=part.observed.between(lo,hi)
            rows.append(dict(model=model,region=region,n=len(part),high_coverage=hit[high].mean(),
                coverage=hit.mean(),width=(hi-lo).mean(),interval_score=interval_score(part.observed,lo,hi).mean()))
    metrics=pd.DataFrame(rows)
    result={name:dict(coverage=part.coverage.median(),high_coverage=part.high_coverage.median(),
             width=part.width.mean(),interval_score=part.interval_score.mean()) for name,part in metrics.groupby('model')}
    result['run_5m']=run
    result['run_28m']=json.loads((ROOT/'tmp/planning/hybrid58/run.json').read_text(encoding='utf-8'))
    (WORK/'comparison.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
    metrics.to_csv(WORK/'regional_metrics.csv',index=False)
    query.to_parquet(WORK/'forecasts.parquet',index=False)
    print(json.dumps(result,indent=2))


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('stage',choices=['infer','score'])
    if parser.parse_args().stage=='infer':inference()
    else:score()
