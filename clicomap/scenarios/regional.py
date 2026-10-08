"""Local EV/industrial emission scenarios, isolated from legacy mock betas."""
from __future__ import annotations

from dataclasses import dataclass
import numpy as np
import pandas as pd

from clicomap.pipeline.spatial import weight_matrix
from .policy_schedule import schedule_fraction, validate_schedule
from .industrial_shutdown import BASIS as SHUTDOWN, SECTORS as SHUTDOWN_SECTORS, validate_shutdown, inventory_fraction, validate_overlap
from clicomap.scenarios.emission_inventory import complete_inventory

POLICY_SECTORS = {
    'ev_transition': ['도로이동오염원'],
    'vehicle_restriction': ['도로이동오염원'],
    'industrial_control': ['에너지산업 연소', '제조업 연소', '생산공정'],
}
POLLUTANTS = {'NOx': 'nox_tpy', 'SOx': 'sox_tpy', 'PM2.5': 'pm25_tpy',
              'VOC': 'voc_tpy', 'NH3': 'nh3_tpy'}


@dataclass(frozen=True)
class PolicyScenario:
    policy_type: str
    targets: tuple[str, ...]
    start_date: str
    end_date: str
    reduction_pct: float
    eligible_fraction: float = 1.0
    efficiency: float = 1.0
    ramp_months: int = 0
    effect_mode: str = 'persistent'
    implementation_lag_months: int = 0
    pollutants: tuple[str, ...] | None = None
    active_dates: tuple[str, ...] | None = None
    daily_start_hour: int = 0
    daily_end_hour: int = 24
    time_activity_fraction: float = 1.0
    excluded_fraction: float = 0.0
    compliance_fraction: float = 1.0
    activity_reduction_fraction: float = 1.0
    target_group: str = ''
    assumption_note: str = ''
    input_basis: str = 'detailed'
    shutdown_baseline_tpy: float | None = None
    shutdown_baseline_year: int | None = None
    shutdown_source: str = ''

    def validate(self, codes):
        if self.policy_type not in POLICY_SECTORS:
            raise ValueError('Unsupported policy type')
        if not self.targets or len(set(self.targets)) != len(self.targets) or not set(self.targets) <= set(codes):
            raise ValueError('Select unique known target regions')
        dates = [pd.Timestamp(self.start_date), pd.Timestamp(self.end_date)]
        if any(pd.isna(day) or day.tz is not None or day != day.normalize() for day in dates):
            raise ValueError('Policy dates must be complete, timezone-naive KST calendar days')
        if pd.Timestamp(self.start_date) > pd.Timestamp(self.end_date):
            raise ValueError('End date precedes start date')
        nums = [self.reduction_pct, self.eligible_fraction, self.efficiency, self.ramp_months,
                self.implementation_lag_months]
        if not np.isfinite(nums).all() or not 0 <= self.reduction_pct <= 100:
            raise ValueError('Reduction must be finite, 0..100%')
        if not 0 <= self.eligible_fraction <= 1 or not 0 <= self.efficiency <= 1:
            raise ValueError('Coverage/efficiency must be 0..1')
        if any(int(n) != n or not 0 <= n <= 60 for n in [self.ramp_months, self.implementation_lag_months]):
            raise ValueError('Ramp/implementation lag must be integer months, 0..60')
        if self.effect_mode not in {'persistent', 'temporary'}:
            raise ValueError('Effect mode must be persistent or temporary')
        if self.policy_type == 'ev_transition' and self.effect_mode != 'persistent':
            raise ValueError('EV adoption is a persistent stock change, not a temporary operating restriction')
        if self.pollutants is not None and (not self.pollutants or len(set(self.pollutants)) != len(self.pollutants)
                                           or not set(self.pollutants) <= set(POLLUTANTS)):
            raise ValueError('Select unique known pollutants affected by this measure')
        if self.effective_start() > pd.Timestamp(self.end_date):
            raise ValueError('Implementation lag places commissioning after deployment/operating end')
        validate_schedule(self)
        if self.input_basis not in ('detailed', 'emission_goal', 'policy_action_v1', SHUTDOWN):
            raise ValueError('지원하지 않는 정책 입력 방식입니다.')
        validate_shutdown(self)
        if self.input_basis == 'emission_goal':
            # A net sector goal already includes coverage, adoption and compliance.
            # It must not silently acquire a second set of reduction multipliers.
            if (self.eligible_fraction != 1 or self.efficiency != 1 or self.ramp_months
                    or self.implementation_lag_months or self.excluded_fraction
                    or self.compliance_fraction != 1 or self.activity_reduction_fraction != 1
                    or self.time_activity_fraction != 1 or self.daily_start_hour != 0
                    or self.daily_end_hour != 24 or self.active_dates is not None
                    or self.pollutants is None or len(self.pollutants) != 1):
                raise ValueError('목표 비교는 한 물질의 부문 전체 순감축 목표입니다. 세부 계수를 함께 적용할 수 없습니다.')

    def effective_start(self):
        return pd.Timestamp(self.start_date) + pd.DateOffset(months=int(self.implementation_lag_months))

    def fraction(self, date):
        return self.reduction_pct / 100 * self.eligible_fraction * self.efficiency * schedule_fraction(self, date)


