"""Numerically replay observed-input ablations before showing their evidence."""
from hashlib import sha256
import json
from pathlib import Path

import numpy as np
import pandas as pd

from .pm_autoregressive import padding,summarize
from .timestral_covariate_inputs import VARIANTS


def load(directory):
    directory=Path(directory)
    read=lambda name:json.loads((directory/name).read_text(encoding='utf-8'))
    digest=lambda name:sha256((directory/name).read_bytes()).hexdigest()
    study=read('study.json');protocol=read('protocol.json');prep=read('preparation.json');prediction=read('prediction.json')
    if study['version']!='timestral_observed_covariates_v1' or study['no_model_promotion'] is not True or study['retrospective_diagnostic'] is not True or study['publication_times_verified'] is not False:
        raise ValueError('Observed-input research scope differs')
    expected={'paired_forecasts.parquet','raw_quantiles.parquet','regional_metrics.csv','calibration.csv','calibration_keys.parquet',
        'protocol.json','preparation.json','prediction.json','bootstrap.json','tails.json'}
    if set(study['files'])!=expected:raise ValueError('Incomplete covariate comparison evidence')
    for name,expected_hash in study['files'].items():
        if digest(name)!=expected_hash:raise ValueError('Covariate comparison changed: '+name)
    if protocol['variants']!=VARIANTS or prediction['no_parameter_updates'] is not True or protocol['outer_periods_previously_inspected'] is not True:
        raise ValueError('Registered covariate/model variants differ')
    if prep['protocol_sha256']!=digest('protocol.json') or prediction['preparation_sha256']!=digest('preparation.json'):
        raise ValueError('Covariate comparison lineage differs')
    if set(prediction['variants'])!=set(VARIANTS):raise ValueError('Missing covariate predictions')
    audit=read('input_audit.json')
    if audit['protocol_sha256']!=digest('protocol.json') or audit['preparation_sha256']!=digest('preparation.json') or audit['source_collection_sha256']!=prep['sources']['data/forecast_covariates/2026-11-04/collection.json']:
        raise ValueError('Input audit lineage differs')
    if audit['all_prepared_values_replayed'] is not True or audit['target_and_future_excluded'] is not True or audit['publication_times_verified'] is not False:raise ValueError('Input audit scope differs')
    if set(audit['splits'])!=set(prep['splits']):raise ValueError('Incomplete input audit splits')
    for split,record in audit['splits'].items():
        n=prep['splits'][split]['n']
        if record['rows']!=n or record['pm_values']!=n*96 or record['covariate_values']!=n*96*sum(len(v['fields']) for v in VARIANTS.values()):raise ValueError('Audited input counts differ')
    raw=pd.read_parquet(directory/'raw_quantiles.parquet');ledger=pd.read_parquet(directory/'paired_forecasts.parquet')
    correction=pd.read_csv(directory/'calibration.csv',dtype={'region':str});calkeys=pd.read_parquet(directory/'calibration_keys.parquet')
    if raw.duplicated(['split','variant','region','date']).any() or correction.duplicated(['variant','kind','region']).any() or calkeys.duplicated(['region','date']).any():
        raise ValueError('Duplicate raw/calibration identities')
    if set(raw.variant)!=set(VARIANTS) or set(raw.split)!= {'calibration','query'}:raise ValueError('Raw prediction variants differ')
    identity=None
    for variant in VARIANTS:
        cal=raw.loc[raw.variant.eq(variant)&raw.split.eq('calibration')].reset_index(drop=True)
        query=raw.loc[raw.variant.eq(variant)&raw.split.eq('query')].reset_index(drop=True)
        if len(cal)!=prep['splits']['calibration']['n'] or len(query)!=prep['splits']['query']['n'] or not cal.date.between(*protocol['calibration']).all() or query.date.min()<=cal.date.max():
            raise ValueError('Calibration/target dates differ')
        if not cal[calkeys.columns].equals(calkeys):raise ValueError('Calibration identities differ')
        query_identity=query[['region','date','period','observed','training_p80','previous','center_kind']]
        if identity is None:identity=query_identity
        elif not identity.equals(query_identity):raise ValueError('Covariate query labels differ')
        for table in (cal,query):
            if not np.isfinite(table[['q05','q50','q95']]).all().all() or (table.q05<0).any() or (table.q05>table.q50).any() or (table.q50>table.q95).any():raise ValueError('Invalid raw covariate quantiles')
            table[['q05','q50','q95']]=table[['q05','q50','q95']].astype(float)
        cal['previous']=cal.previous.astype(float)
        for kind in ('native','weather','persistence'):
            centers=cal.q50 if kind=='native' else cal.weather_center if kind=='weather' else cal.previous
            lo=cal.q05 if kind=='native' else np.maximum(0,centers+cal.q05-cal.q50)
            hi=cal.q95 if kind=='native' else centers+cal.q95-cal.q50
            rows=correction.loc[correction.variant.eq(variant)&correction.kind.eq(kind)].set_index('region')
            if set(rows.index)!=set(cal.region.unique()):raise ValueError('Calibration regions differ')
            for region,local in cal.groupby('region'):
                take=local.index
                if rows.loc[region,'n']!=len(local) or not np.isclose(rows.loc[region,'padding'],padding(local.observed,lo.loc[take],hi.loc[take]),rtol=0,atol=1e-10):raise ValueError('Covariate padding replay differs')
            take=np.ones(len(query),bool) if kind=='native' else query.center_kind.eq('weather_selected' if kind=='weather' else 'persistence').to_numpy()
            q=query.loc[take];point=q.q50.to_numpy() if kind=='native' else q.center.to_numpy()
            low=q.q05.to_numpy() if kind=='native' else np.maximum(0,q.center+q.q05-q.q50).to_numpy()
            high=q.q95.to_numpy() if kind=='native' else (q.center+q.q95-q.q50).to_numpy()
            pad=q.region.map(rows.padding).to_numpy();name=('native_' if kind=='native' else 'fixed_')+variant
            for adjusted in (False,True):
                actual=ledger.loc[ledger.model.eq(name+('_cqr' if adjusted else ''))&ledger.period.isin(q.period.unique())].sort_values(['region','date']).reset_index(drop=True)
                wanted=q[['region','date','period','observed','training_p80','previous','center_kind']].sort_values(['region','date']).reset_index(drop=True)
                if not wanted.equals(actual[wanted.columns]):raise ValueError('Derived forecast identities differ')
                derived=q[['region','date']].assign(predicted=point,lower=np.maximum(0,low-(pad if adjusted else 0)),upper=high+(pad if adjusted else 0)).sort_values(['region','date'])
                if not np.allclose(actual[['predicted','lower','upper']],derived[['predicted','lower','upper']],rtol=0,atol=1e-10):raise ValueError('Covariate derived interval replay differs')
    _,summary=summarize(ledger)
    if summary!=study['metrics']:raise ValueError('Covariate metric replay differs')
    tails=read('tails.json')
    if set(tails)!=set(summary) or any(set(models)!={f'{mode}_{variant}' for mode in ('native','fixed') for variant in VARIANTS} for models in tails.values()):raise ValueError('Incomplete covariate event diagnostics')
    for period,models in tails.items():
        for model,record in models.items():
            part=ledger.loc[ledger.period.eq(period)&ledger.model.eq(model)];tail=part.observed.gt(35);onset=tail&part.previous.le(35);hit=part.observed.between(part.lower,part.upper)
            expected=dict(over35_n=int(tail.sum()),over35_dates=int(part.loc[tail,'date'].nunique()),over35_hits=int(hit[tail].sum()),
                onset35_n=int(onset.sum()),onset35_dates=int(part.loc[onset,'date'].nunique()),onset35_hits=int(hit[onset].sum()),
                onset35_bias=float((part.predicted-part.observed)[onset].mean()) if onset.any() else None)
            if record!=expected:raise ValueError('Covariate onset diagnostics differ')
    runtime=read('runtime.json');runs=read('runtime_runs.json')
    if runtime['study_sha256']!=digest('study.json') or runtime['runtime_runs_sha256']!=digest('runtime_runs.json') or runtime['protocol_sha256']!=digest('protocol.json') or runtime['prediction_sha256']!=digest('prediction.json'):
        raise ValueError('Covariate runtime lineage differs')
    if len(runs)!=3 or len({r['pid'] for r in runs})!=3 or {r['replica'] for r in runs}!={0,1,2}:raise ValueError('Three fresh runtime processes required')
    raw_query=raw.loc[raw.split.eq('query')]
    for variant in VARIANTS:
        reference=raw_query.loc[raw_query.variant.eq(variant)].reset_index(drop=True);values=[]
        for run in runs:
            if run['protocol_sha256']!=digest('protocol.json') or run['prediction_sha256']!=digest('prediction.json') or run['preparation_sha256']!=digest('preparation.json'):raise ValueError('Runtime source differs')
            indices=run['query_indices']
            wanted=np.unique(np.linspace(0,len(reference)-1,protocol['runtime']['queries'],dtype=int)).tolist()
            if indices!=wanted:raise ValueError('Runtime query selection differs')
            samples=[s for s in run['samples'] if s['variant']==variant]
            if len(samples)!=72 or {(s['index'],s['repeat']) for s in samples}!={(i,j) for i in indices for j in range(3)}:raise ValueError('Incomplete repeated runtime queries')
            for sample in samples:
                actual=reference.iloc[sample['index']][['q05','q50','q95']].to_numpy(float)
                if not np.allclose(sample['forecast'],actual,rtol=2e-5,atol=2e-4):raise ValueError('Covariate full-model runtime replay differs')
                if type(sample['nanoseconds']) is not int or sample['nanoseconds']<=0:raise ValueError('Invalid runtime duration')
                values.append(sample['nanoseconds']/1e6)
        m=runtime['models'][variant]
        if m!=dict(requests=len(values),median_ms=float(np.median(values)),p95_ms=float(np.quantile(values,.95))):raise ValueError('Covariate runtime summary differs')
    return dict(study=study,protocol=protocol,preparation=prep,input_audit=audit,runtime=runtime,tails=tails,bootstrap=read('bootstrap.json'))
