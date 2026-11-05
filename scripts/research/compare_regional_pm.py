"""Additive six-region PM study. Register before prepare/fit/infer/score.

Use .venv-policy for all stages except infer (timestral57/env). No network,
provider, parameter updates to Timestral, or operational/default promotion.
"""
import argparse
from datetime import datetime, timezone
from hashlib import file_digest
import json
from pathlib import Path
import sys
from time import perf_counter

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
DIRECTORY = ROOT / 'data/regional_pm/2026-11-05'
WORK = ROOT / 'tmp/planning/regional_pm87'
PANEL = ROOT / 'tmp/planning/quantile61/panel.parquet'
HISTORY = ROOT / 'data/timestral_hindcast/2026-11-03/paired_forecasts_2025.parquet'
WINTER = ROOT / 'data/timestral_hybrid/2026-11-03/forecast_days.parquet'
REGIONS = {'31140': '울산 남구', '26440': '부산 강서구', '26290': '부산 남구',
           '44270': '충남 당진시', '46130': '전남 여수시', '44825': '충남 태안군'}
MODELS = ['persistence', 'ridge_pm', 'hgb_pm', 'timestral_pm']


def digest(path):
    with Path(path).open('rb') as stream:
        return file_digest(stream, 'sha256').hexdigest()


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('x', encoding='utf-8', newline='\n') as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2, allow_nan=False)
        stream.write('\n')


def verify(path, expected):
    if digest(path) != expected:
        raise ValueError('Changed registered evidence: ' + str(path))


def register():
    import sklearn
    from scripts.research.compare_timestral_pm25 import SOURCE_REV, WEIGHTS_SHA, CONFIG_SHA
    cache = read(PANEL.parent / 'panel-receipt.json')
    verify(PANEL, cache['cache_sha256'])
    for path, expected in cache['sources'].items():
        verify(ROOT / path, expected)
    dependencies = [Path(__file__), ROOT / 'clicomap/research_validation/regional_pm.py',
                    ROOT / 'clicomap/research_validation/observation_lag.py',
                    ROOT / 'clicomap/research_validation/pm_autoregressive.py',
                    ROOT / 'clicomap/research_validation/policy_reliability.py']
    save(DIRECTORY / 'protocol.json', dict(
        version='six_regional_pm_validation_v1', registered_at=datetime.now(timezone.utc).isoformat(),
        regions=REGIONS, selection='Fixed industrial/port/power policy contexts, before seeing this experiment scores. Six case regions, not a national representative sample.',
        train_end='2024-06-30', calibration=['2024-07-01', '2024-12-31'],
        periods={'2025': ['2025-01-01', '2025-12-31'], '2026_Jan_Apr': ['2026-01-01', '2026-04-30']},
        horizons=[1, 2], models=MODELS,
        eligibility='Same observed T/T-1/T-2 for both horizons and all four PM methods; intersect archived weather baseline availability for evaluation. Calendar gaps preserved. Calibrations require T/T-1/T-2; no target imputation.',
        features='Reuse fixed PM lag/rolling/calendar design; observations stop at T-h, target calendar stays T. Local ridge per region; HGB pooled over these six regions with categorical region. This is not held-out geography training.',
        ridge_alpha=10., tree=dict(max_iter=100, max_leaf_nodes=15, min_samples_leaf=80,
            l2_regularization=1., early_stopping=False, random_state=66),
        quantiles=[.05, .5, .95], sklearn=sklearn.__version__,
        calibration_rule='Separate region/model/horizon nonnegative CQR on2024H2 only; ceil((n+1)*0.9) rank, >=60 days. Repair crossing by min/max; point=q50. All physical predictions clipped at0; native Timestral values archived before clipping.',
        legacy_weather='Frozen selected_pretest center/interval for2025 and frozen same-parameter replay center/baseline interval for2026Jan-Apr. Only horizon1. Original residual-radius interval; not refitted or relabelled as CQR. No horizon2 legacy-weather estimate.',
        timestral=dict(source=SOURCE_REV, weights_sha256=WEIGHTS_SHA, config_sha256=CONFIG_SHA,
            context=96, threads=6, batch=32, local_files_only=True, parameter_updates=False,
            step='prediction_length=h; select quantiles[:,0,h-1,:]. Past context only, no labels or covariates.'),
        subsets=['all', 'observed>35', 'observed>eligible2018-2023regionalP80', 'observedT>35 and observedT-1<=35'],
        metrics=['MAE', 'RMSE', 'bias', 'underprediction_rate', 'coverage', 'width', 'interval_score_alpha0.1'],
        alert_rules=['point_gt35', 'upper_gt35'],
        alerts='Actual observed>35. TP/FN/FP/TN, onset misses, recall/precision/false-positive rate. Upper bound threshold is an alert heuristic, not a probability. No assumed policy efficacy.',
        decision_sensitivity=dict(missed_to_false_alarm_cost_ratios=[1, 5, 10, 25, 100],
            loss='FP + ratio*FN', scope='Illustrative relative decision losses only, not actual KRW, health benefits, or deployable policy recommendation'),
        bootstrap=dict(block_days=7, repeats=1000, seed=87, dates_joint_across_regions=True,
            contrasts='Every PM method vs HGB within horizon; each method horizon2 vs horizon1. High35 mask supplied as threshold to existing block metric. At least5high-event dates before consistency claims.'),
        cost=dict(threads=6, queries=24, warmups=2, repeats=3, selection='Evenly indexed key order, no error selection',
            scope='Prepared model and features/contexts, all3quantiles; excludes loading/features/source-validation/CQR/LLM/UI. Single and24query batches measured sequentially without concurrent model jobs.'),
        sources={p.relative_to(ROOT).as_posix(): digest(p) for p in [PANEL, PANEL.parent / 'panel-receipt.json', HISTORY, WINTER,
            ROOT / 'tmp/planning/policy-reliability-2026-10-13-reviewed/model_selection.json',
            ROOT / 'data/timestral_hybrid/2026-11-03/protocol.json', ROOT / 'clicomap/data/static/sgg.geojson']},
        source_dependencies=cache['sources'], contract_sha256={p.relative_to(ROOT).as_posix(): digest(p) for p in dependencies},
        source_status={'2018_2025': 'AirKorea final hourly -> quality-filtered regional daily', '2026_Jan_Apr': 'Previously reviewed domestic archive, not verified final publication status'},
        source_publication_times_verified=False, pretraining_overlap_verified=False,
        previously_inspected_periods=True, blind_validation=False, spatial_holdout=False,
        model_default_changed=False, policy_causal_effect_validated=False, actual_llm_calls=0))
    print('Registered six regions/two periods/horizons and decision diagnostics before fitting/scoring', flush=True)


