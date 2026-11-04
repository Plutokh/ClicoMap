"""Registered event diagnostics and interleaved CPU costs of adapted heads."""
from hashlib import sha256
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time

import numpy as np

ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))
WORK=ROOT/'tmp/planning/timestral_finetune68'
AUX=WORK/'additional_checks'
BUNDLE=ROOT/'data/timestral_adaptation/2026-11-04'


def digest(path):return sha256(Path(path).read_bytes()).hexdigest()
def read(path):return json.loads(Path(path).read_text(encoding='utf-8'))
def save(path,value):Path(path).write_text(json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf-8')
def verify(path,expected):
    if digest(path)!=expected:raise ValueError('Evidence changed: '+str(path))


def register():
    import pandas as pd
    AUX.mkdir(exist_ok=True)
    if (AUX/'protocol.json').exists():raise FileExistsError('Do not change diagnostic definitions after scores')
    queries=read(ROOT/'data/forecast_runtime/2026-11-04/queries.json');keys=pd.read_parquet(WORK/'query/keys.parquet')
    indices=[]
    for item in queries:
        matched=np.flatnonzero(keys.region.eq(item['region'])&keys.date.eq(pd.Timestamp(item['date'])))
        if len(matched)!=1:raise ValueError('Runtime key not paired with current experiment')
        indices.append(int(matched[0]))
    np.save(AUX/'contexts.npy',np.load(WORK/'query/contexts.npy',mmap_mode='r')[indices])
    save(AUX/'queries.json',[dict(region=q['region'],date=q['date'],query_index=i) for q,i in zip(queries,indices)])
    save(AUX/'protocol.json',dict(registered_at=pd.Timestamp.now(tz='UTC').isoformat(),primary_protocol_sha256=digest(WORK/'protocol.json'),
        event_thresholds=['observed > historical districtP80','observed >35ug/m3'],
        onset='For the35ug/m3 threshold only: target>35 and previous<=35',
        metrics=['highbias','highMAE','highunderpredictionrate','highintervalhits','uppermisses','distincteventdates','upper-threshold-signal precision/recall'],
        threshold_source='https://airkorea.or.kr/web/dustForecast',
        interpretation='35 is a supplementary concentration reference; this research is not an official forecast, warning, or emergency-action decision',
        timing=dict(models=['original','natural','high3'],fresh_processes=3,queries=24,repeats=3,warmups=3,seed=68,threads=6,
            scope='Full official one-day model inference plus q05/q50/q95 extraction; prepared models and96-day input; excludes loading, source lookup, LLM and UI',
            order='All model/query/repeat requests interleaved using fixed random order in each process'),
        files={'contexts.npy':digest(AUX/'contexts.npy'),'queries.json':digest(AUX/'queries.json')},
        no_model_promotion=True,definitions_frozen_before_adaptation_outer_scores=True))
    print('Supplementary diagnostics and runtime requests registered',flush=True)


def tails():
    import pandas as pd
    study=read(BUNDLE/'study.json');protocol=read(AUX/'protocol.json');verify(WORK/'protocol.json',protocol['primary_protocol_sha256'])
    verify(BUNDLE/'paired_forecasts.parquet',study['files']['paired_forecasts.parquet']);ledger=pd.read_parquet(BUNDLE/'paired_forecasts.parquet')
    keys=pd.read_parquet(WORK/'query/keys.parquet');ledger=ledger.merge(keys[['region','date','previous']],on=['region','date'],validate='many_to_one')
    output=[];dates=[]
    for (period,model),part in ledger.groupby(['period','model']):
        for threshold in ('P80','35'):
            cut=part.training_p80 if threshold=='P80' else 35
            event=part.observed.gt(cut);hit=part.observed.between(part.lower,part.upper);signal=part.upper.gt(cut)
            error=part.predicted-part.observed;n=int(event.sum());onset=event & part.previous.le(35) if threshold=='35' else None
            record=dict(period=period,model=model,threshold=threshold,n=len(part),event_cases=n,event_dates=int(part.loc[event,'date'].nunique()),
                event_mae=float(error[event].abs().mean()) if n else None,event_bias=float(error[event].mean()) if n else None,
                event_underprediction_rate=float(error[event].lt(0).mean()) if n else None,
                interval_hits=int(hit[event].sum()),upper_misses=int(part.loc[event,'observed'].gt(part.loc[event,'upper']).sum()),
                upper_signal_cases=int(signal.sum()),upper_signal_recall=float(signal[event].mean()) if n else None,
                upper_signal_precision=float(event[signal].mean()) if signal.any() else None)
            if onset is not None:
                record.update(onset_cases=int(onset.sum()),onset_dates=int(part.loc[onset,'date'].nunique()),
                    onset_bias=float(error[onset].mean()) if onset.any() else None,onset_interval_hits=int(hit[onset].sum()))
            output.append(record)
            for date,local in part.loc[event].groupby('date'):
                dates.append(dict(period=period,model=model,threshold=threshold,date=str(date.date()),cases=len(local),hits=int(local.observed.between(local.lower,local.upper).sum())))
    pd.DataFrame(dates).to_csv(BUNDLE/'event_dates.csv',index=False,lineterminator='\n')
    save(BUNDLE/'tail_diagnostics.json',dict(study_sha256=digest(BUNDLE/'study.json'),protocol=protocol,metrics=output,
        event_dates_sha256=digest(BUNDLE/'event_dates.csv'),producer_sha256=digest(Path(__file__))))
    print('Event diagnostics:',len(output),'groups',flush=True)


def worker(run):
    from safetensors.torch import load_file
    import torch
    from timestral import TimestralForecaster
    from scripts.research.adapt_timestral_pm25 import SOURCE_REV,WEIGHTS_SHA,CONFIG_SHA,MODEL
    from importlib.metadata import distribution
    started=time.perf_counter();protocol=read(AUX/'protocol.json');training=read(WORK/'training.json');extraction=read(WORK/'extraction.json')
    for name,expected in protocol['files'].items():verify(AUX/name,expected)
    verify(MODEL/'model.safetensors',WEIGHTS_SHA);verify(MODEL/'config.json',CONFIG_SHA)
    if json.loads(distribution('timestral').read_text('direct_url.json'))['vcs_info']['commit_id']!=SOURCE_REV:raise ValueError('Unexpected model source')
    torch.set_num_threads(6);torch.set_num_interop_threads(1)
    contexts=np.load(AUX/'contexts.npy');queries=read(AUX/'queries.json');indices=[q['query_index'] for q in queries];levels=extraction['levels'];ids=[levels.index(p) for p in (.05,.5,.95)]
    engines={};loads={};expected={}
    for name in protocol['timing']['models']:
        tick=time.perf_counter();engine=TimestralForecaster.from_pretrained(str(MODEL),device='cpu',local_files_only=True)
        if name!='original':
            path=WORK/(name+'_head.safetensors');verify(path,training['recipes'][name]['head_sha256']);engine.model.head.load_state_dict(load_file(str(path)))
        engines[name]=engine;loads[name]=time.perf_counter()-tick
        path=WORK/'query'/('original_quantiles.npy' if name=='original' else name+'_quantiles.npy')
        expected[name]=np.load(path,mmap_mode='r')[indices][:,ids]
    def forecast(name,query):
        f=engines[name].forecast(contexts[query:query+1].copy(),prediction_length=1)
        return np.array([float(f.quantile(p).flatten()[0]) for p in (.05,.5,.95)])
    for name in engines:
        for _ in range(protocol['timing']['warmups']):forecast(name,0)
    order=[(name,q,repeat) for name in engines for q in range(len(contexts)) for repeat in range(protocol['timing']['repeats'])]
    rng=np.random.default_rng(protocol['timing']['seed']+run);rng.shuffle(order);samples=[];maximum={name:0. for name in engines}
    for name,q,repeat in order:
        tick=time.perf_counter_ns();value=forecast(name,q);elapsed=time.perf_counter_ns()-tick
        if not np.allclose(value,expected[name][q],rtol=2e-5,atol=2e-5):raise ValueError('Full model differs from cached trained-head forecast')
        maximum[name]=max(maximum[name],float(np.max(np.abs(value-expected[name][q]))))
        samples.append(dict(model=name,query=q,repeat=repeat,nanoseconds=elapsed,forecast=value.tolist()))
    save(AUX/f'run-{run}.json',dict(run=run,pid=os.getpid(),protocol_sha256=digest(AUX/'protocol.json'),training_sha256=digest(WORK/'training.json'),
        model_load_seconds=loads,maximum_cached_replay_difference=maximum,samples=samples,wall_seconds=time.perf_counter()-started,torch=str(torch.__version__),device='cpu'))
    print('Runtime process',run,'completed',flush=True)


def benchmark():
    protocol=read(AUX/'protocol.json')
    if (BUNDLE/'runtime.json').exists():raise FileExistsError('Preserve benchmark observations')
    for i in range(protocol['timing']['fresh_processes']):
        subprocess.run([sys.executable,str(Path(__file__)),'worker','--run',str(i)],check=True,cwd=ROOT)
    runs=[read(AUX/f'run-{i}.json') for i in range(3)]
    if len({r['pid'] for r in runs})!=3:raise ValueError('Expected fresh runtime processes')
    summary={}
    for name in protocol['timing']['models']:
        for run in runs:
            rows=[r for r in run['samples'] if r['model']==name]
            if len(rows)!=72 or {(r['query'],r['repeat']) for r in rows}!={(q,j) for q in range(24) for j in range(3)}:raise ValueError('Incomplete repeated requests')
        values=np.array([r['nanoseconds']/1e6 for run in runs for r in run['samples'] if r['model']==name])
        summary[name]=dict(requests=len(values),median_ms=float(np.median(values)),p95_ms=float(np.quantile(values,.95)),
            model_load_seconds=[r['model_load_seconds'][name] for r in runs],maximum_cached_replay_difference=max(r['maximum_cached_replay_difference'][name] for r in runs))
    for name in ['protocol.json','queries.json','contexts.npy']:(BUNDLE/('runtime_'+name)).write_bytes((AUX/name).read_bytes())
    save(BUNDLE/'runtime_runs.json',runs)
    save(BUNDLE/'runtime.json',dict(study_sha256=digest(BUNDLE/'study.json'),training_sha256=digest(WORK/'training.json'),models=summary,
        files={name:digest(BUNDLE/name) for name in ['runtime_protocol.json','runtime_queries.json','runtime_contexts.npy','runtime_runs.json']},
        producer_sha256=digest(Path(__file__)),no_model_promotion=True))
    print(json.dumps(summary,indent=2),flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('stage',choices=['register','tails','worker','benchmark']);parser.add_argument('--run',type=int,default=0);args=parser.parse_args()
    if args.stage=='worker':worker(args.run)
    else:{'register':register,'tails':tails,'benchmark':benchmark}[args.stage]()
