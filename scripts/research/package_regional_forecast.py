"""Package already validated research bytes; never fit, infer, or promote."""
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))
from scripts.research.audit_regional_service import DIRECTORY,digest,save
from scripts.research.compare_regional_pm import read,verify


def run():
    source=ROOT/'data/regional_pm/2026-11-05';manifest=read(source/'release-manifest.json')
    for name,expected in manifest['files'].items():verify(source/name,expected)
    if manifest['audit']['evaluation_pairs']!=2905:raise ValueError('Regional study scope differs')
    names=['protocol.json','raw-quantiles.parquet','paired-forecasts.parquet','calibration.json','pm-daily.parquet','legacy-weather.parquet']
    for name in names:
        with (DIRECTORY/name).open('xb') as f:f.write((source/name).read_bytes())
    records=read(source/'cost-cheap.json')['records']
    inference=read(source/'inference.json')
    records += [dict(model='timestral_pm',horizon=int(h),**x['cost']) for h,x in inference['times'].items()]
    for row in records:
        if row['model']=='hgb_pm':row['model']='boosted_pm'
    save(DIRECTORY/'cost.json',dict(records=records,threads=6,scope=read(source/'cost-cheap.json')['scope'],
        unmeasured=['selected_weather'],ridge_batch_implementation='One prepared regional row per native Ridge.predict call; not intrinsic algorithm complexity'))
    save(DIRECTORY/'evidence.json',dict(version='regional_forecast_evidence_v1',
        files={name:digest(DIRECTORY/name) for name in names+['cost.json']},
        sources={p.relative_to(ROOT).as_posix():digest(p) for p in [source/'release-manifest.json',source/'study.json',source/'independent-check.json',source/'inference.json',source/'cost-cheap.json']},
        parameter_updates_during_packaging=False,default_model_changed=False,policy_causal_effect_validated=False))
    print('Packaged seven frozen files and source manifest; no training/inference/default change',flush=True)


if __name__=='__main__':run()
