"""Join existing annual context without fitting or inventing policy responses.

Annual means describe available valid days. CAPSS totals cover reported sectors
only; absent sectors/years and incomplete pollutant values never become zero.
The result is retrospective research context, not a causal training target.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from clicomap.pipeline.common import WEATHER_COLUMNS
from clicomap.scenarios.regional import POLLUTANTS, POLICY_SECTORS


def _daily(frame, columns, regions):
    required = ['sgg_code', 'date', *columns]
    if not set(required) <= set(frame):
        raise ValueError(f'Missing daily columns: {sorted(set(required) - set(frame))}')
    result = frame[required].copy()
    result['date'] = pd.to_datetime(result.date)
    if (result.date.isna().any() or result.date.dt.tz is not None
            or not result.date.eq(result.date.dt.normalize()).all()):
        raise ValueError('Daily dates must be timezone-naive KST calendar days')
    if result.sgg_code.isna().any() or not set(result.sgg_code) <= set(regions):
        raise ValueError('Daily region keys must match the fixed boundary')
    if result.duplicated(['sgg_code', 'date']).any():
        raise ValueError('Duplicate region/day rows')
    result['year'] = result.date.dt.year
    return result


def annual_context(observations, weather, capss, regions):
    """Return one row per boundary/year and the unallocated CAPSS rows.

    The 75% flag is the existing UI's descriptive coverage threshold. It does
    not certify regulatory completeness or identification of policy effects.
    All weather means use the same set of days with seven finite variables.
    """
    regions = tuple(regions)
    if not regions or len(set(regions)) != len(regions):
        raise ValueError('Unique boundary regions required')
    pm = _daily(observations, ['pm25', 'quality_flag'], regions)
    met = _daily(weather, WEATHER_COLUMNS, regions)
    valid_pm = np.isfinite(pm.pm25) & pm.pm25.ge(0) & pm.quality_flag.eq('observed')
    pm.loc[~valid_pm, 'pm25'] = np.nan
    met['weather_valid'] = np.isfinite(met[WEATHER_COLUMNS]).all(axis=1)
    met.loc[~met.weather_valid, WEATHER_COLUMNS] = np.nan
    keys = ['sgg_code', 'year']
    pm_annual = pm.groupby(keys).agg(
        observed_pm25_ug_m3=('pm25', 'mean'), pm_valid_days=('pm25', 'count'),
        pm_present_days=('date', 'size'))
    met_annual = met.groupby(keys)[WEATHER_COLUMNS].mean().add_prefix('mean_')
    met_annual['weather_valid_days'] = met.groupby(keys).weather_valid.sum()
    paired = pm[['sgg_code', 'date', 'year', 'pm25']].merge(
        met[['sgg_code', 'date', 'weather_valid']], on=['sgg_code', 'date'],
        how='left', validate='one_to_one')
    paired['joint_valid'] = paired.pm25.notna() & paired.weather_valid.eq(True)
    joint = paired.groupby(keys).joint_valid.sum().rename('joint_valid_days')

    species = list(POLLUTANTS.values())
    if not {'sgg_code', 'year', 'sector', *species} <= set(capss):
        raise ValueError('CAPSS region/year/sector and five pollutant columns required')
    emissions = capss.copy()
    years_numeric = pd.to_numeric(emissions.year, errors='raise')
    if (not np.isfinite(years_numeric).all()
            or not years_numeric.eq(years_numeric.astype(int)).all()):
        raise ValueError('CAPSS years must be finite integers')
    emissions['year'] = years_numeric.astype(int)
    mapped = emissions.sgg_code.isin(regions)
    unallocated = emissions.loc[~mapped].copy()
    emissions = emissions.loc[mapped].copy()
    if emissions.sector.isna().any() or emissions.duplicated([*keys, 'sector']).any():
        raise ValueError('Missing sector or duplicate CAPSS region/year/sector')
    values = emissions[species].to_numpy(dtype=float)
    if np.isinf(values).any() or (values < 0).any():
        raise ValueError('CAPSS mass must be nonnegative finite or missing')
    grouped = emissions.groupby(keys)
    counts = grouped[species].count()
    sizes = grouped.size()
    totals = grouped[species].sum(min_count=1).where(counts.eq(sizes, axis=0))
    totals = totals.rename(columns={c: c.replace('_tpy', '_reported_tpy') for c in species})
    totals['capss_reported_sectors'] = sizes
    totals['capss_missing_value_cells'] = sizes * len(species) - counts.sum(axis=1)

    years = sorted(set(pm.year) | set(met.year) | set(emissions.year))
    index = pd.MultiIndex.from_product([regions, years], names=keys)
    result = pd.DataFrame(index=index).join([pm_annual, met_annual, joint, totals]).reset_index()
    count_columns = ['pm_valid_days', 'pm_present_days', 'weather_valid_days',
                     'joint_valid_days', 'capss_reported_sectors']
    result[count_columns] = result[count_columns].fillna(0).astype(int)
    result['expected_days'] = [366 if pd.Timestamp(int(y), 12, 31).is_leap_year else 365
                               for y in result.year]
    result['pm_coverage'] = result.pm_valid_days / result.expected_days
    result['pm_coverage_at_least_75pct'] = result.pm_coverage.ge(.75)
    result['weather_coverage'] = result.weather_valid_days / result.expected_days
    result['has_reported_capss'] = result.capss_reported_sectors.gt(0)
    result['has_joint_context'] = result.has_reported_capss & result.joint_valid_days.gt(0)
    result['policy_effect_validated'] = False
    return result, unallocated


def policy_mass_coverage(capss, regions):
    """Inspect the existing emission engine's target-sector admission rule.

    Admission describes arithmetic on supplied inventory. It is not evidence
    that the catalog, actual policy targets or control efficiency are complete.
    """
    mapped = capss.loc[capss.sgg_code.isin(regions)].copy()
    if mapped.duplicated(['sgg_code', 'year', 'sector']).any():
        raise ValueError('Duplicate CAPSS region/year/sector')
    values = mapped[list(POLLUTANTS.values())].to_numpy(dtype=float)
    if np.isinf(values).any() or (values < 0).any():
        raise ValueError('CAPSS mass must be nonnegative finite or missing')
    index = pd.MultiIndex.from_product([regions, sorted(mapped.year.unique())],
                                       names=['sgg_code', 'year'])
    output = []
    for policy_type, sectors in POLICY_SECTORS.items():
        selected = mapped.loc[mapped.sector.isin(sectors)]
        grouped = selected.groupby(['sgg_code', 'year'])
        size = grouped.size().reindex(index, fill_value=0)
        for pollutant, column in POLLUTANTS.items():
            count = grouped[column].count().reindex(index, fill_value=0)
            masses = grouped[column].sum(min_count=1).reindex(index).where(count.eq(size) & size.gt(0))
            table = pd.DataFrame(dict(reported_policy_sectors=size, missing_mass_values=size-count,
                selected_mass_tpy=masses, engine_accepts_policy_mass=size.gt(0) & count.eq(size),
                all_catalog_sectors_present=size.eq(len(sectors))))
            output.append(table.reset_index().assign(policy_type=policy_type, pollutant=pollutant))
    return pd.concat(output, ignore_index=True)


def forecast_input_audit(predict, inputs, *, emission_columns=None):
    """Show ignored extra emissions, not a zero physical policy effect.

    Added 100 -> 80 t/year columns are deliberately synthetic plumbing probes.
    A CAMS +1 control confirms that a consumed concentration input can respond.
    """
    species = list(POLLUTANTS.values()) if emission_columns is None else list(emission_columns)
    if set(species) & set(inputs):
        raise ValueError('Probe expects a target-free forecast input without emissions')
    if 'pm25' in inputs or inputs.empty:
        raise ValueError('Nonempty target-free forecast inputs required')
    if 'cams_pm25_forecast' not in inputs:
        raise ValueError('CAMS control input required')
    baseline = predict(inputs.copy())
    reference = inputs.assign(**{column: 100. for column in species})
    alternative = inputs.assign(**{column: 80. for column in species})
    ref_output, alt_output = predict(reference), predict(alternative)
    control = inputs.copy()
    control['cams_pm25_forecast'] += 1.
    control_output = predict(control)
    for output in (baseline, ref_output, alt_output, control_output):
        if (len(output) != len(inputs)
                or not np.isfinite(output.prediction).all()
                or not output[['sgg_code', 'date']].reset_index(drop=True).equals(
                    inputs[['sgg_code', 'date']].reset_index(drop=True))):
            raise ValueError('Forecast rows changed or contain nonfinite predictions')
    ref_values = ref_output.prediction.to_numpy()
    alt_values = alt_output.prediction.to_numpy()
    control_delta = control_output.prediction.to_numpy() - baseline.prediction.to_numpy()
    summary = dict(
        rows=len(inputs), probe='synthetic extra CAPSS mass columns: 100 -> 80 t/year',
        added_columns=species,
        extra_columns_leave_baseline_unchanged=bool(np.array_equal(ref_values, baseline.prediction)),
        max_output_difference_ug_m3=float(np.max(np.abs(alt_values - ref_values))),
        positive_control_max_difference_ug_m3=float(np.max(np.abs(control_delta))),
        policy_delta_pm25=None, policy_effect_validated=False,
        interpretation='Ignored input columns do not imply zero policy effect; no emission response was estimated.')
    rows = inputs[['sgg_code', 'date']].reset_index(drop=True).copy()
    rows['original_prediction'] = baseline.prediction.to_numpy()
    rows['extra_emissions_100_prediction'] = ref_values
    rows['extra_emissions_80_prediction'] = alt_values
    rows['cams_plus1_prediction'] = control_output.prediction.to_numpy()
    return summary, rows
