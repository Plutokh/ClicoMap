"""Reproduce the Korean 2025 next-day PM2.5 hindcast with offline Timestral-28M.

Run 'prepare' and 'score' in the project environment, 'infer' in the isolated
Timestral environment. The model process receives past PM only, never labels.
"""
import argparse
import hashlib
import json
from pathlib import Path
import sys
import time

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
WORK = ROOT / 'tmp/planning/timestral57'
ARCHIVE = ROOT / 'tmp/planning/policy-reliability-2026-10-13-reviewed'
EVIDENCE = ROOT / 'data/policy_reliability/2026-10-13'
WINDOW = 96
WEIGHTS_SHA = 'dfc83c6220937ce5fc6687b35a4df94cd25e28a2cfe6fb92a23dad6301b2015d'
CONFIG_SHA = '0cdf44b8ea981191de53078e0a5ecbbd437046bd939a546d5dbe17868f71281f'
SOURCE_REV = 'a534bdbd244d64f3d9d743f46c7bf6fc330ed4ff'
MODEL_REV = '49b26409ac87b5935539a5d8ffe7f397b720db47'


def digest(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def verify(path, expected):
    if digest(path) != expected:
        raise ValueError(f'Unexpected fingerprint: {path}')


def prepare(work):
    import pandas as pd
    from clicomap.data_access.policy_history import quality_checked_observations
    receipt = json.loads((EVIDENCE/'evaluation.json').read_text(encoding='utf-8'))
    observation = ROOT/'clicomap/data/processed/pm25_sgg_daily.parquet'
    reference = ARCHIVE/'forecast_daily_2025.csv'
    verify(observation, next(v for k,v in receipt['sources'].items() if k.endswith(observation.name)))
    verify(reference, receipt['outputs'][reference.name]['sha256'])
    obs = quality_checked_observations(pd.read_parquet(observation))
    obs['pm25'] = obs.pm25.where(np.isfinite(obs.pm25) & obs.pm25.ge(0))
    obs['sgg_code'] = obs.sgg_code.astype(str)
    obs['date'] = pd.to_datetime(obs.date)
    grid = obs.pivot(index='date', columns='sgg_code', values='pm25')
    grid = grid.reindex(pd.date_range(grid.index.min(), grid.index.max()))
    previous = grid.shift()
    eligible = grid.notna() & previous.notna()
    cutoff = grid.where(eligible).loc[:'2023-12-31'].quantile(.8)
    pairs = pd.read_csv(reference, dtype={'region':str}, parse_dates=['date'])
    days = grid.index.get_indexer(pairs.date)
    regions = grid.columns.get_indexer(pairs.region)
    if (pairs.duplicated(['date','region']).any() or min(days)<WINDOW or min(regions)<0
            or not pairs.date.dt.year.eq(2025).all()
            or len(pairs)!=int(eligible.loc['2025'].sum().sum())):
        raise ValueError('Incomplete or mismatched test calendar')
    series = grid.to_numpy().T
    np.testing.assert_allclose(series[regions, days], pairs.observed, rtol=1e-12)
    np.testing.assert_allclose(series[regions, days-1], pairs.persistence, rtol=1e-12)
    # Sliding window starts at target-WINDOW, includes target-1, excludes target.
    windows = np.lib.stride_tricks.sliding_window_view(series, WINDOW, axis=1)
    contexts = windows[regions, days-WINDOW].astype(np.float32)
    pairs['training_p80'] = cutoff.reindex(pairs.region).to_numpy()
    if pairs.training_p80.isna().any():
        raise ValueError('Missing historical high-day threshold')
    pairs['high_day'] = pairs.observed.gt(pairs.training_p80)
    work.mkdir(parents=True, exist_ok=True)
    np.save(work/'contexts.npy', contexts)
    pairs.to_parquet(work/'pairs.parquet', index=False)
    print(f'{len(pairs):,} paired region-days, {pairs.region.nunique()} regions, {pairs.high_day.sum():,} high days')


def infer(work, model_dir, threads, batch_size, *, weights_sha=WEIGHTS_SHA, config_sha=CONFIG_SHA, model_revision=MODEL_REV):
    from importlib.metadata import distribution, version
    import torch
    from timestral import TimestralForecaster
    verify(model_dir/'model.safetensors', weights_sha)
    verify(model_dir/'config.json', config_sha)
    installed = distribution('timestral').read_text('direct_url.json')
    if json.loads(installed or '{}').get('vcs_info',{}).get('commit_id') != SOURCE_REV:
        raise ValueError('Install the pinned official Timestral revision')
    torch.set_num_threads(threads)
    torch.set_num_interop_threads(1)
    engine = TimestralForecaster.from_pretrained(str(model_dir), device='cpu', local_files_only=True)
    contexts = np.load(work/'contexts.npy', mmap_mode='r')
    values = np.empty((len(contexts),3), dtype=np.float32)
    start = time.monotonic()
    for i in range(0,len(contexts),batch_size):
        batch = contexts[i:i+batch_size].copy()
        forecast = engine.forecast(batch, prediction_length=1)
        output = np.column_stack([forecast.quantile(q).flatten().cpu().numpy() for q in (.05,.5,.95)])
        if not np.isfinite(output).all() or (np.diff(output,axis=1)<0).any():
            raise ValueError(f'Invalid quantiles in batch starting at row {i}')
        values[i:i+len(batch)] = output
        if i==0 or i//batch_size%64==0:
            print(f'inferred {i+len(batch)}/{len(contexts)} in {time.monotonic()-start:.1f}s',flush=True)
    np.save(work/'forecasts.npy',values)
    run = dict(code_revision=SOURCE_REV, weights_revision=model_revision, weights_sha256=weights_sha,
               config_sha256=config_sha, package=version('timestral'), torch=str(torch.__version__),
               device='cpu', threads=threads, batch_size=batch_size, context_days=WINDOW,
               seconds=time.monotonic()-start, input_sha256=digest(work/'contexts.npy'),
               keys_sha256=digest(work/'pairs.parquet'), forecast_sha256=digest(work/'forecasts.npy'))
    (work/'run.json').write_text(json.dumps(run,indent=2),encoding='utf-8')


def interval_score(observed, lower, upper):
    """90% central interval score; smaller rewards sharp, well-calibrated ranges."""
    miss = np.maximum(lower-observed,0) + np.maximum(observed-upper,0)
    return upper-lower + 20*miss


def score(work):
    import pandas as pd
    from clicomap.research_validation.policy_reliability import metrics
    run=json.loads((work/'run.json').read_text(encoding='utf-8'))
    for name,key in [('contexts.npy','input_sha256'),('pairs.parquet','keys_sha256'),('forecasts.npy','forecast_sha256')]:
        verify(work/name,run[key])
    pairs=pd.read_parquet(work/'pairs.parquet')
    pairs[['timestral_lower','timestral','timestral_upper']]=np.load(work/'forecasts.npy')
    groups = {'all':np.ones(len(pairs),dtype=bool), 'high_training_p80':pairs.high_day,
              'winter':pairs.date.dt.month.isin([12,1,2]), 'spring':pairs.date.dt.month.isin([3,4,5]),
              'summer':pairs.date.dt.month.isin([6,7,8]), 'autumn':pairs.date.dt.month.isin([9,10,11])}
    rows=[]
    for group,mask in groups.items():
        for region,part in pairs.loc[mask].groupby('region',sort=True):
            for model in ('selected_pretest','persistence','timestral'):
                observed=part.observed.to_numpy()
                predicted=part[model].to_numpy()
                lower=part[model+'_lower'].to_numpy()
                upper=part[model+'_upper'].to_numpy()
                rows.append(dict(group=group,region=region,model=model,
                                 **metrics(observed,predicted,lower,upper),
                                 underprediction_rate=float(np.mean(predicted<observed)),
                                 interval_score=float(interval_score(observed,lower,upper).mean())))
    by_region=pd.DataFrame(rows)
    # Match the original regional metrics, including the exact training-P80 membership.
    keys=['region','model','group']
    comparable=['n','mae','rmse','bias','coverage','mean_width']
    frozen=pd.read_csv(EVIDENCE/'forecast_metrics.csv',dtype={'region':str})
    expected=frozen[frozen.model.isin(['persistence','selected_pretest'])].set_index(keys).sort_index()
    actual=by_region[by_region.model!='timestral'].set_index(keys).sort_index()
    pd.testing.assert_index_equal(actual.index,expected.index)
    np.testing.assert_allclose(actual[comparable],expected[comparable],rtol=1e-8,atol=1e-9)
    summary={}
    for model,part in by_region.groupby('model'):
        all_days=part[part.group=='all']
        high=part[part.group=='high_training_p80']
        summary[model]=dict(pairs=int(all_days.n.sum()),regions=len(all_days),high_pairs=int(high.n.sum()),
            mae=all_days.mae.mean(),coverage=all_days.coverage.median(),mean_width=all_days.mean_width.mean(),
            interval_score=all_days.interval_score.mean(),high_bias=high.bias.median(),
            high_mae=high.mae.mean(),high_underprediction_rate=high.underprediction_rate.median(),
            high_coverage=high.coverage.median())
    trial=summary['timestral']
    past=summary['selected_pretest']
    gates=dict(high_bias=abs(trial['high_bias'])<abs(past['high_bias']),
               mae=trial['mae']<=past['mae'],
               coverage=abs(trial['coverage']-.90)<abs(past['coverage']-.90) and .88<=trial['coverage']<=.92,
               interval_score=trial['interval_score']<=past['interval_score'])
    result=dict(models=summary,gates={k:bool(v) for k,v in gates.items()},historical_demo_eligible=all(gates.values()),
                input_availability_at_issue_verified=False,pretraining_overlap_verified=False,
                baseline_sha256=digest(ARCHIVE/'forecast_daily_2025.csv'),run=run)
    pairs.to_parquet(work/'paired_forecasts_2025.parquet',index=False)
    by_region.to_csv(work/'regional_metrics.csv',index=False)
    (work/'comparison.json').write_text(json.dumps(result,indent=2,allow_nan=False),encoding='utf-8')
    print(json.dumps(result,indent=2,allow_nan=False))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('stage', choices=['prepare','infer','score'])
    parser.add_argument('--work',type=Path,default=WORK)
    parser.add_argument('--model',type=Path,default=WORK/'model')
    parser.add_argument('--threads',type=int,default=6)
    parser.add_argument('--batch-size',type=int,default=128)
    args=parser.parse_args()
    if args.stage=='prepare':
        prepare(args.work)
    elif args.stage=='infer':
        infer(args.work,args.model,args.threads,args.batch_size)
    else:
        score(args.work)


if __name__=='__main__':
    main()
