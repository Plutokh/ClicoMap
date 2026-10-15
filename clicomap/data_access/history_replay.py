"""Past paired X/Y exploration, never predictions or causal attribution."""
import numpy as np
import pandas as pd
from .decision_context import observed_patterns, WEATHER_FACTORS


def prepare_history(daily, weather, region):
    observed = observed_patterns(daily, region)['daily']
    if observed.empty:
        return {'daily': observed, 'monthly': pd.DataFrame(), 'weekday': pd.DataFrame()}
    calendar = pd.date_range(observed.date.min(), observed.date.max())
    full = observed.set_index('date').reindex(calendar).rename_axis('date').reset_index()
    if not weather.empty:
        selected = weather[weather.sgg_code.astype(str).str.zfill(5).eq(str(region))].copy()
        selected['date'] = pd.to_datetime(selected.date, errors='coerce')
        if selected.date.isna().any() or selected.date.duplicated().any():
            raise ValueError('리플레이 기상 날짜가 없거나 지역·날짜가 중복되었습니다.')
        fields = [f for f in WEATHER_FACTORS if f in selected]
        for field in fields:
            selected[field] = pd.to_numeric(selected[field], errors='coerce').replace([np.inf, -np.inf], np.nan)
            if field != 'temperature_2m_c':
                selected[field] = selected[field].where(selected[field].ge(0))
        full = full.merge(selected[['date', *fields]], on='date', how='left', validate='one_to_one')
    full['month'] = full.date.dt.month
    full['weekday'] = full.date.dt.dayofweek
    full['high_day'] = pd.Series(pd.NA, index=full.index, dtype='boolean')
    for _, ids in full.groupby('month').groups.items():
        values = full.loc[ids, 'pm25'].dropna()
        if len(values) < 30:
            continue
        q1, q3 = values.quantile([.25, .75])
        valid = full.index.isin(ids) & full.pm25.notna()
        full.loc[valid, 'high_day'] = full.loc[valid, 'pm25'] > q3 + 1.5 * (q3 - q1)
    def summary(field):
        return full.groupby(field, as_index=False).agg(pm25=('pm25', 'mean'), valid_days=('pm25', 'count'),
                                                     expected_days=('date', 'size'))
    return {'daily': full, 'monthly': summary('month'), 'weekday': summary('weekday')}
