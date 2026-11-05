"""Registered nonlinear quantile costs on the Timestral comparison's exact24 keys."""
import argparse
import os
from pathlib import Path
import sys
import time

import numpy as np
import pandas as pd

ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))
from scripts.research.compare_observed_quantiles import WORK,BUNDLE,REFERENCE,read,save,digest,verify
from scripts.research.compare_pm_autoregressive import WORK as OLD
from scripts.research.compare_timestral_covariates import WORK as TS


def register():
    if (WORK/'runtime_protocol.json').exists():raise FileExistsError('Preserve CPU protocol')
    keys=pd.read_parquet(TS/'query/keys.parquet');take=np.unique(np.linspace(0,len(keys)-1,24,dtype=int))
    save(WORK/'runtime_protocol.json',dict(registered_at=pd.Timestamp.now(tz='UTC').isoformat(),threads=4,repeats=3,warmups=2,replicas=3,seed=71,
        selection='Exactly Timestral covariate study24 evenly indexed canonical query identities, no error-based selection',
        queries=[dict(region=keys.region.iloc[i],date=str(keys.date.iloc[i].date()),timestral_index=int(i)) for i in take],
        timestral_keys_sha256=digest(TS/'query/keys.parquet'),fit_sha256=digest(WORK/'fit.json'),
        scope='Prepared1-row feature frame, three complete q05/q50/q95 predictions; excludes fitting, feature construction, model/data loading, range calibration, LLM and UI'))
    print('Registered exact24-query CPU comparison',flush=True)


def run(replica):
    import joblib
    from threadpoolctl import threadpool_limits
    path=WORK/f'runtime-run-{replica}.json'
    if path.exists():raise FileExistsError('Preserve completed CPU run')
    protocol=read(WORK/'runtime_protocol.json');fit=read(WORK/'fit.json');verify(WORK/'fit.json',protocol['fit_sha256']);old=read(REFERENCE/'fit.json')
    verify(OLD/'models.joblib',old['files']['models.joblib']);verify(WORK/'models.joblib',fit['files']['models.joblib'])
    start=time.perf_counter();models=joblib.load(WORK/'models.joblib');original=joblib.load(OLD/'models.joblib');models['pm_only']={q:original[q] for q in ('q05','q50','q95')};load_seconds=time.perf_counter()-start
    raw=pd.read_parquet(WORK/'raw_query.parquet');keys=raw.loc[raw.variant.eq('pm_only'),['region','date']].reset_index(drop=True)
    query_keys=pd.MultiIndex.from_tuples([(q['region'],pd.Timestamp(q['date'])) for q in protocol['queries']]);positions=pd.MultiIndex.from_frame(keys).get_indexer(query_keys)
    if (positions<0).any():raise ValueError('Unpaired cost query')
    frames={};expected={}
    for name in read(WORK/'protocol.json')['variants']:
        if name=='pm_only':
            verify(OLD/'query_features.parquet',old['files']['query_features.parquet']);frame=pd.read_parquet(OLD/'query_features.parquet')
            loc=pd.MultiIndex.from_frame(frame[['region','date']]).get_indexer(query_keys);columns=old['timing']['feature_columns']
            if (loc<0).any():raise ValueError('Unpaired control features')
            frames[name]=[frame.iloc[[index]][columns].copy() for index in loc]
        else:
            file=WORK/(name+'_query_features.parquet');verify(file,fit['files'][file.name]);frame=pd.read_parquet(file)
            frames[name]=[frame.iloc[[index]].copy() for index in positions]
        expected[name]=raw.loc[raw.variant.eq(name),['q05','q50','q95']].reset_index(drop=True).iloc[positions].to_numpy()
    def forecast(name,index):
        start=time.perf_counter_ns();out=np.maximum(0,np.array([models[name][q].predict(frames[name][index])[0] for q in ('q05','q50','q95')]))
        elapsed=time.perf_counter_ns()-start
        if name=='pm_only':out=np.array([out.min(),out[1],out.max()])
        return elapsed,out
    names=list(frames);requests=[(n,i,r) for r in range(protocol['repeats']) for i in range(24) for n in names];np.random.default_rng(protocol['seed']+replica).shuffle(requests);samples=[]
    with threadpool_limits(limits=protocol['threads']):
        for _ in range(protocol['warmups']):
            for name in names:forecast(name,0)
        for name,index,repeat in requests:
            elapsed,out=forecast(name,index);np.testing.assert_allclose(out,expected[name][index],rtol=1e-10,atol=1e-10)
            samples.append(dict(variant=name,query=index,repeat=repeat,nanoseconds=elapsed,forecast=out.tolist()))
    save(path,dict(pid=os.getpid(),replica=replica,protocol_sha256=digest(WORK/'runtime_protocol.json'),fit_sha256=digest(WORK/'fit.json'),samples=samples,model_load_seconds=load_seconds,producer_sha256=digest(Path(__file__))))
    print('Completed nonlinear CPU run',replica,'samples',len(samples),flush=True)


def summarize():
    runs=[read(WORK/f'runtime-run-{i}.json') for i in range(3)];models={}
    if len({r['pid'] for r in runs})!=3:raise ValueError('Fresh CPU processes required')
    for name in read(WORK/'protocol.json')['variants']:
        values=[s['nanoseconds']/1e6 for r in runs for s in r['samples'] if s['variant']==name]
        if len(values)!=216:raise ValueError('Incomplete cost comparison')
        models[name]=dict(requests=len(values),median_ms=float(np.median(values)),p95_ms=float(np.quantile(values,.95)))
    save(BUNDLE/'runtime_runs.json',runs);(BUNDLE/'runtime_protocol.json').write_bytes((WORK/'runtime_protocol.json').read_bytes())
    save(BUNDLE/'runtime.json',dict(study_sha256=digest(BUNDLE/'study.json'),protocol_sha256=digest(BUNDLE/'runtime_protocol.json'),runtime_runs_sha256=digest(BUNDLE/'runtime_runs.json'),models=models,
        model_load_seconds=[r['model_load_seconds'] for r in runs],scope=read(WORK/'runtime_protocol.json')['scope'],producer_sha256=digest(Path(__file__))))
    print(models,flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('stage',choices=['register','run','summarize']);parser.add_argument('--replica',type=int,choices=[0,1,2]);args=parser.parse_args()
    if args.stage=='run':
        if args.replica is None:parser.error('--replica required')
        run(args.replica)
    else:{'register':register,'summarize':summarize}[args.stage]()
