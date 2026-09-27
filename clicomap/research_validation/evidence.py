"""Screen intervention evidence separately from operational forecast benchmarks."""
from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path
import pandas as pd

from .sources import digest, public_url


def load_cases(registry: dict, root: Path) -> tuple[list[dict], list[dict]]:
    cases = deepcopy(registry.get('cases', []))
    receipts = []
    for spec in registry.get('legacy_catalogs', []):
        path = (root / spec['path']).resolve()
        if not path.is_relative_to(root.resolve()):
            raise ValueError('Catalog path outside project')
        if not path.exists():
            receipts.append({'path': spec['path'], 'status': 'optional_catalog_missing'})
            continue
        body = path.read_bytes()
        if digest(body) != spec['sha256']:
            receipts.append({'path': spec['path'], 'status': 'catalog_changed_needs_review'})
            continue
        data = json.loads(body)
        sources = {s['source_id']: s for s in data['sources']}
        for case in data['cases']:
            effects = [e for e in data['effects'] if e['case_id'] == case['case_id']]
            source_ids = sorted({e['source_id'] for e in effects})
            cases.append({'case_id': case['case_id'], 'name': case['name_ko'],
                'policy_family': case['policy_family'], 'dependency_group': case['dependency_group'],
                'period': case['evaluation_period'], 'country': case['country_or_region'],
                'sources': [public_url(sources[i]['url']) for i in source_ids],
                'role': case['case_kind'], 'limitations': case['limitations'],
                'reported_effect_count': len(effects),
                'source_link': {'dataset_id': None},
                'gaps': ['source_cohort_and_operational_series_not_linked',
                         'published_summary_is_not_independent_causal_ground_truth']})
        receipts.append({'path': spec['path'], 'sha256': digest(body), 'status': 'verified',
                         'cases': len(data['cases'])})
    ids = [c['case_id'] for c in cases]
    if len(set(ids)) != len(ids):
        raise ValueError('Duplicate policy case ID; reconcile sources instead of double counting')
    for case in cases:
        if case['case_id'] in registry.get('dependency_overrides', {}):
            case['dependency_group'] = registry['dependency_overrides'][case['case_id']]
        for url in case['sources']:
            public_url(url)
    return cases, receipts


def screen_cases(cases: list[dict], panel: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for case in cases:
        reasons = list(case.get('gaps', []))
        link = case.get('source_link', {})
        subset = panel
        for field in ['dataset_id', 'plant_id', 'unit_id', 'pollutant']:
            if link.get(field) is not None and not subset.empty:
                subset = subset[subset[field].eq(link[field])]
        linked = bool(link.get('dataset_id')) and not subset.empty
        if not linked:
            reasons.append('no_matched_source_series')
        if case.get('start') and case.get('end') and linked:
            start, end = pd.Timestamp(case['start']), pd.Timestamp(case['end'])
            if end < start:
                raise ValueError('Reversed intervention dates')
            months = pd.period_range(start, end, freq='M').astype(str)
            if link.get('unit_id') and link.get('pollutant'):
                observed = subset[subset.month.isin(months)]
                if observed.month.nunique() != len(months) or not observed.benchmark_eligible.all():
                    reasons.append('missing_or_unresolved_intervention_observations')
            if start.day != 1 or end.day != end.days_in_month:
                reasons.append('monthly_data_cannot_validate_daily_action')
        else:
            reasons.append('exact_action_dates_or_source_link_missing')
        # This suite has no identified causal estimator or independently observed counterfactual.
        reasons.append('counterfactual_and_confounders_not_independently_validated')
        rows.append({'case_id': case['case_id'], 'name': case['name'],
            'country': case.get('country', '대한민국'), 'policy_family': case['policy_family'],
            'dependency_group': case['dependency_group'], 'period': case.get('period', ''),
            'role': case.get('role', 'implemented_policy'), 'matched_series': linked,
            'status': 'evidence_only_not_causal_validation', 'policy_effect_validated': False,
            'approved_for_model': False, 'gaps': '; '.join(sorted(set(reasons))),
            'sources': json.dumps(case['sources'], ensure_ascii=False),
            'limitations': case.get('limitations', '')})
    return pd.DataFrame(rows)
