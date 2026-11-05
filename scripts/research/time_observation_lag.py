"""Separated prepared-inference cost; do not run simultaneously with model jobs."""
import argparse
import sys
from pathlib import Path
from time import perf_counter
import numpy as np

ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))
from scripts.research.compare_observation_lag import DIRECTORY,WORK,preparation,digest,read,save,verify


def measure(call,indices,p):
    for _ in range(p['warmups']):
        call(indices)
        for i in indices:call([int(i)])
    single=[];batch=[]
    for _ in range(p['repeats']):
        for i in indices:
            start=perf_counter();call([int(i)]);single.append((perf_counter()-start)*1000)
        start=perf_counter();call(indices);batch.append((perf_counter()-start)*1000)
    return dict(single_median_ms=float(np.median(single)),single_p95_ms=float(np.quantile(single,.95)),batch_median_ms=float(np.median(batch)),
        batch_size=len(indices),single_samples_ms=single,batch_samples_ms=batch)


def run(family):
    p,prep=preparation();cost=p['cost'];n=prep['retained_keys'];indices=np.linspace(0,n-1,cost['queries'],dtype=int)
    target=DIRECTORY/('timing-'+family+'.json')
    if target.exists():raise FileExistsError('Preserve measured costs')
    records=[]
    if family=='cheap':
        import pandas as pd
        import joblib
        from threadpoolctl import threadpool_limits
        fit=read(WORK/'fit.json');verify(WORK/'models.joblib',fit['files']['models.joblib']);models=joblib.load(WORK/'models.joblib');keys=pd.read_parquet(WORK/'keys.parquet')
        with threadpool_limits(limits=cost['threads']):
            for h in p['horizons']:
                x=pd.read_parquet(WORK/f'features_h{h}.parquet');ridge_cols=[c for c in x if c!='region_index']
                def predict(ids,model):
                    selected=x.iloc[ids]
                    if model=='hgb_pm':return np.column_stack([models[f'h{h}_{q}'].predict(selected) for q in ('q05','q50','q95')])
                    if model=='persistence':return selected.lag_1.to_numpy()
                    return np.asarray([models[f'h{h}_ridge_{keys.iloc[i].region}'].predict(x.iloc[[i]][ridge_cols])[0] for i in ids])
                for model in ('persistence','ridge_pm','hgb_pm'):
                    records.append(dict(horizon=h,model=model,**measure(lambda ids:predict(ids,model),indices,cost)))
    else:
        from importlib.metadata import distribution
        import torch
        from timestral import TimestralForecaster
        from scripts.research.adapt_timestral_pm25 import MODEL,read_distribution
        from clicomap.research_validation.observation_lag import target_quantiles
        verify(MODEL/'model.safetensors',p['timestral']['weights_sha256'])
        if read_distribution(distribution('timestral'))!=p['timestral']['source']:raise ValueError('Pinned source differs')
        torch.set_num_threads(cost['threads']);torch.set_num_interop_threads(1)
        engine=TimestralForecaster.from_pretrained(str(MODEL),device='cpu',local_files_only=True)
        for h in p['horizons']:
            x=np.load(WORK/f'contexts_h{h}.npy',mmap_mode='r')
            def predict(ids):return target_quantiles(engine.forecast(np.array(x[ids],copy=True),prediction_length=h).quantiles.cpu().numpy(),engine.quantile_levels,h)
            records.append(dict(horizon=h,model='timestral_pm',**measure(predict,indices,cost)))
    save(target,dict(protocol_sha256=digest(DIRECTORY/'protocol.json'),preparation_sha256=digest(WORK/'preparation.json'),producer_sha256=digest(__file__),
        scope=cost['scope'],threads=cost['threads'],indices=indices.tolist(),records=records))
    print([{k:v for k,v in r.items() if not k.endswith('_ms') or not isinstance(v,list)} for r in records],flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('family',choices=['cheap','timestral']);run(p.parse_args().family)
