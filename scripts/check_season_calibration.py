"""Independent arithmetic and delayed-feedback audit, with model/stream replay."""
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))

import joblib
import numpy as np
import pandas as pd

from clicomap.pipeline import season_calibration as sc
from clicomap.pipeline import season_validation as sv
from clicomap.pipeline.common import fingerprint,write_json


def check():
    frozen=sv.verify_freeze()
    checks=[]
    for year in [2023,2024,2025]:
        reports=json.loads((sc.OUT/f'results_{year}.json').read_text(encoding='utf-8'))
        for method,report in reports.items():
            rows=pd.read_parquet(sc.OUT/f'{method}_{year}.parquet')
            observed=rows.loc[rows.pm25.notna()]
            y,p=observed.pm25.to_numpy(),observed.prediction.to_numpy()
            np.testing.assert_allclose([np.sqrt(np.mean((p-y)**2)),np.mean(np.abs(p-y)),np.mean(p-y)],
                [report['point'][k] for k in ['rmse','mae','bias']],rtol=0,atol=1e-10)
            for level in ['90','95']:
                lo,hi=observed['lower_'+level].to_numpy(),observed['upper_'+level].to_numpy()
                covered=(y>=lo)&(y<=hi); alpha=1-int(level)/100
                score=hi-lo+2/alpha*np.maximum(lo-y,0)+2/alpha*np.maximum(y-hi,0)
                record=report['intervals'][level]
                np.testing.assert_allclose([covered.mean(),np.mean(hi-lo),score.mean(),covered[y>=35].mean()],
                    [record['overall']['coverage'],record['overall']['mean_width'],record['overall']['mean_interval_score'],record['high_pm']['coverage']],rtol=0,atol=1e-9)
            trace=json.loads((sc.OUT/f'{method}_{year}.trace.json').read_text(encoding='utf-8'))
            day_rows={d:g for d,g in observed.groupby('date')}
            expected={'90':.1,'95':.05}
            for event in trace:
                day=pd.Timestamp(event['date']); issue=pd.Timestamp(event['issue_at'])
                assert pd.Timestamp(event['latest_release_used'])<=issue
                assert pd.Timestamp(event['latest_used_outcome_date'])<=day-pd.Timedelta(days=2)
                if method=='aci90':
                    released=day-pd.Timedelta(days=2)
                    if released in day_rows:
                        prior=day_rows[released]
                        for level in ['90','95']:
                            error=(prior.pm25.lt(prior['lower_'+level])|prior.pm25.gt(prior['upper_'+level])).mean()
                            expected[level]=float(np.clip(expected[level]+.02*(1-int(level)/100-error),.002,.25))
                    np.testing.assert_allclose([event['alpha90'],event['alpha95']],[expected['90'],expected['95']],rtol=0,atol=1e-12)
            checks.append({'year':year,'method':method,'metric_and_release_checks':True,'requested_rows':len(rows)})
    development={str(y):json.loads((sc.OUT/f'results_{y}.json').read_text(encoding='utf-8')) for y in [2023,2024]}
    assert sc.choose(development)==frozen['selection']
    # Replay the actual adaptive challenger as well as the selected fixed baseline.
    predictions=pd.read_parquet(sc.OUT/'inputs_2025.parquet')
    outcomes=pd.read_parquet(sc.OUT/'outcomes_2025.parquet')
    for method in ['static','aci90']:
        replay,_=sc.stream(predictions,outcomes,'2025-01-01','2025-12-31',method)
        saved=pd.read_parquet(sc.OUT/f'{method}_2025.parquet')
        for col in ['prediction','high_pm_probability','lower_90','upper_90','lower_95','upper_95']:
            np.testing.assert_array_equal(replay[col],saved[col])
    data=sc.mt.load_frame()
    cal=data.loc[data.date.dt.year.eq(2025)].drop(columns='pm25')
    seed=sc.prediction_rows(joblib.load(sc.OUT/'model_2026.joblib'),cal,True)
    saved=pd.read_parquet(sc.OUT/'seed_predictions_2025.parquet')
    for col in ['prediction',*sc.QCOLS]:
        np.testing.assert_array_equal(seed[col],saved[col])
    challenge=sv.prepare_challenger()
    write_json(sc.OUT/'independent_check.json',{'checks':checks,'daily_feedback_recurrence_verified':True,
        'selected_and_adaptive_2025_streams_reproduced':True,'frozen_2026_seed_reproduced_without_targets':True,
        'challenger':challenge['challenger'],'new_season_evaluated':False,'checker':fingerprint(__file__)})
    print(json.dumps({'checks':len(checks),'challenger':challenge['challenger'],'passed':True}),flush=True)


if __name__=='__main__':
    check()
