"""Offline single-query cost of fixed PM-only forecast recipes; no model selection."""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
import time

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
WORK=ROOT/'tmp/planning/runtime63'
BUNDLE=ROOT/'data/forecast_runtime/2026-11-04'
STUDY=ROOT/'data/pm_only_seasons/2026-11-04'
PAST=ROOT/'tmp/planning/seoul62/pm-only'
ENV=ROOT/'tmp/planning/timestral57/env/Scripts/python.exe'


def save(path,value):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_bytes((json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False)+'\n').encode())


def read(path):return json.loads(path.read_text(encoding='utf-8'))


def prepare():
    import numpy as np
    import pandas as pd
    from scripts.research.compare_timestral_pm25 import digest,verify,SOURCE_REV
    from scripts.research.compare_pm_only_seasons import SIZES
    if (BUNDLE/'protocol.json').exists():raise FileExistsError('Inspect frozen protocol before a new run')
    prep=read(PAST/'preparation.json');study=read(STUDY/'study.json')
    verify(PAST/'28m/contexts.npy',prep['contexts_sha256'])
    verify(PAST/'28m/pairs.parquet',prep['pairs_sha256'])
    verify(STUDY/'paired_forecasts.parquet',study['paired_forecasts_sha256'])
    for name,expected in prep['sources'].items():verify(ROOT/name,expected)
    pairs=pd.read_parquet(PAST/'28m/pairs.parquet')
    contexts=np.load(PAST/'28m/contexts.npy')
    indices=np.linspace(0,len(pairs)-1,24,dtype=int)
    # Selection is over the already frozen region/date order, never target values.
    selected=pairs.iloc[indices].reset_index(drop=True)
    history=pd.read_parquet(ROOT/'tmp/planning/quantile61/panel.parquet')
    fresh=pd.read_parquet(ROOT/'data/seoul_daily_holdout/2026-11-04/seoul_pm25_daily_provisional_2026_01_10.parquet')
    fresh['date']=pd.to_datetime(fresh.date)
    prefixes={}
    for i,row in selected.iterrows():
        old=history.loc[history.sgg_code.eq(row.region),['date','pm25']]
        new=fresh.loc[fresh.sgg_code.eq(row.region)&fresh.date.ge('2026-05-01'),['date','pm25']]
        full=pd.concat([old,new]).sort_values('date').set_index('date').pm25
        if full.index.has_duplicates:raise ValueError('Duplicate source dates')
        prefix=full.reindex(pd.date_range(full.index.min(),row.date-pd.Timedelta(days=1))).to_numpy(dtype=float)
        np.testing.assert_allclose(prefix[-96:],contexts[indices[i]],rtol=1e-6,equal_nan=True)
        prefixes['q'+str(i)]=prefix
    WORK.mkdir(parents=True,exist_ok=True)
    np.savez(WORK/'prefixes.npz',**prefixes)
    np.save(WORK/'contexts.npy',contexts[indices])
    np.save(WORK/'radii.npy',selected[['persistence_radius','weekly_radius','ewma_radius']].to_numpy())
    keys=selected[['region','date']].assign(source_row=indices)
    keys.to_json(WORK/'queries.json',orient='records',date_format='iso',force_ascii=False)
    protocol=dict(version='pm_single_query_runtime_v1',registered_at=datetime.now(timezone.utc).isoformat(),
        producer_sha256=digest(Path(__file__)),source_revision=SOURCE_REV,
        source_study_sha256=digest(STUDY/'study.json'),source_forecasts_sha256=study['paired_forecasts_sha256'],
        context_source_sha256=prep['contexts_sha256'],keys_source_sha256=prep['pairs_sha256'],
        queries=24,selection='24 evenly spaced source-row indices, inclusive endpoints, no target-value selection',
        repeats=3,warmups=3,fresh_processes_per_family=3,
        execution_order=['stats','28m','5m','5m','stats','28m','28m','5m','stats'],
        threads=6,context_days=96,forecast_steps=1,quantiles=[.05,.5,.95],
        statistical_recipes='Persistence, weekly lag7 fallback to last; full-history EWMA alpha=.3 adjust=True ignore_na=False. Frozen H2-2024 radii.',
        measured_scope='One query kernel incl input copy, forecast and quantile/range materialization. Prefetched history; no data fetch, feature construction, LLM, HTTP, UI or queue.',
        cold_scope='New process import/load/first call; OS file cache is neither flushed nor measured. Not cold disk startup.',
        hybrid_scope='Native and persistence-centered ranges share the same Timestral forward pass. Cheap recentering is not separately timed; no extra forward pass implied.',
        labels_already_inspected=True,performance_only=True,no_model_promotion=True,
        models={key:{k:v for k,v in cfg.items() if k!='folder'} for key,cfg in SIZES.items()},
        files={name:digest(WORK/name) for name in ('prefixes.npz','contexts.npy','radii.npy','queries.json')},
        limitations=['Single Windows CPU host with other applications running; thread cap is not CPU affinity',
            'Three new processes per model; warm requests are repeated, dependent cases, not independent machines',
            'No inference about deployment capacity, energy consumption, user API latency or causal policy effect',
            'Forecast skill is the separate frozen provisional-Seoul study; no refitting or tuning here'])
    save(BUNDLE/'protocol.json',protocol)
    print('Frozen benchmark protocol and 24 past-only queries',flush=True)


