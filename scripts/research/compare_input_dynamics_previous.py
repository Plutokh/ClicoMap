"""Match the new and prior research hindcasts on identical region/calendar days."""
import argparse
import hashlib
import json
from pathlib import Path
import numpy as np
import pandas as pd

ROOT=Path(__file__).resolve().parents[2]


def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--previous',type=Path,default=ROOT/'tmp/planning/policy-reliability-2026-10-13-reviewed/forecast_daily_2025.csv')
    parser.add_argument('--current',type=Path,default=ROOT/'data/input_dynamics/2026-10-14/pm_predictions.parquet')
    parser.add_argument('--output',type=Path,default=ROOT/'data/input_dynamics/2026-10-14')
    args=parser.parse_args()
    if args.output.resolve().is_relative_to(ROOT/'clicomap/data'):
        raise ValueError('Keep comparison output outside original inputs')
    prior_receipt=ROOT/'data/policy_reliability/2026-10-13/evaluation.json'
    receipt=json.loads(prior_receipt.read_text(encoding='utf-8'))
    if sha(args.previous)!=receipt['outputs']['forecast_daily_2025.csv']['sha256']:
        raise ValueError('Prior forecast does not match its archived audit receipt')
    old=pd.read_csv(args.previous,dtype={'region':str},parse_dates=['date'])
    new=pd.read_parquet(args.current)
    new=new.loc[new.test_year.eq(2025)]
    paired=new.merge(old[['date','region','observed','selected_pretest']],on=['date','region'],
        validate='one_to_one',suffixes=('_new','_previous'))
    difference=float(np.max(np.abs(paired.observed_new-paired.observed_previous)))
    if len(paired)!=len(new) or not np.allclose(paired.observed_new,paired.observed_previous,rtol=0,atol=1e-12):
        raise ValueError('Sample membership or observed targets differ')
    paired['current_error']=(paired.predicted-paired.observed_new).abs()
    paired['previous_error']=(paired.selected_pretest-paired.observed_new).abs()
    regional=paired.groupby('region',as_index=False).agg(n=('date','size'),
        previous_mae=('previous_error','mean'),multivariate_mae=('current_error','mean'))
    args.output.mkdir(parents=True,exist_ok=True)
    table=args.output/'previous_model_matched.csv'; regional.to_csv(table,index=False)
    metadata=dict(previous_source=str(args.previous.relative_to(ROOT)) if args.previous.is_relative_to(ROOT) else args.previous.name,
        previous_sha256=sha(args.previous),prior_receipt_sha256=sha(prior_receipt),current_sha256=sha(args.current),
        comparison_code_sha256=sha(Path(__file__)),table_sha256=sha(table),
        join='one-to-one region/date, 2025 only, same observed target',paired_region_days=len(paired),
        observed_roundtrip_max_difference=difference,region_equal_weight_mae=regional[['previous_mae','multivariate_mae']].mean().to_dict(),
        new_better_regions=int(regional.multivariate_mae.lt(regional.previous_mae).sum()),
        interpretation='Earlier selection uses 2024 H1, new selection uses 2023; different training/calibration protocols, not a controlled lag-only ablation. No test-based model promotion.')
    (args.output/'previous_model_matched.json').write_text(json.dumps(metadata,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(metadata,ensure_ascii=False,indent=2))


if __name__=='__main__':main()
