"""Replayable compute-cost diagnostics; timings do not certify forecast skill."""
from hashlib import sha256
import json
from pathlib import Path

import numpy as np


def statistical_forecast(model,prefix,radius):
    """Full-history, adjusted EWMA weights age through NaNs, matching pandas."""
    if model=='persistence':point=prefix[-1]
    elif model=='weekly':point=prefix[-7] if np.isfinite(prefix[-7]) else prefix[-1]
    elif model=='ewma':
        weights=.7**np.arange(len(prefix)-1,-1,-1,dtype=float)
        keep=np.isfinite(prefix)
        point=np.dot(prefix[keep],weights[keep])/weights[keep].sum()
    else:raise ValueError('Unknown statistical recipe')
    return np.array([max(0.,point-radius),point,point+radius])


def summarize(protocol,runs,protocol_sha):
    if protocol['version']!='pm_single_query_runtime_v1' or not protocol['performance_only'] or not protocol['no_model_promotion']:raise ValueError('Benchmark scope differs')
    if len(runs)!=len(protocol['execution_order']) or [r['family'] for r in runs]!=protocol['execution_order']:raise ValueError('Missing or reordered processes')
    if len({r['pid'] for r in runs})!=len(runs):raise ValueError('Expected fresh processes')
    expected={(i,j) for i in range(protocol['queries']) for j in range(protocol['repeats'])}
    output={}
    for family in ('stats','28m','5m'):
        group=[r for r in runs if r['family']==family]
        if {r['run'] for r in group}!=set(range(protocol['fresh_processes_per_family'])):raise ValueError('Process repetitions differ')
        names=['persistence','weekly','ewma'] if family=='stats' else ['timestral_'+family]
        for run in group:
            if run['protocol_sha256']!=protocol_sha or run['source_study_sha256']!=protocol['source_study_sha256']:raise ValueError('Run lineage differs')
            timings=[run['dependency_setup_seconds'],run['process_wall_seconds']]
            if family!='stats':
                cfg=protocol['models'][family];meta=run['metadata']
                if any(meta[key]!=cfg[source] for key,source in [('weights_sha256','weights_sha'),('config_sha256','config_sha'),('weights_revision','model_revision')]):raise ValueError('Model lineage differs')
                timings.append(run['model_load_seconds'])
            elif run['model_load_seconds'] is not None:raise ValueError('Statistical recipe has no checkpoint load')
            if not all(type(t) in (int,float) and np.isfinite(t) and t>0 for t in timings):raise ValueError('Invalid process timing')
            if {s['model'] for s in run['samples']}!=set(names):raise ValueError('Candidate set differs')
            if len(run['cold'])!=len(names) or {s['model'] for s in run['cold']}!=set(names) or any(type(s['nanoseconds']) is not int or s['nanoseconds']<=0 for s in run['cold']):raise ValueError('First forecast measurements differ')
            for name in names:
                rows=[s for s in run['samples'] if s['model']==name]
                if len(rows)!=len(expected) or {(s['query'],s['repeat']) for s in rows}!=expected:raise ValueError('Paired repeated requests differ')
                for row in rows:
                    if type(row['nanoseconds']) is not int or row['nanoseconds']<=0:raise ValueError('Invalid timer measurement')
                    values=np.asarray(row['forecast'])
                    if values.shape!=(3,) or not np.isfinite(values).all() or (np.diff(values)<0).any():raise ValueError('Invalid forecast range')
        for name in names:
            warm=np.array([s['nanoseconds']/1e6 for r in group for s in r['samples'] if s['model']==name])
            first=[next(s['nanoseconds']/1e6 for s in r['cold'] if s['model']==name) for r in group]
            loads=[r['model_load_seconds'] for r in group]
            output[name]=dict(requests=len(warm),processes=len(group),median_ms=float(np.median(warm)),p95_ms=float(np.quantile(warm,.95)),
                min_ms=float(warm.min()),max_ms=float(warm.max()),process_medians_ms=[float(np.median([s['nanoseconds']/1e6 for s in r['samples'] if s['model']==name])) for r in group],
                first_forecast_ms=first,model_load_seconds=loads,dependency_setup_seconds=[r['dependency_setup_seconds'] for r in group],
                process_wall_seconds=[r['process_wall_seconds'] for r in group],weights_bytes=group[0]['metadata'].get('weights_bytes'))
    return output


def validate_replay(runs,queries,ledger):
    """Single-query outputs must match the frozen batch predictions, not labels."""
    import pandas as pd
    errors={}
    keyed=ledger.set_index(['region','date','model'])
    if keyed.index.has_duplicates:raise ValueError('Forecast key is not unique')
    for run in runs:
        for row in [*run['samples'],*[{**r,'query':0} for r in run['cold']]]:
            key=queries[row['query']]
            expected=keyed.loc[(key['region'],pd.Timestamp(key['date']),row['model']),['lower','predicted','upper']].to_numpy(float)
            actual=np.asarray(row['forecast'])
            if not np.allclose(actual,expected,rtol=2e-5,atol=2e-5):raise ValueError('Single-query outputs differ from frozen forecasts')
            errors[row['model']]=max(errors.get(row['model'],0.),float(np.max(np.abs(actual-expected))))
    return dict(replayed=True,maximum_absolute_difference=errors,rtol=2e-5,atol=2e-5)


def load(directory,study,ledger):
    directory=Path(directory)
    read=lambda name:json.loads((directory/name).read_text(encoding='utf-8'))
    digest=lambda name:sha256((directory/name).read_bytes()).hexdigest()
    result=read('benchmark.json');protocol=read('protocol.json')
    if result['protocol_sha256']!=digest('protocol.json') or result['source_study_sha256']!=study:raise ValueError('Runtime evidence lineage differs')
    if result['producer_sha256']!=protocol['producer_sha256']:raise ValueError('Runtime producer differs')
    for name,expected in protocol['files'].items():
        if name not in ('prefixes.npz','contexts.npy','radii.npy','queries.json') or digest('inputs/'+name)!=expected:raise ValueError('Runtime input snapshot differs')
    if set(protocol['files'])!={'prefixes.npz','contexts.npy','radii.npy','queries.json'}:raise ValueError('Incomplete runtime input snapshot')
    for name,expected in result['files'].items():
        if name not in ('queries.json','runs.json') or digest(name)!=expected:raise ValueError('Runtime receipt changed')
    if set(result['files'])!={'queries.json','runs.json'}:raise ValueError('Incomplete runtime evidence')
    if len(read('queries.json'))!=protocol['queries']:raise ValueError('Runtime query count differs')
    if read('queries.json')!=read('inputs/queries.json'):raise ValueError('Runtime query keys differ')
    recomputed=summarize(protocol,read('runs.json'),result['protocol_sha256'])
    if recomputed!=result['models'] or not result['replay']['replayed'] or result['no_model_promotion'] is not True or result['performance_only'] is not True:raise ValueError('Runtime summary differs')
    if validate_replay(read('runs.json'),read('queries.json'),ledger)!=result['replay']:raise ValueError('Runtime forecasts differ')
    return dict(result=result,protocol=protocol,runs=read('runs.json'),queries=read('queries.json'))