def worker(family,run):
    if (WORK/f'{family}-{run}.json').exists():raise FileExistsError('Existing receipt; do not overwrite')
    imported=time.perf_counter()
    import numpy as np
    from importlib.metadata import distribution,version
    from scripts.research.compare_timestral_pm25 import digest,verify
    from scripts.research.compare_pm_only_seasons import SIZES
    from clicomap.research_validation.forecast_runtime import statistical_forecast
    protocol=read(BUNDLE/'protocol.json')
    if digest(Path(__file__))!=protocol['producer_sha256']:raise ValueError('Benchmark code changed after protocol')
    for name,expected in protocol['files'].items():verify(WORK/name,expected)
    source=read(STUDY/'study.json')
    if digest(STUDY/'study.json')!=protocol['source_study_sha256']:raise ValueError('Source study changed')
    contexts=np.load(WORK/'contexts.npy');radii=np.load(WORK/'radii.npy')
    with np.load(WORK/'prefixes.npz') as archive:prefixes=[archive['q'+str(i)].copy() for i in range(protocol['queries'])]
    import_seconds=time.perf_counter()-imported
    engine=None;load_seconds=None;metadata={}
    if family!='stats':
        started=time.perf_counter()
        import torch
        from timestral import TimestralForecaster
        import_seconds+=time.perf_counter()-started
        cfg=SIZES[family]
        if json.loads(distribution('timestral').read_text('direct_url.json'))['vcs_info']['commit_id']!=protocol['source_revision']:raise ValueError('Timestral revision differs')
        verify(cfg['folder']/'model.safetensors',cfg['weights_sha']);verify(cfg['folder']/'config.json',cfg['config_sha'])
        torch.set_num_threads(protocol['threads']);torch.set_num_interop_threads(1);torch.manual_seed(0)
        started=time.perf_counter()
        engine=TimestralForecaster.from_pretrained(str(cfg['folder']),device='cpu',local_files_only=True)
        load_seconds=time.perf_counter()-started
        metadata=dict(torch=str(torch.__version__),timestral=version('timestral'),
            weights_sha256=cfg['weights_sha'],config_sha256=cfg['config_sha'],weights_revision=cfg['model_revision'],
            weights_bytes=(cfg['folder']/'model.safetensors').stat().st_size)
    names=['persistence','weekly','ewma'] if family=='stats' else ['timestral_'+family]
    def forecast(name,index):
        if family=='stats':return statistical_forecast(name,prefixes[index].copy(),radii[index,names.index(name)])
        f=engine.forecast(contexts[index:index+1].copy(),prediction_length=1)
        return np.maximum(0.,np.array([f.quantile(q).flatten().cpu().numpy()[0] for q in protocol['quantiles']]))
    cold=[];samples=[]
    for name in names:
        start=time.perf_counter_ns();predicted=forecast(name,0);elapsed=time.perf_counter_ns()-start
        cold.append(dict(model=name,nanoseconds=elapsed,forecast=predicted.tolist()))
        for i in range(protocol['warmups']):forecast(name,i%protocol['queries'])
    # Each family receives the same seeded request order in each process number.
    rng=np.random.default_rng(6400+run)
    for repeat in range(protocol['repeats']):
        for index in rng.permutation(protocol['queries']):
            for name in names:
                start=time.perf_counter_ns();values=forecast(name,int(index));elapsed=time.perf_counter_ns()-start
                if values.shape!=(3,) or not np.isfinite(values).all() or (np.diff(values)<0).any():raise ValueError('Invalid benchmark forecast')
                samples.append(dict(model=name,query=int(index),repeat=repeat,nanoseconds=elapsed,forecast=values.tolist()))
    save(WORK/f'{family}-{run}.json',dict(family=family,run=run,pid=os.getpid(),
        protocol_sha256=digest(BUNDLE/'protocol.json'),dependency_setup_seconds=import_seconds,model_load_seconds=load_seconds,
        cold=cold,samples=samples,metadata=metadata,host=dict(platform=sys.platform,processor=os.environ.get('PROCESSOR_IDENTIFIER','unavailable'),
            logical_cpus=os.cpu_count(),numpy=np.__version__,python=sys.version),
        source_study_sha256=digest(STUDY/'study.json')))
    print(f'{family} process {run}: {len(samples)} timed requests',flush=True)


