"""Synthetic UI benchmark; no network, training or source writes.

Run: python scripts/benchmark_dashboard.py --runs 3
Timing excludes Streamlit result caching; this is not policy-effect validation.
"""
import argparse
from dataclasses import asdict
import json
from pathlib import Path
import statistics
import sys
import time

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from clicomap.planning.drafts import new_draft
from clicomap.planning.contracts import PlanningInputs
from clicomap.planning.comparison import calculate_emissions
from clicomap.scenarios.regional import PolicyScenario
from clicomap.utils.data_loader import aggregate_observed_annual


def fixtures():
    codes = [str(11000 + i) for i in range(250)]
    source, target = np.where(~np.eye(len(codes), dtype=bool))
    edges = pd.DataFrame({'source_sgg': np.array(codes)[source], 'receptor_sgg': np.array(codes)[target],
        'distance_km': 10. + abs(source - target), 'bearing_deg': 90., 'adjacent': False})
    capss = pd.DataFrame({'sgg_code': codes, 'sector': '도로이동오염원', 'year': 2023, 'nox_tpy': 100.})
    draft = new_draft('emissions', codes[0])
    draft.update(period_mode='custom', start='2024-01-01', end='2024-01-31', b_enabled=True)
    for plan, pct in [('A', 20.), ('B', 30.)]:
        draft['plans'][plan] = [asdict(PolicyScenario('ev_transition', (codes[0],), '2024-01-01',
            '2024-12-31', pct, ramp_months=1, pollutants=('NOx',)))]
    dates = pd.date_range('2018-01-01', '2025-12-31')
    daily = pd.DataFrame({'sgg_code': np.repeat(codes, len(dates)),
                         'date': np.tile(dates, len(codes)), 'pm25': 20.})
    geo = pd.DataFrame({'sgg_code': codes, 'sido_name': '시도', 'sgg_short_name': codes})
    return {
        'policy_250_regions_31_days_AB': lambda: calculate_emissions(draft, PlanningInputs(tuple(codes), {}, capss, edges, None)),
        'annual_730500_rows': lambda: aggregate_observed_annual(daily, geo),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--runs', type=int, default=3)
    args = parser.parse_args()
    if args.runs < 1:
        parser.error('--runs must be positive')
    results = {}
    for name, call in fixtures().items():
        elapsed = []
        for _ in range(args.runs):
            start = time.perf_counter()
            call()
            elapsed.append(time.perf_counter() - start)
        results[name] = {'median_seconds': statistics.median(elapsed), 'runs_seconds': elapsed}
    print(json.dumps(results, indent=2))


if __name__ == '__main__':
    main()
