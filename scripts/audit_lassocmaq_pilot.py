"""Audit public emulator output. Does not promote it to a regional policy model."""
import json, hashlib
from pathlib import Path
import numpy as np
import pandas as pd
import rdata

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / 'clicomap/data/raw/lassocmaq_pilot_v1'
OUT = ROOT / 'clicomap/data/processed/lassocmaq_pilot_v1'

def audit():
    OUT.mkdir(parents=True, exist_ok=True)
    arrays = {}
    checks = []
    for name in ['chungnam_industry_r00', 'chungnam_industry_r10']:
        path = RAW / f'{name}.rds'
        receipt = json.loads(path.with_suffix('.rds.source.json').read_text())
        assert hashlib.sha256(path.read_bytes()).hexdigest() == receipt['sha256']
        obj = rdata.read_rds(path)
        assert set(obj) == {'o3', 'pm'} and obj['o3'] is None
        x = obj['pm']
        assert isinstance(x, np.ndarray) and x.shape == (5494,24,123)
        assert np.isfinite(x).all() and np.min(x) >= 0
        arrays[name] = x.mean(axis=(1,2))
        checks.append(dict(name=name,shape=list(x.shape),value_count=int(x.size),
            missing_count=int(np.isnan(x).sum()),negative_count=int((x<0).sum()),
            min_hourly_ug_m3=float(x.min()),max_hourly_ug_m3=float(x.max()),
            all_grid_time_mean_ug_m3=float(x.mean()),sha256=receipt['sha256']))
        del x,obj
    scenario = pd.read_csv(RAW/'chungnam_industry_r10.csv').set_index('Region')
    assert scenario.shape == (17,7) and scenario.index.is_unique
    expected = pd.DataFrame(1.0, index=scenario.index, columns=scenario.columns)
    expected.loc['Chungnam','Industry']=0.9
    assert np.allclose(scenario.to_numpy(), expected.to_numpy(), rtol=0,atol=1e-12)
    baseline, reduced = arrays.values()
    # Explicitly retain export index; no invented geography or grid ordering.
    delta = reduced-baseline
    assert not np.allclose(delta,0,rtol=0,atol=1e-10), 'No numerical scenario response'
    frame = pd.DataFrame(dict(export_grid_index_1based=np.arange(1,5495),
        baseline_four_month_mean_ug_m3=baseline,
        industry_r10_four_month_mean_ug_m3=reduced,
        delta_ug_m3=delta,
        secant_ug_m3_per_reduction_percentage_point=delta/10))
    frame.to_csv(OUT/'grid_response_r00_r10.csv',index=False)
    result=dict(status='two_emulator_outputs_acquired_regional_mapping_missing',
        source_region='Chungnam',source_sector='Industry',source_reduction=0.1,
        receptor='entire exported model grid; not Chungnam or national land mean',
        aggregation='equal weight of 5494 exported grid cells and 2952 simulated hours',
        shape_checks=checks,scenario_input_cells=119,changed_input_cells=1,
        all_grid_mean_delta_ug_m3=float(delta.mean()),
        grid_delta_min_ug_m3=float(delta.min()),grid_delta_max_ug_m3=float(delta.max()),
        grid_delta_quantiles=dict(zip(['p05','p50','p95'],np.quantile(delta,[.05,.5,.95]).tolist())),
        grid_count_decrease=int((delta < -1e-10).sum()),
        grid_count_increase=int((delta > 1e-10).sum()),
        grid_count_unchanged=int((np.abs(delta)<=1e-10).sum()),
        duplicate_output_hash=checks[0]['sha256']==checks[1]['sha256'],
        baseline_ui_rounded_mean_matches=round(float(baseline.mean()),1)==12.2,
        grid_coordinates_present=False,administrative_mapping_present=False,
        time_axis_timestamps_present=False,
        raw_ctm_outputs_acquired=False,heldout_scenarios_acquired=False,
        interpolator_fitted=False,operational_regional_coefficients_confirmed=False,
        original_mvp_response_data_acquired=False,production_enabled=False,
        limitation='Secant only at 0-to-10 percent joint Industry scaling; no NOx-only or per-tonne inference; not a confidence interval')
    assert not result['duplicate_output_hash']
    assert result['baseline_ui_rounded_mean_matches']
    (OUT/'audit.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(result,ensure_ascii=False,indent=2))
    return result

if __name__=='__main__':
    import sys
    sys.stdout.reconfigure(encoding='utf-8')
    audit()
