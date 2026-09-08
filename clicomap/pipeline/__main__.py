"""python -m clicomap.pipeline <command> (from repository root)."""
import argparse
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

from .common import ROOT, PROCESSED


def main():
    parser = argparse.ArgumentParser(__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    pm = commands.add_parser('pm')
    pm.add_argument('--input', type=Path, default=ROOT / 'airkorea')
    pm.add_argument('--start-year', type=int, default=2018)
    pm.add_argument('--end-year', type=int, default=2025)
    pm.add_argument('--workers', type=int, default=2)
    capss = commands.add_parser('capss')
    capss.add_argument('--input', type=Path, default=ROOT / 'CAPSS')
    reference = commands.add_parser('station-reference')
    reference.add_argument('file', type=Path)
    commands.add_parser('spatial')
    commands.add_parser('ee-boundaries')
    weather = commands.add_parser('weather')
    weather.add_argument('files', nargs='+', type=Path)
    asos = commands.add_parser('asos')
    asos.add_argument('--stations', type=Path, required=True)
    asos.add_argument('--daily-rain', type=Path)
    asos.add_argument('files', nargs='+', type=Path)
    registry = commands.add_parser('policies')
    registry.add_argument('file', type=Path)
    commands.add_parser('panel')
    train = commands.add_parser('train')
    train.add_argument('--test-year', type=int, default=2025)
    commands.add_parser('audit')
    commands.add_parser('catalog')
    diagnostics = commands.add_parser('diagnose-policy')
    diagnostics.add_argument('--policy-type', choices=['ev_transition', 'industrial_control'], required=True)
    args = parser.parse_args()
    if args.command == 'pm':
        from .observations import build_pm_file, combine_pm
        paths = [p for p in sorted(args.input.glob('*/*.xlsx'))
                 if p.parent.name.isdigit() and args.start_year <= int(p.parent.name) <= args.end_year]
        results = []
        failures = []
        with ProcessPoolExecutor(max_workers=args.workers) as pool:
            futures = {pool.submit(build_pm_file, p): p for p in paths}
            for future in as_completed(futures):
                try:
                    results.append(future.result())
                    print(f'[{len(results) + len(failures)}/{len(paths)}] {futures[future].name}', flush=True)
                except Exception as exc:
                    failures.append({'file': str(futures[future]), 'error': str(exc)})
                    print(f'FAILED: {futures[future].name}: {exc}', flush=True)
        if failures:
            from .common import write_json
            write_json(PROCESSED / 'pm_failures.json', failures)
            raise ValueError(f'{len(failures)} files failed; see pm_failures.json. Combined panel not replaced.')
        frame = combine_pm(results)
        from .common import write_json
        write_json(PROCESSED / 'pm_failures.json', [])
        print(f'PM panel: {len(frame):,} rows; {frame.pm25.count():,} observed', flush=True)
    elif args.command == 'capss':
        from .observations import build_capss
        print(build_capss(sorted(args.input.glob('*.xlsx'))).groupby('year').size())
    elif args.command == 'station-reference':
        from .observations import build_station_reference
        print(build_station_reference(args.file))
    elif args.command in ('spatial', 'ee-boundaries'):
        from .spatial import build_edges, export_boundaries
        print(build_edges() if args.command == 'spatial' else export_boundaries())
    elif args.command in ('weather', 'policies', 'panel', 'audit'):
        from . import inputs
        if args.command == 'weather':
            print(inputs.ingest_weather(args.files))
        elif args.command == 'policies':
            print(inputs.ingest_policies(args.file))
        elif args.command == 'panel':
            print(inputs.build_panel())
        else:
            print(inputs.audit())
    elif args.command == 'train':
        from .model import train_baseline
        print(train_baseline(PROCESSED / 'model_panel.parquet', args.test_year))
    elif args.command == 'asos':
        from .asos import ingest_asos
        print(ingest_asos(args.files, args.stations, args.daily_rain))
    elif args.command == 'catalog':
        from .catalog import build_catalog
        print(build_catalog())
    elif args.command == 'diagnose-policy':
        from .diagnostics import diagnose
        print(diagnose(args.policy_type))


if __name__ == '__main__':
    main()
