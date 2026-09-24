"""GAINS/SHERPA-inspired paired screening, not a calibrated IAM or CTM.

Both complete policy packages share an inventory/activity pathway, meteorology
and external boundary case. Only their difference is attributed to the scenario.
See docs/IAM_POLICY_ADAPTATION.md for scientific scope and source references.
"""
from dataclasses import asdict, dataclass
import json

import numpy as np
import pandas as pd

from .regional import POLLUTANTS, _PreparedInventory, _policy_key, simulate_regional

from clicomap.pipeline.spatial import PreparedSpatial, weight_matrix


MAX_PERIOD_DAYS = 366
MAX_PROJECTION_YEARS = 5


@dataclass(frozen=True)
class ReferencePathway:
    """Exogenous annual activity and residual emission-factor assumptions.

    These are common to both packages, NOT estimated responses to a subsidy.
    CAPSS already includes historical controls: do not apply their removal
    efficiencies a second time. Zero growth is a frozen-inventory assumption,
    not a current-legislation forecast validated against future activity.
    """
    activity_growth_pct: float = 0.0
    emission_factor_growth_pct: float = 0.0

    def multiplier(self, base_year, year):
        values = [self.activity_growth_pct, self.emission_factor_growth_pct]
        if not np.isfinite(values).all() or any(not -100 < value <= 100 for value in values):
            raise ValueError('Annual pathway rates must be finite and in (-100, 100] percent')
        steps = int(year) - int(base_year)
        return ((1 + self.activity_growth_pct / 100) * (1 + self.emission_factor_growth_pct / 100))**steps


def _day(value):
    day = pd.Timestamp(value)
    if pd.isna(day) or day.tz is not None or day != day.normalize():
        raise ValueError('Evaluation dates must be complete, timezone-naive KST calendar days')
    return day


def _regional_totals(frame, codes, column):
    # Unknown inventory cells cannot disappear inside a partial sector sum.
    groups = frame.groupby('sgg_code')[column]
    totals = groups.sum(min_count=1)
    totals.loc[groups.count() != groups.size()] = np.nan
    return totals.reindex(codes).to_numpy()


def _validate_package(policies, codes, base_year):
    from .industrial_shutdown import validate_overlap, BASIS
    validate_overlap(policies)
    signatures = []
    for policy in policies:
        record = asdict(policy)
        record.pop('assumption_note', None)
        record['targets'] = sorted(record['targets'])
        if record['pollutants'] is not None:
            record['pollutants'] = sorted(record['pollutants'])
        if record['active_dates'] is not None:
            record['active_dates'] = sorted(record['active_dates'])
        signatures.append(json.dumps(record, sort_keys=True))
    if len(set(signatures)) != len(signatures):
        raise ValueError('Duplicate identical measures in one package would double-count a policy')
    for policy in policies:
        policy.validate(codes)
        if policy.input_basis == BASIS and policy.shutdown_baseline_year != base_year:
            raise ValueError('전면중단 대상 배출량과 지역 자료의 기준연도가 다릅니다.')
        if policy.effective_start().year <= base_year:
            raise ValueError('Policy commissioning is already in/before the inventory year; avoid double-counting historical controls')


class _PreparedAssessment:
    """Call-local static inputs and at most one day's reference/transport."""

    def __init__(self, emissions, edges, codes, base_year, pollutant, max_km, decay_km):
        self.inventory = _PreparedInventory(emissions, codes, base_year, pollutant)
        self.totals = _regional_totals(self.inventory.base, self.inventory.codes, POLLUTANTS[pollutant])
        self.spatial = PreparedSpatial(edges, codes, max_km, decay_km)
        self.distance = self.spatial.weights()
        self.base_year = base_year
        self.packages = set()
        self.reference_key = None
        self.reference = None
        self.reference_transport = None

    def validate_package(self, policies):
        key = tuple(_policy_key(p) for p in policies)
        if key not in self.packages:
            _validate_package(policies, self.inventory.codes, self.base_year)
            self.packages.add(key)


def _daily_weather(weather, start, end, *, allow_empty=False):
    if weather is None or (allow_empty and weather.empty):
        return {}
    if not {'sgg_code', 'date', 'u10_ms', 'v10_ms'} <= set(weather):
        raise ValueError('Daily meteorology needs region, date and U/V columns')
    dates = pd.to_datetime(weather.date)
    if dates.isna().any() or dates.dt.tz is not None or not dates.eq(dates.dt.normalize()).all():
        raise ValueError('Meteorology must use KST calendar days')
    # Validate the complete input, even when duplicates lie outside the window.
    if pd.DataFrame({'sgg_code': weather.sgg_code, 'date': dates}).duplicated().any():
        raise ValueError('Duplicate daily regional meteorology')
    within = dates.between(start, end)
    selected = weather.loc[within, ['sgg_code', 'u10_ms', 'v10_ms']].copy()
    selected['date'] = dates.loc[within].to_numpy()
    return dict(tuple(selected.groupby('date')))


