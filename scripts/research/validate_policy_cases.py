"""Automatically collect approved public inputs, benchmark and report (no API key)."""
from pathlib import Path
import argparse
import json
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from clicomap.research_validation.suite import run_suite


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--registry', type=Path, default=ROOT / 'data/case_validation/registry.json')
    parser.add_argument('--output', type=Path, default=ROOT / 'tmp/case-validation')
    parser.add_argument('--cache', type=Path, default=ROOT / 'clicomap/data/raw/case_validation')
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument('--offline', action='store_true', help='Use only hash-verified local inputs')
    modes.add_argument('--refresh', action='store_true', help='Recheck registered downloads; quarantine changed bytes')
    args = parser.parse_args(argv)
    path, summary = run_suite(ROOT, args.registry, args.output, args.cache, offline=args.offline, refresh=args.refresh)
    print(json.dumps({'status': summary['status'], 'counts': summary['counts'],
                      'activity': {k: summary['activity_evaluation'][k] for k in
                                   ['daily_rows', 'paired_month_scenarios', 'excluded_month_scenarios']},
                      'report': str(path / 'report.html'), 'failures': summary['failures']}, ensure_ascii=False))
    return 0 if summary['status'] == 'complete' else 2


if __name__ == '__main__':
    raise SystemExit(main())