def protocol():
    p = read(DIRECTORY / 'protocol.json')
    amendment = DIRECTORY / 'environment-amendment.json'
    changes = read(amendment)['changes'] if amendment.exists() else {}
    for group in ['sources', 'source_dependencies', 'contract_sha256']:
        for path, expected in p[group].items():
            if group == 'contract_sha256' and path in changes:
                change = changes[path]
                if change['registered_sha256'] != expected:
                    raise ValueError('Amendment does not match registered contract')
                verify(DIRECTORY / change['registered_snapshot'], expected)
                verify(ROOT / path, change['amended_sha256'])
            else:
                verify(ROOT / path, expected)
    return p


def preparation():
    p = protocol()
    receipt = read(WORK / 'preparation.json')
    verify(DIRECTORY / 'protocol.json', receipt['protocol_sha256'])
    for path, expected in receipt['files'].items():
        verify(WORK / path, expected)
    return p, receipt


def weather_reference():
    import pandas as pd
    past = pd.read_parquet(HISTORY).rename(columns={'selected_pretest': 'predicted', 'selected_pretest_lower': 'lower', 'selected_pretest_upper': 'upper'})
    winter = pd.read_parquet(WINTER).rename(columns={'center': 'predicted', 'baseline_lower': 'lower', 'baseline_upper': 'upper'})
    fields = ['region', 'date', 'observed', 'predicted', 'lower', 'upper']
    return pd.concat([past[fields], winter.loc[winter.date.le('2026-04-30'), fields]], ignore_index=True).query('region in @REGIONS')


