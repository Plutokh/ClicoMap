"""Reviewed daily activity, conservative monthly reconciliation and as-of forecasts.

Daily generation is an input, never a fabricated daily emissions observation.
Publication delays are scenario assumptions, not verified historical availability.
"""
from __future__ import annotations

from io import BytesIO
from decimal import Decimal

import numpy as np
import pandas as pd

from .sources import digest

DAILY_COLUMNS = ['기관명', '발전소명', '호기', '발전원', '연월일', '설비용량(MW)',
                 '발전량(MWh)', '열효율(퍼센트)', '이용율(퍼센트)']
ROLLING_BASE = 'available_annual_uniform'
RECENT = 'available_recent_three'
DAILY = 'recent_daily_activity'
MODELS = (ROLLING_BASE, RECENT, DAILY)


def validate_protocol(protocol: dict) -> None:
    if (protocol.get('schema_version') != 1 or protocol.get('candidate_models') != list(MODELS)
            or protocol.get('daily_activity_window_days') != 30
            or protocol.get('mass_and_intensity_window_months') != 12
            or protocol.get('selection_metric') != 'development_macro_plant_mae_t'
            or protocol.get('test_role') != 'reused_historical_data_not_fresh_independent_test'
            or protocol.get('availability') != 'assumed_delay_scenarios_not_verified_vintages'
            or protocol.get('target') != 'monthly_reported_positive_NOx_SOx_mass'
            or protocol.get('daily_emissions_available') is not False
            or protocol.get('auto_promote') is not False
            or protocol.get('policy_effect_validated') is not False):
        raise ValueError('Unsupported activity evaluation protocol')
    first, last = [pd.Period(x, freq='M') for x in protocol['target_period'].split('/')]
    if first >= last or last.year != protocol['test_year'] or first.year >= protocol['test_year']:
        raise ValueError('Development must precede the final retrospective year')
    for field, allowed, main in [('mass_delay_months', {0, 1, 3}, 'main_mass_delay_months'),
                                 ('activity_delay_days', {1, 8, 31}, 'main_activity_delay_days')]:
        values = protocol[field]
        if not values or len(values) != len(set(values)) or not set(values) <= allowed or protocol[main] not in values:
            raise ValueError('Unsupported or duplicated delay scenarios')


def normalize_daily(body: bytes, spec: dict) -> pd.DataFrame:
    if (digest(body) != spec['sha256'] or spec['adapter'] != 'west_taean_daily_mwh'
            or spec['unit'] != 'MWh/day'):
        raise ValueError('Unreviewed daily source version, adapter or unit')
    x = pd.read_csv(BytesIO(body), encoding=spec['encoding'], dtype=str)
    if list(x.columns) != DAILY_COLUMNS or len(x) != spec['expected_rows']:
        raise ValueError('Unexpected daily source schema or rows')
    if not (x['기관명'].eq('한국서부발전') & x['발전소명'].eq('태안') & x['발전원'].eq('유연탄')).all():
        raise ValueError('Unreviewed daily plant or fuel scope')
    # Explicit source-to-source label map; not a physical stack identification.
    mapping = spec['unit_mapping']
    if not x['호기'].isin(mapping).all():
        raise ValueError('Unmapped daily unit')
    x['date'] = pd.to_datetime(x['연월일'], format='%Y-%m-%d', errors='raise')
    if not x['연월일'].str.fullmatch(r'\d{4}-\d{2}-\d{2}').all():
        raise ValueError('Expected daily ISO date')
    if f"{x['연월일'].min()}/{x['연월일'].max()}" != spec['actual_period']:
        raise ValueError('Daily source period changed')
    x['unit_id'] = x['호기'].map(mapping)
    if x.duplicated(['unit_id', 'date']).any():
        raise ValueError('Duplicate daily unit/date')
    x['generation_mwh'] = pd.to_numeric(x['발전량(MWh)'], errors='raise')
    x['capacity_mw'] = pd.to_numeric(x['설비용량(MW)'], errors='raise')
    for field in ['generation_mwh', 'capacity_mw']:
        values = x[field].dropna()
        if not np.isfinite(values).all() or values.lt(0).any():
            raise ValueError('Negative or nonfinite daily measurement')
    # Source text precision, not a tolerance selected by prediction performance.
    x['generation_quantum_mwh'] = x['발전량(MWh)'].map(
        lambda value: float(Decimal(10) ** Decimal(value).as_tuple().exponent) if pd.notna(value) else np.nan)
    x['activity_status'] = np.select([
        x.capacity_mw.isna() | x.capacity_mw.eq(0), x.generation_mwh.isna(),
        x.generation_mwh.gt(x.capacity_mw * 24), x.generation_mwh.eq(0)
    ], ['capacity_unconfirmed', 'missing_value', 'above_daily_capacity', 'reported_zero'], default='reported_positive')
    x['source_row'] = np.arange(2, len(x) + 2)
    x['source_sha256'] = spec['sha256']
    x['dataset_id'], x['plant_id'], x['month'] = spec['id'], 'taean', x.date.dt.strftime('%Y-%m')
    return x[['dataset_id', 'plant_id', 'unit_id', 'date', 'month', 'generation_mwh',
              'capacity_mw', 'generation_quantum_mwh', 'activity_status', 'source_row', 'source_sha256']].sort_values(['unit_id', 'date'])


