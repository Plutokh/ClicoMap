"""Fixed PM-only candidates on Seoul provisional May-October 2026 observations.

This diagnostic cannot replace the weather-dependent selected baseline study.
Prepare/score use the project environment; infer uses the pinned Timestral env.
"""
import argparse
import json
from pathlib import Path
import shutil
import sys
import time

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from scripts.research.compare_timestral_pm25 import digest, infer, interval_score, verify, WINDOW

WORK = ROOT/'tmp/planning/seoul62/pm-only'
SOURCE = ROOT/'data/seoul_daily_holdout/2026-11-04'
BUNDLE = ROOT/'data/pm_only_seasons/2026-11-04'
SIZES = {
    '28m': dict(folder=ROOT/'tmp/planning/timestral57/model',
        weights_sha='dfc83c6220937ce5fc6687b35a4df94cd25e28a2cfe6fb92a23dad6301b2015d',
        config_sha='0cdf44b8ea981191de53078e0a5ecbbd437046bd939a546d5dbe17868f71281f',
        model_revision='49b26409ac87b5935539a5d8ffe7f397b720db47'),
    '5m': dict(folder=ROOT/'tmp/planning/candidates59/model-5m',
        weights_sha='7ace108c4987e7f2a99a75a445240019d1d31c2117139d1bd05ffdfd25aca738',
        config_sha='b5f27f61513f8fd1a3aa996f3720d3679cb40bce5bcb08eb3dc320ce726e7c2f',
        model_revision='bdd20cfc15a3fea0e4cb5ccef37f8d3ca7aa335f')}


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes((json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False)+'\n').encode())


def past_windows(values, indices, window=WINDOW):
    """Target index t receives [t-window, t); NaNs are kept, never future-filled."""
    indices = np.asarray(indices)
    if indices.ndim != 1 or not len(indices) or indices.min() < window or indices.max() >= len(values):
        raise ValueError('Invalid next-day context indices')
    return np.lib.stride_tricks.sliding_window_view(np.asarray(values), window)[indices-window].astype(np.float32)


def statistical_points(series):
    import pandas as pd
    previous = series.shift(1)
    return pd.DataFrame(dict(persistence=previous, weekly=series.shift(7).fillna(previous),
        ewma=previous.ewm(alpha=.3, min_periods=1).mean()))