def vehicle_share(vehicles, combustion_vehicle_count):
    if not np.isfinite([vehicles, combustion_vehicle_count]).all() or combustion_vehicle_count <= 0:
        raise ValueError('A positive, observed combustion-vehicle denominator is required')
    if not 0 <= vehicles <= combustion_vehicle_count:
        raise ValueError('Replacement vehicles cannot exceed the denominator')
    return 100 * vehicles / combustion_vehicle_count


def _policy_key(policy):
    # JSON-backed callers supply lists for the dataclass's tuple-typed fields.
    return tuple(tuple(value) if isinstance(value, list) else value for value in vars(policy).values())


class _PreparedInventory:
    """One selected inventory and policy masks for a single assessment call."""

    def __init__(self, emissions, codes, base_year, pollutant):
        self.codes = list(map(str, codes))
        if len(set(self.codes)) != len(self.codes):
            raise ValueError('Unique region codes and a valid evaluation date are required')
        if pollutant not in POLLUTANTS:
            raise ValueError('Unknown pollutant')
        self.pollutant = pollutant
        self.base_year = base_year
        col = POLLUTANTS[pollutant]
        self.base = emissions.loc[emissions.year.eq(base_year) & emissions.sgg_code.isin(self.codes),
                                  ['sgg_code', 'sector', col]].copy().reset_index(drop=True)
        if self.base.empty:
            raise ValueError('No observed CAPSS data for the chosen base year')
        if self.base.duplicated(['sgg_code', 'sector']).any():
            raise ValueError('Duplicate regional sector totals')
        self.values = self.base[col].to_numpy()
        if (self.values < 0).any() or np.isinf(self.values).any():
            raise ValueError('Baseline emissions must be nonnegative finite values or missing')
        self.masks = {}
        # Only the most recent fraction state per package, never daily matrices.
        self.deltas = {}

    def delta(self, policies, date, factor):
        package_key = tuple(_policy_key(p) for p in policies)
        fractions = tuple(p.fraction(date) if p.pollutants is None or self.pollutant in p.pollutants
                          else 0. for p in policies)
        state = (factor, fractions)
        cached = self.deltas.get(package_key)
        if cached is not None and cached[0] == state:
            return cached[1]
        remaining = np.ones(len(self.base))
        for policy, fraction in zip(policies, fractions):
            policy_key = _policy_key(policy)
            if policy_key not in self.masks:
                selected = (self.base.sgg_code.isin(policy.targets)
                            & self.base.sector.isin(SHUTDOWN_SECTORS if policy.input_basis == SHUTDOWN else POLICY_SECTORS[policy.policy_type])).to_numpy()
                complete = complete_inventory(self.base, policy.targets,
                    SHUTDOWN_SECTORS if policy.input_basis == SHUTDOWN else POLICY_SECTORS[policy.policy_type],
                    POLLUTANTS[self.pollutant])
                self.masks[policy_key] = selected, complete
            selected, complete = self.masks[policy_key]
            if fraction > 0 and not complete:
                raise ValueError('Selected target/sector lacks this pollutant baseline; no zero filling')
            if policy.input_basis == SHUTDOWN and self.pollutant in policy.pollutants:
                fraction *= inventory_fraction(policy, self.values[selected], self.base_year)
            remaining[selected] *= 1 - fraction
        values = self.values * factor * (remaining - 1)
        values[remaining == 1] = 0.
        delta = pd.Series(values).groupby(self.base.sgg_code).sum().reindex(self.codes, fill_value=0).to_numpy()
        self.deltas[package_key] = state, delta
        return delta


