"""Daily mass accounting across annual chunks, using the paired scenario engine."""
import numpy as np
import pandas as pd

from .assessment import MAX_PROJECTION_YEARS, _PreparedAssessment, _daily_weather, _day, simulate_paired
from .policy_schedule import is_operating

RATE_COLUMNS = ('reference_emission_tpy', 'scenario_emission_tpy', 'delta_emission_tpy',
                'neighbor_emission_exposure_tpy')
MASS_COLUMNS = ('reference_emission_tonnes', 'scenario_emission_tonnes', 'delta_emission_tonnes')


def _strict_reduce(grouped, columns, *, mean=False):
    """Vectorize the original NumPy reductions, including their rounding order.

    Pandas' groupby sum uses compensated summation, which changes saved JSON
    numbers. Contiguous group rows retain the original Series.sum/mean arithmetic
    and propagate missing cells without thousands of Python callbacks. Engine
    groups have equal lengths; bucketing also supports partial/ragged groups.
    """
    sizes = grouped.size()
    indices = list(grouped.indices.values())
    values = grouped.obj[columns].to_numpy().T
    result = np.empty((len(sizes), len(columns)))
    for size in sizes.unique():
        groups = np.flatnonzero(sizes.to_numpy() == size)
        positions = np.stack([indices[i] for i in groups])
        block = np.ascontiguousarray(values[:, positions])
        reduced = block.mean(axis=-1) if mean else block.sum(axis=-1)
        result[groups] = reduced.T
    return pd.DataFrame(result, index=sizes.index, columns=columns)


def _weights(dates, annual_weights):
    if annual_weights is None:
        return pd.Series(np.where(dates.is_leap_year, 1 / 366, 1 / 365), index=dates)
    required = pd.DatetimeIndex([d for year in dates.year.unique()
                                for d in pd.date_range(f'{year}-01-01', f'{year}-12-31')])
    weights = annual_weights.copy()
    if not isinstance(weights, pd.Series) or not isinstance(weights.index, pd.DatetimeIndex):
        raise ValueError('Annual activity weights need a dated Series')
    if weights.index.has_duplicates or weights.index.tz is not None or not weights.index.equals(weights.index.normalize()):
        raise ValueError('Annual activity weights need unique KST calendar dates')
    weights = weights.reindex(required)
    if weights.isna().any() or not np.isfinite(weights).all() or weights.lt(0).any():
        raise ValueError('Annual activity weights must cover complete years with finite nonnegative values')
    if not np.allclose(weights.groupby(weights.index.year).sum(), 1, rtol=0, atol=1e-10):
        raise ValueError('Each full year of activity weights must sum to one')
    return weights.reindex(dates)


def _aggregate(daily, keys):
    grouped = daily.groupby(keys, sort=True)
    metadata = grouped.agg(evaluated_days=('date', 'size'), active_days=('policy_active', 'sum'),
                           scheduled_days=('policy_scheduled', 'sum'),
                           weather_fallback_fraction=('weather_fallback', 'mean'), targeted=('targeted', 'max'))
    out = pd.concat([_strict_reduce(grouped, list(MASS_COLUMNS)),
                     _strict_reduce(grouped, list(RATE_COLUMNS), mean=True), metadata], axis=1).reset_index()
    out['reduction_tonnes'] = -out.delta_emission_tonnes
    return out


def simulate_project(emissions, edges, codes, policies, start_date, end_date, base_year,
                     pollutant='NOx', reference_policies=(), pathway=None, weather=None,
                     max_km=180., decay_km=70., spillover_ratio=.35,
                     background_case='shared_East_Asia_boundary_unquantified',
                     annual_weights=None, progress=None):
    """Yield <=366-day frames; nonuniform profiles retain full-year normalization.

    Days are grouped only when their policy fractions, activity weight and wind
    inputs agree. Dates without wind share a distance matrix across annual chunks.
    """
    for chunks in _simulate_projects(emissions, edges, codes, [policies], start_date, end_date, base_year,
                                     pollutant, reference_policies, pathway, weather, max_km, decay_km,
                                     spillover_ratio, background_case, annual_weights, progress):
        yield chunks[0]