def simulate_paired(emissions, edges, codes, policies, date, base_year, pollutant='NOx',
                    reference_policies=(), pathway=None, weather=None, sensitivity=None,
                    spillover_ratio=0.35, max_km=180.0, decay_km=70.0,
                    background_case='shared_East_Asia_boundary_unquantified', transport=None, *, prepared=None):
    """Compare two complete packages, not observed before/after concentrations.

    `policies` is the complete comparison package, not an increment implicitly
    appended to reference_policies. Weaker comparison controls may yield a
    positive delta. Background is held shared but is NOT estimated or set to 0.
    """
    when = _day(date)
    codes = list(map(str, codes))
    if int(base_year) != base_year or not int(base_year) < when.year <= int(base_year) + MAX_PROJECTION_YEARS:
        raise ValueError('Paired assessment covers the five years after the inventory year')
    if not isinstance(background_case, str) or not background_case.strip():
        raise ValueError('Name the shared external boundary case; it is not zero background')
    if pollutant not in POLLUTANTS:
        raise ValueError('Unknown pollutant')
    for package in (reference_policies, policies):
        if prepared is None:
            _validate_package(package, codes, base_year)
        else:
            prepared.validate_package(package)
    pathway = pathway or ReferencePathway()
    factor = pathway.multiplier(base_year, when.year)
    projected = emissions
    if prepared is None:
        projected = emissions.copy()
        for col in POLLUTANTS.values():
            if col in projected:
                projected[col] = projected[col] * factor
    # The same transport is used for both counterfactual packages on this day.
    transport = weight_matrix(edges, codes, weather, max_km, decay_km) if transport is None else transport
    kwargs = dict(weather=weather, spillover_ratio=spillover_ratio, max_km=max_km, factor=factor,
                  decay_km=decay_km, transport=transport)
    if prepared is not None:
        kwargs.update(prepared=prepared.inventory, factor=factor)
    reference_key = (when, tuple(_policy_key(p) for p in reference_policies), factor)
    if (prepared is not None and prepared.reference_key == reference_key
            and prepared.reference_transport is transport):
        reference = prepared.reference
    else:
        reference = simulate_regional(projected, edges, codes, reference_policies, when,
                                      base_year, pollutant, **kwargs)
        if prepared is not None:
            prepared.reference_key, prepared.reference = reference_key, reference
            prepared.reference_transport = transport
    scenario = simulate_regional(projected, edges, codes, policies, when, base_year, pollutant, **kwargs)
    out = {column: scenario[column] for column in scenario}
    col = POLLUTANTS[pollutant]
    if prepared is None:
        inventory = emissions[emissions.year.eq(base_year) & emissions.sgg_code.isin(codes)]
        out['inventory_emission_tpy'] = _regional_totals(inventory, codes, col)
    else:
        out['inventory_emission_tpy'] = prepared.totals
    out['reference_emission_tpy'] = out['inventory_emission_tpy'] * factor + reference.delta_emission_tpy
    out['scenario_emission_tpy'] = out['inventory_emission_tpy'] * factor + scenario.delta_emission_tpy
    out['delta_emission_tpy'] = scenario.delta_emission_tpy - reference.delta_emission_tpy
    out['neighbor_emission_exposure_tpy'] = scenario.neighbor_emission_exposure_tpy - reference.neighbor_emission_exposure_tpy
    out['targeted'] = scenario.sgg_code.isin({code for policy in [*reference_policies, *policies] for code in policy.targets})
    out['reference_inventory_complete'] = pd.notna(out['inventory_emission_tpy'])
    if sensitivity is not None:
        if len(sensitivity) != 3 or not np.isfinite(sensitivity).all() or min(sensitivity) < 0 or list(sensitivity) != sorted(sensitivity):
            raise ValueError('Sensitivity must be ordered, nonnegative low/central/high')
        low, mid, high = sensitivity
        out['direct_pm25'] = out['delta_emission_tpy'] * mid
        out['spillover_pm25'] = out['neighbor_emission_exposure_tpy'] * spillover_ratio * mid
        combined = out['delta_emission_tpy'] + out['neighbor_emission_exposure_tpy'] * spillover_ratio
        out['delta_pm25'] = combined * mid
        out['delta_pm25_low'] = np.minimum(combined * low, combined * high)
        out['delta_pm25_high'] = np.maximum(combined * low, combined * high)
    out['source'] = 'CAPSS + shared exogenous pathway + paired policy assumptions'
    out['comparison'] = 'policy_package_minus_reference_package'
    out['background_case'] = background_case
    out['background_mode'] = 'shared_external_boundary_not_quantified'
    out['response_model'] = 'uncalibrated_distance_wind_screening'
    out['temporal_allocation'] = 'uniform_annual_rate_no_activity_profile'
    out['calendar_timezone'] = 'Asia/Seoul'
    out['pathway_multiplier'] = factor
    out['legacy_all_pollutant_assumption'] = any(p.pollutants is None for p in [*reference_policies, *policies])
    # A screening coefficient is intentionally not promoted to causal or CTM validation.
    out['policy_effect_validated'] = False
    return pd.DataFrame(out, index=scenario.index)


