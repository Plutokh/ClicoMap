"""Run the fixed, offline next-month forecasting experiment into a new tmp directory."""
from __future__ import annotations
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
from importlib.metadata import version

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
import pandas as pd
from clicomap.emissions_forecast.data import load_inputs, input_hashes
from clicomap.emissions_forecast.models import generation_panel, training_cases, run_months
from clicomap.emissions_forecast.evaluation import select_generation, generation_scores, add_intervals, score_emissions, release_gates
from clicomap.research_validation.sources import digest
from clicomap.research_validation.suite import write_json


def run(output):
    output = Path(output).resolve()
    if not output.is_relative_to(ROOT/'tmp') or output.exists():
        raise ValueError('Choose a new output directory under tmp/')
    hashes = input_hashes()
    x, p, receipt = load_inputs()
    cases = training_cases(generation_panel(x), p)
    # Fixed design and development selection saved before diagnostic evaluation.
    dev_end = p['development_period'].split('/')[1]
    g1,e1,l1 = run_months(x,cases,pd.period_range(p['warmup_start'],dev_end,freq='M').astype(str),p)
    selected, development = select_generation(g1,p)
    output.mkdir(parents=True,exist_ok=False)
    write_json(output/'selection.json',dict(model=selected,locked_at_utc=datetime.now(timezone.utc).isoformat(),
        selection_period=p['development_period'],selection_metric=p['selection_metric'],protocol_id=p['protocol_id']))
    write_json(output/'protocol.json',p)
    start,end=p['diagnostic_period'].split('/')
    g2,e2,l2=run_months(x,cases,pd.period_range(start,end,freq='M').astype(str),p)
    e=add_intervals(pd.concat([e1,e2],ignore_index=True),p)
    comparisons,sensitivity,strata=score_emissions(e,selected,p)
    ledger=pd.concat([l1,l2],ignore_index=True)
    gates=release_gates(comparisons,e,ledger,selected,p)
    tables=dict(availability_ledger=x,development_generation_scores=development,
        generation_predictions=pd.concat([g1,g2],ignore_index=True),
        diagnostic_generation_scores=generation_scores(g2),emission_predictions=e,
        coverage=ledger,comparisons=comparisons,sensitivity=sensitivity,stratified_scores=strata)
    for name,table in tables.items(): table.to_csv(output/(name+'.csv'),index=False,encoding='utf-8-sig')
    summary=dict(selected_generation_model=selected,protocol_id=p['protocol_id'],
        source=receipt,comparisons=comparisons.to_dict('records'),gates=gates,
        availability_verified=False,independent_validation=False,auto_promote=False,
        limitations=['Diagnostic periods were previously inspected; no new independent test.',
            'Issue is the first day of the preceding month, Asia/Seoul. One-calendar-month lead.',
            'Observation availability is assumed at month+4, not a verified historical release.',
            'Generation uses reported zeros; unexplained zero/missing mass remains unscored.',
            'Both forecast and actual-generation diagnostic use the same fixed recent unit intensity.',
            'Intervals use only delayed, earlier prequential residuals; nominal coverage is not guaranteed.',
            'No start/stop policy effect, substitution generation, or PM2.5 response validation.'])
    if hashes != input_hashes(): raise RuntimeError('Code or inputs changed during run')
    write_json(output/'summary.json',summary)
    write_json(output/'manifest.json',dict(input_sha256=hashes,source_receipt=receipt,
        runtime=dict(python=sys.version, packages={name:version(name) for name in ['numpy','pandas','scikit-learn','threadpoolctl']}),
        artifacts={v.name:digest(v.read_bytes()) for v in sorted(output.iterdir()) if v.is_file()}))
    return summary


if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--output',required=True,type=Path)
    args=ap.parse_args()
    print(json.dumps(run(args.output),ensure_ascii=True,indent=2,allow_nan=False))
