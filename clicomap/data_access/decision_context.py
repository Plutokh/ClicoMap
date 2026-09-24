"""Observed patterns and associations. Never extrapolates or estimates policy effects."""
import pandas as pd
import numpy as np


def observed_patterns(daily, region):
    data = daily[daily.sgg_code.astype(str).str.zfill(5).eq(str(region))][['date', 'pm25']].copy()
    data['date'] = pd.to_datetime(data.date, errors='coerce')
    if data.date.isna().any() or data.date.duplicated().any():
        raise ValueError('관측 날짜가 없거나 같은 지역·날짜가 중복되었습니다.')
    data['pm25'] = pd.to_numeric(data.pm25, errors='coerce').where(lambda x: np.isfinite(x) & x.ge(0))
    data = data.sort_values('date')
    if data.empty:
        return {'daily': data, 'annual': pd.DataFrame(), 'seasonal': pd.DataFrame(), 'peak_month': None}
    # Reindex full calendar years: absent rows must lower coverage, not disappear.
    calendar = pd.date_range(f'{data.date.min().year}-01-01', f'{data.date.max().year}-12-31')
    full = data.set_index('date').reindex(calendar).rename_axis('date').reset_index()
    full['year'], full['month'] = full.date.dt.year, full.date.dt.month
    annual = full.groupby('year', as_index=False).agg(pm25=('pm25', 'mean'), valid_days=('pm25', 'count'), expected_days=('date', 'size'))
    annual['coverage'] = annual.valid_days / annual.expected_days
    monthly = full.groupby(['year', 'month'], as_index=False).agg(pm25=('pm25', 'mean'), valid_days=('pm25', 'count'), expected_days=('date', 'size'))
    monthly['qualified'] = monthly.valid_days / monthly.expected_days >= .75
    qualified = monthly[monthly.qualified]
    seasonal = qualified.groupby('month').agg(pm25=('pm25', 'mean'), years=('year', 'count')).reindex(range(1, 13)).reset_index()
    seasonal['years'] = seasonal.years.fillna(0).astype(int)
    # Three adequately observed years per month are required to describe a cycle.
    seasonal.loc[seasonal.years < 3, 'pm25'] = np.nan
    peak = int(seasonal.loc[seasonal.pm25.idxmax(), 'month']) if seasonal.pm25.notna().all() else None
    return {'daily': data, 'annual': annual, 'seasonal': seasonal, 'peak_month': peak}


WEATHER_FACTORS = {'wind_speed_mean_ms': '풍속', 'pblh_m': '대기 혼합 높이',
                   'precipitation_mm': '강수량', 'temperature_2m_c': '기온'}


def weather_associations(daily, weather, region):
    observed = observed_patterns(daily, region)['daily']
    if weather.empty or observed.empty:
        return pd.DataFrame()
    selected = weather[weather.sgg_code.astype(str).str.zfill(5).eq(str(region))].copy()
    selected['date'] = pd.to_datetime(selected.date, errors='coerce')
    if selected.date.isna().any() or selected.date.duplicated().any():
        raise ValueError('기상 날짜가 없거나 같은 지역·날짜가 중복되었습니다.')
    joined = observed.merge(selected, on='date', validate='one_to_one')
    rows = []
    for field, label in WEATHER_FACTORS.items():
        if field not in joined:
            continue
        paired = joined[['pm25', field]].apply(pd.to_numeric, errors='coerce').replace([np.inf, -np.inf], np.nan).dropna()
        count = len(paired)
        # Pearson correlation of ranks is Spearman's rho; no optional SciPy dependency.
        correlation = paired.rank().corr().iloc[0, 1] if count >= 30 and (paired.nunique() > 1).all() else None
        rows.append({'요인': label, '동시 관측일': count, '순위상관': correlation})
    return pd.DataFrame(rows)