def prepare():
    import pandas as pd
    from clicomap.research_validation.policy_reliability import interval_radius
    WORK.mkdir(parents=True, exist_ok=True)
    protocol = dict(registered_at=pd.Timestamp.now(tz='UTC').isoformat(),
        study='PM-only diagnostic; not a selected-weather-model comparison',
        periods={'2026_May_Oct':['2026-05-01','2026-10-31'], 'May':['2026-05-01','2026-05-31'],
            'Summer':['2026-06-01','2026-08-31'], 'Autumn_partial':['2026-09-01','2026-10-31']},
        target_data_already_collected=True, forecast_scores_inspected_before_this_protocol=False,
        parameters='Reuse existing fixed 96-day Timestral, weekly-lag7 fallback-to-prior-day, EWMA(alpha=.3,adjust=True) recipes; no new-period tuning',
        calibration=['2024-07-01','2024-12-31'], high_day='Above per-district eligible pre-2024 observation P80',
        eligibility='Same numeric target and prior-day dates for all seven models; preserve missing context values',
        range='Native q05/q95 or frozen H2-2024 absolute residual radius; hybrid offsets q05-q50/q95-q50 around persistence',
        weights={k:{f:v for f,v in cfg.items() if f!='folder'} for k,cfg in SIZES.items()},
        threads=6, batch_size=128, no_model_promotion=True,
        limitations=['Provisional integer Seoul observations, no daily-hour completeness',
            'Seoul urban stations only, not national or independently confirmed labels',
            'Weather-dependent selected baseline absent: same-source meteorology credentials unavailable',
            'No live publication-time or pretrained-model contamination certification',
            'A forecast interval is not a policy-causal concentration/health effect interval'])
    if (WORK/'protocol.json').exists():
        raise FileExistsError('Inspect the existing study before repeating preparation')
    save(WORK/'protocol.json', protocol)
    cache = ROOT/'tmp/planning/quantile61/panel.parquet'
    receipt = json.loads((cache.parent/'panel-receipt.json').read_text(encoding='utf-8'))
    verify(cache, receipt['cache_sha256'])
    for name, expected in receipt['sources'].items(): verify(ROOT/name, expected)
    collection = json.loads((SOURCE/'collection.json').read_text(encoding='utf-8'))
    fresh_path = SOURCE/collection['normalized_file']; verify(fresh_path, collection['normalized_sha256'])
    history = pd.read_parquet(cache)
    fresh = pd.read_parquet(fresh_path)
    fresh['date'] = pd.to_datetime(fresh.date)
    sources = {cache.relative_to(ROOT).as_posix(): digest(cache), fresh_path.relative_to(ROOT).as_posix(): digest(fresh_path),
        'scripts/research/compare_forecast_candidates.py': digest(ROOT/'scripts/research/compare_forecast_candidates.py'),
        'scripts/research/compare_timestral_pm25.py': digest(ROOT/'scripts/research/compare_timestral_pm25.py')}
    frames = []; windows = []; started = time.perf_counter()
    for region in sorted(fresh.sgg_code.unique()):
        past = history.loc[history.sgg_code.eq(region), ['date','pm25']]
        new = fresh.loc[fresh.sgg_code.eq(region) & fresh.date.ge('2026-05-01'), ['date','pm25']]
        full = pd.concat([past, new]).sort_values('date').set_index('date').pm25
        if full.index.has_duplicates: raise ValueError('Overlapping source periods')
        full = full.reindex(pd.date_range(full.index.min(), '2026-10-31'))
        point = statistical_points(full)
        eligible = full.notna() & full.shift().notna()
        calibration = eligible & (full.index>='2024-07-01') & (full.index<='2024-12-31')
        p80 = full[eligible & (full.index<'2024-01-01')].quantile(.8)
        test = eligible & (full.index>='2026-05-01')
        indices = np.flatnonzero(test)
        windows.append(past_windows(full.to_numpy(), indices))
        table = point.loc[test].copy()
        table['region'] = region; table['date'] = full.index[test]; table['observed'] = full[test].to_numpy()
        table['training_p80'] = p80
        for name in point:
            table[name+'_radius'] = interval_radius(full[calibration]-point.loc[calibration, name])
        frames.append(table.reset_index(drop=True))
    pairs = pd.concat(frames, ignore_index=True)
    contexts = np.concatenate(windows)
    if not (np.isfinite(pairs.observed).all() and np.isfinite(pairs.persistence).all()):
        raise ValueError('Unpaired target/prior-day values')
    np.testing.assert_allclose(contexts[:, -1], pairs.persistence, rtol=1e-6)
    for size in SIZES:
        folder = WORK/size; folder.mkdir(exist_ok=True)
        np.save(folder/'contexts.npy', contexts)
        pairs.to_parquet(folder/'pairs.parquet', index=False)
    save(WORK/'preparation.json', dict(sources=sources, cache_dependencies=receipt['sources'],
        records=len(pairs), regions=int(pairs.region.nunique()), high_n=int(pairs.observed.gt(pairs.training_p80).sum()),
        context_missing=int(np.isnan(contexts).sum()), feature_seconds=time.perf_counter()-started,
        contexts_sha256=digest(WORK/'28m/contexts.npy'), pairs_sha256=digest(WORK/'28m/pairs.parquet')))
    print('Prepared paired PM-only targets:', len(pairs), flush=True)


def run_inference(size):
    cfg = SIZES[size]
    infer(WORK/size, cfg['folder'], 6, 128, **{k:v for k,v in cfg.items() if k!='folder'})


