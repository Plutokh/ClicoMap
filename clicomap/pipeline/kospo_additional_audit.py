"""Additional source reconciliation; aggregate consistency is not causal validation."""
import numpy as np
import pandas as pd

FUELS = {'복합': 'combined', '석탄': 'coal', '소수력': 'small_hydro',
         '연료전지': 'fuel_cell', '중유': 'heavy_oil', '태양광': 'solar', '풍력': 'wind'}


def generation_long(raw, source_sha256):
    expected = ['발전년월'] + [f'{f}{m}' for f in FUELS for m in ['설비용량(kW)', '발전량(kWh)']]
    if list(raw.columns) != expected:
        raise ValueError('Unexpected generation schema')
    dates = pd.to_datetime(raw['발전년월'], format='%Y-%m-%d', errors='raise')
    months = dates.dt.to_period('M')
    if dates.isna().any() or not dates.dt.day.eq(1).all() or months.duplicated().any():
        raise ValueError('Invalid or duplicate month')
    rows = []
    for label, fuel in FUELS.items():
        cap = pd.to_numeric(raw[f'{label}설비용량(kW)'], errors='raise')
        gen = pd.to_numeric(raw[f'{label}발전량(kWh)'], errors='raise')
        if ((cap.dropna() < 0).any() or (gen.dropna() < 0).any()
                or not np.isfinite(cap.dropna()).all() or not np.isfinite(gen.dropna()).all()):
            raise ValueError('Negative or nonfinite activity')
        part = pd.DataFrame({'month': months.astype(str), 'fuel_category': fuel,
                             'source_fuel_label': label, 'capacity_kw': cap, 'generation_kwh': gen})
        part['calendar_hours'] = dates.dt.days_in_month * 24
        part['capacity_factor'] = gen / (cap.where(cap.gt(0)) * part.calendar_hours)
        part['activity_status'] = np.select(
            [gen.isna() | cap.isna(), cap.eq(0) & gen.gt(0), part.capacity_factor.gt(1), gen.eq(0)],
            ['missing_source_cell', 'positive_generation_zero_capacity', 'capacity_factor_above_one', 'reported_zero'],
            default='reported_positive')
        part['source_row'] = np.arange(2, len(raw)+2)
        part['source_sha256'] = source_sha256
        part['grain'] = 'company_fuel_month'
        part['physical_unit_id'] = pd.NA
        part['policy_effect_eligible'] = False
        rows.append(part)
    return pd.concat(rows, ignore_index=True).sort_values(['month', 'fuel_category']).reset_index(drop=True)


def annual_generation(long):
    x = long.assign(year=long.month.str[:4].astype(int))
    g = x.groupby(['year', 'fuel_category'])
    y = g.agg(observed_months=('month', 'nunique'), nonmissing_months=('generation_kwh', 'count'),
              invalid_months=('activity_status', lambda s: s.isin(['capacity_factor_above_one', 'positive_generation_zero_capacity']).sum())).reset_index()
    y = y.merge(g.generation_kwh.sum(min_count=1).div(1000).rename('reported_subtotal_mwh').reset_index(),
                on=['year', 'fuel_category'], validate='1:1')
    y['complete_year'] = y.observed_months.eq(12) & y.nonmissing_months.eq(12) & y.invalid_months.eq(0)
    y['complete_annual_mwh'] = y.reported_subtotal_mwh.where(y.complete_year)
    return y


def revise_fuel_history(v1):
    x = v1.copy()
    x['v1_value_status'] = x.value_status
    x['v1_fuel_scope'] = x.fuel_scope
    affected = x.plant_id.eq('namjeju_cc') & x.pollutant.isin(['SOx', 'total_dust'])
    x.loc[x.plant_id.eq('namjeju_cc'), 'fuel_scope'] = 'diesel_to_LNG_transition_date_unverified'
    x.loc[affected, 'value_status'] = 'historical_fuel_measurement_unresolved'
    x.loc[affected, 'reviewed_value_kg'] = np.nan
    x['fuel_history_evidence'] = ''
    x.loc[affected, 'fuel_history_evidence'] = 'sustainability_2024_ksa PDF36; sustainability_2023_ksa PDF28'
    x['policy_effect_eligible'] = False
    return x


def reconcile_emissions(long, evidence):
    x = long.assign(year=long.month.str[:4].astype(int))
    # Raw sums deliberately retain unresolved values; no claim of measured completeness.
    total = x.groupby(['year', 'pollutant']).reported_value_kg.sum().div(1000).rename('raw_reported_tonnes').reset_index()
    y = evidence.merge(total, on=['year', 'pollutant'], how='left', validate='m:1')
    if y.raw_reported_tonnes.isna().any():
        raise ValueError('Missing source-year for reconciliation')
    y['difference_tonnes'] = y.raw_reported_tonnes-y.report_tonnes
    y['difference_pct'] = 100*y.difference_tonnes/y.report_tonnes.where(y.report_tonnes.ne(0))
    y['within_integer_rounding'] = y.difference_tonnes.abs().le(0.5)
    y['scope_equivalence_verified'] = False
    return y