def simulate_regional(emissions, edges, codes, policies, date, base_year, pollutant='NOx',
                      weather=None, sensitivity=None, spillover_ratio=0.35,
                      max_km=180.0, decay_km=70.0, transport=None, *, prepared=None, factor=1.):
    """sensitivity=(low,central,high) in µg/m³ per tonne/year, explicitly assumed.

    Missing calibration returns emission changes and NULL PM changes. The range
    spans assumptions, never a statistical confidence interval.
    """
    codes = list(map(str, codes))
    if len(set(codes)) != len(codes) or pd.isna(pd.Timestamp(date)):
        raise ValueError('Unique region codes and a valid evaluation date are required')
    if pollutant not in POLLUTANTS or not np.isfinite(spillover_ratio) or not 0 <= spillover_ratio <= 1:
        raise ValueError('Invalid pollutant or spillover ratio')
    if prepared is not None:
        delta = prepared.delta(policies, date, factor)
    else:
        validate_overlap(policies)
        for policy in policies:
            policy.validate(codes)
        col = POLLUTANTS[pollutant]
        base = emissions[emissions.year.eq(base_year) & emissions.sgg_code.isin(codes)].copy()
        if base.empty:
            raise ValueError('No observed CAPSS data for the chosen base year')
        if base.duplicated(['sgg_code', 'sector']).any():
            raise ValueError('Duplicate regional sector totals')
        if (base[col] < 0).any() or np.isinf(base[col]).any():
            raise ValueError('Baseline emissions must be nonnegative finite values or missing')
        base['remaining_fraction'] = 1.0
        for policy in policies:
            if policy.pollutants is not None and pollutant not in policy.pollutants:
                continue
            fraction = policy.fraction(date)
            selected = base.sgg_code.isin(policy.targets) & base.sector.isin(
                SHUTDOWN_SECTORS if policy.input_basis == SHUTDOWN else POLICY_SECTORS[policy.policy_type])
            if fraction > 0:
                if not complete_inventory(base, policy.targets,
                        SHUTDOWN_SECTORS if policy.input_basis == SHUTDOWN else POLICY_SECTORS[policy.policy_type], col):
                    raise ValueError('Selected target/sector lacks this pollutant baseline; no zero filling')
            if policy.input_basis == SHUTDOWN:
                # The scalar paired caller supplies projected inventory; the
                # cohort source is in the base year, like the prepared path.
                fraction *= inventory_fraction(policy, base.loc[selected, col].to_numpy() / factor, base_year)
            base.loc[selected, 'remaining_fraction'] *= 1 - fraction
        base['delta_emission_tpy'] = base[col] * (base.remaining_fraction - 1)
        # Unchanged sectors with missing species are irrelevant to the intervention.
        base.loc[base.remaining_fraction.eq(1), 'delta_emission_tpy'] = 0.0
        delta = base.groupby('sgg_code').delta_emission_tpy.sum().reindex(codes, fill_value=0).to_numpy()
    w, quality = weight_matrix(edges, codes, weather, max_km, decay_km) if transport is None else transport
    # Build result columns together: daily ramps otherwise repeatedly resize
    # a DataFrame for the same metadata on every evaluation day.
    out = {column: quality[column] for column in quality}
    out['date'] = pd.Timestamp(date)
    out['base_year'] = base_year
    out['pollutant'] = pollutant
    out['delta_emission_tpy'] = delta
    out['neighbor_emission_exposure_tpy'] = w.T @ delta
    out['targeted'] = quality.sgg_code.isin({c for p in policies for c in p.targets})
    out['result_status'] = 'assumption_only'
    out['source'] = 'CAPSS + user scenario assumptions'
    out['range_type'] = 'assumption_range_not_confidence_interval'
    for name in ['direct_pm25', 'spillover_pm25', 'delta_pm25', 'delta_pm25_low', 'delta_pm25_high']:
        out[name] = np.nan
    if sensitivity is not None:
        if len(sensitivity) != 3 or not np.isfinite(sensitivity).all() or min(sensitivity) < 0 or list(sensitivity) != sorted(sensitivity):
            raise ValueError('Sensitivity must be ordered, nonnegative low/central/high')
        low, mid, high = sensitivity
        out['direct_pm25'] = delta * mid
        out['spillover_pm25'] = (w.T @ delta) * spillover_ratio * mid
        combined = delta + (w.T @ delta) * spillover_ratio
        out['delta_pm25'] = combined * mid
        out['delta_pm25_low'] = np.minimum(combined * low, combined * high)
        out['delta_pm25_high'] = np.maximum(combined * low, combined * high)
    return pd.DataFrame(out, index=quality.index)
