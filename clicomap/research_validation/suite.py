"""One bounded run: acquire, audit, hindcast, replay, screen, publish locally."""
from __future__ import annotations

from datetime import datetime, timezone
import importlib.metadata
import json
from pathlib import Path
import platform
import uuid

import pandas as pd

from .benchmark import activity_diagnostics, benchmark, select_candidates, summarize_scores
from .accuracy import original_accuracy, rolling_accuracy, rolling_decisions
from .activity import normalize_daily, reconcile_daily, rolling_benchmark, validate_protocol
from .engine import replay_engine
from .evidence import load_cases, screen_cases
from .normalize import normalize_source, coverage_table
from .report import render_report
from .sources import digest, read_registry, resolve_source
from .operation_models import validate_operation_protocol
from .operation_suite import run_operations


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + '\n', encoding='utf-8')


def code_hashes(root: Path) -> dict:
    paths = list((root / 'clicomap/research_validation').glob('*.py'))
    paths += list((root / 'clicomap/scenarios').glob('*.py'))
    paths += [root / p for p in ['clicomap/pipeline/spatial.py', 'clicomap/pipeline/params.py',
        'clicomap/pipeline/kospo_audit.py',
        'clicomap/pipeline/kospo_additional_audit.py', 'scripts/research/validate_policy_cases.py']]
    return {p.relative_to(root).as_posix(): digest(p.read_bytes()) for p in sorted(paths) if p.exists()}


