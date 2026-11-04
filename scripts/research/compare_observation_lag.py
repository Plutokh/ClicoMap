"""Registered past-PM availability stress. No provider, no default promotion.

register/prepare/fit/score use .venv-policy; infer uses timestral57/env.
All outputs are additive and successful stages cannot be overwritten.
"""
import argparse
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import sys
import time

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
DIRECTORY = ROOT/'data/observation_lag/2026-11-05'
WORK = ROOT/'tmp/planning/observation_lag85'


def digest(path):
    with Path(path).open('rb') as f:
        from hashlib import file_digest
        return file_digest(f, 'sha256').hexdigest()


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('x', encoding='utf-8', newline='\n') as f:
        json.dump(value, f, ensure_ascii=False, indent=2, allow_nan=False); f.write('\n')


def verify(path, expected):
    if digest(path) != expected:
        raise ValueError('Changed registered input: '+str(path))


def register():
    import sklearn
    from scripts.research.compare_timestral_pm25 import SOURCE_REV, WEIGHTS_SHA, CONFIG_SHA
    baseline = ROOT/'tmp/planning/autoreg66'
    p = read(baseline/'protocol.json')
    save(DIRECTORY/'protocol.json', dict(
        version='pm_observation_lag_stress_v1', registered_at=datetime.now(timezone.utc).isoformat(),
        horizons=[1, 2], latest_observation='For fixed target dateT, PM context ends T-horizon. Horizon2 is an assumed one-calendar-day availability delay, not verified historical publication timing.',
        train_end=p['train_end'], calibration=p['calibration'], periods=p['periods'],
        paired_eligibility='Use original native-PM archived target keys; require observedT, observedT-1 and observedT-2. All horizons/methods use identical regional/calendar keys. Keep earlier missing context days; never shift by available row.',
        targets='Original quality-filtered2018-2025, reviewed2026Jan-Apr; provisional integer daily2026May-Oct. No zero-fill targets.',
        features='Original autoregressive PM design, observational columns shifted by horizon-1, target-date annual/weekday calendar unchanged. Region-specific ridge, region categorical HGB.',
        models=['persistence', 'ridge_pm', 'hgb_pm', 'timestral_pm'],
        baseline='Reuse verified autoreg66 fitted parameters for horizon1, do not refit. Direct horizon2 fit only to labels <=2024-06-30 with same fixed hyperparameters. No claim that PM-only regression is the legacy weather-selected service baseline.',
        ridge_alpha=p['ridge_alpha'], tree=p['tree'], quantiles=p['quantiles'], sklearn=sklearn.__version__,
        timestral=dict(source=SOURCE_REV, weights_sha256=WEIGHTS_SHA, config_sha256=CONFIG_SHA,
            context=96, threads=6, batch=32, parameter_updates=False, local_files_only=True,
            horizon_selection='Call prediction_length=horizon, choose quantiles[:,0,horizon-1,:]. No observed target/covariates/labels passed to inference.',
            replay='Live horizon1, 24 evenly indexed cases, compare against frozen archive before accepting results.'),
        calibration_rule='Separate per-region, per-model and per-horizon nonnegativeCQR on2024H2 only: max(lower-y,y-upper,0), ceil((n+1)*0.9) rank, >=60days. Persistence/ridge start as point intervals; quantile bounds repaired by min/max. Same alpha0.1 for all.',
        subsets=['all', 'observed>35', 'observed>frozen regional2018-2023P80', 'observedT>35 and observedT-1<=35 onset'],
        scores=['MAE', 'RMSE', 'bias', 'underprediction_rate', 'coverage', 'width', 'interval_score_alpha0.1'],
        bootstrap=dict(block_days=7, repeats=1000, seed=85, dates_joint_across_regions=True),
        cost=dict(threads=6, queries=24, warmups=2, repeats=3, selection='Evenly indexed query order, no error-based case selection',
            scope='Prepared model+input only. All3quantiles together. Excludes model load/source verification/feature creation/LLM/UI. Full stages separately timed.'),
        interpretation='Compare both degradation from horizon1 to horizon2 and methods within each horizon. At least5high-event dates per period to discuss high-event consistency; no automatic/default promotion. No selection/refit using2025/26 scores.',
        previously_inspected_periods=True, blind_validation=False, publication_times_verified=False,
        pretraining_overlap_verified=False, spatial_rows_are_independent=False, policy_causal_effect_validated=False,
        actual_llm_calls=0, no_model_promotion=True,
        reuse_sources={str(p.relative_to(ROOT)).replace('\\','/'):digest(p) for p in [baseline/'protocol.json', baseline/'fit.json',
            ROOT/'data/timestral_covariates/2026-11-04/raw_quantiles.parquet']},
        producer_sha256=digest(__file__), contract_sha256=digest(ROOT/'clicomap/research_validation/observation_lag.py'),
        references=['https://github.com/mistralai/timestral/blob/a534bdbd244d64f3d9d743f46c7bf6fc330ed4ff/src/timestral/forecaster.py',
            'https://arxiv.org/abs/1905.03222']))
    print('Registered target-preserving availability stress before preparation/fitting/scoring', flush=True)


