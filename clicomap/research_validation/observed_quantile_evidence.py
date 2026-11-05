"""Replay nonlinear observed-input forecast summaries without fitting models."""
from hashlib import sha256
import json
from pathlib import Path

import numpy as np
import pandas as pd

from .pm_autoregressive import padding,summarize
from .timestral_covariate_inputs import VARIANTS


def load(directory):
    directory=Path(directory);read=lambda name:json.loads((directory/name).read_text(encoding='utf-8'))
    digest=lambda name:sha256((directory/name).read_bytes()).hexdigest()
    study=read('study.json');protocol=read('protocol.json');fit=read('fit.json')
    expected={'protocol.json','fit.json','raw_query.parquet','raw_calibration.parquet','paired_forecasts.parquet','calibration.csv','regional_metrics.csv','bootstrap.json'}
    if study['version']!='observed_quantile_ablation_v1' or study['no_model_promotion'] is not True or study['retrospective_diagnostic'] is not True or study['publication_times_verified'] is not False or set(study['files'])!=expected:
        raise ValueError('Observed quantile research scope differs')
    for name,expected_hash in study['files'].items():
        if digest(name)!=expected_hash:raise ValueError('Observed quantile evidence changed')
    if fit['protocol_sha256']!=digest('protocol.json') or protocol['variants']!=VARIANTS or fit['no_outer_score_selection'] is not True:
        raise ValueError('Observed quantile lineage differs')
    raw=pd.read_parquet(directory/'raw_query.parquet');cal=pd.read_parquet(directory/'raw_calibration.parquet');ledger=pd.read_parquet(directory/'paired_forecasts.parquet')
    corrections=pd.read_csv(directory/'calibration.csv',dtype={'region':str})
    if raw.duplicated(['variant','region','date']).any() or cal.duplicated(['variant','region','date']).any() or corrections.duplicated(['variant','region']).any():raise ValueError('Duplicate quantile identities')
    if set(raw.variant)!=set(VARIANTS) or set(cal.variant)!=set(VARIANTS):raise ValueError('Missing quantile candidates')
    identity=None
    for variant in VARIANTS:
        q=raw.loc[raw.variant.eq(variant)];c=cal.loc[cal.variant.eq(variant)];current=q[['region','date','period','observed','training_p80']].reset_index(drop=True)
        if identity is None:identity=current
        elif not identity.equals(current):raise ValueError('Quantile comparison cases differ')
        if len(c)!=fit['calibration_rows'] or not c.date.between(*protocol['calibration']).all() or q.date.min()<=c.date.max():raise ValueError('Quantile calibration dates differ')
        low=c[['q05','q50','q95']].min(axis=1);high=c[['q05','q50','q95']].max(axis=1)
        rows=corrections.loc[corrections.variant.eq(variant)].set_index('region')
        if set(rows.index)!=set(c.region):raise ValueError('Calibration regions differ')
        for region,part in c.groupby('region'):
            amount=padding(part.observed,low.loc[part.index],high.loc[part.index])
            if rows.loc[region,'n']!=len(part) or not np.isclose(rows.loc[region,'padding'],amount,rtol=0,atol=1e-10):raise ValueError('Quantile padding replay differs')
        lower=q[['q05','q50','q95']].min(axis=1).to_numpy();upper=q[['q05','q50','q95']].max(axis=1).to_numpy()
        for calibrated in (False,True):
            pad=q.region.map(rows.padding).to_numpy() if calibrated else 0
            derived=q[['region','date']].assign(predicted=q.q50,lower=np.maximum(0,lower-pad),upper=upper+pad).sort_values(['region','date']).reset_index(drop=True)
            actual=ledger.loc[ledger.model.eq(variant+('_cqr' if calibrated else ''))].sort_values(['region','date']).reset_index(drop=True)
            wanted=q[['region','date','period','observed','training_p80']].sort_values(['region','date']).reset_index(drop=True)
            if not wanted.equals(actual[wanted.columns]) or not np.allclose(derived[['predicted','lower','upper']],actual[['predicted','lower','upper']],rtol=0,atol=1e-10):raise ValueError('Derived observed quantile replay differs')
    _,summary=summarize(ledger)
    if summary!=study['metrics']:raise ValueError('Observed quantile metric replay differs')
    result=dict(study=study,protocol=protocol,fit=fit,bootstrap=read('bootstrap.json'))
    if (directory/'runtime.json').exists():
        runtime=read('runtime.json');timing=read('runtime_protocol.json');runs=read('runtime_runs.json')
        if runtime['study_sha256']!=digest('study.json') or runtime['protocol_sha256']!=digest('runtime_protocol.json') or runtime['runtime_runs_sha256']!=digest('runtime_runs.json') or timing['fit_sha256']!=digest('fit.json'):
            raise ValueError('Quantile cost lineage differs')
        if len(runs)!=3 or len({r['pid'] for r in runs})!=3 or {r['replica'] for r in runs}!={0,1,2}:raise ValueError('Three fresh quantile cost runs required')
        if len(timing['queries'])!=24 or len({(q['region'],q['date']) for q in timing['queries']})!=24:raise ValueError('Quantile cost keys differ')
        for variant in VARIANTS:
            reference=raw.loc[raw.variant.eq(variant)].set_index(['region','date']);values=[]
            for run in runs:
                if run['protocol_sha256']!=digest('runtime_protocol.json') or run['fit_sha256']!=digest('fit.json'):raise ValueError('Quantile timed model differs')
                samples=[s for s in run['samples'] if s['variant']==variant]
                if len(samples)!=72 or {(s['query'],s['repeat']) for s in samples}!={(i,j) for i in range(24) for j in range(3)}:raise ValueError('Incomplete quantile timed queries')
                for sample in samples:
                    key=timing['queries'][sample['query']];wanted=reference.loc[(key['region'],pd.Timestamp(key['date'])),['q05','q50','q95']].to_numpy(float)
                    if not np.allclose(sample['forecast'],wanted,rtol=1e-10,atol=1e-10):raise ValueError('Timed quantile model replay differs')
                    if type(sample['nanoseconds']) is not int or sample['nanoseconds']<=0:raise ValueError('Invalid quantile duration')
                    values.append(sample['nanoseconds']/1e6)
            if runtime['models'][variant]!=dict(requests=len(values),median_ms=float(np.median(values)),p95_ms=float(np.quantile(values,.95))):raise ValueError('Quantile cost summary differs')
        result.update(runtime=runtime,runtime_protocol=timing)
    return result
