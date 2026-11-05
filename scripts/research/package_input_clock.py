"""Package frozen raw/CQR inputs for portable, offline product replay (no fit)."""
from hashlib import sha256
import json
from pathlib import Path
import sys
import numpy as np
import pandas as pd

ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))
from scripts.research.audit_input_clock_service import DIRECTORY,save,digest
SOURCE=ROOT/'data/observation_lag/2026-11-05';WORK=ROOT/'tmp/planning/observation_lag85'


def run():
    from scripts.research.report_observation_lag import independent_check
    independent_check()
    if (DIRECTORY/'evidence.json').exists():raise FileExistsError('Preserve packaged evidence')
    study=json.loads((SOURCE/'study.json').read_text(encoding='utf-8'));source=pd.read_parquet(SOURCE/'cheap_raw.parquet');rows=[]
    for h in (1,2):
        part=source.loc[source.horizon.eq(h)].reset_index(drop=True)
        for model,columns in [('persistence',['persistence']*3),('ridge_pm',['ridge']*3),('boosted_pm',['q05','q50','q95']),('timestral_pm',None)]:
            values=np.load(WORK/f'timestral_h{h}.npy') if columns is None else part[columns].to_numpy()
            if columns is None:
                expected=study['inference']['files'][f'timestral_h{h}.npy'];assert digest(WORK/f'timestral_h{h}.npy')==expected
            out=part[['region','date','period','split','horizon','observed','previous','training_p80']].copy()
            out['model']=model
            for i,name in enumerate(('q05','q50','q95')):out[name]=values[:,i]
            rows.append(out)
    raw=pd.concat(rows,ignore_index=True);raw.to_parquet(DIRECTORY/'raw_quantiles.parquet',index=False)
    ledger=pd.read_parquet(SOURCE/'paired_forecasts.parquet').replace({'model':{'hgb_pm':'boosted_pm'}})
    ledger.to_parquet(DIRECTORY/'paired_forecasts.parquet',index=False)
    with (DIRECTORY/'model-protocol.json').open('xb') as f:f.write((SOURCE/'protocol.json').read_bytes())
    correction=json.loads((SOURCE/'calibration.json').read_text(encoding='utf-8'))
    for row in correction:
        if row['model']=='hgb_pm':row['model']='boosted_pm'
    save(DIRECTORY/'calibration.json',correction)
    cost=[]
    for family in ('cheap','timestral'):
        r=json.loads((SOURCE/('timing-'+family+'.json')).read_text(encoding='utf-8'))
        for row in r['records']:
            row=dict(row)
            if row['model']=='hgb_pm':row['model']='boosted_pm'
            cost.append(row)
    save(DIRECTORY/'cost.json',dict(scope='Prepared model/input only; excludes source verification, loading, features, CQR, LLM and UI. CPU6threads,24queries,2warmups,3repeats. Small device-specific benchmark.',records=cost))
    names=['raw_quantiles.parquet','paired_forecasts.parquet','model-protocol.json','calibration.json','cost.json']
    save(DIRECTORY/'evidence.json',dict(version='forecast_input_clock_evidence_v1',files={n:digest(DIRECTORY/n) for n in names},
        normalization='Exact raw/CQR85 values; hgb_pm renamed boosted_pm to match product terminology, no refit/recalibration/reselection.',
        sources={p.relative_to(ROOT).as_posix():digest(p) for p in [SOURCE/'release-manifest.json',SOURCE/'study.json',SOURCE/'paired_forecasts.parquet',SOURCE/'cheap_raw.parquet',SOURCE/'protocol.json',SOURCE/'calibration.json',SOURCE/'timing-cheap.json',SOURCE/'timing-timestral.json',WORK/'timestral_h1.npy',WORK/'timestral_h2.npy']},
        producer_sha256=digest(__file__),train_end='2024-06-30',calibration=['2024-07-01','2024-12-31'],
        eligible_dates=['2025-01-01','2026-10-31'],horizons=[1,2],methods=['persistence','ridge_pm','boosted_pm','timestral_pm'],
        calibration_pairs=4456,evaluation_pairs=16166,regions=25,distinct_dates=669,
        retrospective=True,previously_inspected=True,publication_times_verified=False,pretraining_overlap_verified=False,
        actual_llm_calls=0,parameter_updates_during_packaging=False,default_model_changed=False,policy_causal_effect_validated=False))
    print('Packaged',len(raw),'raw calibration/query rows and',len(ledger),'corrected forecasts; no fitting',flush=True)


if __name__=='__main__':run()
