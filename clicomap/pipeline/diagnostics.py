"""Single-cohort policy event study and deterministic placebo diagnostics.

This is an exploratory diagnostic; staggered adoption and contaminated controls
must be handled by a dedicated study design before any causal claim.
"""
import numpy as np
import pandas as pd

from .common import DATA, PROCESSED, WEATHER_COLUMNS, write_frame, write_json
from .model import event_design, two_way_fit


def diagnose(policy_type, placebo_seed=2026):
    required = [PROCESSED / 'model_panel.parquet', PROCESSED / 'policy_registry.parquet']
    if not all(p.exists() for p in required):
        raise ValueError('Observed PM/weather panel and verified policy registry are required')
    panel, registry = [pd.read_parquet(p) for p in required]
    policies = registry[registry.policy_type.eq(policy_type) & registry.training_eligible]
    if policies.empty:
        raise ValueError('No verified policies of the selected type')
    cohorts = policies.start_date.dt.to_period('M').unique()
    if len(cohorts) != 1:
        raise ValueError('Staggered adoption detected. Use a cohort-safe estimator, not pooled TWFE.')
    start = cohorts[0].start_time
    targets = set(policies.sgg_code)
    excluded = set(registry.sgg_code) - targets
    observed = panel[panel.training_eligible & ~panel.sgg_code.isin(excluded)].copy()
    observed['date'] = observed.date.dt.to_period('M').dt.to_timestamp()
    monthly = observed.groupby(['sgg_code', 'date']).agg(
        **{c: (c, 'mean') for c in ['pm25', *WEATHER_COLUMNS]}, valid_days=('pm25', 'count')).reset_index()
    monthly = monthly[monthly.valid_days >= 20].reset_index(drop=True)
    controls = sorted(set(monthly.sgg_code) - targets)
    targets &= set(monthly.sgg_code)
    if len(targets) < 2 or len(controls) < 5:
        raise ValueError('Need at least two treated and five control regions for exploratory diagnostics')
    weather_cols = [c for c in WEATHER_COLUMNS if monthly[c].notna().all()]
    event, terms = event_design(monthly, targets, start)
    result = two_way_fit(event, weather_cols + terms)
    result['analysis'] = 'event_study'
    # Placebo dates use a strictly pre-policy window; no post-treatment observations.
    pre_only = monthly[monthly.date < start].copy()
    fake_date = start - pd.DateOffset(months=6)
    fake, terms_fake = event_design(pre_only, targets, fake_date, pre_months=6, post_months=5)
    diagnostics = [result]
    notes = []
    try:
        timing = two_way_fit(fake, weather_cols + terms_fake)
        timing['analysis'] = 'pre_policy_time_placebo'
        diagnostics.append(timing)
    except ValueError as exc:
        notes.append('Time placebo unavailable: ' + str(exc))
    rng = np.random.default_rng(placebo_seed)
    fake_targets = set(rng.choice(controls, size=min(len(targets), len(controls) - 2), replace=False))
    control_only = monthly[~monthly.sgg_code.isin(targets)].copy()
    geo, terms_geo = event_design(control_only, fake_targets, start)
    try:
        geography = two_way_fit(geo, weather_cols + terms_geo)
        geography['analysis'] = 'control_region_placebo'
        diagnostics.append(geography)
    except ValueError as exc:
        notes.append('Spatial placebo unavailable: ' + str(exc))
    out = pd.concat(diagnostics, ignore_index=True)
    directory = DATA / 'models' / f'diagnostics_{policy_type}'
    write_frame(directory / 'coefficients.parquet', out)
    report = {'policy_type': policy_type, 'cohort_month': str(cohorts[0]),
              'treated_regions': sorted(targets), 'controls': controls, 'notes': notes,
              'validated': False, 'status': 'exploratory_only',
              'limitations': ['No automatic causal qualification from p-values',
                              'Neighbor spillover contamination not eliminated',
                              'Single common-adoption cohort only',
                              'No continuous-dose or facility-specific attribution yet']}
    write_json(directory / 'model_card.json', report)
    return report