def protocol():
    p = read(DIRECTORY/'protocol.json')
    for path, expected in p['reuse_sources'].items(): verify(ROOT/path, expected)
    contract = ROOT/'clicomap/research_validation/observation_lag.py'
    amendment = DIRECTORY/'environment-amendment.json'
    if amendment.exists():
        a = read(amendment)
        if a['registered_contract_sha256'] != p['contract_sha256']: raise ValueError('Amendment origin differs')
        verify(DIRECTORY/'registered-observation-lag.txt',p['contract_sha256'])
        verify(contract,a['lazy_import_contract_sha256'])
    else:
        verify(contract,p['contract_sha256'])
    return p


def preparation():
    p = protocol(); prep = read(WORK/'preparation.json')
    verify(DIRECTORY/'protocol.json', prep['protocol_sha256'])
    for path, expected in prep['files'].items(): verify(WORK/path, expected)
    return p, prep


def prepare():
    import pandas as pd
    from clicomap.research_validation.observation_lag import lagged_features, pm_context
    from scripts.research.compare_pm_autoregressive import panel
    if (WORK/'preparation.json').exists(): raise FileExistsError('Preserve previous preparation')
    p = protocol(); start = time.perf_counter(); raw, sources, dependencies = panel()
    archive = pd.read_parquet(ROOT/'data/timestral_covariates/2026-11-04/raw_quantiles.parquet')
    base = archive.loc[archive.variant.eq('pm_only')].sort_values(['region','date']).reset_index(drop=True)
    if base.duplicated(['region','date']).any(): raise ValueError('Duplicate archived key')
    regions = sorted(raw.sgg_code.unique()); frames = {h:[] for h in p['horizons']}; contexts = {h:[] for h in frames}
    keys = []; omitted = []; h1reference = []
    for region in regions:
        local = raw.loc[raw.sgg_code.eq(region)]
        y = local.set_index('date').pm25.reindex(pd.date_range(local.date.min(), '2026-10-31'))
        features = {h:lagged_features(y, h) for h in frames}
        for x in features.values():
            x['region_index'] = float(regions.index(region)); x['region'] = region; x['observed'] = y
        for row in base.loc[base.region.eq(region)].itertuples():
            t = pd.Timestamp(row.date); unavailable = [h for h in frames if not np.isfinite(y.loc[t-pd.Timedelta(days=h)])]
            if unavailable:
                omitted.append(dict(region=region, date=str(t.date()), missing_horizons=unavailable)); continue
            if not np.isclose(y.loc[t], row.observed, rtol=0, atol=1e-10): raise ValueError('Archived target differs')
            split = 'calibration' if row.split == 'calibration' else 'evaluation'
            keys.append(dict(region=region, date=t, observed=float(row.observed), previous=float(row.previous),
                training_p80=float(row.training_p80), period='calibration' if split=='calibration' else row.period, split=split))
            h1reference.append([row.q05,row.q50,row.q95])
            for h in frames:
                frames[h].append(features[h].loc[t].drop(['region','observed']).to_dict())
                contexts[h].append(pm_context(y,t,h,p['timestral']['context']))
        for h,x in features.items():
            take = (x.index <= pd.Timestamp(p['train_end'])) & x.observed.notna() & x.lag_1.notna()
            directory = WORK/f'train_h{h}'; directory.mkdir(parents=True,exist_ok=True)
            x.loc[take].rename_axis('date').reset_index().to_parquet(directory/(region+'.parquet'), index=False)
    WORK.mkdir(parents=True,exist_ok=True)
    pd.DataFrame(keys).to_parquet(WORK/'keys.parquet',index=False)
    np.save(WORK/'archived_h1.npy',np.asarray(h1reference))
    for h in frames:
        pd.DataFrame(frames[h]).to_parquet(WORK/f'features_h{h}.parquet',index=False)
        np.save(WORK/f'contexts_h{h}.npy',np.asarray(contexts[h],dtype=np.float32))
    files = {path.relative_to(WORK).as_posix():digest(path) for path in WORK.rglob('*') if path.is_file()}
    counts = pd.DataFrame(keys).groupby('period').agg(pairs=('region','size'),dates=('date','nunique')).to_dict('index')
    save(WORK/'preparation.json',dict(protocol_sha256=digest(DIRECTORY/'protocol.json'), files=files, sources=sources, dependencies=dependencies,
        regions=regions, counts=counts, omitted=omitted, original_keys=len(base), retained_keys=len(keys), seconds=time.perf_counter()-start,
        feature_producer_sha256=digest(ROOT/'clicomap/research_validation/pm_autoregressive.py'), producer_sha256=digest(__file__)))
    print('Prepared',counts,'omitted',len(omitted),flush=True)


