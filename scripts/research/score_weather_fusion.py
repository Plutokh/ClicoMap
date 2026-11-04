"""Read labels only after fit/inference; select, calibrate, then score in stages."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys

import numpy as np
import pandas as pd

ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))
from clicomap.research_validation.pm_autoregressive import padding,date_block_comparison
from clicomap.research_validation.weather_fusion_evaluation import repaired,metrics,subsets,select

DIRECTORY=ROOT/'data/weather_fusion/2026-11-05';WORK=ROOT/'tmp/planning/weather_fusion80'


def digest(path):return sha256(Path(path).read_bytes()).hexdigest()
def read(path):return json.loads(Path(path).read_text(encoding='utf-8'))
def save(path,value):
    with path.open('x',encoding='utf-8',newline='\n') as f:json.dump(value,f,ensure_ascii=False,indent=2,allow_nan=False);f.write('\n')


def ledger(split):
    p=read(DIRECTORY/'protocol.json');prep=read(WORK/'pm_preparation.json');path=WORK/split/'keys.parquet'
    if prep['protocol_sha256']!=digest(DIRECTORY/'protocol.json') or digest(path)!=prep['files'][split+'/keys.parquet']:raise ValueError('Target identity source changed')
    keys=pd.read_parquet(path);keys['date']=pd.to_datetime(keys.date);rows=[];sources={}
    for name,spec in p['models'].items():
        if name=='persistence':lo=point=hi=keys.previous.to_numpy(float)
        else:
            receipt_path=WORK/(name+'_prediction.json');receipt=read(receipt_path);path=WORK/split/(name+'_quantiles.npy')
            if receipt['protocol_sha256']!=prep['protocol_sha256'] or receipt['files'][split+'/'+path.name]!=digest(path):raise ValueError('Frozen model prediction changed')
            sources[receipt_path.name]=digest(receipt_path);sources[split+'/'+path.name]=digest(path)
            lo,point,hi=repaired(np.load(path),receipt['levels'])
        if len(point)!=len(keys):raise ValueError('Forecast/target identity count differs')
        rows.append(keys.assign(model=name,predicted=point,lower=lo,upper=hi))
    return p,pd.concat(rows,ignore_index=True),sources


def selection():
    p,data,sources=ledger('selection');decision=select(data,p)
    save(DIRECTORY/'selection.json',dict(protocol_sha256=digest(DIRECTORY/'protocol.json'),sources=sources,decision=decision,producer_sha256=digest(Path(__file__))))
    print('Selection frozen on2024H1:',decision['model'],flush=True)


def calibration():
    selection=read(DIRECTORY/'selection.json')
    if selection['protocol_sha256']!=digest(DIRECTORY/'protocol.json'):raise ValueError('Selection protocol changed')
    p,data,sources=ledger('calibration');rows=[]
    for (model,region),local in data.groupby(['model','region'],sort=True):
        if local.date.nunique()!=len(local):raise ValueError('Duplicate calibration dates')
        amount=padding(local.observed,local.lower,local.upper)
        rows.append(dict(model=model,region=region,n=len(local),padding=amount))
    save(DIRECTORY/'calibration.json',dict(protocol_sha256=digest(DIRECTORY/'protocol.json'),selection_sha256=digest(DIRECTORY/'selection.json'),sources=sources,
        rows=rows,producer_sha256=digest(Path(__file__)),rule=p['calibration']))
    print('Calibrated',len(rows),'model/district ranges from2024H2; no outer targets opened',flush=True)


def score():
    p=read(DIRECTORY/'protocol.json');cal=read(DIRECTORY/'calibration.json');selection=read(DIRECTORY/'selection.json')
    if cal['protocol_sha256']!=digest(DIRECTORY/'protocol.json') or cal['selection_sha256']!=digest(DIRECTORY/'selection.json'):raise ValueError('Calibration/selection changed')
    pads={(r['model'],r['region']):r['padding'] for r in cal['rows']};frames=[];stats=[];sources={};bootstrap={}
    for split in [*p['evaluation']['periods'],'diagnostic']:
        _,raw,used=ledger(split);sources.update(used)
        for kind in ('raw','cqr'):
            data=raw.copy()
            if kind=='cqr':
                amounts=np.array([pads[(r.model,r.region)] for r in data.itertuples()]);data['lower']=np.maximum(0,data.lower-amounts);data['upper']=data.upper+amounts
            data['period']=split;data['interval_kind']=kind;frames.append(data)
            for name,local in data.groupby('model',sort=False):
                for subset,mask in subsets(local).items():stats.append(dict(period=split,interval_kind=kind,model=name,subset=subset,**metrics(local.loc[mask])))
        if split!='diagnostic':
            # Use absolute35 for high-day bootstrap; date clusters travel jointly.
            query=frames[-1].assign(training_p80=35.)
            chosen=selection['decision']['model']
            spec=p['evaluation']['uncertainty']
            bootstrap[split]=date_block_comparison(query,chosen,'timestral_pm',block=spec['joint_date_blocks'],repeats=spec['repeats'],seed=spec['seed'])
    pd.concat(frames,ignore_index=True).to_parquet(DIRECTORY/'paired_forecasts.parquet',index=False)
    pd.DataFrame(stats).to_csv(DIRECTORY/'metrics.csv',index=False,lineterminator='\n')
    save(DIRECTORY/'bootstrap.json',bootstrap)
    save(DIRECTORY/'study.json',dict(version=p['version'],protocol_sha256=digest(DIRECTORY/'protocol.json'),selection_sha256=digest(DIRECTORY/'selection.json'),calibration_sha256=digest(DIRECTORY/'calibration.json'),
        sources=sources,metrics=stats,producer_sha256=digest(Path(__file__)),evaluator_sha256=digest(ROOT/'clicomap/research_validation/weather_fusion_evaluation.py'),
        no_model_promotion=True,outer_periods_previously_inspected=True,new_blind_holdout=False,policy_causality_validated=False))
    print('Scored fixed paired outer/diagnostic cases; no automatic default change',flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('stage',choices=['selection','calibration','score']);args=parser.parse_args();globals()[args.stage]()
