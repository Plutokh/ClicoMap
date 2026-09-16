"""Issue-time validation and a complete dependency audit of the frozen v4 inputs.

This module verifies supplied metadata and local evidence hashes. It cannot
authenticate a provider's historical publication claims. Unknown availability
fails closed; retrospective weather never becomes a forecast by relabelling time.
"""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re

import numpy as np
import pandas as pd

from .common import ROOT, DATA, WEATHER_COLUMNS, fingerprint, write_json

CONTRACT = ROOT / 'examples/forecast_issue_contract_v1.json'
OUT = DATA / 'processed/forecast_readiness_v1'
STATIC = {'latitude', 'longitude', 'region_id', 'province_id', 'year', 'month',
          'weekday', 'doy_sin', 'doy_cos'}
WEATHER_CURRENT = {*WEATHER_COLUMNS, 'wind_speed_mean_ms', 'wind_vector_speed_ms',
                   'ventilation_proxy_m2s', 'rh_from_daily_means_pct'}


def aware(value):
    stamp = pd.Timestamp(value)
    if pd.isna(stamp) or stamp.tzinfo is None:
        raise ValueError('Explicit timezone required')
    return stamp.tz_convert('UTC')


def issue_times(target_date):
    day = pd.Timestamp(target_date)
    if pd.isna(day) or day.tzinfo is not None or day != day.normalize():
        raise ValueError('Target must be a timezone-free calendar date')
    start = day.tz_localize('Asia/Seoul')
    return {'target_start': start, 'target_end': start + pd.Timedelta(days=1),
            'issue_at': start - pd.Timedelta(hours=3),
            'observation_cutoff': start - pd.Timedelta(hours=4)}


def dependency(feature):
    """Known v4 dependencies only; unclassified features stop the audit."""
    if feature in STATIC:
        return 'known_at_issue', 'Fixed geometry or target calendar; no future observation'
    if feature in WEATHER_CURRENT or feature.startswith('change_') or feature == 'pm_upwind_lag1':
        return 'future_weather', 'Target-day ERA5; upwind PM also uses target-day wind'
    if feature.startswith('previous_'):
        return 'unfinished_previous_day_reanalysis', 'Previous full KST day ends after 21:00; ERA5 is retrospective'
    if feature in {'pm_lag2', 'pm_lag3', 'pm_lag7'}:
        return 'availability_unproven', 'Past finalized PM; historical issue-time version/receipt not recorded'
    if feature.startswith('pm_'):
        return 'unfinished_previous_day_pm', 'Contains previous full-day PM including hours after issue time'
    if feature.startswith('state_'):
        # Even early6 uses the FULL day's >=18-hour PM eligibility, a future dependency.
        return 'unfinished_previous_day_state', 'Full-day aggregates or full-day eligibility; rebuild using hours <=20'
    if feature.startswith('fire_'):
        return 'availability_unproven', 'Full prior-day fire catalogue plus unverified publication latency/product revision'
    raise ValueError('Unclassified frozen feature: ' + feature)


def audit_v4():
    from .model_intervals import verified_inputs
    frozen, _ = verified_inputs()
    records = [{'feature': col, 'status': dependency(col)[0], 'reason': dependency(col)[1]}
               for col in frozen['feature_columns']]
    if len(records) != len({r['feature'] for r in records}):
        raise ValueError('Duplicate frozen features')
    report = {'contract': fingerprint(CONTRACT), 'v4_freeze': fingerprint(DATA / 'models/improvement_v4/freeze.json'),
              'audit_code': fingerprint(__file__), 'features': records,
              'counts': dict(Counter(r['status'] for r in records)),
              'v4_integrity_verified': True, 'all_features_issue_time_ready': False,
              'model_retrained': False, 'operational_forecast_validated': False,
              'note': 'Dependency audit, not a measured live availability assessment. No target data read.'}
    write_json(OUT / 'v4_feature_audit.json', report)
    return report


