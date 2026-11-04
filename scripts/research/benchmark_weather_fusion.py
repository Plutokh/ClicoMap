"""Prepared-model latency, separate from collection, input audit, LLM and UI."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys
import time

import numpy as np

ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))
DIRECTORY=ROOT/'data/weather_fusion/2026-11-05';WORK=ROOT/'tmp/planning/weather_fusion80'


def digest(path):return sha256(Path(path).read_bytes()).hexdigest()
def read(path):return json.loads(Path(path).read_text(encoding='utf-8'))


def run(family):
    p=read(DIRECTORY/'protocol.json');prep=read(WORK/'pm_preparation.json');runs=[];split_rows={};groups={}
    for split in p['evaluation']['periods']:
        identities=read(WORK/split/'identity.json');split_rows[split]=identities
        for i,row in enumerate(identities):groups.setdefault(row['date'],[]).append((split,i,row['region']))
    dates=sorted(groups);chosen=[dates[i] for i in np.unique(np.linspace(0,len(dates)-1,p['cost']['queries'],dtype=int))]
    if family=='native':
        import torch
        from importlib.metadata import distribution
        from timestral import TimestralForecaster
        from scripts.research.adapt_timestral_pm25 import MODEL,read_distribution
        if read_distribution(distribution('timestral'))!=p['timestral']['source'] or digest(MODEL/'model.safetensors')!=p['timestral']['weights_sha256']:raise ValueError('Expected frozen checkpoint')
        torch.set_num_threads(p['cost']['threads']);torch.set_num_interop_threads(1)
        engine=TimestralForecaster.from_pretrained(str(MODEL),device='cpu',local_files_only=True)
    for variant,spec in p['models'].items():
        native=spec['family']=='frozen_Timestral28M'
        if native!=(family=='native'):continue
        if variant=='persistence':continue
        prediction=read(WORK/(variant+'_prediction.json'));arrays={};expected={}
        for split in p['evaluation']['periods']:
            path=WORK/split/(variant+'_quantiles.npy')
            if digest(path)!=prediction['files'][split+'/'+path.name]:raise ValueError('Expected inference output changed')
            expected[split]=np.load(path)
        if native:
            for split in p['evaluation']['periods']:
                arrays[split]=(np.load(WORK/split/'pm.npy'),np.load(WORK/split/(variant+'.npy')) if spec['weather'] else None)
        else:
            import joblib
            from threadpoolctl import threadpool_limits
            from scripts.research.fit_weather_fusion import feature_frame
            fit=read(WORK/(variant+'_fit.json'));path=WORK/'models'/(variant+'.joblib')
            if digest(path)!=fit['model_sha256']:raise ValueError('Trained model changed')
            models=joblib.load(path);weather=read(WORK/'weather_preparation.json') if spec['weather'] else None
            for split in p['evaluation']['periods']:arrays[split]=feature_frame(split,spec,prep,weather)
        for day in chosen:
            group=groups[day]
            for mode in ('date_cohort','one_district'):
                take=group if mode=='date_cohort' else group[:1];split=take[0][0];indices=[i for _,i,_ in take]
                if native:
                    x,known=arrays[split];x=np.array(x[indices],copy=True);known=None if known is None else np.array(known[indices],copy=True)
                    def call():return engine.forecast(x,prediction_length=1,known_covariates=known).quantiles[:,0,0,:].cpu().numpy()
                else:
                    x=arrays[split].iloc[indices]
                    def call():
                        with threadpool_limits(limits=p['cost']['threads']):out=[np.maximum(0,m.predict(x)) for m in models]
                        return np.column_stack(out if len(out)==3 else out*3)
                for _ in range(p['cost']['warmups']):result=call()
                difference=float(abs(result-expected[split][indices]).max())
                if not np.allclose(result,expected[split][indices],atol=2e-5,rtol=2e-5):raise ValueError('Benchmark output differs from scored inference')
                for repeat in range(p['cost']['repeats']):
                    start=time.perf_counter();call();ms=(time.perf_counter()-start)*1000
                    runs.append(dict(model=variant,date=day,mode=mode,rows=len(indices),repeat=repeat,ms=ms,replay_max_difference=difference))
        print('Benchmarked',variant,'prepared inputs',flush=True)
    summary=[]
    for model in sorted({r['model'] for r in runs}):
        for mode in ('date_cohort','one_district'):
            values=[r['ms'] for r in runs if r['model']==model and r['mode']==mode]
            summary.append(dict(model=model,mode=mode,n=len(values),median_ms=float(np.median(values)),p95_ms=float(np.quantile(values,.95))))
    result=dict(protocol_sha256=digest(DIRECTORY/'protocol.json'),family=family,threads=p['cost']['threads'],runs=runs,summary=summary,
        producer_sha256=digest(Path(__file__)),scope=p['cost'],one_district='First code among paired districts on each selected date; additional prepared-input diagnostic, not user-perceived latency')
    with (DIRECTORY/('runtime_'+family+'.json')).open('x',encoding='utf-8',newline='\n') as f:json.dump(result,f,ensure_ascii=False,indent=2,allow_nan=False);f.write('\n')


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--family',choices=['native','cheap'],required=True);args=parser.parse_args();run(args.family)
