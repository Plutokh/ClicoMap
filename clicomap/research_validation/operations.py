"""Audited public operating data. No fuzzy unit joins or inferred annual totals."""
from __future__ import annotations

from io import BytesIO
import calendar
import numpy as np
import pandas as pd

from .normalize import normalize_source
from .sources import digest

KEY = ['company', 'plant_id', 'unit_id', 'year']
UNITS = {f'태안#{n}': f'{n}호기' for n in range(1, 11)}
SCHEMAS = {
    'fuel': ['년도', '발전기명', '주연료원', '연료사용량', '단위'],
    'performance': ['연도', '발전기명', '발전원', '설비용량(MW)', '발전량(MWh)', '발전열효율(퍼센트)', '이용률(퍼센트)'],
    'utilization': ['년도', '발전기명', '발전원', '역일이용률(퍼센트)'],
}


def read_operation_source(body: bytes, spec: dict) -> pd.DataFrame:
    if digest(body) != spec['sha256']:
        raise ValueError('Unreviewed operation source version')
    x = pd.read_csv(BytesIO(body), encoding=spec['encoding'], dtype=str)
    if len(x) != spec['expected_rows'] or list(x.columns) != spec['columns']:
        raise ValueError('Operation source row count or schema changed')
    kind = spec['adapter']
    if kind == 'catalog':
        # Kept as source evidence only: nominal removal, ambiguous units, economics.
        return x
    expected_units = {'fuel': 'per_row_Ton_Kg_KL', 'performance': 'MW_MWh_percent', 'utilization': 'percent'}
    if (kind not in SCHEMAS or list(x.columns) != SCHEMAS[kind]
            or spec['company'] != 'west' or spec['unit'] != expected_units[kind]):
        raise ValueError('Unreviewed operation company, unit or adapter')
    y = pd.DataFrame({'company': spec['company'], 'year': pd.to_numeric(x.iloc[:, 0], errors='raise'),
        'source_name': x['발전기명'], 'unit_id': x['발전기명'].map(UNITS),
        'fuel': x['주연료원' if kind == 'fuel' else '발전원'],
        'source_row': np.arange(2, len(x)+2), 'source_sha256': digest(body)})
    y['plant_id'] = np.where(y.unit_id.notna(), 'taean', None)
    y['mapping_status'] = np.where(y.unit_id.notna(), 'explicit_reported_unit_match', 'outside_reviewed_scope')
    if y[['year', 'source_name', 'fuel']].isna().any().any() or y.duplicated(['year', 'source_name']).any():
        raise ValueError('Missing or duplicate annual source key')
    if not np.isfinite(y.year).all() or not y.year.between(1900, 2100).all() or (y.year % 1 != 0).any():
        raise ValueError('Invalid source year')
    y['year'] = y.year.astype(int)
    if kind == 'fuel':
        if not x['단위'].isin(['Ton', 'Kg', 'KL']).all():
            raise ValueError('Unknown fuel mass unit')
        y['fuel_source_unit'] = x['단위']
        y['fuel_source_value'] = pd.to_numeric(x['연료사용량'], errors='raise')
        y['fuel_t'] = y.fuel_source_value * x['단위'].map({'Ton': 1., 'Kg': .001})
        y['fuel_unit_status'] = np.where(x['단위'].eq('KL'), 'volume_not_converted_to_mass', 'explicit_mass_unit')
        numeric = ['fuel_source_value', 'fuel_t']
    elif kind == 'performance':
        for source, target in [('설비용량(MW)', 'capacity_mw'), ('발전량(MWh)', 'annual_generation_mwh'),
                               ('발전열효율(퍼센트)', 'efficiency_pct'), ('이용률(퍼센트)', 'utilization_pct')]:
            y[target] = pd.to_numeric(x[source], errors='raise')
        numeric = ['capacity_mw', 'annual_generation_mwh', 'efficiency_pct', 'utilization_pct']
    else:
        y['calendar_utilization_pct'] = pd.to_numeric(x['역일이용률(퍼센트)'], errors='raise')
        numeric = ['calendar_utilization_pct']
    for c in numeric:
        values = y[c].dropna()
        if not np.isfinite(values).all() or (values < 0).any():
            raise ValueError('Negative or nonfinite operating value')
    return y


def operating_months(body: bytes, spec: dict) -> pd.DataFrame:
    """Retain capacity reported in the same monthly source; no external identity guess."""
    x = normalize_source(body, spec)
    raw = pd.read_csv(BytesIO(body), encoding=spec['encoding'])
    capacity = pd.to_numeric(raw['발전용량(MW)'], errors='raise')
    x['capacity_mw'] = x.source_row.map(dict(zip(np.arange(2, len(raw)+2), capacity)))
    x = x[x.plant_id.eq('taean') & x.unit_id.isin(UNITS.values()) & x.pollutant.isin(['NOx', 'SOx'])].copy()
    x['company'] = 'west'
    x['year'] = x.month.str[:4].astype(int)
    x['days'] = pd.to_datetime(x.month).dt.days_in_month
    x['load_fraction'] = x.generation_mwh / (x.capacity_mw * x.days * 24)
    return x


