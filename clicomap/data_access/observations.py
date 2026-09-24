"""Observed-only annual aggregation; no UI, fallback generation, or file writes."""
import pandas as pd

def aggregate_observed_annual(daily, geo):
    """Average available valid days, retaining coverage and regions with no observations."""
    daily = daily.copy()
    daily['date'] = pd.to_datetime(daily.date)
    if daily.date.isna().any():
        raise ValueError('Observation dates must be present')
    daily['pm25'] = pd.to_numeric(daily.pm25, errors='coerce').replace([float('inf'), -float('inf')], float('nan'))
    daily.loc[daily.pm25 < 0, 'pm25'] = float('nan')
    daily['sgg_code'] = daily.sgg_code.astype(str).str.strip().str.replace(r'\.0$', '', regex=True).str.zfill(5)
    if daily.duplicated(['sgg_code', 'date']).any():
        raise ValueError('Duplicate region/day observations cannot be counted as extra valid days')
    daily['year'] = daily.date.dt.year
    annual = daily.groupby(['sgg_code', 'year']).agg(
        pm25=('pm25', 'mean'), valid_days=('pm25', 'count'), total_days=('date', 'count')).reset_index()
    years = sorted(daily.year.dropna().astype(int).unique())
    full = pd.MultiIndex.from_product([geo.sgg_code.astype(str), years], names=['sgg_code', 'year']).to_frame(index=False)
    annual = full.merge(annual, on=['sgg_code', 'year'], how='left', validate='one_to_one')
    annual[['valid_days', 'total_days']] = annual[['valid_days', 'total_days']].fillna(0).astype(int)
    annual['expected_days'] = annual.year.map({year: 366 if pd.Timestamp(int(year), 12, 31).is_leap_year else 365
                                             for year in years})
    annual['coverage'] = annual.valid_days / annual.expected_days
    annual['is_real'] = annual.pm25.notna()
    annual['data_source'] = 'observed_daily'
    annual['value_status'] = '관측 연평균'
    partial = annual.valid_days.gt(0) & annual.coverage.lt(.75)
    annual.loc[partial, 'value_status'] = [
        f'관측 연평균 · 유효일 75% 미만 ({days}/{expected}일, {coverage:.1%})'
        for days, expected, coverage in annual.loc[partial, ['valid_days', 'expected_days', 'coverage']].itertuples(index=False, name=None)]
    annual.loc[annual.valid_days.eq(0), 'value_status'] = '관측값 없음'
    labels = geo[['sgg_code', 'sido_name', 'sgg_short_name']].copy()
    labels['sgg_name'] = labels.sido_name + ' ' + labels.sgg_short_name
    labels['sido'] = labels.sido_name
    return annual.merge(labels[['sgg_code', 'sgg_name', 'sido']], on='sgg_code', validate='many_to_one')
