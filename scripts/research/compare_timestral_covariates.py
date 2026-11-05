"""Registered, offline past-covariate ablation; no automatic demo promotion."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys
import time

import numpy as np

ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))
from scripts.research.adapt_timestral_pm25 import SOURCE_REV,WEIGHTS_SHA,CONFIG_SHA,MODEL,read_distribution

WORK=ROOT/'tmp/planning/covariates70'
BUNDLE=ROOT/'data/timestral_covariates/2026-11-04'
INPUT=ROOT/'data/forecast_covariates/2026-11-04'
BASE=ROOT/'tmp/planning/timestral_finetune68'


def digest(path):return sha256(Path(path).read_bytes()).hexdigest()
def read(path):return json.loads(Path(path).read_text(encoding='utf-8'))
def save(path,value):Path(path).write_text(json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf-8')
def verify(path,expected):
    if digest(path)!=expected:raise ValueError('Source changed: '+str(path))


def register():
    import pandas as pd
    from clicomap.research_validation.timestral_covariate_inputs import VARIANTS
    WORK.mkdir(parents=True,exist_ok=True)
    if (WORK/'protocol.json').exists():raise FileExistsError('Preserve registered protocol')
    save(WORK/'protocol.json',dict(version='timestral_observed_covariates_v1',registered_at=pd.Timestamp.now(tz='UTC').isoformat(),
        source_revision=SOURCE_REV,weights_sha256=WEIGHTS_SHA,config_sha256=CONFIG_SHA,context_days=96,
        geography='Same25 Seoul districts; one shared Seoul weather station',variants=VARIANTS,
        fit='No parameter updates; original pinned Timestral28M native past_covariates API, no future-known inputs',
        calibration=['2024-07-01','2024-12-31'],periods={'2025':['2025-01-01','2025-12-31'],
            '2026_Jan_Apr':['2026-01-01','2026-04-30'],'2026_May_Oct':['2026-05-01','2026-10-31']},
        identities='Exact original head-study calibration/query rows and PM contexts; no high-event or covariate-completeness filtering',
        clock='KST input days strictly before target; SSOD UTC day must end before each input cutoff minus assumed delay',
        release_delay='0h or48h assumptions only; combined_delay48h delays gases2 calendar days and uses48h-aligned weather; PM timing remains common unverified source',
        missingness='Retain NaN and calendar gaps; native model mask/forward-fill handles missing context; never target/future interpolation',
        source_change='Historic hourly-derived>=18h gas means to2025; provisional Seoul daily in2026, hourly completeness unverified',
        interval='All21 original quantiles; native and unchanged fixed center, each raw and per-region nonnegative CQR padding using2024H2 only',
        fixed_center={'2025':'archived selected-weather center','2026_Jan_Apr':'archived selected-weather center','2026_May_Oct':'persistence; selected-weather unavailable'},
        high='Frozen district training-through2023 P80; separate observed>35 and previous<=35 to>35 onset diagnostics',
        comparison='Retrospective ablation:2025/2026 periods already inspected; not a blind new validation or validated live forecast',
        no_model_promotion=True,outer_periods_previously_inspected=True,
        gates='Diagnostic only; examine every period, high coverage AND interval score/width/bias, joint-date uncertainty; no replacement from seen labels',
        runtime=dict(device='cpu',threads=6,batch=32,queries=24,repeats=3,warmups=2,seed=70,
            scope='Single query prepared PM/covariates through full original model, exclude loading/data/LLM/UI; include actual output replay'),
        bootstrap=dict(block_days=7,repeats=1000,seed=70),
        limitations=['One reference station cannot represent all local weather or transport',
            'No verified publication timestamps; observed replays are not archived operational forecasts',
            'No PBLH, target-day weather forecast, dust transport or emission causal inputs invented',
            'Pretraining overlap unverified; same-day25regions are not independent events',
            'Original univariate fine-tuned head not reused without multivariate validation',
            'Forecast range is not policy concentration-response or health-benefit range'],
        references=['https://github.com/mistralai/timestral/','https://www.ncei.noaa.gov/products/global-historical-climatology-network-hourly/synoptic-summary-of-the-day',
            'https://cleanair.seoul.go.kr/statistics/period/day','https://arxiv.org/abs/1905.03222']))
    print('Registered5 input variants before prediction scores',flush=True)


def prepare():
    import pandas as pd
    from clicomap.research_validation.timestral_covariate_inputs import observed_inputs,GAS_FIELDS
    from clicomap.research_validation.forecast_covariates import verify_collection
    protocol=read(WORK/'protocol.json');base=read(BASE/'preparation.json');extract=read(BASE/'extraction.json')
    if (WORK/'preparation.json').exists():raise FileExistsError('Preserve prepared arrays')
    verification=verify_collection(INPUT);verify(BASE/'protocol.json',base['protocol_sha256']);verify(BASE/'preparation.json',extract['preparation_sha256'])
    fresh=pd.read_parquet(INPUT/'seoul_gases_provisional_2026.parquet').pivot(index=['sgg_code','date'],columns='field',values='value').reset_index()
    historical=pd.read_parquet(INPUT/'seoul_gases_historic_2018_2025.parquet')
    gases=pd.concat([historical,fresh],ignore_index=True).sort_values(['sgg_code','date'])
    if gases.duplicated(['sgg_code','date']).any():raise ValueError('Gas histories overlap')
    weather={h:pd.read_parquet(INPUT/f'ssod_kst_context_delay{h}h.parquet').set_index('input_date_kst') for h in (0,48)}
    files={};splits={};sources={p.relative_to(ROOT).as_posix():digest(p) for p in [INPUT/'collection.json',BASE/'preparation.json',BASE/'extraction.json']}
    for split in ('calibration','query'):
        directory=WORK/split;directory.mkdir(exist_ok=True)
        for name,receipt in [('keys.parquet',base),('contexts.npy',base),('original_quantiles.npy',extract)]:
            path=BASE/split/name;verify(path,receipt['files'][f'{split}/{name}']);sources[path.relative_to(ROOT).as_posix()]=digest(path)
        keys=pd.read_parquet(BASE/split/'keys.parquet');x=np.load(BASE/split/'contexts.npy');q=np.load(BASE/split/'original_quantiles.npy')
        if len(x)!=len(keys) or x.shape[1]!=96 or not np.allclose(x[:,-1],keys.previous):raise ValueError('PM context/identity differs')
        keys.to_parquet(directory/'keys.parquet',index=False);np.save(directory/'pm.npy',x);np.save(directory/'pm_only_quantiles.npy',q)
        counts={}
        for variant,spec in protocol['variants'].items():
            if not spec['fields']:continue
            cov=np.full((len(keys),len(spec['fields']),96),np.nan,dtype=np.float32)
            for region,part in keys.groupby('region'):
                gas=gases.loc[gases.sgg_code.eq(region)].set_index('date')[GAS_FIELDS]
                cov[part.index]=observed_inputs(gas,weather[spec['delay_hours']],part.date,variant,96)
            np.save(directory/(variant+'_cov.npy'),cov)
            counts[variant]=dict(channels=cov.shape[1],missing=int(np.isnan(cov).sum()),values=int(cov.size),
                last_input_numeric={field:int(np.isfinite(cov[:,j,-1]).sum()) for j,field in enumerate(spec['fields'])})
        for p in directory.iterdir():
            if p.is_file():files[f'{split}/{p.name}']=digest(p)
        splits[split]=dict(n=len(keys),start=str(keys.date.min().date()),end=str(keys.date.max().date()),covariates=counts)
    save(WORK/'preparation.json',dict(protocol_sha256=digest(WORK/'protocol.json'),source_verification=verification,sources=sources,files=files,
        splits=splits,levels=extract['levels'],producer_sha256=digest(Path(__file__)),input_producer_sha256=digest(ROOT/'clicomap/research_validation/timestral_covariate_inputs.py')))
    print(json.dumps(splits,indent=2),flush=True)


def setup():
    import torch
    from importlib.metadata import distribution
    from timestral import TimestralForecaster
    protocol=read(WORK/'protocol.json');prep=read(WORK/'preparation.json');verify(WORK/'protocol.json',prep['protocol_sha256'])
    verify(MODEL/'model.safetensors',WEIGHTS_SHA);verify(MODEL/'config.json',CONFIG_SHA)
    if read_distribution(distribution('timestral'))!=SOURCE_REV:raise ValueError('Expected pinned source')
    torch.set_num_threads(protocol['runtime']['threads']);torch.set_num_interop_threads(1)
    engine=TimestralForecaster.from_pretrained(str(MODEL),device='cpu',local_files_only=True)
    if not engine.supports_covariates:raise ValueError('Past covariates unsupported')
    return protocol,prep,engine


def predict():
    protocol,prep,engine=setup();records={}
    for variant,spec in protocol['variants'].items():
        receipt_path=WORK/(variant+'_prediction.json')
        if receipt_path.exists():
            record=read(receipt_path);verify(WORK/'preparation.json',record['preparation_sha256'])
            for name,expected in record['files'].items():verify(WORK/name,expected)
            records[variant]=record;print('Reused complete variant',variant,flush=True);continue
        record=dict(preparation_sha256=digest(WORK/'preparation.json'),files={},seconds={},producer_sha256=digest(Path(__file__)))
        for split in ('calibration','query'):
            directory=WORK/split;verify(directory/'pm.npy',prep['files'][f'{split}/pm.npy']);x=np.load(directory/'pm.npy',mmap_mode='r')
            cov=None
            if spec['fields']:
                path=directory/(variant+'_cov.npy');verify(path,prep['files'][f'{split}/{path.name}']);cov=np.load(path,mmap_mode='r')
            start=time.perf_counter();rows=[]
            if variant=='pm_only':
                path=directory/'pm_only_quantiles.npy';verify(path,prep['files'][f'{split}/{path.name}']);q=np.load(path)
                take=np.unique(np.linspace(0,len(x)-1,24,dtype=int));replayed=engine.forecast(np.array(x[take],copy=True),prediction_length=1).quantiles[:,0,0,:].cpu().numpy()
                np.testing.assert_allclose(q[take],replayed,rtol=2e-5,atol=2e-5)
                record.setdefault('cached_control_replay',{})[split]=dict(n=len(take),maximum_difference=float(np.abs(q[take]-replayed).max()))
            else:
                batch=protocol['runtime']['batch']
                for i in range(0,len(x),batch):
                    result=engine.forecast(np.array(x[i:i+batch],copy=True),prediction_length=1,past_covariates=np.array(cov[i:i+batch],copy=True)).quantiles[:,0,0,:].cpu().numpy()
                    rows.append(result)
                    if i%2048==0:print(variant,split,i+len(result),'/',len(x),'seconds',round(time.perf_counter()-start,1),flush=True)
                q=np.concatenate(rows)
                if not np.isfinite(q).all() or (q<0).any() or (np.diff(q,axis=1)<-1e-5).any():raise ValueError('Invalid covariate quantiles')
                np.save(directory/(variant+'_quantiles.npy'),q)
            path=directory/(variant+'_quantiles.npy');record['files'][f'{split}/{path.name}']=digest(path);record['seconds'][split]=time.perf_counter()-start
        save(receipt_path,record);records[variant]=record
    save(WORK/'prediction.json',dict(preparation_sha256=digest(WORK/'preparation.json'),variants=records,no_parameter_updates=True,producer_sha256=digest(Path(__file__))))
    print('All registered forecasts preserved; no outer scores inspected yet',flush=True)


def score():
    import pandas as pd
    from clicomap.research_validation.timestral_adaptation import fixed_center
    from clicomap.research_validation.pm_autoregressive import padding,summarize,date_block_comparison
    protocol=read(WORK/'protocol.json');prep=read(WORK/'preparation.json');prediction=read(WORK/'prediction.json');verify(WORK/'preparation.json',prediction['preparation_sha256'])
    tables={s:pd.read_parquet(WORK/s/'keys.parquet') for s in ('calibration','query')}
    for s in tables:verify(WORK/s/'keys.parquet',prep['files'][f'{s}/keys.parquet'])
    levels=prep['levels'];ids=[levels.index(q) for q in (.05,.5,.95)];rows=[];raw=[];corrections=[]
    for variant in protocol['variants']:
        values={}
        for s in tables:
            name=f'{s}/{variant}_quantiles.npy';verify(WORK/name,prediction['variants'][variant]['files'][name]);values[s]=np.load(WORK/name)
            q=values[s];raw.append(tables[s].assign(split=s,variant=variant,q05=q[:,ids[0]],q50=q[:,ids[1]],q95=q[:,ids[2]]))
        for kind in ('native','weather','persistence'):
            cal=tables['calibration'];query=tables['query'];cq=values['calibration'];qq=values['query']
            if kind!='native':
                cq=fixed_center(cal.weather_center.to_numpy() if kind=='weather' else cal.previous.to_numpy(),cq,levels)
                qq=fixed_center(query.center.to_numpy(),qq,levels)
            pads={}
            for region,local in cal.groupby('region'):
                take=local.index.to_numpy();amount=padding(local.observed,cq[take,ids[0]],cq[take,ids[2]]);pads[region]=amount
                corrections.append(dict(variant=variant,kind=kind,region=region,n=len(local),padding=amount))
            take=np.ones(len(query),bool) if kind=='native' else query.center_kind.eq('weather_selected' if kind=='weather' else 'persistence').to_numpy()
            local=query.loc[take,['region','date','period','observed','training_p80','previous','center_kind']].reset_index(drop=True);q=qq[take]
            for calibrated in (False,True):
                pad=local.region.map(pads).to_numpy() if calibrated else 0
                rows.append(local.assign(model=('native_' if kind=='native' else 'fixed_')+variant+('_cqr' if calibrated else ''),
                    predicted=q[:,ids[1]],lower=np.maximum(0,q[:,ids[0]]-pad),upper=q[:,ids[2]]+pad))
    ledger=pd.concat(rows,ignore_index=True);regional,summary=summarize(ledger);bootstrap={};tails={}
    for period,local in ledger.groupby('period'):
        bootstrap[period]={};tails[period]={}
        for mode in ('native','fixed'):
            for variant in protocol['variants']:
                model=f'{mode}_{variant}';part=local.loc[local.model.eq(model)];tail=part.observed.gt(35);onset=tail&part.previous.le(35);hit=part.lower.le(part.observed)&part.upper.ge(part.observed)
                tails[period][model]=dict(over35_n=int(tail.sum()),over35_dates=int(part.loc[tail,'date'].nunique()),over35_hits=int(hit[tail].sum()),
                    onset35_n=int(onset.sum()),onset35_dates=int(part.loc[onset,'date'].nunique()),onset35_hits=int(hit[onset].sum()),
                    onset35_bias=float((part.predicted-part.observed)[onset].mean()) if onset.any() else None)
                if variant!='pm_only':
                    bootstrap[period][model]=date_block_comparison(local,model,f'{mode}_pm_only',repeats=protocol['bootstrap']['repeats'],block=protocol['bootstrap']['block_days'],seed=protocol['bootstrap']['seed'])
    BUNDLE.mkdir(parents=True,exist_ok=True)
    ledger.to_parquet(BUNDLE/'paired_forecasts.parquet',index=False);pd.concat(raw,ignore_index=True).to_parquet(BUNDLE/'raw_quantiles.parquet',index=False)
    regional.to_csv(BUNDLE/'regional_metrics.csv',index=False,lineterminator='\n');pd.DataFrame(corrections).to_csv(BUNDLE/'calibration.csv',index=False,lineterminator='\n')
    for name in ('protocol.json','preparation.json','prediction.json'):(BUNDLE/name).write_bytes((WORK/name).read_bytes())
    tables['calibration'].to_parquet(BUNDLE/'calibration_keys.parquet',index=False)
    save(BUNDLE/'bootstrap.json',bootstrap);save(BUNDLE/'tails.json',tails)
    save(BUNDLE/'study.json',dict(version=protocol['version'],metrics=summary,no_model_promotion=True,retrospective_diagnostic=True,publication_times_verified=False,
        files={p.name:digest(p) for p in BUNDLE.iterdir() if p.is_file() and p.name!='study.json'},producer_sha256=digest(Path(__file__)),
        input_producer_sha256=digest(ROOT/'clicomap/research_validation/timestral_covariate_inputs.py')))
    print(json.dumps({period:{name:value for name,value in metrics.items() if not name.endswith('_cqr')} for period,metrics in summary.items()},indent=2),flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('stage',choices=['register','prepare','predict','score']);args=parser.parse_args()
    {'register':register,'prepare':prepare,'predict':predict,'score':score}[args.stage]()
