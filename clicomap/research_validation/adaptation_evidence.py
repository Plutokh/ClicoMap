"""Replay derived intervals and scores; loading evidence never trains a model."""
from hashlib import sha256
import json
from pathlib import Path

import numpy as np
import pandas as pd

from .pm_autoregressive import padding,summarize
from .timestral_adaptation import eligible_checkpoint


def load(directory):
    directory=Path(directory)
    read=lambda name:json.loads((directory/name).read_text(encoding='utf-8'))
    digest=lambda name:sha256((directory/name).read_bytes()).hexdigest()
    study=read('study.json')
    if study['version']!='timestral_pm_head_adaptation_v1' or study['no_model_promotion'] is not True or study['outer_periods_previously_inspected'] is not True:
        raise ValueError('미세조정 연구의 적용 범위를 확인하세요.')
    expected={'paired_forecasts.parquet','raw_quantiles.parquet','calibration.csv','regional_metrics.csv','protocol.json','preparation.json','extraction.json','training.json','prediction.json','bootstrap.json'}
    if set(study['files'])!=expected:raise ValueError('Incomplete adaptation evidence')
    for name,sha in study['files'].items():
        if digest(name)!=sha:raise ValueError('Adaptation evidence changed: '+name)
    protocol,prep,extraction,training,prediction=[read(name+'.json') for name in ('protocol','preparation','extraction','training','prediction')]
    for obj,key,name in [(prep,'protocol_sha256','protocol.json'),(extraction,'preparation_sha256','preparation.json'),(training,'protocol_sha256','protocol.json'),(training,'preparation_sha256','preparation.json'),(training,'extraction_sha256','extraction.json'),(prediction,'training_sha256','training.json')]:
        if obj[key]!=digest(name):raise ValueError('Adaptation lineage changed')
    if training['outer_labels_read'] is not False or training['calibration_labels_read'] is not False or training['allowed_label_splits']!=['train','selection']:
        raise ValueError('Training split boundary differs')
    for name,recipe in training['recipes'].items():
        curves=recipe['selection'];original=curves[0]['metrics']
        if [c['step'] for c in curves]!=protocol['checkpoints']:raise ValueError('Missing registered checkpoints')
        for c in curves:
            if c['eligible']!=(True if c['step']==0 else eligible_checkpoint(c['metrics'],original)):raise ValueError('Checkpoint admission differs')
        best=min((c['metrics']['interval_score'],c['step']) for c in curves if c['eligible'])
        if recipe['selected_step']!=best[1]:raise ValueError('Selected checkpoint differs')
    raw=pd.read_parquet(directory/'raw_quantiles.parquet');ledger=pd.read_parquet(directory/'paired_forecasts.parquet')
    corrections=pd.read_csv(directory/'calibration.csv',dtype={'region':str})
    if raw.duplicated(['split','recipe','region','date']).any() or corrections.duplicated(['recipe','kind','region']).any():raise ValueError('Duplicate calibration or raw forecasts')
    for recipe in ('original',*protocol['recipes']):
        cal=raw.loc[raw.recipe.eq(recipe)&raw.split.eq('calibration')].reset_index(drop=True)
        query=raw.loc[raw.recipe.eq(recipe)&raw.split.eq('query')].reset_index(drop=True)
        # Match fixed_center's explicit float64 arithmetic, including the
        # float32 previous-day center used for the PM-only calibration.
        cal[['q05','q50','q95']]=cal[['q05','q50','q95']].astype(float)
        query[['q05','q50','q95']]=query[['q05','q50','q95']].astype(float)
        cal['previous']=cal.previous.astype(float)
        if len(cal)!=prep['splits']['calibration']['n'] or len(query)!=prep['splits']['query']['n']:raise ValueError('Calibration cases differ')
        if not cal.date.between(*protocol['splits']['calibration']).all() or query.date.min()<=cal.date.max():raise ValueError('Calibration/target dates overlap')
        for kind in ('native','fixed_weather','fixed_persistence'):
            selected=cal.copy()
            if kind!='native':
                center=selected.weather_center if kind=='fixed_weather' else selected.previous
                selected['q05']=np.maximum(0,center+selected.q05-selected.q50);selected['q95']=center+selected.q95-selected.q50
            rows=corrections.loc[corrections.recipe.eq(recipe)&corrections.kind.eq(kind)].set_index('region')
            if set(rows.index)!=set(cal.region.unique()):raise ValueError('Calibration districts differ')
            for region,part in selected.groupby('region'):
                if rows.loc[region,'n']!=len(part) or not np.isclose(rows.loc[region,'padding'],padding(part.observed,part.q05,part.q95),rtol=0,atol=1e-10):raise ValueError('Calibration padding differs')
            take=np.ones(len(query),dtype=bool) if kind=='native' else query.center_kind.eq('weather_selected' if kind=='fixed_weather' else 'persistence').to_numpy()
            q=query.loc[take].copy()
            if kind=='native':point=q.q50.to_numpy();low=q.q05.to_numpy();high=q.q95.to_numpy()
            else:point=q.center.to_numpy();low=np.maximum(0,q.center+q.q05-q.q50).to_numpy();high=(q.center+q.q95-q.q50).to_numpy()
            pad=q.region.map(rows.padding).to_numpy();name=('native_' if kind=='native' else 'fixed_')+recipe
            for adjusted in (False,True):
                actual=ledger.loc[ledger.model.eq(name+('_cqr' if adjusted else '')) & ledger.period.isin(q.period.unique())].sort_values(['region','date'])
                identity=q[['region','date','observed','training_p80','center_kind']].sort_values(['region','date'])
                if not identity.reset_index(drop=True).equals(actual[identity.columns].reset_index(drop=True)):raise ValueError('Forecast identities differ')
                derived=q[['region','date']].assign(predicted=point,lower=np.maximum(0,low-(pad if adjusted else 0)),upper=high+(pad if adjusted else 0)).sort_values(['region','date'])
                if not np.allclose(actual[['predicted','lower','upper']],derived[['predicted','lower','upper']],rtol=0,atol=1e-10):raise ValueError('Derived interval differs')
    _,summary=summarize(ledger)
    if summary!=study['metrics']:raise ValueError('Adaptation scores differ')
    gates={}
    for period,models in summary.items():
        base=models['fixed_original'];gates[period]={}
        for recipe in protocol['recipes']:
            m=models['fixed_'+recipe+'_cqr'];gates[period][recipe]=dict(unchanged_center=bool(m['mae']==base['mae']),high_coverage=bool(m['high_coverage']>=base['high_coverage']+.02),interval_score=bool(m['interval_score']<=.99*base['interval_score']))
    if gates!=study['gates']:raise ValueError('Adaptation admission claims differ')
    runtime=read('runtime.json');tails=read('tail_diagnostics.json')
    if runtime['study_sha256']!=digest('study.json') or tails['study_sha256']!=digest('study.json') or runtime['training_sha256']!=digest('training.json'):raise ValueError('Supplementary evidence lineage differs')
    for name,sha in runtime['files'].items():
        if name not in {'runtime_protocol.json','runtime_queries.json','runtime_contexts.npy','runtime_runs.json'} or digest(name)!=sha:raise ValueError('Runtime evidence differs')
    timing_protocol=read('runtime_protocol.json');runs=read('runtime_runs.json');queries=read('runtime_queries.json')
    if len(runs)!=3 or len({r['pid'] for r in runs})!=3 or len(queries)!=24:raise ValueError('Missing repeated CPU comparisons')
    if set(runtime['models'])!=set(timing_protocol['timing']['models']):raise ValueError('Runtime candidates differ')
    keyed=raw.loc[raw.split.eq('query')].set_index(['recipe','region','date'])
    for name,m in runtime['models'].items():
        values=[];maximum=0.
        for run in runs:
            if run['protocol_sha256']!=digest('runtime_protocol.json') or run['training_sha256']!=digest('training.json'):raise ValueError('Runtime model lineage differs')
            rows=[s for s in run['samples'] if s['model']==name]
            if len(rows)!=72 or {(s['query'],s['repeat']) for s in rows}!={(i,j) for i in range(24) for j in range(3)}:raise ValueError('Missing repeated requests')
            for sample in rows:
                query=queries[sample['query']];record=keyed.loc[(name,query['region'],pd.Timestamp(query['date'])),['q05','q50','q95']].to_numpy(float)
                if not np.allclose(sample['forecast'],record,rtol=2e-5,atol=2e-5):raise ValueError('Full inference replay differs')
                if type(sample['nanoseconds']) is not int or sample['nanoseconds']<=0:raise ValueError('Invalid runtime sample')
                maximum=max(maximum,float(np.max(np.abs(np.asarray(sample['forecast'])-record))));values.append(sample['nanoseconds']/1e6)
        if m['requests']!=len(values) or m['median_ms']!=float(np.median(values)) or m['p95_ms']!=float(np.quantile(values,.95)) or not np.isclose(m['maximum_cached_replay_difference'],maximum,atol=1e-12):raise ValueError('Runtime summary differs')
        if m['model_load_seconds']!=[r['model_load_seconds'][name] for r in runs]:raise ValueError('Runtime loading costs differ')
    if tails['event_dates_sha256']!=digest('event_dates.csv'):raise ValueError('Event dates differ')
    if len(tails['metrics'])!=len(summary)*len(ledger.model.unique())*2:raise ValueError('Missing event diagnostics')
    previous=keyed.loc['original']['previous']
    for record in tails['metrics']:
        part=ledger.loc[ledger.period.eq(record['period'])&ledger.model.eq(record['model'])]
        cut=part.training_p80 if record['threshold']=='P80' else 35
        event=part.observed.gt(cut);hit=part.observed.between(part.lower,part.upper);signal=part.upper.gt(cut);error=part.predicted-part.observed
        n=int(event.sum());check=dict(n=len(part),event_cases=n,event_dates=int(part.loc[event,'date'].nunique()),
            event_mae=float(error[event].abs().mean()) if n else None,event_bias=float(error[event].mean()) if n else None,
            event_underprediction_rate=float(error[event].lt(0).mean()) if n else None,interval_hits=int(hit[event].sum()),
            upper_misses=int(part.loc[event,'observed'].gt(part.loc[event,'upper']).sum()),upper_signal_cases=int(signal.sum()),
            upper_signal_recall=float(signal[event].mean()) if n else None,upper_signal_precision=float(event[signal].mean()) if signal.any() else None)
        if record['threshold']=='35':
            keys=pd.MultiIndex.from_frame(part[['region','date']]);prev=previous.reindex(keys).to_numpy()
            onset=event.to_numpy() & (prev<=35)
            check.update(onset_cases=int(onset.sum()),onset_dates=int(part.loc[onset,'date'].nunique()),onset_bias=float(error[onset].mean()) if onset.any() else None,onset_interval_hits=int(hit[onset].sum()))
        if any(record[key]!=value for key,value in check.items()):raise ValueError('High-event diagnostics differ')
    return dict(study=study,training=training,runtime=runtime,tails=tails,protocol=protocol,bootstrap=read('bootstrap.json'))
