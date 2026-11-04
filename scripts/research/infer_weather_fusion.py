"""Frozen offline Timestral controls/known-weather forecasts; never reads targets."""
import argparse
from hashlib import sha256
from importlib.metadata import distribution
import json
from pathlib import Path
import sys
import time

import numpy as np

ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))
from scripts.research.adapt_timestral_pm25 import MODEL,read_distribution

DIRECTORY=ROOT/'data/weather_fusion/2026-11-05';WORK=ROOT/'tmp/planning/weather_fusion80'


def digest(path):return sha256(Path(path).read_bytes()).hexdigest()
def read(path):return json.loads(Path(path).read_text(encoding='utf-8'))
def save(path,value):
    with path.open('x',encoding='utf-8',newline='\n') as f:json.dump(value,f,ensure_ascii=False,indent=2,allow_nan=False);f.write('\n')


def run(variant):
    import torch
    from timestral import TimestralForecaster
    p=read(DIRECTORY/'protocol.json');spec=p['models'][variant];prep=read(WORK/'pm_preparation.json')
    if spec['family']!='frozen_Timestral28M':raise ValueError('Registered native Timestral variant required')
    receipt=WORK/(variant+'_prediction.json')
    if receipt.exists():raise FileExistsError('Preserve successful frozen-model inference')
    if prep['protocol_sha256']!=digest(DIRECTORY/'protocol.json') or read_distribution(distribution('timestral'))!=p['timestral']['source']:raise ValueError('Expected registered model/preparation')
    if digest(MODEL/'model.safetensors')!=p['timestral']['weights_sha256'] or digest(MODEL/'config.json')!=p['timestral']['config_sha256']:raise ValueError('Frozen checkpoint changed')
    weather=read(WORK/'weather_preparation.json') if spec['weather'] else None
    if weather and (weather['pm_preparation_sha256']!=digest(WORK/'pm_preparation.json') or weather['protocol_sha256']!=prep['protocol_sha256']):raise ValueError('Weather and PM identity differ')
    torch.set_num_threads(p['timestral']['threads']);torch.set_num_interop_threads(1)
    engine=TimestralForecaster.from_pretrained(str(MODEL),device='cpu',local_files_only=True)
    if weather and not engine.supports_known_covariates:raise ValueError('Pinned checkpoint cannot route future-known covariates')
    files={};timing={};input_files={};batch=p['timestral']['batch']
    for split in prep['counts']:
        path=WORK/split/'pm.npy'
        if digest(path)!=prep['files'][split+'/pm.npy']:raise ValueError('PM context changed')
        x=np.load(path,mmap_mode='r');known=None
        if weather:
            path=WORK/split/(variant+'.npy')
            if digest(path)!=weather['files'][split+'/'+path.name]:raise ValueError('Known-weather context changed')
            input_files[split+'/'+path.name]=digest(path);known=np.load(path,mmap_mode='r')
            if len(known)!=len(x) or known.shape[-1]!=97 or not np.isfinite(known[:,:,-1]).all():raise ValueError('Known horizon is missing or misaligned')
        rows=[];start=time.perf_counter()
        for i in range(0,len(x),batch):
            result=engine.forecast(np.array(x[i:i+batch],copy=True),prediction_length=1,
                known_covariates=None if known is None else np.array(known[i:i+batch],copy=True)).quantiles[:,0,0,:].cpu().numpy()
            rows.append(result)
        q=np.concatenate(rows)
        if not np.isfinite(q).all() or (q<0).any() or (np.diff(q,axis=1)<-1e-5).any():raise ValueError('Invalid native quantile outputs')
        timing[split]=time.perf_counter()-start;target=WORK/split/(variant+'_quantiles.npy')
        if target.exists():raise FileExistsError('Preserve partial inference output; review before resuming')
        np.save(target,q);files[split+'/'+target.name]=digest(target)
        print(variant,split,len(q),'rows',round(timing[split],2),'seconds',flush=True)
    save(receipt,dict(protocol_sha256=digest(DIRECTORY/'protocol.json'),pm_preparation_sha256=digest(WORK/'pm_preparation.json'),
        weather_preparation_sha256=digest(WORK/'weather_preparation.json') if weather else None,input_files=input_files,files=files,timing=timing,
        levels=list(engine.quantile_levels),supports_known_covariates=engine.supports_known_covariates,parameter_updates=False,
        producer_sha256=digest(Path(__file__)),source=p['timestral']['source'],weights_sha256=digest(MODEL/'model.safetensors')))


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--variant',default='timestral_pm');args=parser.parse_args();run(args.variant)