def reconcile_daily(daily: pd.DataFrame, panel: pd.DataFrame, spec: dict) -> pd.DataFrame:
    """One output per expected unit-month, including completely missing months."""
    monthly = panel[(panel.dataset_id == spec['emissions_dataset_id']) &
                    (panel.plant_id == 'taean') & (panel.pollutant == 'NOx')]
    if monthly.duplicated(['unit_id', 'month']).any():
        raise ValueError('Ambiguous monthly activity join')
    monthly = monthly.set_index(['unit_id', 'month'])
    groups = {(u, m): x for (u, m), x in daily.groupby(['unit_id', 'month'])}
    rows = []
    start, end = spec['actual_period'].split('/')
    for unit in sorted(spec['unit_mapping'].values()):
        for month in pd.period_range(start[:7], end[:7], freq='M'):
            key = (unit, str(month))
            x = groups.get(key, daily.iloc[:0])
            valid = x.activity_status.isin(['reported_positive', 'reported_zero'])
            complete = len(x) == month.days_in_month and valid.all()
            ref = monthly.loc[key] if key in monthly.index else None
            reference = float(ref.generation_mwh) if ref is not None else np.nan
            usable_ref = ref is not None and ref.activity_status in ('reported_positive', 'reported_zero')
            observed_sum = float(x.generation_mwh.sum(min_count=1))
            difference = observed_sum - reference if complete and usable_ref else np.nan
            # Nearest-rounding compatibility is an explicit assumption, not proof
            # of measurement equivalence. Keep the original strict check too.
            precision_bound = float(.5*x.generation_quantum_mwh.sum() + .5*spec['monthly_generation_quantum_mwh'])
            strict = complete and usable_ref and abs(difference) <= spec['rounding_tolerance_mwh']
            status = ('incomplete_daily_month' if not complete else 'monthly_reference_unusable' if not usable_ref
                      else 'matched_within_rounding' if strict
                      else 'compatible_reported_precision' if abs(difference) <= precision_bound + 1e-8
                      else 'generation_disagreement')
            rows.append(dict(dataset_id=spec['id'], plant_id='taean', unit_id=unit, month=str(month),
                expected_days=month.days_in_month, reported_days=len(x), usable_days=int(valid.sum()),
                missing_days=month.days_in_month-len(x), reported_zero_days=int(x.activity_status.eq('reported_zero').sum()),
                daily_sum_mwh=observed_sum, monthly_generation_mwh=reference, difference_mwh=difference,
                strict_tolerance_match=bool(strict), reported_precision_bound_mwh=precision_bound if complete else np.nan,
                status=status, daily_sha256=spec['sha256'],
                monthly_sha256=ref.source_sha256 if ref is not None else '',
                monthly_source_row=int(ref.source_row) if ref is not None else None,
                physical_stack_mapping_verified=False, daily_emissions_validated=False))
    return pd.DataFrame(rows)