def prepare():
    import pandas as pd
    from clicomap.research_validation.observation_lag import lagged_features, pm_context
    p = protocol()
    if (WORK / 'preparation.json').exists():
        raise FileExistsError('Preserve successful preparation')
    WORK.mkdir(parents=True, exist_ok=True)
    started = perf_counter()
    table = pd.read_parquet(PANEL, columns=['sgg_code', 'date', 'pm25'])
    table = table.loc[table.sgg_code.isin(p['regions'])].copy()
    if table.duplicated(['sgg_code', 'date']).any() or set(table.sgg_code) != set(p['regions']):
        raise ValueError('Missing or duplicate regional histories')
    table.to_parquet(DIRECTORY / 'pm-daily.parquet', index=False)
    weather = weather_reference().set_index(['region', 'date']).sort_index()
    keys, omissions, coverage = [], [], []
    frames = {h: [] for h in p['horizons']}
    contexts = {h: [] for h in frames}
    for region in sorted(p['regions']):
        local = table.loc[table.sgg_code.eq(region)].sort_values('date')
        y = local.set_index('date').pm25.reindex(pd.date_range('2018-01-01', '2026-04-30'))
        if np.isinf(y).any() or y.dropna().lt(0).any():
            raise ValueError('Invalid physical observations')
        eligible = y.notna() & y.shift(1).notna() & y.shift(2).notna()
        cutoff = float(y.where(y.shift(1).notna()).loc[:'2023-12-31'].quantile(.8))
        full = {h: lagged_features(y, h) for h in frames}
        for h, x in full.items():
            x['region_index'] = float(sorted(p['regions']).index(region))
            train = x.assign(region=region, observed=y)
            train = train.loc[(train.index <= pd.Timestamp(p['train_end'])) & train.observed.notna() & train.lag_1.notna()]
            train.rename_axis('date').reset_index().to_parquet(WORK / f'train-{h}-{region}.parquet', index=False)
        for year, part in y.groupby(y.index.year):
            coverage.append(dict(region=region, year=int(year), expected=len(part), valid=int(part.notna().sum())))
        for t in y.loc[p['calibration'][0]:].index:
            period = 'calibration' if t <= pd.Timestamp(p['calibration'][1]) else ('2025' if t.year == 2025 else '2026_Jan_Apr')
            if not eligible.loc[t] or (period != 'calibration' and (region, t) not in weather.index):
                omissions.append(dict(region=region, date=str(t.date()), missing_observed=not bool(eligible.loc[t]), missing_legacy=(region, t) not in weather.index))
                continue
            if period != 'calibration':
                if not np.isclose(weather.loc[(region, t), 'observed'], y.loc[t], rtol=0, atol=1e-9):
                    raise ValueError('Legacy/current target mismatch')
            keys.append(dict(region=region, date=t, observed=float(y.loc[t]), previous=float(y.loc[t-pd.Timedelta(days=1)]), training_p80=cutoff,
                split='calibration' if period == 'calibration' else 'evaluation', period=period))
            for h in frames:
                frames[h].append(full[h].loc[t].to_dict())
                contexts[h].append(pm_context(y, t, h, p['timestral']['context']))
    keyframe = pd.DataFrame(keys)
    keyframe.to_parquet(WORK / 'keys.parquet', index=False)
    evaluation = keyframe.loc[keyframe.split.eq('evaluation')]
    reference = evaluation[['region', 'date', 'period', 'observed', 'previous', 'training_p80']].merge(weather.reset_index().drop(columns='observed'), on=['region', 'date'], validate='one_to_one')
    reference.assign(horizon=1, model='selected_weather').to_parquet(DIRECTORY / 'legacy-weather.parquet', index=False)
    for h in frames:
        pd.DataFrame(frames[h]).to_parquet(WORK / f'features_h{h}.parquet', index=False)
        np.save(WORK / f'contexts_h{h}.npy', np.asarray(contexts[h], dtype=np.float32))
    save(DIRECTORY / 'coverage.json', dict(years=coverage, omitted=omissions, counts=keyframe.groupby('period').size().to_dict(),
        targets_not_imputed=True, hourly_completeness_newly_verified=False))
    save(WORK / 'preparation.json', dict(protocol_sha256=digest(DIRECTORY / 'protocol.json'), files={x.name: digest(x) for x in WORK.iterdir() if x.is_file()},
        data_files={x.name: digest(x) for x in DIRECTORY.iterdir() if x.name in ['coverage.json', 'legacy-weather.parquet', 'pm-daily.parquet']},
        keys=len(keys), seconds=perf_counter()-started))
    print('Prepared', len(keys), 'paired calibration/evaluation keys; omissions', len(omissions), flush=True)