def run_suite(root: Path, registry_path: Path, output_root: Path, cache: Path, *, offline=False, refresh=False) -> tuple[Path, dict]:
    root = root.resolve()
    # Generated reports always stay outside inputs, credentials, Git, and harness.
    if not output_root.resolve().is_relative_to(root / 'tmp'):
        raise ValueError('Reports must stay under the project tmp directory')
    if not cache.resolve().is_relative_to(root / 'clicomap/data/raw'):
        raise ValueError('Source cache must stay under clicomap/data/raw')
    registry_bytes = registry_path.read_bytes()
    registry = read_registry(registry_path, body=registry_bytes)
    registry_hash = digest(registry_bytes)
    protocol_path, protocol, protocol_hash = None, None, None
    if registry.get('activity_datasets'):
        if len(registry['activity_datasets']) != 1:
            raise ValueError('Activity protocol currently requires one reviewed daily dataset')
        protocol_path = (root / registry['activity_protocol_path']).resolve()
        if not protocol_path.is_relative_to(root / 'data/case_validation'):
            raise ValueError('Protocol must stay under data/case_validation')
        protocol_bytes = protocol_path.read_bytes()
        protocol, protocol_hash = json.loads(protocol_bytes), digest(protocol_bytes)
        validate_protocol(protocol)
    start_code = code_hashes(root)
    operation_path, operation_protocol, operation_hash = None, None, None
    if registry.get('operation_datasets'):
        operation_path = (root / registry['operation_protocol_path']).resolve()
        if not operation_path.is_relative_to(root / 'data/case_validation'):
            raise ValueError('Operation protocol must stay under data/case_validation')
        operation_bytes = operation_path.read_bytes()
        operation_protocol, operation_hash = json.loads(operation_bytes), digest(operation_bytes)
        validate_operation_protocol(operation_protocol)
    now = datetime.now(timezone.utc)
    run_id = now.strftime('%Y%m%dT%H%M%SZ') + '-' + uuid.uuid4().hex[:8]
    destination = output_root / run_id
    destination.mkdir(parents=True, exist_ok=False)
    try:
        panels, receipts, failures, bodies = [], [], [], {}
        for spec in registry['datasets']:
            body, receipt = resolve_source(spec, root, cache, offline=offline, refresh=refresh)
            receipts.append(receipt)
            if body is None:
                failures.append(spec['id'] + ': source unavailable')
                continue
            try:
                panels.append(normalize_source(body, spec))
                bodies[spec['id']] = body
            except (ValueError, KeyError, UnicodeError) as exc:
                receipt['status'] = 'schema_or_measurement_rejected'
                receipt['error'] = str(exc)
                failures.append(spec['id'] + ': normalization rejected')
            if receipt['remote_status'] not in ('not_requested', 'unchanged'):
                failures.append(spec['id'] + ': remote change or refresh failure; pinned snapshot only')
        panel = pd.concat(panels, ignore_index=True) if panels else pd.DataFrame()
        cases, catalog_receipts = load_cases(registry, root)
        if any(x['status'] != 'verified' for x in catalog_receipts):
            failures.append('optional evidence catalog unavailable or changed; case coverage reduced')
        predictions, metrics, exclusions = benchmark(panel)
        scores = summarize_scores(metrics)
        eligible = screen_cases(cases, panel)
        engine = replay_engine(panel, metrics)
        coverage = coverage_table(panel) if not panel.empty else pd.DataFrame()
        accuracy = original_accuracy(predictions)
        daily, reconciliation, rolling, rolling_excluded, rolling_scores = [pd.DataFrame() for _ in range(5)]
        for spec in registry.get('activity_datasets', []):
            body, receipt = resolve_source(spec, root, cache, offline=offline, refresh=refresh)
            receipts.append(receipt)
            if receipt['remote_status'] not in ('not_requested', 'unchanged'):
                failures.append(spec['id'] + ': remote change or refresh failure; pinned snapshot only')
            if body is None:
                failures.append(spec['id'] + ': activity source unavailable')
                continue
            if panel.empty or not panel.dataset_id.eq(spec['emissions_dataset_id']).any():
                failures.append(spec['id'] + ': matching emissions dataset unavailable')
                continue
            try:
                daily = normalize_daily(body, spec)
                reconciliation = reconcile_daily(daily, panel, spec)
            except (ValueError, KeyError, UnicodeError) as exc:
                receipt.update(status='schema_or_measurement_rejected', error=str(exc))
                failures.append(spec['id'] + ': activity normalization or join rejected')
                continue
            rolling, rolling_excluded = rolling_benchmark(panel, daily, reconciliation, protocol, spec)
            rolling_scores = rolling_accuracy(rolling)
            if rolling.empty:
                failures.append(spec['id'] + ': no eligible rolling comparisons')
        operation_summary, operation_tables = None, {}
        if operation_protocol is not None:
            operation_summary, operation_tables, operation_receipts, operation_failures = run_operations(
                registry, bodies, root, cache, operation_protocol, offline=offline, refresh=refresh)
            receipts.extend(operation_receipts)
            failures.extend(operation_failures)
        primary = metrics[(metrics.model == 'annual_uniform') & (metrics.cohort == 'emissions_only')] if not metrics.empty else metrics
        if primary.empty:
            failures.append('no eligible benchmark folds')
        summary = {'schema_version': 2, 'run_id': run_id, 'created_at_utc': now.isoformat(),
            'status': 'complete' if not failures else 'partial', 'failures': failures,
            'policy_effect_validated': False, 'auto_promote': False,
            'holdout_years': {dataset: (int(x.month.max()[:4]) if x.month.max().endswith('-12')
                              else int(x.month.max()[:4])-1) for dataset, x in panel.groupby('dataset_id')} if not panel.empty else {},
            'counts': {'datasets': len(panels),
                'plants': len(panel[['dataset_id', 'plant_id']].drop_duplicates()) if not panel.empty else 0,
                'reported_units': len(panel[['dataset_id', 'plant_id', 'unit_id']].drop_duplicates()) if not panel.empty else 0,
                'measurement_cells': len(panel), 'policy_cases': len(cases),
                'dependency_groups': eligible.dependency_group.nunique() if not eligible.empty else 0,
                'benchmark_folds': len(primary),
                'development_folds': int(primary.phase.eq('development').sum()) if not primary.empty else 0,
                'holdout_folds': int(primary.phase.eq('final_holdout').sum()) if not primary.empty else 0,
                'engine_replays': len(engine), 'excluded_series_years': len(exclusions)},
            'decisions': select_candidates(scores), 'activity_diagnostics': activity_diagnostics(scores),
            'current_accuracy': accuracy.to_dict('records'),
            'operation_evaluation': operation_summary,
            'activity_evaluation': {'enabled': protocol is not None, 'protocol': protocol,
                'daily_rows': len(daily), 'unit_month_audits': len(reconciliation),
                'reconciliation_status_counts': {str(k): int(v) for k, v in reconciliation.status.value_counts().items()}
                    if not reconciliation.empty else {},
                'missing_daily_records': int(reconciliation.missing_days.sum()) if not reconciliation.empty else 0,
                'reported_zero_days': int(reconciliation.reported_zero_days.sum()) if not reconciliation.empty else 0,
                'paired_month_scenarios': int(rolling.model.eq('available_annual_uniform').sum()) if not rolling.empty else 0,
                'excluded_month_scenarios': len(rolling_excluded),
                'decisions': rolling_decisions(rolling_scores, protocol) if protocol else []},
            'source_receipts': receipts,
            'catalog_receipts': catalog_receipts, 'screened_sources': registry.get('screened_sources', []),
            'limitations': ['monthly_positive_reported_emissions_only', 'current_revision_not_historical_vintage',
                'no_independent_causal_effect_validation', 'no_policy_coefficients_promoted']}
        tables = dict(predictions=predictions, fold_metrics=metrics, scores=scores, exclusions=exclusions,
            coverage=coverage, case_eligibility=eligible, engine_replay=engine, current_accuracy=accuracy,
            daily_activity=daily, activity_reconciliation=reconciliation, rolling_predictions=rolling,
            rolling_exclusions=rolling_excluded, rolling_scores=rolling_scores)
        tables.update(operation_tables)
        def unchanged():
            return (code_hashes(root) == start_code and digest(registry_path.read_bytes()) == registry_hash
                    and (protocol_path is None or digest(protocol_path.read_bytes()) == protocol_hash)
                    and (operation_path is None or digest(operation_path.read_bytes()) == operation_hash))
        if not unchanged():
            raise RuntimeError('Code, registry or protocol changed during validation; rerun before using this result')
        for name, table in tables.items():
            table.to_csv(destination / f'{name}.csv', index=False, encoding='utf-8-sig', lineterminator='\n')
        markdown, html = render_report(summary, tables)
        (destination / 'report.md').write_text(markdown, encoding='utf-8')
        (destination / 'report.html').write_text(html, encoding='utf-8')
        write_json(destination / 'summary.json', summary)
        write_json(destination / 'registry_snapshot.json', registry)
        if protocol is not None:
            write_json(destination / 'activity_protocol_snapshot.json', protocol)
        if operation_protocol is not None:
            write_json(destination / 'operation_protocol_snapshot.json', operation_protocol)
        if not unchanged():
            raise RuntimeError('Code, registry or protocol changed during validation; rerun before using this result')
        manifest = {'registry_sha256': registry_hash,
            'activity_protocol_sha256': protocol_hash,
            'operation_protocol_sha256': operation_hash,
            'code_sha256': start_code, 'source_receipts': receipts, 'catalog_receipts': catalog_receipts,
            'environment': {'python': platform.python_version(),
                **{p: importlib.metadata.version(p) for p in ['numpy', 'pandas', 'scikit-learn', 'threadpoolctl']}},
            'artifacts': {p.name: digest(p.read_bytes()) for p in sorted(destination.iterdir()) if p.is_file()}}
        write_json(destination / 'manifest.json', manifest)
        pointer = {'run_id': run_id, 'status': summary['status'], 'report': f'{run_id}/report.html',
                   'summary': f'{run_id}/summary.json'}
        temporary = output_root / f'.latest-{run_id}.json'
        write_json(temporary, pointer)
        temporary.replace(output_root / 'latest_attempt.json')
        if summary['status'] == 'complete':
            temporary = output_root / f'.success-{run_id}.json'
            write_json(temporary, pointer)
            temporary.replace(output_root / 'latest_success.json')
        return destination, summary
    except Exception as exc:
        failure = {'run_id': run_id, 'status': 'failed', 'error_type': type(exc).__name__}
        write_json(destination / 'failure.json', failure)
        temporary = output_root / f'.failure-{run_id}.json'
        write_json(temporary, failure)
        temporary.replace(output_root / 'latest_attempt.json')
        raise