def _simulate_projects(emissions, edges, codes, packages, start_date, end_date, base_year,
                       pollutant='NOx', reference_policies=(), pathway=None, weather=None,
                       max_km=180., decay_km=70., spillover_ratio=.35,
                       background_case='shared_East_Asia_boundary_unquantified',
                       annual_weights=None, progress=None):
    """Advance packages together; retain annual output and only one wind matrix."""
    start, end = _day(start_date), _day(end_date)
    if start > end or not base_year < start.year <= end.year <= base_year + MAX_PROJECTION_YEARS:
        raise ValueError('Paired assessment covers the five years after the inventory year')
    dates = pd.date_range(start, end)
    weights = _weights(dates, annual_weights)
    winds = _daily_weather(weather, start, end, allow_empty=True)
    prepared = _PreparedAssessment(emissions, edges, codes, base_year, pollutant, max_km, decay_km)
    for package in [reference_policies, *packages]:
        prepared.validate_package(package)
    all_policies = [*reference_policies, *(policy for package in packages for policy in package)]
    scenario_policies = [policy for package in packages for policy in package]
    for year in dates.year.unique():
        if progress:
            progress(int(year), int(end.year))
        groups = {}
        for day in dates[dates.year == year]:
            key = (day if day in winds else None, float(weights.loc[day]),
                   *(policy.fraction(day) for policy in all_policies), *(is_operating(p, day) for p in scenario_policies))
            groups.setdefault(key, []).append(day)
        blocks = [[] for _ in packages]
        for days in groups.values():
            day = days[0]
            wind = winds.get(day)
            transport = prepared.distance if wind is None else prepared.spatial.weights(wind)
            for policies, plan_blocks in zip(packages, blocks):
                result = simulate_paired(emissions, edges, codes, policies, day, base_year,
                                        pollutant, reference_policies, pathway, wind, None,
                                        spillover_ratio, max_km, decay_km, background_case, transport,
                                        prepared=prepared)
                active_targets = {code for p in policies if p.fraction(day) > 0
                                  and (p.pollutants is None or pollutant in p.pollutants) for code in p.targets}
                result['policy_active'] = result.sgg_code.isin(active_targets)
                scheduled_targets = {code for p in policies if is_operating(p, day) for code in p.targets}
                result['policy_scheduled'] = result.sgg_code.isin(scheduled_targets)
                block = result.loc[result.index.repeat(len(days))].reset_index(drop=True)
                block['date'] = np.tile(pd.DatetimeIndex(days).to_numpy(), len(result))
                share = block.date.map(weights)
                for rate, mass in zip(RATE_COLUMNS[:3], MASS_COLUMNS):
                    block[mass] = block[rate] * share
                block['reduction_tonnes'] = -block.delta_emission_tonnes
                block['temporal_allocation'] = ('uniform_annual_rate_no_activity_profile' if annual_weights is None
                                                else 'explicit_full_year_activity_weights')
                plan_blocks.append(block)
        # Release construction blocks before sorting/yielding the annual frames.
        # Otherwise the suspended generator retains both representations of A/B
        # while the caller summarizes or serializes them.
        del block
        chunks = []
        for plan_blocks in blocks:
            annual = pd.concat(plan_blocks, ignore_index=True)
            plan_blocks.clear()
            annual.sort_values(['date', 'sgg_code'], ignore_index=True, inplace=True)
            chunks.append(annual)
        del annual
        yield tuple(chunks)
        del chunks


def summarize_project(chunks, *, resolution, region):
    """Keep only annual aggregates and the selected region's daily series in memory."""
    summary = _ProjectSummary(resolution, region)
    for daily in chunks:
        summary.add(daily)
    return summary.finish()


class _ProjectSummary:
    """Incremental summary, also used when A/B chunks arrive together."""

    def __init__(self, resolution, region):
        self.resolution, self.region = resolution, region
        self.annual, self.series = [], []

    def add(self, daily):
        year = str(daily.date.iloc[0].year)
        part = _aggregate(daily, ['sgg_code'])
        part['period'] = year
        self.annual.append(part)
        if self.resolution == 'daily':
            selected = daily.loc[daily.sgg_code.eq(self.region), ['sgg_code', 'date', *MASS_COLUMNS,
                                  'reduction_tonnes', 'policy_active', 'policy_scheduled']].copy()
            selected['period'] = selected.pop('date').dt.strftime('%Y-%m-%d')
            selected['evaluated_days'] = 1
            selected['active_days'] = selected.pop('policy_active').astype(int)
            selected['scheduled_days'] = selected.pop('policy_scheduled').astype(int)
            self.series.append(selected)

    def finish(self):
        yearly = pd.concat(self.annual, ignore_index=True)
        grouped = yearly.groupby('sgg_code')
        metadata = grouped.agg(
            evaluated_days=('evaluated_days', 'sum'), active_days=('active_days', 'sum'), scheduled_days=('scheduled_days', 'sum'), targeted=('targeted', 'max'))
        totals = pd.concat([_strict_reduce(grouped, list(MASS_COLUMNS)), metadata], axis=1)
        columns = [*RATE_COLUMNS, 'weather_fallback_fraction']
        weighted = yearly[columns].mul(yearly.evaluated_days, axis=0).groupby(yearly.sgg_code)
        totals[columns] = _strict_reduce(weighted, columns).div(totals.evaluated_days, axis=0)
        totals['reduction_tonnes'] = -totals.delta_emission_tonnes
        detail = yearly if self.resolution == 'annual' else pd.concat(self.series, ignore_index=True)
        return totals.reset_index(), detail