def fit():
    import joblib
    import pandas as pd
    import sklearn
    from sklearn.ensemble import HistGradientBoostingRegressor
    from threadpoolctl import threadpool_limits
    from clicomap.research_validation.policy_reliability import Ridge
    p, prep = preparation()
    if (WORK / 'fit.json').exists():
        raise FileExistsError('Never refit after scoring')
    if sklearn.__version__ != p['sklearn']:
        raise ValueError('Registered library version differs')
    keys = pd.read_parquet(WORK / 'keys.parquet')
    models, outputs, times = {}, [], {}
    with threadpool_limits(limits=p['cost']['threads']):
        for h in p['horizons']:
            start = perf_counter()
            x = pd.read_parquet(WORK / f'features_h{h}.parquet')
            train = pd.concat([pd.read_parquet(WORK / f'train-{h}-{r}.parquet') for r in sorted(p['regions'])], ignore_index=True)
            if train.date.max() > pd.Timestamp(p['train_end']):
                raise ValueError('Training label beyond cutoff')
            ridge_cols = [c for c in x if c != 'region_index']
            output = keys.assign(horizon=h, persistence=x.lag_1.to_numpy())
            ridge = np.empty(len(keys))
            for region, local in train.groupby('region'):
                m = Ridge.fit(local[ridge_cols], local.observed, p['ridge_alpha'])
                models[f'h{h}_ridge_{region}'] = m
                ids = keys.index[keys.region.eq(region)]
                ridge[ids] = np.maximum(0, m.predict(x.loc[ids, ridge_cols]))
            output['ridge'] = ridge
            for name, quantile in zip(['q05', 'q50', 'q95'], p['quantiles']):
                m = HistGradientBoostingRegressor(**p['tree'], loss='quantile', quantile=quantile,
                    categorical_features=[list(x).index('region_index')]).fit(train[list(x)], train.observed)
                output[name] = np.maximum(0, m.predict(x))
                models[f'h{h}_{name}'] = m
            outputs.append(output)
            times[str(h)] = dict(seconds=perf_counter()-start, train_rows=len(train), min_label=str(train.date.min().date()), max_label=str(train.date.max().date()))
            print('Fixed local training', h, times[str(h)], flush=True)
    pd.concat(outputs, ignore_index=True).to_parquet(WORK / 'cheap.parquet', index=False)
    joblib.dump(models, WORK / 'models.joblib')
    save(WORK / 'fit.json', dict(protocol_sha256=digest(DIRECTORY / 'protocol.json'), preparation_sha256=digest(WORK / 'preparation.json'),
        files={name: digest(WORK / name) for name in ['cheap.parquet', 'models.joblib']}, times=times))


def measure(call, indices, spec):
    for _ in range(spec['warmups']):
        call(indices)
        for i in indices:
            call([int(i)])
    single, batch = [], []
    for _ in range(spec['repeats']):
        for i in indices:
            tick = perf_counter(); call([int(i)]); single.append((perf_counter()-tick)*1000)
        tick = perf_counter(); call(indices); batch.append((perf_counter()-tick)*1000)
    return dict(single_median_ms=float(np.median(single)), single_p95_ms=float(np.quantile(single, .95)), batch_median_ms=float(np.median(batch)),
        batch_size=len(indices), single_samples_ms=single, batch_samples_ms=batch)


