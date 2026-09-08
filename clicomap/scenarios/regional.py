"""Local EV/industrial emission scenarios, isolated from legacy mock betas."""
from __future__ import annotations

from dataclasses import dataclass
import numpy as np
import pandas as pd

try:
    from clicomap.pipeline.spatial import weight_matrix
except ModuleNotFoundError:
    from pipeline.spatial import weight_matrix

POLICY_SECTORS = {
    'ev_transition': ['도로이동오염원'],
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

    def validate(self, codes):
        if self.policy_type not in POLICY_SECTORS:
            raise ValueError('Unsupported policy type')
        if not self.targets or len(set(self.targets)) != len(self.targets) or not set(self.targets) <= set(codes):
            raise ValueError('Select unique known target regions')
        if pd.isna(pd.Timestamp(self.start_date)) or pd.isna(pd.Timestamp(self.end_date)):
            raise ValueError('Policy dates cannot be missing')
        if pd.Timestamp(self.start_date) > pd.Timestamp(self.end_date):
            raise ValueError('End date precedes start date')
        nums = [self.reduction_pct, self.eligible_fraction, self.efficiency, self.ramp_months]
        if not np.isfinite(nums).all() or not 0 <= self.reduction_pct <= 100:
            raise ValueError('Reduction must be finite, 0..100%')
        if not 0 <= self.eligible_fraction <= 1 or not 0 <= self.efficiency <= 1 or not 0 <= self.ramp_months <= 12:
            raise ValueError('Coverage/efficiency must be 0..1; ramp 0..12 months')

    def fraction(self, date):
        date, start, end = pd.Timestamp(date), pd.Timestamp(self.start_date), pd.Timestamp(self.end_date)
        if date < start:
            return 0.0
        if date > end and self.policy_type == 'industrial_control':
            return 0.0
        # EV stock remains after deployment ends. end_date closes new deployment.
        effective_date = min(date, end)
        ramp = 1.0 if self.ramp_months == 0 else min(1.0, ((effective_date - start).days + 1) / (self.ramp_months * 30.4375))
        return self.reduction_pct / 100 * self.eligible_fraction * self.efficiency * ramp


def vehicle_share(vehicles, combustion_vehicle_count):
    if not np.isfinite([vehicles, combustion_vehicle_count]).all() or combustion_vehicle_count <= 0:
        raise ValueError('A positive, observed combustion-vehicle denominator is required')
    if not 0 <= vehicles <= combustion_vehicle_count:
        raise ValueError('Replacement vehicles cannot exceed the denominator')
    return 100 * vehicles / combustion_vehicle_count


def simulate_regional(emissions, edges, codes, policies, date, base_year, pollutant='NOx',
                      weather=None, sensitivity=None, spillover_ratio=0.35,
                      max_km=180.0, decay_km=70.0, transport=None):
    """sensitivity=(low,central,high) in µg/m³ per tonne/year, explicitly assumed.

    Missing calibration returns emission changes and NULL PM changes. The range
    spans assumptions, never a statistical confidence interval.
    """
    codes = list(map(str, codes))
    if len(set(codes)) != len(codes) or pd.isna(pd.Timestamp(date)):
        raise ValueError('Unique region codes and a valid evaluation date are required')
    if pollutant not in POLLUTANTS or not np.isfinite(spillover_ratio) or not 0 <= spillover_ratio <= 1:
        raise ValueError('Invalid pollutant or spillover ratio')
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
        fraction = policy.fraction(date)
        selected = base.sgg_code.isin(policy.targets) & base.sector.isin(POLICY_SECTORS[policy.policy_type])
        if fraction > 0:
            available = base[selected]
            if set(available.sgg_code) != set(policy.targets) or available[col].isna().any():
                raise ValueError('Selected target/sector lacks this pollutant baseline; no zero filling')
        base.loc[selected, 'remaining_fraction'] *= 1 - fraction
    base['delta_emission_tpy'] = base[col] * (base.remaining_fraction - 1)
    # Unchanged sectors with missing species are irrelevant to the intervention.
    base.loc[base.remaining_fraction.eq(1), 'delta_emission_tpy'] = 0.0
    delta = base.groupby('sgg_code').delta_emission_tpy.sum().reindex(codes, fill_value=0).to_numpy()
    w, quality = weight_matrix(edges, codes, weather, max_km, decay_km) if transport is None else transport
    out = quality.copy()
    out['date'] = pd.Timestamp(date)
    out['base_year'] = base_year
    out['pollutant'] = pollutant
    out['delta_emission_tpy'] = delta
    out['neighbor_emission_exposure_tpy'] = w.T @ delta
    out['targeted'] = out.sgg_code.isin({c for p in policies for c in p.targets})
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
    return out