def validate_snapshot(records, target_date, required_features, evidence_root):
    """Validate one district's long-form feature snapshot; return every rejection.

    Raw or derived features must carry the latest upstream availability and full
    upstream observation window (including QC). A derived value cannot hide a
    future dependency. Evidence files are local receipts/release archives, not
    promises based on schedules. Only exact feature sets are accepted.
    """
    required = list(required_features)
    if not required or len(required) != len(set(required)):
        raise ValueError('A unique nonempty feature allowlist is required')
    frame = records.copy()
    fields = {'feature', 'value', 'source_kind', 'source_version', 'source_sha256',
              'available_at', 'availability_kind', 'evidence_file', 'evidence_sha256',
              'valid_start', 'valid_end', 'initialized_at', 'lineage_verified'}
    if not fields <= set(frame):
        raise ValueError('Missing snapshot metadata: ' + ', '.join(sorted(fields - set(frame))))
    if frame.feature.duplicated().any() or set(frame.feature) != set(required):
        raise ValueError('Snapshot must have exactly one row per required feature')
    times = issue_times(target_date)
    issue = aware(times['issue_at'])
    cutoff = aware(times['observation_cutoff'])
    root = Path(evidence_root).resolve()
    diagnostics = []
    for row in frame.to_dict('records'):
        reasons = []
        if not isinstance(row['source_version'], str) or not row['source_version'].strip():
            reasons.append('missing_source_version')
        if not isinstance(row['source_sha256'], str) or not re.fullmatch(r'[a-f0-9]{64}', row['source_sha256']):
            reasons.append('missing_source_hash')
        try:
            if not np.isfinite(float(row['value'])):
                reasons.append('missing_or_nonfinite_value')
        except (TypeError, ValueError):
            reasons.append('invalid_value')
        if row['lineage_verified'] is not True:
            reasons.append('upstream_lineage_unverified')
        kind = row['source_kind']
        if kind not in {'observation', 'forecast', 'static', 'calendar'}:
            reasons.append('disallowed_source_kind')
        if row['availability_kind'] not in {'original_receipt', 'archived_release'}:
            reasons.append('availability_not_observed')
        try:
            available = aware(row['available_at'])
            if available > issue:
                reasons.append('available_after_issue')
            if kind in {'observation', 'forecast'}:
                start, end = aware(row['valid_start']), aware(row['valid_end'])
                if end < start:
                    reasons.append('reversed_valid_window')
                if kind == 'observation' and (end > cutoff or end > available):
                    reasons.append('observation_or_quality_window_too_late')
                if kind == 'forecast':
                    origin = aware(row['initialized_at'])
                    if origin > available or origin > start:
                        reasons.append('invalid_forecast_origin')
                    if start > aware(times['target_start']) or end < aware(times['target_end']):
                        reasons.append('forecast_does_not_cover_target')
        except (TypeError, ValueError, OverflowError):
            reasons.append('invalid_or_timezone_free_timestamp')
        try:
            path = (root / row['evidence_file']).resolve()
            if not path.is_relative_to(root) or not path.is_file():
                raise ValueError('Evidence outside allowed root or missing')
            if hashlib.sha256(path.read_bytes()).hexdigest() != row['evidence_sha256']:
                raise ValueError('Evidence changed')
        except (OSError, TypeError, ValueError):
            reasons.append('invalid_availability_evidence')
        diagnostics.append({'feature': row['feature'], 'accepted': not reasons, 'reasons': reasons})
    return {'target_date': str(pd.Timestamp(target_date).date()),
            'issue_at': times['issue_at'].isoformat(),
            'observation_cutoff': times['observation_cutoff'].isoformat(),
            'accepted': all(r['accepted'] for r in diagnostics), 'features': diagnostics,
            'scope': 'Metadata/lineage contract check; does not authenticate provider claims or validate prediction accuracy'}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(__doc__)
    parser.add_argument('action', choices=['audit'])
    parser.parse_args()
    result = audit_v4()
    print(json.dumps({'counts': result['counts'], 'ready': result['all_features_issue_time_ready']}, ensure_ascii=True))