def fit():
    import pandas as pd
    import joblib
    import sklearn
    from sklearn.ensemble import HistGradientBoostingRegressor
    from threadpoolctl import threadpool_limits
    from clicomap.research_validation.policy_reliability import Ridge
    if (WORK/'fit.json').exists(): raise FileExistsError('Never refit after scoring')
    p,prep = preparation(); base = ROOT/'tmp/planning/autoreg66'; previous = read(base/'fit.json')
    verify(base/'models.joblib',previous['files']['models.joblib'])
    if sklearn.__version__ != p['sklearn']: raise ValueError('Library version differs')
    old = joblib.load(base/'models.joblib'); keys = pd.read_parquet(WORK/'keys.parquet'); outputs = []; models = {}; timing = {}
    with threadpool_limits(limits=p['cost']['threads']):
        for h in p['horizons']:
            start = time.perf_counter(); x = pd.read_parquet(WORK/f'features_h{h}.parquet'); cols = list(x); ridge_cols = [c for c in cols if c!='region_index']
            train = pd.concat([pd.read_parquet(path) for path in sorted((WORK/f'train_h{h}').glob('*.parquet'))],ignore_index=True)
            if train.date.max() > pd.Timestamp(p['train_end']): raise ValueError('Training target beyond cutoff')
            result = keys.copy(); result['horizon'] = h; result['persistence'] = x.lag_1.to_numpy(); ridge = np.zeros(len(keys))
            for region, local in train.groupby('region'):
                model = old['ridge_'+region] if h==1 else Ridge.fit(local[ridge_cols],local.observed,p['ridge_alpha'])
                models[f'h{h}_ridge_{region}'] = model; ids = keys.index[keys.region.eq(region)]
                ridge[ids] = np.maximum(0,model.predict(x.loc[ids,ridge_cols]))
            result['ridge'] = ridge
            for name,quantile in zip(('q05','q50','q95'),p['quantiles']):
                model = old[name] if h==1 else HistGradientBoostingRegressor(**p['tree'],loss='quantile',quantile=quantile,categorical_features=[cols.index('region_index')]).fit(train[cols],train.observed)
                result[name] = np.maximum(0,model.predict(x)); models[f'h{h}_{name}'] = model
            timing[str(h)] = dict(seconds=time.perf_counter()-start,train_rows=len(train),min_target=str(train.date.min().date()),max_target=str(train.date.max().date()),parameters_reused=(h==1))
            outputs.append(result); print('Cheap fit/predict',h,timing[str(h)],flush=True)
    path = WORK/'cheap_raw.parquet'; pd.concat(outputs,ignore_index=True).to_parquet(path,index=False); joblib.dump(models,WORK/'models.joblib')
    save(WORK/'fit.json',dict(protocol_sha256=digest(DIRECTORY/'protocol.json'),preparation_sha256=digest(WORK/'preparation.json'),
        files={leaf:digest(WORK/leaf) for leaf in ('cheap_raw.parquet','models.joblib')},timing=timing,producer_sha256=digest(__file__)))