def reconcile_annual(performance: pd.DataFrame, fuel: pd.DataFrame, utilization: pd.DataFrame,
                     monthly: pd.DataFrame, protocol: dict) -> pd.DataFrame:
    """Full-calendar reconciliation, including gaps: a matching partial sum is not enough."""
    def scoped(x):
        x = x[x.mapping_status.eq('explicit_reported_unit_match')].copy()
        if x.duplicated(KEY).any() or not x.company.eq('west').all():
            raise ValueError('Ambiguous or wrong-company annual join')
        return x
    p, f, u = [scoped(x) for x in [performance, fuel, utilization]]
    x = p.merge(f[KEY+['fuel', 'fuel_t', 'source_sha256']], on=KEY, how='left',
                validate='one_to_one', suffixes=('', '_fuel'))
    x = x.merge(u[KEY+['fuel', 'calendar_utilization_pct', 'source_sha256']], on=KEY, how='left',
                validate='one_to_one', suffixes=('', '_utilization'))
    m = monthly[monthly.pollutant.eq('NOx')]
    if m.duplicated(['company', 'plant_id', 'unit_id', 'month']).any():
        raise ValueError('Duplicate monthly operation key')
    rows = []
    for _, r in x.iterrows():
        h = m[(m.company == r.company) & (m.plant_id == r.plant_id) &
              (m.unit_id == r.unit_id) & (m.year == r.year)]
        complete = (len(h) == 12 and h.month.nunique() == 12 and
                    h.activity_status.isin(['reported_positive', 'reported_zero']).all())
        total = float(h.generation_mwh.sum()) if complete else np.nan
        calculated_cf = r.annual_generation_mwh / (r.capacity_mw*24*(366 if calendar.isleap(r.year) else 365))*100 if r.capacity_mw > 0 else np.nan
        capacity_matches = complete and h.capacity_mw.eq(r.capacity_mw).all()
        difference = r.annual_generation_mwh-total
        reasons = []
        if not complete: reasons.append('incomplete_monthly_calendar')
        if complete and abs(difference) > protocol['annual_generation_tolerance_mwh']:
            reasons.append('annual_monthly_generation_disagreement')
        if not capacity_matches: reasons.append('capacity_not_confirmed_for_full_year')
        if (not np.isfinite(calculated_cf) or not np.isfinite(r.utilization_pct)
                or abs(calculated_cf-r.utilization_pct) > protocol['annual_capacity_factor_tolerance_pp']):
            reasons.append('calendar_utilization_disagreement')
        if not np.isfinite(r.calendar_utilization_pct) or abs(r.calendar_utilization_pct-r.utilization_pct) > .01:
            reasons.append('utilization_sources_disagree_or_missing')
        if r.fuel != '유연탄' or r.fuel_fuel != r.fuel or r.fuel_utilization != r.fuel:
            reasons.append('fuel_identity_unconfirmed')
        if not (r.fuel_t > 0 and r.annual_generation_mwh > 0 and 0 < r.efficiency_pct <= 100):
            reasons.append('missing_or_invalid_fuel_efficiency')
        available = pd.Timestamp(r.year+1, 1, 1) + pd.DateOffset(months=protocol['annual_delay_months'])
        rows.append({**r.to_dict(), 'monthly_rows': len(h), 'monthly_valid_generation_cells': int(h.generation_mwh.notna().sum()),
            'monthly_sum_mwh': total, 'generation_difference_mwh': difference,
            'calculated_calendar_utilization_pct': calculated_cf,
            'fuel_t_per_mwh': r.fuel_t/r.annual_generation_mwh if r.annual_generation_mwh > 0 else np.nan,
            'feature_eligible': not reasons, 'reasons': ';'.join(reasons) or 'passed_calendar_checks',
            'assumed_available_from': available.strftime('%Y-%m-%d'), 'availability_verified': False,
            'physical_stack_mapping_verified': False})
    return pd.DataFrame(rows)


def annual_features(audit: pd.DataFrame, unit_id: str, month: str, protocol: dict) -> dict | None:
    """Use only reviewed annual rows available by this forecast origin, with bounded age."""
    origin = pd.Timestamp(month)
    eligible = audit[audit.feature_eligible & audit.company.eq('west') & audit.plant_id.eq('taean') & audit.unit_id.eq(unit_id)]
    eligible = eligible[pd.to_datetime(eligible.assumed_available_from) <= origin].copy()
    eligible['age'] = (origin.year-eligible.year)*12 + origin.month - 12
    eligible = eligible[eligible.age.between(1, protocol['maximum_annual_age_months'])]
    if eligible.empty: return None
    r = eligible.sort_values('year').iloc[-1]
    return {'annual_feature_year': int(r.year), 'annual_feature_age_months': int(r.age),
            'annual_assumed_available_from': r.assumed_available_from,
            'fuel_t_per_mwh': float(r.fuel_t_per_mwh), 'efficiency_pct': float(r.efficiency_pct),
            'annual_capacity_mw': float(r.capacity_mw)}
