"""Fit registered cheap controls/fusions on2023 only; never read outer targets."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys
import time

import joblib
import numpy as np
import pandas as pd

ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))
from clicomap.research_validation.policy_reliability import Ridge

DIRECTORY=ROOT/'data/weather_fusion/2026-11-05';WORK=ROOT/'tmp/planning/weather_fusion80'


def digest(path):return sha256(Path(path).read_bytes()).hexdigest()
def read(path):return json.loads(Path(path).read_text(encoding='utf-8'))
def save(path,value):
    with path.open('x',encoding='utf-8',newline='\n') as f:json.dump(value,f,ensure_ascii=False,indent=2,allow_nan=False);f.write('\n')


def feature_frame(split,spec,prep,weather):
    path=WORK/split/'pm_features.parquet'
    if digest(path)!=prep['files'][split+'/pm_features.parquet']:raise ValueError('PM feature source changed')
    x=pd.read_parquet(path)
    if spec['weather']:
        path=WORK/split/'nwp_features.parquet'
        if digest(path)!=weather['files'][split+'/nwp_features.parquet']:raise ValueError('Future weather features changed')
        w=pd.read_parquet(path)
        if spec['weather']!='both':w=w[[c for c in w if c.startswith(spec['weather']+'_')]]
        if len(w)!=len(x):raise ValueError('NWP/PM identity differs')
        x=pd.concat([x,w],axis=1)
    if spec['family']=='ridge_point':
        identities=read(WORK/split/'identity.json');index=x.index;x=x.drop(columns='region_index')
        missing=x.isna().astype(float).add_prefix('missing_')
        onehot=pd.DataFrame({f'region_{r}':[float(row['region']==r) for row in identities] for r in prep['regions']},index=index)
        x=pd.concat([x,missing,onehot],axis=1)
    return x


def run(variant):
    import sklearn
    from sklearn.ensemble import HistGradientBoostingRegressor
    from threadpoolctl import threadpool_limits
    p=read(DIRECTORY/'protocol.json');spec=p['models'][variant];prep=read(WORK/'pm_preparation.json')
    if spec['family'] not in ('ridge_point','hist_gradient_quantiles'):raise ValueError('Registered learned candidate required')
    if sklearn.__version__!=p['fit']['sklearn'] or prep['protocol_sha256']!=digest(DIRECTORY/'protocol.json'):raise ValueError('Registered library or protocol changed')
    if (WORK/(variant+'_fit.json')).exists():raise FileExistsError('Never refit after inspecting other dates')
    weather=read(WORK/'weather_preparation.json') if spec['weather'] else None
    if weather and (weather['pm_preparation_sha256']!=digest(WORK/'pm_preparation.json') or weather['protocol_sha256']!=prep['protocol_sha256']):raise ValueError('Prepared weather identity changed')
    x=feature_frame('train',spec,prep,weather);path=WORK/'train/keys.parquet'
    if digest(path)!=prep['files']['train/keys.parquet']:raise ValueError('Training labels changed')
    y=pd.read_parquet(path).observed.to_numpy();models=[];started=time.perf_counter()
    with threadpool_limits(limits=p['cost']['threads']):
        if spec['family']=='ridge_point':models=[Ridge.fit(x,y,p['fit']['ridge_alpha'])]
        else:
            for level in p['fit']['quantiles']:
                model=HistGradientBoostingRegressor(**p['fit']['tree'],loss='quantile',quantile=level,categorical_features=[list(x).index('region_index')]);model.fit(x,y);models.append(model)
    fit_seconds=time.perf_counter()-started;directory=WORK/'models';directory.mkdir(exist_ok=True);model_path=directory/(variant+'.joblib')
    if model_path.exists():raise FileExistsError('Preserve partial trained model')
    joblib.dump(models,model_path)
    fit=dict(protocol_sha256=digest(DIRECTORY/'protocol.json'),pm_preparation_sha256=digest(WORK/'pm_preparation.json'),
        weather_preparation_sha256=digest(WORK/'weather_preparation.json') if weather else None,
        model_sha256=digest(model_path),training_target_sha256=prep['files']['train/keys.parquet'],training_rows=len(y),columns=list(x),
        fit_seconds=fit_seconds,producer_sha256=digest(Path(__file__)),target_split_read='train only',refit_after_selection=False)
    save(WORK/(variant+'_fit.json'),fit)
    files={};timing={}
    # Parameters have been frozen before any other split's input is opened.
    for split in prep['counts']:
        query=feature_frame(split,spec,prep,weather)
        if list(query)!=fit['columns']:raise ValueError('Candidate feature schema changed across splits')
        start=time.perf_counter()
        with threadpool_limits(limits=p['cost']['threads']):
            result=[np.maximum(0,model.predict(query)) for model in models]
        q=np.column_stack(result if len(result)==3 else result*3);timing[split]=time.perf_counter()-start
        if not np.isfinite(q).all():raise ValueError('Nonfinite learned quantiles')
        target=WORK/split/(variant+'_quantiles.npy')
        if target.exists():raise FileExistsError('Preserve earlier learned predictions')
        np.save(target,q);files[split+'/'+target.name]=digest(target)
    save(WORK/(variant+'_prediction.json'),dict(fit_sha256=digest(WORK/(variant+'_fit.json')),files=files,timing=timing,levels=p['fit']['quantiles'],
        protocol_sha256=fit['protocol_sha256'],producer_sha256=digest(Path(__file__))))
    print(variant,'fitted',len(y),'rows in',round(fit_seconds,3),'seconds; no outer labels read',flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--variant',required=True);args=parser.parse_args();run(args.variant)
