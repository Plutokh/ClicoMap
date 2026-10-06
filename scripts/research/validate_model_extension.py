"""Offline, non-overwriting 2025 extension of the fixed industrial model experiment."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import importlib.metadata
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from clicomap.research_validation.accuracy import accuracy_table
from clicomap.research_validation.extension import (
    coverage, diagnostics, lock_selection, paired_rows, validate_protocol)
from clicomap.research_validation.operation_models import evaluate_operations
from clicomap.research_validation.operations import operating_months, read_operation_source, reconcile_annual
from clicomap.research_validation.sources import digest, read_registry, resolve_source
from clicomap.research_validation.suite import code_hashes, write_json


def run(output: Path):
    output = output.resolve()
    if not output.is_relative_to(ROOT/'tmp') or output.exists():
        raise ValueError('Choose a NEW output directory under project tmp/')
    registry_path = ROOT/'data/case_validation/registry.json'
    protocol_path = ROOT/'data/case_validation/extension_protocol.json'
    original = {str(p.relative_to(ROOT)): digest(p.read_bytes()) for p in [registry_path, protocol_path]}
    protocol = json.loads(protocol_path.read_bytes())
    validate_protocol(protocol)
    base_path = ROOT/protocol['base_protocol_path']
    original[str(base_path.relative_to(ROOT))] = digest(base_path.read_bytes())
    base = json.loads(base_path.read_bytes())
    codes = code_hashes(ROOT)
    codes[str(Path(__file__).resolve().relative_to(ROOT))] = digest(Path(__file__).read_bytes())
    registry = read_registry(registry_path)
    west = next(s for s in registry['datasets'] if s['id'] == 'west')
    specs = [west] + [s for s in registry['operation_datasets'] if s['adapter'] in ['fuel', 'performance', 'utilization']]
    receipts, bodies, frames = [], {}, {}
    cache = ROOT/'clicomap/data/raw/case_validation'
    for spec in specs:
        body, receipt = resolve_source(spec, ROOT, cache, offline=True)
        if body is None or receipt['status'] != 'verified_local':
            raise ValueError('Required pinned source unavailable: '+spec['id'])
        receipts.append(receipt)
        bodies[spec['id']] = body
        if spec != west:
            frames[spec['adapter']] = read_operation_source(body, spec)
    monthly = operating_months(bodies['west'], west)
    audit = reconcile_annual(frames['performance'], frames['fuel'], frames['utilization'], monthly, base)
    # Reproduce prior development selections before evaluating any extension output.
    old, old_excluded, _, _ = evaluate_operations(monthly, audit, base)
    choices, development = lock_selection(old, protocol)
    output.mkdir(parents=True, exist_ok=False)
    write_json(output/'protocol_snapshot.json', protocol)
    write_json(output/'base_protocol_snapshot.json', base)
    write_json(output/'selection_lock.json', dict(locked_at_utc=datetime.now(timezone.utc).isoformat(),
        choices=choices, protocol_sha256=digest(protocol_path.read_bytes()),
        source_receipts=receipts, code_sha256=codes))
    # Only the evaluation horizon changes. The existing monthly refit and delays remain.
    extension = dict(base, target_period='2024-01/2025-06', test_year=2025)
    future, exclusions, _, _ = evaluate_operations(monthly, audit, extension)
    start, end = protocol['extension_period'].split('/')
    future = future[future.month.between(start, end)].copy()
    pairs = paired_rows(future, choices)
    comparisons, sensitivity = diagnostics(pairs)
    ledger = coverage(future, exclusions, protocol)
    tables = dict(development_scores=development, prior_predictions=old,
        prior_exclusions=old_excluded, annual_audit=audit, extension_predictions=future,
        extension_coverage=ledger, paired_predictions=pairs, comparisons=comparisons,
        sensitivity=sensitivity, all_candidate_scores=accuracy_table(future, ['mode', 'pollutant', 'model']))
    for group in ['month', 'unit_id', 'observed_load_group']:
        tables['scores_by_'+group] = accuracy_table(future, ['mode', 'pollutant', group, 'model'])
    for name, table in tables.items():
        table.to_csv(output/(name+'.csv'), index=False, encoding='utf-8-sig')
    for p, sha in {**original, **codes}.items():
        if digest((ROOT/p).read_bytes()) != sha:
            raise RuntimeError('Input or code changed during evaluation')
    for spec in specs:
        body, _ = resolve_source(spec, ROOT, cache, offline=True)
        if body is None or digest(body) != spec['sha256']:
            raise RuntimeError('Pinned source changed during evaluation')
    summary = dict(status='completed_retrospective_extension', comparisons=comparisons.to_dict('records'),
        coverage=ledger.groupby(['pollutant', 'status']).size().rename('count').reset_index().to_dict('records'),
        exclusions=ledger[ledger.status.eq('excluded')].groupby(['pollutant','reason']).size().rename('count').reset_index().to_dict('records'),
        selection=choices, policy_effect_validated=False, auto_promote=False,
        limitations=['One plant, six calendar months; no prospective or other-plant validation.',
            'Current source revision; historical release times only assumed.',
            'Monthly rolling refit may use earlier 2025 labels after the original three-month delay.',
            'Positive reported mass and eligible annual features only; shutdown/zero/missing rows excluded.',
            'Observed-activity reconstruction uses actual target-month generation, not forecast information.',
            'Leave-one-group-out ranges are sensitivity, not confidence intervals or unseen-unit tests.',
            'No causal emission reduction or PM2.5 policy response validated.'])
    write_json(output/'summary.json', summary)
    write_json(output/'manifest.json', dict(input_sha256=original, code_sha256=codes, source_receipts=receipts,
        environment={p: importlib.metadata.version(p) for p in ['numpy', 'pandas', 'scikit-learn', 'threadpoolctl']},
        artifacts={p.name: digest(p.read_bytes()) for p in sorted(output.iterdir()) if p.is_file()}))
    return summary


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    print(json.dumps(run(args.output), ensure_ascii=False, indent=2))