def score():
    import pandas as pd
    protocol = json.loads((WORK/'protocol.json').read_text(encoding='utf-8'))
    prep = json.loads((WORK/'preparation.json').read_text(encoding='utf-8'))
    for name,expected in prep['sources'].items(): verify(ROOT/name,expected)
    pairs = pd.read_parquet(WORK/'28m/pairs.parquet')
    verify(WORK/'28m/pairs.parquet', prep['pairs_sha256'])
    candidates = {}; runs = {}
    for name in ('persistence', 'weekly', 'ewma'):
        point = pairs[name].to_numpy(); radius = pairs[name+'_radius'].to_numpy()
        candidates[name] = (point, np.maximum(0., point-radius), point+radius)
    for size in SIZES:
        folder = WORK/size; run = json.loads((folder/'run.json').read_text(encoding='utf-8'))
        for name, key in [('forecasts.npy','forecast_sha256'), ('contexts.npy','input_sha256'), ('pairs.parquet','keys_sha256')]: verify(folder/name, run[key])
        if run['input_sha256'] != prep['contexts_sha256'] or run['keys_sha256'] != prep['pairs_sha256']:
            raise ValueError('Different evaluation windows or target order')
        q = np.load(folder/'forecasts.npy')
        native = np.maximum(0., q)
        candidates['timestral_'+size] = (native[:,1], native[:,0], native[:,2])
        center = pairs.persistence.to_numpy()
        candidates['persistence_timestral_'+size] = (center, np.maximum(0., center+q[:,0]-q[:,1]), center+q[:,2]-q[:,1])
        runs[size] = run
    ledgers = []
    for model, (point, lower, upper) in candidates.items():
        if not np.isfinite([point, lower, upper]).all() or (lower>point).any() or (point>upper).any(): raise ValueError('Invalid forecast range')
        ledgers.append(pairs[['region','date','observed','training_p80']].assign(model=model, predicted=point, lower=lower, upper=upper))
    ledger = pd.concat(ledgers, ignore_index=True)
    from scripts.research.compare_quantile_forecasts import summarize
    summaries = {}; metrics = []
    for period, (start, end) in protocol['periods'].items():
        selected=ledger[ledger.date.between(start,end)].assign(period=period)
        regional, summary = summarize(selected)
        for model, part in selected.groupby('model'):
            high=part.observed.gt(part.training_p80)
            metrics_for_model=summary[period][model]
            metrics_for_model.update(high_event_dates=int(part.loc[high,'date'].nunique()),
                high_regions=int(part.loc[high,'region'].nunique()),
                high_hits=int(part.observed.between(part.lower,part.upper)[high].sum()),
                pooled_high_coverage=float(part.observed.between(part.lower,part.upper)[high].mean()),
                pooled_high_bias=float((part.predicted-part.observed)[high].mean()),
                median_high_cases_per_region=float(regional.loc[regional.model.eq(model),'high_n'].median()))
        metrics.append(regional); summaries[period] = summary[period]
    BUNDLE.mkdir(parents=True, exist_ok=True)
    output = BUNDLE/'paired_forecasts.parquet'; ledger.to_parquet(output, index=False)
    pd.concat(metrics).to_csv(BUNDLE/'regional_metrics.csv', index=False,lineterminator='\n')
    pairs.groupby('region',as_index=False)[['training_p80','persistence_radius','weekly_radius','ewma_radius']].first().to_csv(BUNDLE/'frozen_calibration.csv',index=False,lineterminator='\n')
    save(BUNDLE/'study.json', dict(metrics=summaries, runs=runs, preparation=prep,
        paired_forecasts_sha256=digest(output), baseline_definition='Persistence/EWMA/weekly only; archived weather-selected baseline is not evaluated here',
        aggregation='MAE/width/interval-score: mean regional metric; coverage/high coverage: median regional rate. Pooled high rates/counts and distinct event dates separately reported; spatial rows are not independent events.',
        producer_sha256=digest(Path(__file__)), metric_producer_sha256=digest(ROOT/'scripts/research/compare_quantile_forecasts.py'),
        no_model_promotion=True, source_final_confirmed=False, causal_policy_effect_validated=False))
    shutil.copyfile(WORK/'protocol.json', BUNDLE/'protocol.json')
    print(json.dumps(summaries, indent=2), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('stage', choices=['prepare','infer','score'])
    parser.add_argument('--size', choices=list(SIZES), default='28m')
    args = parser.parse_args()
    if args.stage == 'prepare': prepare()
    elif args.stage == 'infer': run_inference(args.size)
    else: score()