def simulate_period(emissions, edges, codes, policies, start_date, end_date, base_year,
                    pollutant='NOx', reference_policies=(), pathway=None, weather=None,
                    sensitivity=None, spillover_ratio=0.35, max_km=180.0, decay_km=70.0,
                    background_case='shared_East_Asia_boundary_unquantified', *, prepared=None):
    """Daily paired calculations, then true means over the requested days.

    Annualized emissions are allocated uniformly within each calendar year only
    for an explicitly assumed period mass. Leap years retain their 366-day divisor.
    Partial months report their actual number of evaluated days.
    """
    start, end = _day(start_date), _day(end_date)
    if start > end or (end - start).days + 1 > MAX_PERIOD_DAYS:
        raise ValueError(f'Choose an ordered evaluation window of at most {MAX_PERIOD_DAYS} days')
    dates = pd.date_range(start, end)
    by_date = _daily_weather(weather, start, end)
    if prepared is None:
        prepared = _PreparedAssessment(emissions, edges, codes, base_year, pollutant, max_km, decay_km)
    rows = []
    for day in dates:
        wind = by_date.get(day)
        transport = prepared.distance if wind is None else prepared.spatial.weights(wind)
        result = simulate_paired(emissions, edges, codes, policies, day, base_year, pollutant,
                                 reference_policies, pathway, wind, sensitivity, spillover_ratio,
                                 max_km, decay_km, background_case, transport, prepared=prepared)
        result['period_emission_delta_tonnes'] = result.delta_emission_tpy / (366 if day.is_leap_year else 365)
        rows.append(result)
    daily = pd.concat(rows, ignore_index=True)
    daily['month'] = daily.date.dt.to_period('M').dt.to_timestamp()
    mean_columns = ['reference_emission_tpy', 'scenario_emission_tpy', 'delta_emission_tpy',
                    'neighbor_emission_exposure_tpy', 'direct_pm25', 'spillover_pm25',
                    'delta_pm25', 'delta_pm25_low', 'delta_pm25_high']
    grouped = daily.groupby(['sgg_code', 'month'])
    monthly = grouped.agg(**{col: (col, 'mean') for col in mean_columns},
                          evaluated_days=('date', 'count'), valid_pm25_days=('delta_pm25', 'count'),
                          weather_fallback_days=('weather_fallback', 'sum'),
                          isolated_days=('isolated', 'sum'), targeted=('targeted', 'max'),
                          period_emission_delta_tonnes=('period_emission_delta_tonnes', 'sum')).reset_index()
    monthly['weather_fallback_fraction'] = monthly.weather_fallback_days / monthly.evaluated_days
    monthly['aggregation'] = 'mean_of_evaluated_KST_days_not_month_end_snapshot'
    monthly['result_status'] = 'assumption_only'
    monthly['base_year'] = base_year
    monthly['pollutant'] = pollutant
    monthly['evaluation_start'] = start
    monthly['evaluation_end'] = end
    monthly['calendar_timezone'] = 'Asia/Seoul'
    monthly['comparison'] = 'policy_package_minus_reference_package'
    monthly['response_model'] = 'uncalibrated_distance_wind_screening'
    monthly['range_type'] = 'assumption_range_not_confidence_interval'
    monthly['policy_effect_validated'] = False
    monthly['background_case'] = background_case
    monthly['background_mode'] = 'shared_external_boundary_not_quantified'
    monthly['temporal_allocation'] = 'uniform_annual_rate_no_activity_profile'
    return daily, monthly