def forecast_month(history: pd.DataFrame, daily: pd.DataFrame, month: str,
                   mass_delay_months: int, activity_delay_days: int) -> tuple[dict, dict]:
    """Only already-available rows accepted; target measurements cannot be inputs.

At origin month-start, mass delay 0 permits the preceding complete month;
delay 3 permits months through origin-4. Activity delay 1 permits yesterday.
"""
    if mass_delay_months not in (0, 1, 3) or activity_delay_days not in (1, 8, 31):
        raise ValueError('Unsupported publication-delay scenario')
    period = pd.Period(month, freq='M')
    mass_end = period - 1 - mass_delay_months
    activity_end = period.start_time - pd.Timedelta(days=activity_delay_days)
    if history.empty or history.month.max() > str(mass_end) or daily.empty or daily.date.max() > activity_end:
        raise ValueError('Inputs exceed as-of information cutoff')
    if history.duplicated('month').any() or daily.duplicated('date').any():
        raise ValueError('Duplicate forecast inputs')
    for key in ['dataset_id', 'plant_id', 'unit_id', 'pollutant']:
        if key in history and history[key].nunique() != 1:
            raise ValueError('History must describe one emissions series')
    for key in ['plant_id', 'unit_id']:
        if daily[key].nunique() != 1 or daily[key].iloc[0] != history[key].iloc[0]:
            raise ValueError('Daily/monthly identity mismatch')
    months = pd.period_range(mass_end-11, mass_end, freq='M')
    h = history.set_index('month').reindex(months.astype(str))
    if h.benchmark_eligible.isna().any() or not h.benchmark_eligible.all():
        raise ValueError('Need twelve complete usable emissions months')
    if not h.activity_status.eq('reported_positive').all():
        raise ValueError('Need same-unit positive monthly generation')
    mass, generation = h.emissions_t.to_numpy(float), h.generation_mwh.to_numpy(float)
    if not np.isfinite(mass).all() or not np.isfinite(generation).all() or (mass <= 0).any() or (generation <= 0).any():
        raise ValueError('Invalid training emissions or generation')
    dates = pd.date_range(activity_end-pd.Timedelta(days=29), activity_end, freq='D')
    d = daily.set_index('date').reindex(dates)
    if not d.activity_status.isin(['reported_positive', 'reported_zero']).all():
        raise ValueError('Need thirty complete usable daily generation records')
    activity = d.generation_mwh.to_numpy(float)
    if not np.isfinite(activity).all() or (activity < 0).any():
        raise ValueError('Invalid recent generation')
    ndays = np.array([m.days_in_month for m in months])
    estimates = {
        ROLLING_BASE: float(mass.sum() / ndays.sum() * period.days_in_month),
        RECENT: float(mass[-3:].sum() / ndays[-3:].sum() * period.days_in_month),
        DAILY: float(mass.sum() / generation.sum() * activity.mean() * period.days_in_month),
    }
    inputs = dict(mass_training_start=str(months[0]), mass_training_end=str(mass_end),
        activity_training_start=dates[0].strftime('%Y-%m-%d'),
        activity_training_end=activity_end.strftime('%Y-%m-%d'),
        recent_generation_mwh_day=float(activity.mean()), intensity_t_mwh=float(mass.sum()/generation.sum()))
    return estimates, inputs


def rolling_benchmark(panel: pd.DataFrame, daily: pd.DataFrame, audit: pd.DataFrame,
                      protocol: dict, source: dict) -> tuple[pd.DataFrame, pd.DataFrame]:
    validate_protocol(protocol)
    rows, excluded = [], []
    first, last = protocol['target_period'].split('/')
    groups = {u: x for u, x in daily.groupby('unit_id')}
    disagreements = audit[audit.status.eq('generation_disagreement')]
    emissions = panel[(panel.dataset_id == source['emissions_dataset_id']) & (panel.plant_id == 'taean')
                      & panel.unit_id.isin(source['unit_mapping'].values()) & panel.pollutant.isin(['NOx', 'SOx'])]
    for (unit, species), frame in emissions.groupby(['unit_id', 'pollutant'], sort=True):
        activity = groups.get(unit, daily.iloc[:0])
        targets = frame.set_index('month')
        for period in pd.period_range(first, last, freq='M'):
            month = str(period)
            for delay in protocol['mass_delay_months']:
                for days in protocol['activity_delay_days']:
                    info = dict(dataset_id=source['emissions_dataset_id'], plant_id='taean', unit_id=unit,
                        pollutant=species, month=month, origin=period.start_time.strftime('%Y-%m-%d'),
                        mass_delay_months=delay, activity_delay_days=days,
                        phase='retrospective_test' if period.year == protocol['test_year'] else 'development',
                        evaluation_role='reused_historical_data_not_fresh_independent_test',
                        policy_effect_validated=False)
                    mass_end = period - 1 - delay
                    activity_end = period.start_time - pd.Timedelta(days=days)
                    try:
                        # Do not inspect future reconciliation outcomes to admit an earlier origin.
                        conflicting = disagreements[(disagreements.unit_id == unit) &
                            (disagreements.month >= str(mass_end-11)) & (disagreements.month <= str(mass_end))]
                        if not conflicting.empty:
                            raise ValueError('Unresolved daily/monthly generation disagreement in training window')
                        estimates, inputs = forecast_month(frame[frame.month <= str(mass_end)],
                            activity[activity.date <= activity_end], month, delay, days)
                        if month not in targets.index or not bool(targets.loc[month].benchmark_eligible):
                            raise ValueError('Target emissions missing, zero-unresolved or unmeasured')
                    except ValueError as exc:
                        excluded.append({**info, 'reason': str(exc)})
                        continue
                    target = targets.loc[month]
                    for model, value in estimates.items():
                        rows.append({**info, **inputs, 'model': model, 'observed_t': float(target.emissions_t),
                            'predicted_t': value, 'residual_t': value-float(target.emissions_t),
                            'source_sha256': target.source_sha256, 'source_row': int(target.source_row),
                            'daily_sha256': source['sha256'], 'availability_verified': False})
    return pd.DataFrame(rows), pd.DataFrame(excluded)