def run_all():
    from scripts.research.compare_timestral_pm25 import digest
    protocol=read(BUNDLE/'protocol.json');counts={}
    if list(WORK.glob('wall-*.json')):raise FileExistsError('Inspect completed/running benchmark before retry')
    env={**os.environ,'HF_HUB_OFFLINE':'1','TRANSFORMERS_OFFLINE':'1','OMP_NUM_THREADS':str(protocol['threads']),
        'OPENBLAS_NUM_THREADS':str(protocol['threads']),'MKL_NUM_THREADS':str(protocol['threads']),'PYTHONUTF8':'1'}
    for order,family in enumerate(protocol['execution_order']):
        run=counts.get(family,0);counts[family]=run+1
        if (WORK/f'{family}-{run}.json').exists():raise FileExistsError('Existing worker receipt; do not overwrite')
        start=time.perf_counter()
        subprocess.run([str(ENV),str(Path(__file__)),'worker','--family',family,'--run',str(run)],env=env,check=True,cwd=ROOT)
        save(WORK/f'wall-{order}.json',dict(order=order,family=family,run=run,process_wall_seconds=time.perf_counter()-start,
            receipt_sha256=digest(WORK/f'{family}-{run}.json')))


def score():
    import pandas as pd
    from scripts.research.compare_timestral_pm25 import digest
    from clicomap.research_validation.forecast_runtime import summarize,validate_replay
    protocol=read(BUNDLE/'protocol.json')
    runs=[]
    for order,family in enumerate(protocol['execution_order']):
        wall=read(WORK/f'wall-{order}.json');path=WORK/f"{family}-{wall['run']}.json"
        if wall['family']!=family or digest(path)!=wall['receipt_sha256']:raise ValueError('Run receipt differs')
        runs.append({**read(path),'process_wall_seconds':wall['process_wall_seconds']})
    summary=summarize(protocol,runs,digest(BUNDLE/'protocol.json'))
    ledger=pd.read_parquet(STUDY/'paired_forecasts.parquet')
    queries=read(WORK/'queries.json')
    replay=validate_replay(runs,queries,ledger)
    save(BUNDLE/'runs.json',runs)
    save(BUNDLE/'queries.json',queries)
    save(BUNDLE/'benchmark.json',dict(protocol_sha256=digest(BUNDLE/'protocol.json'),
        producer_sha256=digest(Path(__file__)),source_study_sha256=digest(STUDY/'study.json'),
        files={name:digest(BUNDLE/name) for name in ('runs.json','queries.json')},models=summary,replay=replay,
        no_model_promotion=True,performance_only=True))
    print(json.dumps(summary,indent=2),flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('stage',choices=['prepare','run','worker','score'])
    parser.add_argument('--family',choices=['stats','28m','5m']);parser.add_argument('--run',type=int)
    args=parser.parse_args()
    if args.stage=='prepare':prepare()
    elif args.stage=='run':run_all()
    elif args.stage=='score':score()
    else:worker(args.family,args.run)
