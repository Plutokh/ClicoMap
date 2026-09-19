"""Daily mass accounting across annual chunks, using the paired scenario engine."""
import numpy as np
import pandas as pd

from .assessment import MAX_PROJECTION_YEARS, _day, simulate_paired
from .policy_schedule import is_operating
from clicomap.pipeline.spatial import weight_matrix

RATE_COLUMNS = ('reference_emission_tpy', 'scenario_emission_tpy', 'delta_emission_tpy',
                'neighbor_emission_exposure_tpy')
MASS_COLUMNS = ('reference_emission_tonnes', 'scenario_emission_tonnes', 'delta_emission_tonnes')


def _strict_sum(values):
    return values.sum() if values.notna().all() else np.nan


def _strict_mean(values):
    return values.mean() if values.notna().all() else np.nan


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
    out = grouped.agg(**{name: (name, _strict_sum) for name in MASS_COLUMNS},
                      **{name: (name, _strict_mean) for name in RATE_COLUMNS},
                      evaluated_days=('date', 'size'), active_days=('policy_active', 'sum'), scheduled_days=('policy_scheduled', 'sum'),
                      weather_fallback_fraction=('weather_fallback', 'mean'), targeted=('targeted', 'max')).reset_index()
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
    start, end = _day(start_date), _day(end_date)
    if start > end or not base_year < start.year <= end.year <= base_year + MAX_PROJECTION_YEARS:
        raise ValueError('Paired assessment covers the five years after the inventory year')
    dates = pd.date_range(start, end)
    weights = _weights(dates, annual_weights)
    winds = {}
    if weather is not None and not weather.empty:
        if not {'sgg_code', 'date', 'u10_ms', 'v10_ms'} <= set(weather):
            raise ValueError('Daily meteorology needs region, date and U/V columns')
        weather = weather.copy()
        weather['date'] = pd.to_datetime(weather.date)
        if weather.date.isna().any() or weather.date.dt.tz is not None or not weather.date.eq(weather.date.dt.normalize()).all():
            raise ValueError('Meteorology must use KST calendar days')
        if weather.duplicated(['sgg_code', 'date']).any():
            raise ValueError('Duplicate daily regional meteorology')
        winds = dict(tuple(weather.loc[weather.date.between(start, end)].groupby('date')))
    for policy in [*reference_policies, *policies]:
        policy.validate(codes)
    distance = weight_matrix(edges, codes, None, max_km, decay_km)
    all_policies = [*reference_policies, *policies]
    for year in dates.year.unique():
        if progress:
            progress(int(year), int(end.year))
        groups = {}
        for day in dates[dates.year == year]:
            key = (day if day in winds else None, float(weights.loc[day]),
                   *(policy.fraction(day) for policy in all_policies), *(is_operating(p, day) for p in policies))
            groups.setdefault(key, []).append(day)
        blocks = []
        for days in groups.values():
            day = days[0]
            wind = winds.get(day)
            transport = distance if wind is None else weight_matrix(edges, codes, wind, max_km, decay_km)
            result = simulate_paired(emissions, edges, codes, policies, day, base_year,
                                    pollutant, reference_policies, pathway, wind, None,
                                    spillover_ratio, max_km, decay_km, background_case, transport)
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
            blocks.append(block)
        yield pd.concat(blocks, ignore_index=True).sort_values(['date', 'sgg_code']).reset_index(drop=True)


def summarize_project(chunks, *, resolution, region):
    """Keep only annual aggregates and the selected region's daily series in memory."""
    annual, series = [], []
    for daily in chunks:
        year = str(daily.date.iloc[0].year)
        part = _aggregate(daily, ['sgg_code'])
        part['period'] = year
        annual.append(part)
        if resolution == 'daily':
            selected = daily.loc[daily.sgg_code.eq(region), ['sgg_code', 'date', *MASS_COLUMNS,
                                  'reduction_tonnes', 'policy_active', 'policy_scheduled']].copy()
            selected['period'] = selected.pop('date').dt.strftime('%Y-%m-%d')
            selected['evaluated_days'] = 1
            selected['active_days'] = selected.pop('policy_active').astype(int)
            selected['scheduled_days'] = selected.pop('policy_scheduled').astype(int)
            series.append(selected)
    yearly = pd.concat(annual, ignore_index=True)
    totals = yearly.groupby('sgg_code').agg(**{name: (name, _strict_sum) for name in MASS_COLUMNS},
        evaluated_days=('evaluated_days', 'sum'), active_days=('active_days', 'sum'), scheduled_days=('scheduled_days', 'sum'), targeted=('targeted', 'max'))
    for name in [*RATE_COLUMNS, 'weather_fallback_fraction']:
        weighted = yearly[name] * yearly.evaluated_days
        totals[name] = weighted.groupby(yearly.sgg_code).agg(_strict_sum) / totals.evaluated_days
    totals['reduction_tonnes'] = -totals.delta_emission_tonnes
    detail = yearly if resolution == 'annual' else pd.concat(series, ignore_index=True)
    return totals.reset_index(), detail
