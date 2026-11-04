"""Bounded PM2.5 quantile-head experiment; keep original deployment unchanged.

register/prepare/score use the project environment. extract/train/predict use the
pinned offline Timestral environment. Training cannot read outer target files.
"""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys
import time

import numpy as np

ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))
from clicomap.research_validation.timestral_adaptation import sample_weights,metrics,eligible_checkpoint,fixed_center

WORK=ROOT/'tmp/planning/timestral_finetune68'
BUNDLE=ROOT/'data/timestral_adaptation/2026-11-04'
MODEL=ROOT/'tmp/planning/timestral57/model'
SOURCE_REV='a534bdbd244d64f3d9d743f46c7bf6fc330ed4ff'
WEIGHTS_SHA='dfc83c6220937ce5fc6687b35a4df94cd25e28a2cfe6fb92a23dad6301b2015d'
CONFIG_SHA='0cdf44b8ea981191de53078e0a5ecbbd437046bd939a546d5dbe17868f71281f'


def digest(path):return sha256(Path(path).read_bytes()).hexdigest()
def read(path):return json.loads(Path(path).read_text(encoding='utf-8'))
def save(path,value):Path(path).write_text(json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf-8')
def verify(path,expected):
    if digest(path)!=expected:raise ValueError('Changed source: '+str(path))


def register():
    import pandas as pd
    WORK.mkdir(parents=True,exist_ok=True)
    if (WORK/'protocol.json').exists():raise FileExistsError('Do not overwrite the protocol after fitting')
    save(WORK/'protocol.json',dict(version='timestral_pm_head_adaptation_v1',registered_at=pd.Timestamp.now(tz='UTC').isoformat(),
        scope='Retrospective Seoul25 next-day PM research; not a trained policy-causal response',
        splits=dict(train=['2018-01-01','2023-12-31'],selection=['2024-01-01','2024-06-30'],calibration=['2024-07-01','2024-12-31']),
        periods={'2025':['2025-01-01','2025-12-31'],'2026_Jan_Apr':['2026-01-01','2026-04-30'],'2026_May_Oct':['2026-05-01','2026-10-31']},
        original_code=SOURCE_REV,weights_sha256=WEIGHTS_SHA,config_sha256=CONFIG_SHA,context_days=96,device='cpu',threads=6,extraction_batch=128,
        frozen='All backbone, patch/scaler/mask parameters; only1,880,064 quantile-head parameters train',
        recipes={'natural':1.,'high3':3.},seed=68,steps=400,checkpoints=[0,100,200,400],batch_size=128,learning_rate=1e-5,gradient_clip=1.,weight_decay=0.,
        loss='21-quantile pinball divided by known past-context scale, target>P80 weight1 or3; plus0.01 mean squared normalized forecast drift from original',
        selection='Native 2024H1 interval-score minimum among registered checkpoints subject to MAE<=1.05*original, high coverage>=original, interval score<=original; else step0. No2025/2026 labels read.',
        calibration='Per-region nonnegative CQR padding on natural-frequency H22024; separately for native, fixed weather center, and fixed persistence center',
        high_definition='District P80 of eligible observations through2023, identical to archived threshold; not an official health alert',
        fixed_center={'2025':'archived selected-weather center','2026_Jan_Apr':'archived selected-weather center','2026_May_Oct':'persistence; weather-selected baseline unavailable'},
        no_model_promotion=True,outer_periods_previously_inspected=True,
        limitations=['Not a blind independent outer holdout: earlier2025/2026 forecast comparisons already inspected',
            '2026May-Oct Seoul provisional integer means; sparse high-event dates and spatial dependence',
            'Pretrained-data overlap and real-time observation/weather availability not certified',
            'Tail weighting changes target distribution; no nominal coverage guarantee without evaluation',
            'Only next-day outputs validated; other horizons and regions not certified'],
        references=['https://mistral.ai/news/timestral/','https://github.com/mistralai/timestral/','https://arxiv.org/abs/1905.03222']))
    print('Registered bounded head experiment',flush=True)


def prepare():
    import pandas as pd
    from scripts.research.compare_quantile_forecasts import cached_panel
    from scripts.research.compare_pm_only_seasons import past_windows
    from scripts.research.validate_timestral_hybrid import replay,ARCHIVE
    protocol=read(WORK/'protocol.json')
    if (WORK/'preparation.json').exists():raise FileExistsError('Preserve prepared windows')
    panel,dependencies=cached_panel()
    source=ROOT/'data/seoul_daily_holdout/2026-11-04';collection=read(source/'collection.json');fresh_path=source/collection['normalized_file']
    verify(fresh_path,collection['normalized_sha256']);fresh=pd.read_parquet(fresh_path);fresh['date']=pd.to_datetime(fresh.date)
    regions=sorted(fresh.sgg_code.unique());panel=panel.loc[panel.sgg_code.isin(regions)]
    selections={r['region']:r['selection'] for r in read(ARCHIVE/'model_selection.json')}
    old_path=ROOT/'data/timestral_hindcast/2026-11-03/paired_forecasts_2025.parquet'
    winter_path=ROOT/'data/timestral_hybrid/2026-11-03/forecast_days.parquet'
    summer_path=ROOT/'data/pm_only_seasons/2026-11-04/paired_forecasts.parquet'
    old=pd.read_parquet(old_path);winter=pd.read_parquet(winter_path);summer=pd.read_parquet(summer_path)
    identities=['region','date','observed','training_p80']
    old=old.loc[old.region.isin(regions),[*identities,'selected_pretest','timestral_lower','timestral','timestral_upper']].rename(columns={'selected_pretest':'center','timestral_lower':'q05','timestral':'q50','timestral_upper':'q95'}).assign(period='2025',center_kind='weather_selected')
    winter=winter.loc[winter.region.isin(regions)&winter.observed.notna(),[*identities,'center','q05','q50','q95']].assign(period='2026_Jan_Apr',center_kind='weather_selected')
    recent=summer.loc[summer.model.eq('timestral_28m')].rename(columns={'lower':'q05','predicted':'q50','upper':'q95'}).drop(columns='model')
    persistence=summer.loc[summer.model.eq('persistence'),['region','date','predicted']].rename(columns={'predicted':'center'})
    recent=recent.merge(persistence,on=['region','date'],validate='one_to_one').assign(period='2026_May_Oct',center_kind='persistence')
    reference=pd.concat([old,winter,recent],ignore_index=True).sort_values(['region','date'])
    if reference.duplicated(['region','date']).any():raise ValueError('Duplicated outer cases')
    frames={s:[] for s in ('train','selection','calibration','query')};contexts={s:[] for s in frames}
    for region,local in panel.groupby('sgg_code',sort=True):
        new=fresh.loc[fresh.sgg_code.eq(region)&fresh.date.ge('2026-05-01'),['date','pm25']]
        past=local[['date','pm25']];full=pd.concat([past,new]).set_index('date').pm25.sort_index()
        if full.index.has_duplicates:raise ValueError('Overlapping observations')
        full=full.reindex(pd.date_range(full.index.min(),'2026-10-31'))
        valid=full.notna() & full.shift().notna();p80=float(full.loc[valid & (full.index<'2024-01-01')].quantile(.8))
        selected=reference.loc[reference.region.eq(region)].set_index('date')
        if not np.allclose(selected.training_p80,p80,rtol=1e-10):raise ValueError('High-event definition changed')
        frozen=replay(local,selections[region])
        for split in frames:
            if split=='query':indices=full.index.get_indexer(selected.index)
            else:
                start,end=protocol['splits'][split];mask=valid & (full.index>=start)&(full.index<=end);indices=np.flatnonzero(mask)
                indices=indices[indices>=protocol['context_days']]
            windows=past_windows(full.to_numpy(),indices);dates=full.index[indices]
            if not np.isfinite(windows[:,-1]).all():raise ValueError('Missing prior day')
            table=pd.DataFrame(dict(region=region,date=dates,observed=full.iloc[indices].to_numpy(),training_p80=p80,previous=windows[:,-1]))
            if split=='query':
                record=selected.loc[dates]
                np.testing.assert_allclose(table.observed,record.observed,rtol=1e-9,atol=1e-9)
                table['observed']=record.observed.to_numpy()
                for col in ['period','center','center_kind','q05','q50','q95']:table[col]=record[col].to_numpy()
            elif split=='calibration':table['weather_center']=frozen.loc[dates,'center'].to_numpy()
            frames[split].append(table);contexts[split].append(windows)
    files={};split_meta={}
    for split in frames:
        directory=WORK/split;directory.mkdir(exist_ok=True);table=pd.concat(frames[split],ignore_index=True);x=np.concatenate(contexts[split])
        np.save(directory/'contexts.npy',x);np.save(directory/'targets.npy',table.observed.to_numpy());np.save(directory/'thresholds.npy',table.training_p80.to_numpy())
        table.to_parquet(directory/'keys.parquet',index=False)
        for name in ['contexts.npy','targets.npy','thresholds.npy','keys.parquet']:files[f'{split}/{name}']=digest(directory/name)
        split_meta[split]=dict(n=len(table),start=str(table.date.min().date()),end=str(table.date.max().date()),high_n=int(table.observed.gt(table.training_p80).sum()),missing_context=int(np.isnan(x).sum()))
    save(WORK/'preparation.json',dict(protocol_sha256=digest(WORK/'protocol.json'),sources={str(p.relative_to(ROOT).as_posix()):digest(p) for p in [fresh_path,old_path,winter_path,summer_path,ARCHIVE/'model_selection.json',ROOT/'tmp/planning/quantile61/panel.parquet']},dependencies=dependencies,files=files,splits=split_meta,producer_sha256=digest(Path(__file__))))
    print(json.dumps(split_meta,indent=2),flush=True)


def setup():
    from importlib.metadata import distribution
    import torch
    from timestral import TimestralForecaster
    protocol=read(WORK/'protocol.json');prep=read(WORK/'preparation.json');verify(WORK/'protocol.json',prep['protocol_sha256'])
    verify(MODEL/'model.safetensors',WEIGHTS_SHA);verify(MODEL/'config.json',CONFIG_SHA)
    if read_distribution(distribution('timestral'))!=SOURCE_REV:raise ValueError('Expected pinned official source')
    torch.set_num_threads(protocol['threads']);torch.set_num_interop_threads(1);torch.manual_seed(protocol['seed'])
    engine=TimestralForecaster.from_pretrained(str(MODEL),device='cpu',local_files_only=True)
    return protocol,prep,engine


def read_distribution(package):return json.loads(package.read_text('direct_url.json'))['vcs_info']['commit_id']


def decoded(head,positive,negative,moments):
    from timestral.scaler import denormalize_quantiles
    pos=denormalize_quantiles(head(positive[:,None,:])[:,:1,:],moments[:,0,None,None],moments[:,1,None,None],True)[:,0,:]
    neg=denormalize_quantiles(head(negative[:,None,:])[:,:1,:],moments[:,2,None,None],moments[:,3,None,None],True)[:,0,:]
    pos=pos.clamp(moments[:,4,None],moments[:,5,None]);neg=neg.clamp(moments[:,6,None],moments[:,7,None])
    return (.5*(pos-neg.flip(-1))).clamp_min(0)


def extract():
    import torch
    from timestral.forecaster import ffill_with_mask
    protocol,prep,engine=setup();model=engine.model
    if (WORK/'extraction.json').exists():raise FileExistsError('Do not overwrite frozen features')
    captures=[]
    hook=model.head.register_forward_pre_hook(lambda module,args:captures.append(args[0][:,0,:].detach()))
    files={};maximum=0.;timing={}
    with torch.inference_mode():
        for split in ('train','selection','calibration','query'):
            directory=WORK/split;verify(directory/'contexts.npy',prep['files'][split+'/contexts.npy']);x=np.load(directory/'contexts.npy',mmap_mode='r');n=len(x)
            arrays={name:np.lib.format.open_memmap(directory/(name+'.npy'),mode='w+',dtype=np.float32,shape=(n,width)) for name,width in [('positive',model.config.d_model),('negative',model.config.d_model),('moments',8),('original_quantiles',21)]}
            started=time.perf_counter()
            for i in range(0,n,protocol['extraction_batch']):
                context=x[i:i+protocol['extraction_batch']].copy();raw=torch.tensor(context);mask=torch.isfinite(raw);values=ffill_with_mask(raw,mask);groups=torch.arange(len(raw))
                captures.clear();model.predict_block(values,mask,groups,1);positive=captures.pop();model.predict_block(-values,mask,groups,1);negative=captures.pop()
                _,locp,scalep=model.scale(values,mask);_,locn,scalen=model.scale(-values,mask);lp=locp[:,-32];sp=scalep[:,-32];ln=locn[:,-32];sn=scalen[:,-32]
                small=raw.masked_fill(~mask,float('inf')).amin(-1);large=raw.masked_fill(~mask,float('-inf')).amax(-1)
                moments=torch.stack([lp,sp,ln,sn,small-1e4*sp,large+1e4*sp,-large-1e4*sn,-small+1e4*sn],dim=1)
                q=decoded(model.head,positive,negative,moments)
                if i==0 or i+len(raw)>=n:
                    captures.clear();official=engine.forecast(context,prediction_length=1).quantiles[:,0,0,:];captures.clear()
                    difference=float((q-official).abs().max());maximum=max(maximum,difference)
                    if not torch.allclose(q,official,rtol=2e-5,atol=2e-5):raise ValueError('Cached decoder differs from official forecast')
                for name,value in [('positive',positive),('negative',negative),('moments',moments),('original_quantiles',q)]:arrays[name][i:i+len(raw)]=value.cpu().numpy()
                if i%4096==0:print(split,i+len(raw),'/',n,'seconds',round(time.perf_counter()-started,2),flush=True)
            for name,array in arrays.items():array.flush();files[split+'/'+name+'.npy']=digest(directory/(name+'.npy'))
            timing[split]=time.perf_counter()-started
    hook.remove()
    save(WORK/'extraction.json',dict(preparation_sha256=digest(WORK/'preparation.json'),files=files,seconds=timing,
        official_path_maximum_difference=maximum,source_revision=SOURCE_REV,weights_sha256=WEIGHTS_SHA,levels=list(model.config.quantile_knots),producer_sha256=digest(Path(__file__))))


def cached(split,prep,extraction,labels=False):
    if split not in ('train','selection','calibration','query'):raise ValueError('Unknown split')
    values={}
    for name in ('positive','negative','moments','original_quantiles'):
        file=WORK/split/(name+'.npy');verify(file,extraction['files'][split+'/'+name+'.npy']);values[name]=np.load(file,mmap_mode='r')
    if labels:
        if split not in ('train','selection'):raise ValueError('Training process cannot load calibration or outer targets')
        for name in ('targets','thresholds'):
            file=WORK/split/(name+'.npy');verify(file,prep['files'][split+'/'+name+'.npy']);values[name]=np.load(file)
    return values


def predict_cached(head,values,batch=512):
    import torch
    rows=[]
    with torch.no_grad():
        for i in range(0,len(values['positive']),batch):
            args=[torch.tensor(np.array(values[name][i:i+batch],copy=True)) for name in ('positive','negative','moments')]
            rows.append(decoded(head,*args).cpu().numpy())
    return np.concatenate(rows)


def train():
    from copy import deepcopy
    import torch
    from safetensors.torch import save_file
    protocol,prep,engine=setup();extraction=read(WORK/'extraction.json');verify(WORK/'preparation.json',extraction['preparation_sha256'])
    if (WORK/'training.json').exists():raise FileExistsError('Do not refit after outer-score inspection')
    training=cached('train',prep,extraction,labels=True);validation=cached('selection',prep,extraction,labels=True)
    levels=extraction['levels'];original=deepcopy(engine.model.head.state_dict());base=metrics(validation['targets'],validation['original_quantiles'],validation['thresholds'],levels)
    records={};head=engine.model.head
    for recipe,multiplier in protocol['recipes'].items():
        head.load_state_dict(original);head.train();optimizer=torch.optim.AdamW(head.parameters(),lr=protocol['learning_rate'],weight_decay=protocol['weight_decay'])
        rng=np.random.default_rng(protocol['seed']);weights=sample_weights(training['targets'],training['thresholds'],multiplier)
        curve=[dict(step=0,metrics=base,eligible=True)];best=(base['interval_score'],0,deepcopy(original));losses=[];started=time.perf_counter()
        for step in range(1,protocol['steps']+1):
            indices=rng.integers(len(weights),size=protocol['batch_size'])
            positive,negative,moments=[torch.tensor(np.array(training[name][indices],copy=True)) for name in ('positive','negative','moments')]
            y=torch.tensor(training['targets'][indices],dtype=torch.float32);weight=torch.tensor(weights[indices]);scale=moments[:,1].clamp_min(1)
            baseline=torch.tensor(np.array(training['original_quantiles'][indices],copy=True));pred=decoded(head,positive,negative,moments)
            error=(y[:,None]-pred)/scale[:,None];taus=torch.tensor(levels)
            pinball=torch.maximum(taus*error,(taus-1)*error).mean(-1);distillation=((pred-baseline)/scale[:,None]).square().mean()
            objective=(weight*pinball).sum()/weight.sum()+.01*distillation
            optimizer.zero_grad();objective.backward();norm=torch.nn.utils.clip_grad_norm_(head.parameters(),protocol['gradient_clip'])
            if not torch.isfinite(objective) or not torch.isfinite(norm):raise ValueError('Nonfinite training loss or gradient')
            optimizer.step();losses.append(float(objective.detach()))
            if step in protocol['checkpoints']:
                q=predict_cached(head,validation);m=metrics(validation['targets'],q,validation['thresholds'],levels);ok=eligible_checkpoint(m,base)
                curve.append(dict(step=step,metrics=m,eligible=ok))
                if ok and (m['interval_score'],step)<best[:2]:best=(m['interval_score'],step,deepcopy(head.state_dict()))
                print(recipe,'step',step,'selection',m,'eligible',ok,flush=True)
        head.load_state_dict(best[2]);file=WORK/(recipe+'_head.safetensors');save_file({k:v.contiguous() for k,v in head.state_dict().items()},str(file))
        records[recipe]=dict(selected_step=best[1],selection=curve,head_sha256=digest(file),seconds=time.perf_counter()-started,
            training_loss_first10=float(np.mean(losses[:10])),training_loss_last10=float(np.mean(losses[-10:])),
            high_training_cases=int((weights>1).sum()),weight_multiplier=multiplier,trainable_parameters=sum(p.numel() for p in head.parameters()))
    verify(MODEL/'model.safetensors',WEIGHTS_SHA)
    save(WORK/'training.json',dict(protocol_sha256=digest(WORK/'protocol.json'),preparation_sha256=digest(WORK/'preparation.json'),extraction_sha256=digest(WORK/'extraction.json'),
        allowed_label_splits=['train','selection'],outer_labels_read=False,calibration_labels_read=False,recipes=records,original_checkpoint_unchanged=True,producer_sha256=digest(Path(__file__))))


def predict():
    from safetensors.torch import load_file
    protocol,prep,engine=setup();extraction=read(WORK/'extraction.json');training=read(WORK/'training.json')
    verify(WORK/'protocol.json',training['protocol_sha256']);verify(WORK/'extraction.json',training['extraction_sha256'])
    if (WORK/'prediction.json').exists():raise FileExistsError('Preserve frozen predictions')
    files={}
    for recipe in protocol['recipes']:
        file=WORK/(recipe+'_head.safetensors');verify(file,training['recipes'][recipe]['head_sha256']);engine.model.head.load_state_dict(load_file(str(file)))
        for split in ('calibration','query'):
            values=cached(split,prep,extraction);q=predict_cached(engine.model.head,values)
            out=WORK/split/(recipe+'_quantiles.npy');np.save(out,q);files[split+'/'+out.name]=digest(out)
    save(WORK/'prediction.json',dict(training_sha256=digest(WORK/'training.json'),files=files,producer_sha256=digest(Path(__file__))))


def score():
    import pandas as pd
    from clicomap.research_validation.pm_autoregressive import padding,summarize,date_block_comparison
    protocol=read(WORK/'protocol.json');prep=read(WORK/'preparation.json');extraction=read(WORK/'extraction.json');training=read(WORK/'training.json');prediction=read(WORK/'prediction.json')
    verify(WORK/'training.json',prediction['training_sha256'])
    for name,expected in prediction['files'].items():verify(WORK/name,expected)
    tables={s:pd.read_parquet(WORK/s/'keys.parquet') for s in ('calibration','query')}
    for split in tables:verify(WORK/split/'keys.parquet',prep['files'][split+'/keys.parquet'])
    levels=extraction['levels'];ids=[levels.index(q) for q in (.05,.5,.95)];rows=[];calrows=[];raws=[]
    for recipe in ('original',*protocol['recipes']):
        values={s:np.load(WORK/s/('original_quantiles.npy' if recipe=='original' else recipe+'_quantiles.npy')) for s in tables}
        for s,q in values.items():
            if recipe=='original':verify(WORK/s/'original_quantiles.npy',extraction['files'][s+'/original_quantiles.npy'])
            raws.append(tables[s].assign(split=s,recipe=recipe,q05=q[:,ids[0]],q50=q[:,ids[1]],q95=q[:,ids[2]]))
        if recipe=='original':np.testing.assert_allclose(values['query'][:,ids],tables['query'][['q05','q50','q95']],rtol=2e-5,atol=2e-5)
        for kind in ('native','fixed_weather','fixed_persistence'):
            cal=tables['calibration'];query=tables['query'];cq=values['calibration'];qq=values['query']
            if kind!='native':
                center=cal.weather_center.to_numpy() if kind=='fixed_weather' else cal.previous.to_numpy()
                cq=fixed_center(center,cq,levels);qq=fixed_center(query.center.to_numpy(),qq,levels)
            corrections={}
            for region,part in cal.groupby('region'):
                index=part.index.to_numpy();amount=padding(part.observed,cq[index,ids[0]],cq[index,ids[2]])
                corrections[region]=amount;calrows.append(dict(recipe=recipe,kind=kind,region=region,n=len(part),padding=amount))
            take=np.ones(len(query),dtype=bool) if kind=='native' else query.center_kind.eq('weather_selected' if kind=='fixed_weather' else 'persistence').to_numpy()
            selected=query.loc[take,['region','date','period','observed','training_p80','center_kind']].reset_index(drop=True);q=qq[take];pad=selected.region.map(corrections).to_numpy()
            name=('native_' if kind=='native' else 'fixed_')+recipe
            for calibrated in (False,True):
                lower=np.maximum(0,q[:,ids[0]]-(pad if calibrated else 0));upper=q[:,ids[2]]+(pad if calibrated else 0)
                rows.append(selected.assign(model=name+('_cqr' if calibrated else ''),predicted=q[:,ids[1]],lower=lower,upper=upper))
    ledger=pd.concat(rows,ignore_index=True);regional,summary=summarize(ledger)
    bootstrap={}
    for period,local in ledger.groupby('period'):
        bootstrap[period]={}
        for mode in ('native','fixed'):
            for recipe in protocol['recipes']:
                name=f'{mode}_{recipe}_cqr';baseline=f'{mode}_original_cqr'
                bootstrap[period][name]=date_block_comparison(local,name,baseline,repeats=1000,block=7,seed=68)
    BUNDLE.mkdir(parents=True,exist_ok=True)
    ledger.to_parquet(BUNDLE/'paired_forecasts.parquet',index=False);pd.concat(raws,ignore_index=True).to_parquet(BUNDLE/'raw_quantiles.parquet',index=False)
    pd.DataFrame(calrows).to_csv(BUNDLE/'calibration.csv',index=False,lineterminator='\n');regional.to_csv(BUNDLE/'regional_metrics.csv',index=False,lineterminator='\n')
    for name in ['protocol.json','preparation.json','extraction.json','training.json','prediction.json']:(BUNDLE/name).write_bytes((WORK/name).read_bytes())
    save(BUNDLE/'bootstrap.json',bootstrap)
    gates={}
    for period,models in summary.items():
        base=models['fixed_original'];gates[period]={}
        for recipe in protocol['recipes']:
            m=models['fixed_'+recipe+'_cqr'];gates[period][recipe]=dict(unchanged_center=bool(m['mae']==base['mae']),high_coverage=bool(m['high_coverage']>=base['high_coverage']+.02),interval_score=bool(m['interval_score']<=.99*base['interval_score']))
    save(BUNDLE/'study.json',dict(version=protocol['version'],metrics=summary,gates=gates,no_model_promotion=True,outer_periods_previously_inspected=True,
        center_scope=protocol['fixed_center'],files={p.name:digest(p) for p in BUNDLE.iterdir() if p.is_file() and p.name!='study.json'},
        producer_sha256=digest(Path(__file__)),numerical_producer_sha256=digest(ROOT/'clicomap/research_validation/timestral_adaptation.py'),metric_producer_sha256=digest(ROOT/'clicomap/research_validation/pm_autoregressive.py')))
    print(json.dumps(dict(metrics=summary,gates=gates),indent=2),flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('stage',choices=['register','prepare','extract','train','predict','score']);args=parser.parse_args()
    {'register':register,'prepare':prepare,'extract':extract,'train':train,'predict':predict,'score':score}[args.stage]()
