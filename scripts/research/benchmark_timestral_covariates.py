"""Interleaved full-model CPU cost, with output replay for every timed query."""
import argparse
import os
from pathlib import Path
import sys
import time

import numpy as np

ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))
from scripts.research.compare_timestral_covariates import WORK,BUNDLE,read,save,digest,verify,setup


def run(replica):
    path=WORK/f'runtime-run-{replica}.json'
    if path.exists():raise FileExistsError('Preserve completed CPU run')
    started=time.perf_counter();protocol,prep,engine=setup();load_seconds=time.perf_counter()-started
    prediction=read(WORK/'prediction.json');verify(WORK/'preparation.json',prediction['preparation_sha256'])
    config=protocol['runtime'];names=list(protocol['variants']);x=np.load(WORK/'query/pm.npy',mmap_mode='r');verify(WORK/'query/pm.npy',prep['files']['query/pm.npy'])
    take=np.unique(np.linspace(0,len(x)-1,config['queries'],dtype=int));cov={};expected={}
    for name in names:
        if protocol['variants'][name]['fields']:
            file=WORK/'query'/(name+'_cov.npy');verify(file,prep['files']['query/'+file.name]);cov[name]=np.load(file,mmap_mode='r')
        else:cov[name]=None
        file=WORK/'query'/(name+'_quantiles.npy');verify(file,prediction['variants'][name]['files']['query/'+file.name]);expected[name]=np.load(file,mmap_mode='r')
    def forecast(name,index):
        pm=np.array(x[index:index+1],copy=True);c=np.array(cov[name][index:index+1],copy=True) if cov[name] is not None else None
        start=time.perf_counter_ns();out=engine.forecast(pm,prediction_length=1,past_covariates=c).quantiles[:,0,0,:].cpu().numpy()
        elapsed=time.perf_counter_ns()-start
        return elapsed,out[0]
    for _ in range(config['warmups']):
        for name in names:forecast(name,int(take[0]))
    requests=[(name,int(index),repeat) for repeat in range(config['repeats']) for index in take for name in names]
    rng=np.random.default_rng(config['seed']+replica);rng.shuffle(requests);samples=[];levels=prep['levels'];ids=[levels.index(q) for q in (.05,.5,.95)]
    for name,index,repeat in requests:
        elapsed,out=forecast(name,index);np.testing.assert_allclose(out,expected[name][index],rtol=2e-5,atol=2e-4)
        samples.append(dict(variant=name,index=index,repeat=repeat,nanoseconds=elapsed,forecast=out[ids].tolist()))
    save(path,dict(pid=os.getpid(),replica=replica,protocol_sha256=digest(WORK/'protocol.json'),prediction_sha256=digest(WORK/'prediction.json'),
        preparation_sha256=digest(WORK/'preparation.json'),query_indices=take.tolist(),samples=samples,model_load_seconds=load_seconds,
        producer_sha256=digest(Path(__file__)),scope=config['scope']))
    print('Completed fresh CPU run',replica,'samples',len(samples),'load_seconds',round(load_seconds,3),flush=True)


def summarize():
    protocol=read(WORK/'protocol.json');runs=[read(WORK/f'runtime-run-{i}.json') for i in range(3)]
    if len({run['pid'] for run in runs})!=3:raise ValueError('Three fresh processes required')
    models={}
    for name in protocol['variants']:
        values=[s['nanoseconds']/1e6 for run in runs for s in run['samples'] if s['variant']==name]
        if len(values)!=216:raise ValueError('Missing repeated CPU queries')
        models[name]=dict(requests=len(values),median_ms=float(np.median(values)),p95_ms=float(np.quantile(values,.95)))
    save(BUNDLE/'runtime_runs.json',runs)
    save(BUNDLE/'runtime.json',dict(protocol_sha256=digest(WORK/'protocol.json'),prediction_sha256=digest(WORK/'prediction.json'),study_sha256=digest(BUNDLE/'study.json'),
        runtime_runs_sha256=digest(BUNDLE/'runtime_runs.json'),models=models,model_load_seconds=[r['model_load_seconds'] for r in runs],
        scope=protocol['runtime']['scope'],producer_sha256=digest(Path(__file__))))
    print(models,flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('stage',choices=['run','summarize']);parser.add_argument('--replica',type=int,choices=[0,1,2]);args=parser.parse_args()
    if args.stage=='run':
        if args.replica is None:parser.error('--replica required')
        run(args.replica)
    else:summarize()
