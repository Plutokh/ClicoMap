"""Rebuild local evidence receipts; never relabel software tests as causal validation."""
from hashlib import sha256
import json
from pathlib import Path

import pandas as pd

from scripts.research.build_regional_iam_evidence import build, DEST, ROOT
from clicomap.planning.regional_iam import published_assessment
from clicomap.scenarios.response_curve import RegionalResponseCurve


def verify():
    evidence=json.loads((DEST/'evidence.json').read_text(encoding='utf-8'))
    if evidence!=build():raise ValueError('Normalized evidence does not reproduce')
    observed=json.loads((DEST/'observations.json').read_text(encoding='utf-8'))
    for source in observed['sources']:
        if sha256((ROOT/source['path']).read_bytes()).hexdigest()!=source['sha256']:
            raise ValueError('Preserved observation input changed')
    curve_dir=ROOT/'clicomap/data/processed/lassocmaq_pilot_v2'
    curve=RegionalResponseCurve.load(curve_dir/'response_bundle.json')
    heldout=pd.read_csv(curve_dir/'heldout_validation.csv',dtype={'sido_code':str})
    errors=[]
    for rate, part in heldout.groupby('reduction'):
        predicted={r['receptor_id']:r['delta_ug_m3'] for r in curve.compare(0,float(rate))['results']}
        for row in part.itertuples():errors.append(predicted[row.sido_code]-row.reference_delta_ug_m3)
    result=published_assessment(evidence)
    receipt=dict(schema=1,new_primary_files=len(evidence['sources']),
        reused_station_month_files=len(observed['sources']),
        common_station_codes=sum(r['station_count'] for r in observed['coverage']),
        regional_observation_months=len(observed['monthly']),
        public_annual_case_regions=len(evidence['regions']),
        annual_case_observations='published_462_station_metrics_only_no_raw_pairs',
        older_curve_recheck=dict(pairs=len(errors),mae_ug_m3=sum(map(abs,errors))/len(errors),
            max_abs_error_ug_m3=max(map(abs,errors)),scope='same_emulator_heldout_reductions_not_observed_policy_effect'),
        curve_input_sha256={name:sha256((curve_dir/name).read_bytes()).hexdigest()
                            for name in ('response_bundle.json','heldout_validation.csv')},
        conditional_stroke_avoided=result['cases'][0]['avoided_deaths'],
        policy_causal_validation=False,health_outcome_validation=False,
        independently_reproduced_annual_ctm_observation_validation=False)
    (DEST/'validation.json').write_text(json.dumps(receipt,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    manifest={name:sha256((DEST/name).read_bytes()).hexdigest() for name in ('evidence.json','observations.json')}
    (DEST/'data_manifest.json').write_text(json.dumps(manifest,indent=2)+'\n',encoding='utf-8')
    return receipt


if __name__=='__main__':print(json.dumps(verify(),ensure_ascii=False,indent=2))