def infer():
    from importlib.metadata import distribution
    import torch
    from timestral import TimestralForecaster
    from clicomap.research_validation.observation_lag import target_quantiles
    from scripts.research.adapt_timestral_pm25 import MODEL, read_distribution
    if (WORK/'inference.json').exists(): raise FileExistsError('Preserve frozen inference')
    p,prep = preparation(); spec = p['timestral']
    verify(MODEL/'model.safetensors',spec['weights_sha256']); verify(MODEL/'config.json',spec['config_sha256'])
    if read_distribution(distribution('timestral')) != spec['source']: raise ValueError('Pinned official source required')
    torch.set_num_threads(spec['threads']); torch.set_num_interop_threads(1)
    start = time.perf_counter(); engine = TimestralForecaster.from_pretrained(str(MODEL),device='cpu',local_files_only=True)
    loaded = time.perf_counter()-start; files = {}; timing = {}; replay = None
    for h in p['horizons']:
        x = np.load(WORK/f'contexts_h{h}.npy',mmap_mode='r'); start = time.perf_counter()
        if h==1:
            ids = np.linspace(0,len(x)-1,p['cost']['queries'],dtype=int)
            actual = target_quantiles(engine.forecast(np.array(x[ids],copy=True),prediction_length=h).quantiles.cpu().numpy(),engine.quantile_levels,h)
            q = np.load(WORK/'archived_h1.npy'); difference = float(np.max(np.abs(actual-q[ids])))
            if difference > 1e-4: raise ValueError('Cached horizon1 replay differs: '+str(difference))
            replay = dict(cases=len(ids),maximum_absolute_difference=difference,tolerance=1e-4)
        else:
            chunks = []
            for i in range(0,len(x),spec['batch']):
                chunks.append(target_quantiles(engine.forecast(np.array(x[i:i+spec['batch']],copy=True),prediction_length=h).quantiles.cpu().numpy(),engine.quantile_levels,h))
                if i==0 or (i//spec['batch'])%128==0: print('Timestral',h,min(i+spec['batch'],len(x)),'/',len(x),round(time.perf_counter()-start,1),'sec',flush=True)
            q = np.concatenate(chunks)
        path = WORK/f'timestral_h{h}.npy'; np.save(path,q); files[path.name]=digest(path); timing[str(h)]=time.perf_counter()-start
    save(WORK/'inference.json',dict(protocol_sha256=digest(DIRECTORY/'protocol.json'),preparation_sha256=digest(WORK/'preparation.json'),files=files,
        weights_sha256=digest(MODEL/'model.safetensors'),config_sha256=digest(MODEL/'config.json'),source=spec['source'],model_load_seconds=loaded,
        timing=timing,replay=replay,parameter_updates=False,levels=list(engine.quantile_levels),producer_sha256=digest(__file__)))


def score():
    import pandas as pd
    from clicomap.research_validation.pm_autoregressive import padding, date_block_comparison
    if (DIRECTORY/'study.json').exists(): raise FileExistsError('Preserve previous study')
    p,prep = preparation(); fit_receipt=read(WORK/'fit.json'); inference=read(WORK/'inference.json')
    for receipt in (fit_receipt,inference):
        verify(WORK/'preparation.json',receipt['preparation_sha256']); verify(DIRECTORY/'protocol.json',receipt['protocol_sha256'])
        for name,expected in receipt['files'].items(): verify(WORK/name,expected)
    raw = pd.read_parquet(WORK/'cheap_raw.parquet'); ledger = []; adjustments = []
    for h in p['horizons']:
        local = raw.loc[raw.horizon.eq(h)].reset_index(drop=True)
        tq = np.load(WORK/f'timestral_h{h}.npy')
        variants = dict(persistence=np.repeat(local[['persistence']].to_numpy(),3,axis=1),ridge_pm=np.repeat(local[['ridge']].to_numpy(),3,axis=1),
            hgb_pm=local[['q05','q50','q95']].to_numpy(),timestral_pm=tq)
        for model,q in variants.items():
            lo=q.min(axis=1); hi=q.max(axis=1); point=q[:,1]
            for region,ids in local.groupby('region').groups.items():
                ids = np.asarray(ids); c=ids[local.loc[ids,'split'].eq('calibration')]; e=ids[local.loc[ids,'split'].eq('evaluation')]
                radius = padding(local.loc[c,'observed'],lo[c],hi[c]); adjustments.append(dict(horizon=h,model=model,region=region,calibration_pairs=len(c),padding=radius))
                part = local.loc[e,['region','date','period','observed','previous','training_p80']].copy()
                part['horizon']=h; part['model']=model; part['predicted']=point[e]; part['lower']=np.maximum(0,lo[e]-radius); part['upper']=hi[e]+radius
                ledger.append(part)
    ledger = pd.concat(ledger,ignore_index=True); ledger.to_parquet(DIRECTORY/'paired_forecasts.parquet',index=False)
    raw.to_parquet(DIRECTORY/'cheap_raw.parquet',index=False)
    save(DIRECTORY/'calibration.json',adjustments)
    from scripts.research.audit_holdout_journeys import scalar_scores
    scores = []
    for (period,h,model),part in ledger.groupby(['period','horizon','model']):
        masks = dict(all=np.ones(len(part),dtype=bool),high35=part.observed.gt(35),P80=part.observed.gt(part.training_p80),onset35=part.observed.gt(35)&part.previous.le(35))
        for subset,take in masks.items():
            rows = part.loc[take].to_dict('records')
            scores.append(dict(period=period,horizon=int(h),model=model,subset=subset,**scalar_scores(rows)))
    pd.DataFrame(scores).to_csv(DIRECTORY/'scores.csv',index=False,encoding='utf-8-sig')
    contrasts = []
    for period,part in ledger.groupby('period'):
        part=part.copy(); part['model']=part.model+'_h'+part.horizon.astype(str)
        pairs = [(m+'_h2',m+'_h1') for m in p['models']]+[(m+'_h'+str(h),'hgb_pm_h'+str(h)) for h in p['horizons'] for m in ('timestral_pm','ridge_pm','persistence')]
        for candidate,reference in pairs:
            contrasts.append(dict(period=period,**date_block_comparison(part,candidate,reference,repeats=p['bootstrap']['repeats'],block=p['bootstrap']['block_days'],seed=p['bootstrap']['seed'])))
    save(DIRECTORY/'contrasts.json',contrasts)
    save(DIRECTORY/'study.json',dict(version=p['version'],protocol_sha256=digest(DIRECTORY/'protocol.json'),preparation=prep,fit=fit_receipt,inference=inference,
        scores=scores,files={name:digest(DIRECTORY/name) for name in ('paired_forecasts.parquet','cheap_raw.parquet','calibration.json','scores.csv','contrasts.json')},
        default_changed=False,blind_validation=False,policy_causal_effect_validated=False,actual_llm_calls=0,producer_sha256=digest(__file__)))
    print(pd.DataFrame(scores).query("subset in ['all','high35']")[['period','horizon','model','subset','n','dates','mae','coverage','interval_score']].to_string(index=False),flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser(); parser.add_argument('stage',choices=['register','prepare','fit','infer','score']); args=parser.parse_args()
    globals()[args.stage]()
