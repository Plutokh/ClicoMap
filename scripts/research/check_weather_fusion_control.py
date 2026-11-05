"""Match the fresh PM-only run with previously frozen native outputs."""
from hashlib import sha256
import json
from pathlib import Path
import sys

import numpy as np
import pandas as pd

ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))
DIRECTORY=ROOT/'data/weather_fusion/2026-11-05';WORK=ROOT/'tmp/planning/weather_fusion80'


def digest(path):return sha256(Path(path).read_bytes()).hexdigest()
def main():
    receipt=json.loads((WORK/'timestral_pm_prediction.json').read_text(encoding='utf-8'));prep=json.loads((WORK/'pm_preparation.json').read_text(encoding='utf-8'))
    if receipt['pm_preparation_sha256']!=digest(WORK/'pm_preparation.json'):raise ValueError('PM input preparation changed')
    path=ROOT/'data/timestral_covariates/2026-11-04/raw_quantiles.parquet';old=pd.read_parquet(path);old=old.loc[old.variant.eq('pm_only')].set_index(['region','date'])
    if old.index.has_duplicates:raise ValueError('Duplicate archived control')
    indices=[receipt['levels'].index(q) for q in (.05,.5,.95)];checks=[]
    for split in ['calibration','outer_2025','outer_2026_Jan_Apr','outer_2026_May_Oct','diagnostic']:
        keys=pd.read_parquet(WORK/split/'keys.parquet');keys['date']=pd.to_datetime(keys.date)
        source=WORK/split/'timestral_pm_quantiles.npy'
        if receipt['files'][split+'/'+source.name]!=digest(source):raise ValueError('Current baseline output changed')
        q=np.load(source)[:,indices];multi=pd.MultiIndex.from_frame(keys[['region','date']]);paired=old.reindex(multi)
        if paired.q50.isna().any():raise ValueError('Archived control does not cover the registered paired cases')
        np.testing.assert_allclose(keys[['observed','training_p80']],paired[['observed','training_p80']],rtol=0,atol=1e-10)
        # The archived control stored previous from float32 model contexts;
        # current keys retain original float64 observations. Check the actual
        # float32 inputs exactly, and record any event-boundary difference.
        previous=paired.previous.to_numpy();current=keys.previous.to_numpy()
        np.testing.assert_array_equal(current.astype(np.float32),previous.astype(np.float32))
        np.testing.assert_array_equal(np.load(WORK/split/'pm.npy')[:,-1],previous.astype(np.float32))
        expected=paired[['q05','q50','q95']].to_numpy();difference=float(abs(q-expected).max())
        np.testing.assert_allclose(q,expected,rtol=2e-5,atol=2e-5)
        checks.append(dict(split=split,pairs=len(keys),maximum_quantile_difference=difference,
            previous_float32_inputs_equal=True,previous_max_absolute_representation_difference=float(abs(current-previous).max()),
            onset35_boundary_differences=int(((current<=35)!=(previous<=35)).sum())))
    result=dict(protocol_sha256=digest(DIRECTORY/'protocol.json'),prediction_sha256=digest(WORK/'timestral_pm_prediction.json'),
        archive_sha256=digest(path),checks=checks,passed=True,scope='Numerical native-control/input identity replay; not an outer accuracy score',producer_sha256=digest(Path(__file__)))
    with (DIRECTORY/'control_replay.json').open('x',encoding='utf-8',newline='\n') as f:json.dump(result,f,ensure_ascii=False,indent=2);f.write('\n')
    print('Archived native control identity/quantiles replay PASS',sum(c['pairs'] for c in checks),flush=True)


if __name__=='__main__':main()