def infer():
    from importlib.metadata import distribution
    import torch
    from timestral import TimestralForecaster
    from scripts.research.adapt_timestral_pm25 import MODEL, read_distribution
    from clicomap.research_validation.regional_pm import target_quantiles
    p, prep = preparation()
    if (WORK / 'inference.json').exists():
        raise FileExistsError('Preserve frozen inference')
    spec = p['timestral']
    verify(MODEL / 'model.safetensors', spec['weights_sha256']); verify(MODEL / 'config.json', spec['config_sha256'])
    if read_distribution(distribution('timestral')) != spec['source']:
        raise ValueError('Pinned official source required')
    torch.set_num_threads(spec['threads']); torch.set_num_interop_threads(1)
    tick = perf_counter(); engine = TimestralForecaster.from_pretrained(str(MODEL), device='cpu', local_files_only=True)
    load_seconds = perf_counter()-tick
    times, files = {}, {}
    for h in p['horizons']:
        x = np.load(WORK / f'contexts_h{h}.npy', mmap_mode='r'); chunks = []; tick = perf_counter()
        for i in range(0, len(x), spec['batch']):
            forecast = engine.forecast(np.array(x[i:i+spec['batch']], copy=True), prediction_length=h)
            chunks.append(target_quantiles(forecast.quantiles.cpu().numpy(), engine.quantile_levels, h))
        q = np.concatenate(chunks)
        np.save(WORK / f'timestral-native-h{h}.npy', q)
        indices = np.linspace(0, len(x)-1, p['cost']['queries'], dtype=int)
        elapsed = perf_counter()-tick
        def call(ids):
            return target_quantiles(engine.forecast(np.array(x[ids], copy=True), prediction_length=h).quantiles.cpu().numpy(), engine.quantile_levels, h)
        # Replay evenly indexed cases before accepting the source output.
        difference = float(np.max(np.abs(call(indices)-q[indices])))
        if difference > 1e-4:
            raise ValueError('Inference batch replay mismatch')
        times[str(h)] = dict(inference_seconds=elapsed, negative_native_values=int((q < 0).sum()), replay_maximum_error=difference,
            cost=measure(call, indices, p['cost']))
        files[f'timestral-native-h{h}.npy'] = digest(WORK / f'timestral-native-h{h}.npy')
        print('Timestral offline inference', h, len(q), round(elapsed, 2), 'sec', flush=True)
    save(WORK / 'inference.json', dict(protocol_sha256=digest(DIRECTORY / 'protocol.json'), preparation_sha256=digest(WORK / 'preparation.json'),
        files=files, times=times, load_seconds=load_seconds, timestral_source=spec['source'], parameter_updates=False))


def cost():
    import joblib
    import pandas as pd
    from threadpoolctl import threadpool_limits
    p, prep = preparation(); fit_record = read(WORK / 'fit.json')
    verify(WORK / 'models.joblib', fit_record['files']['models.joblib'])
    models = joblib.load(WORK / 'models.joblib'); keys = pd.read_parquet(WORK / 'keys.parquet')
    indices = np.linspace(0, len(keys)-1, p['cost']['queries'], dtype=int); records = []
    with threadpool_limits(limits=p['cost']['threads']):
        for h in p['horizons']:
            x = pd.read_parquet(WORK / f'features_h{h}.parquet'); cols = [c for c in x if c != 'region_index']
            def predict(ids, model):
                if model == 'persistence':
                    return x.iloc[ids].lag_1.to_numpy()
                if model == 'hgb_pm':
                    return np.column_stack([models[f'h{h}_{q}'].predict(x.iloc[ids]) for q in ['q05', 'q50', 'q95']])
                return np.array([models[f'h{h}_ridge_{keys.iloc[i].region}'].predict(x.iloc[[i]][cols])[0] for i in ids])
            for model in ['persistence', 'ridge_pm', 'hgb_pm']:
                records.append(dict(horizon=h, model=model, **measure(lambda ids: predict(ids, model), indices, p['cost'])))
    save(DIRECTORY / 'cost-cheap.json', dict(records=records, scope=p['cost']['scope'], indices=indices.tolist(), threads=p['cost']['threads']))
    print('Measured cheap methods sequentially; no concurrent inference', flush=True)


