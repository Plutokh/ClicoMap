"""Benchmark current planning paths with local data, without UI caches or network.

Run: .venv-policy/Scripts/python.exe scripts/benchmark_planning.py --case all --runs 3
The daily CSV is staged in a temporary directory and removed after measurement.
Input loading and snapshot preparation for CSV are excluded from case timings.
"""
import argparse
from dataclasses import asdict
import json
from pathlib import Path
import statistics
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from clicomap.data_access.paths import DataPaths
from clicomap.data_access.planning_inputs import load_planning_inputs
from clicomap.planning.daily_export import export_daily_csv
from clicomap.planning.drafts import new_draft
from clicomap.planning.service import evaluate_plan
from clicomap.scenarios.regional import PolicyScenario


def request(inputs, year, kind, end_year=None):
    draft = new_draft('emissions', inputs.codes[0], base_year=2023, project_kind=kind)
    draft.update(year=year, end_year=end_year or year, start=f'{year}-01-01',
                 end=f'{year}-01-30', b_enabled=True)
    short = kind == 'short_term'
    for plan, pct in [('A', 20.), ('B', 30.)]:
        draft['plans'][plan] = [asdict(PolicyScenario(
            'vehicle_restriction' if short else 'ev_transition', (inputs.codes[0],),
            f'{year}-01-01', f'{year}-01-30' if short else f'{year}-12-31', pct,
            effect_mode='temporary' if short else 'persistent', pollutants=('NOx',),
            target_group='performance audit vehicles' if short else ''))]
    return draft


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--case', choices=['all', 'short', 'annual', 'long', 'export'], default='all')
    parser.add_argument('--runs', type=int, default=3)
    args = parser.parse_args()
    if args.runs < 1:
        parser.error('--runs must be positive')
    paths = DataPaths(ROOT / 'clicomap' / 'data', ROOT / 'tmp' / 'performance')
    inputs = load_planning_inputs(paths)
    result = {'regions': len(inputs.codes), 'edges': len(inputs.edges), 'cases': {}}
    specs = {'short': (2024, 'short_term', 2024), 'annual': (2024, 'long_term', 2024),
             'long': (2026, 'long_term', 2028), 'export': (2026, 'long_term', 2028)}
    for case in specs if args.case == 'all' else [args.case]:
        draft = request(inputs, *specs[case])
        times, cpu_times = [], []
        details = {}
        with tempfile.TemporaryDirectory(prefix='clicomap-benchmark-') as temporary:
            if case == 'export':
                import geopandas as gpd
                geo = gpd.read_file(paths.boundary)
                names = dict(zip(geo.sgg_code.astype(str), geo.sido_name + ' ' + geo.sgg_short_name))
                calculation = evaluate_plan(draft, inputs)
                target = Path(temporary) / 'daily.csv'
            for _ in range(args.runs):
                started = time.perf_counter()
                cpu_started = time.process_time()
                if case == 'export':
                    exported = export_daily_csv(calculation, inputs, target, names)
                else:
                    evaluate_plan(draft, inputs)
                times.append(time.perf_counter() - started)
                cpu_times.append(time.process_time() - cpu_started)
            if case == 'export':
                details = {'rows': exported['row_count'], 'bytes': target.stat().st_size}
        result['cases'][case] = {'median_seconds': statistics.median(times),
                                 'runs_seconds': times,
                                 'median_cpu_seconds': statistics.median(cpu_times),
                                 'runs_cpu_seconds': cpu_times, **details}
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