def score():
    import pandas as pd
    from clicomap.research_validation.regional_pm import calibrated, validate_pairs, masks, scores, alerts, decision_frontier
    from clicomap.research_validation.pm_autoregressive import date_block_comparison
    p, prep = preparation()
    if (DIRECTORY / 'study.json').exists():
        raise FileExistsError('Preserve registered scores; no retuning')
    for name in ['fit', 'inference']:
        receipt = read(WORK / (name+'.json'))
        verify(DIRECTORY / 'protocol.json', receipt['protocol_sha256']); verify(WORK / 'preparation.json', receipt['preparation_sha256'])
        for path, expected in receipt['files'].items():
            verify(WORK / path, expected)
    raw = []
    cheap = pd.read_parquet(WORK / 'cheap.parquet')
    for h in p['horizons']:
        base = cheap.loc[cheap.horizon.eq(h)].reset_index(drop=True)
        variants = dict(persistence=np.repeat(base[['persistence']].to_numpy(), 3, axis=1),
            ridge_pm=np.repeat(base[['ridge']].to_numpy(), 3, axis=1), hgb_pm=base[['q05', 'q50', 'q95']].to_numpy(),
            timestral_pm=np.maximum(0, np.load(WORK / f'timestral-native-h{h}.npy')))
        for model, q in variants.items():
            part = base.drop(columns=['persistence', 'ridge', 'q05', 'q50', 'q95']).assign(model=model)
            part[['q05', 'q50', 'q95']] = q
            raw.append(part)
    raw = pd.concat(raw, ignore_index=True)
    ledger, calibration = calibrated(raw)
    ledger = pd.concat([ledger, pd.read_parquet(DIRECTORY / 'legacy-weather.parquet')], ignore_index=True)
    validate_pairs(ledger, p['models'])
    raw.to_parquet(DIRECTORY / 'raw-quantiles.parquet', index=False)
    ledger.to_parquet(DIRECTORY / 'paired-forecasts.parquet', index=False)
    save(DIRECTORY / 'calibration.json', calibration)
    metrics, alert_rows, frontier = [], [], []
    for geography, table in [('SIX_CASES', ledger), *[(r, ledger.loc[ledger.region.eq(r)]) for r in sorted(p['regions'])]]:
        for (period, h, model), part in table.groupby(['period', 'horizon', 'model']):
            for subset, take in masks(part).items():
                metrics.append(dict(geography=geography, period=period, horizon=int(h), model=model, subset=subset, **scores(part.loc[take])))
            for rule in p['alert_rules']:
                alert_rows.append(dict(geography=geography, period=period, horizon=int(h), model=model, rule=rule, **alerts(part, rule)))
        for (period, h), part in pd.DataFrame([x for x in alert_rows if x['geography'] == geography]).groupby(['period', 'horizon']):
            frontier.append(dict(geography=geography, period=period, horizon=int(h), sensitivity=decision_frontier(part.to_dict('records'))))
    pd.DataFrame(metrics).to_csv(DIRECTORY / 'scores.csv', index=False, encoding='utf-8-sig', lineterminator='\n')
    save(DIRECTORY / 'alerts.json', alert_rows); save(DIRECTORY / 'decision-sensitivity.json', frontier)
    contrasts = []
    for period, part in ledger.groupby('period'):
        part = part.copy(); part['model'] = part.model+'_h'+part.horizon.astype(str); part['training_p80'] = 35.
        pairs = [(m+'_h2', m+'_h1') for m in p['models']] + [(m+'_h'+str(h), 'hgb_pm_h'+str(h)) for h in p['horizons'] for m in ['timestral_pm', 'ridge_pm', 'persistence']] + [('selected_weather_h1', 'hgb_pm_h1')]
        for candidate, reference in pairs:
            contrasts.append(dict(period=period, **date_block_comparison(part, candidate, reference,
                repeats=p['bootstrap']['repeats'], block=p['bootstrap']['block_days'], seed=p['bootstrap']['seed'])))
    save(DIRECTORY / 'contrasts.json', contrasts)
    for name in ['fit.json', 'inference.json', 'preparation.json']:
        with (DIRECTORY / name).open('xb') as stream:
            stream.write((WORK / name).read_bytes())
    save(DIRECTORY / 'study.json', dict(version=p['version'], protocol_sha256=digest(DIRECTORY / 'protocol.json'),
        files={x.name: digest(x) for x in DIRECTORY.iterdir() if x.is_file()},
        no_model_promotion=True, actual_llm_calls=0, blind_validation=False, policy_causal_effect_validated=False,
        native_quantiles_clipped_at_zero=True, registered_cost_ratio_not_actual_money=True))
    print('Scored', len(ledger), 'paired forecasts;', len(metrics), 'subset scores;', len(alert_rows), 'decision diagnostics', flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('stage', choices=['register', 'prepare', 'fit', 'infer', 'cost', 'score'])
    globals()[parser.parse_args().stage]()
