"""High-PM2.5 event diagnostics for the frozen nationwide outlook ledger."""
import numpy as np
import pandas as pd

from .outlook_validation import PM25_THRESHOLD


PERIODS = {'1~2월': (1, 2), '3~4월': (3, 4)}
REQUIRED = ['observed', 'previous', 'center', 'hybrid_lower', 'hybrid_upper']


def outside_seoul(rows):
    selected = rows.loc[~rows.region.str.startswith('11')].copy()
    selected['province'] = selected.region.str[:2]
    selected['paired'] = np.isfinite(selected[REQUIRED]).all(axis=1)
    paired = selected.paired
    observed = selected.observed
    high = observed.gt(PM25_THRESHOLD)
    selected['high'] = high.where(paired, pd.NA).astype('boolean')
    selected['high_inside'] = (high & observed.between(selected.hybrid_lower, selected.hybrid_upper)).where(paired, pd.NA).astype('boolean')
    selected['high_above'] = (high & observed.gt(selected.hybrid_upper)).where(paired, pd.NA).astype('boolean')
    selected['high_below'] = (high & observed.lt(selected.hybrid_lower)).where(paired, pd.NA).astype('boolean')
    selected['point_high'] = (high & selected.center.gt(PM25_THRESHOLD)).where(paired, pd.NA).astype('boolean')
    selected['above_by'] = observed.sub(selected.hybrid_upper).where(selected.high_above.fillna(False))
    return selected


def group_events(rows, by):
    return rows.groupby(by, sort=True).agg(paired=('paired', 'sum'), high=('high', 'sum'),
        high_inside=('high_inside', 'sum'), high_above=('high_above', 'sum'), high_below=('high_below', 'sum'),
        point_high=('point_high', 'sum'))


def event_days(rows, period):
    in_period = rows.date.dt.month.isin(PERIODS[period])
    return group_events(rows.loc[in_period], 'date')


def busiest(summary):
    """Ties follow the ascending date or province code established by group_events."""
    return summary.high_above.idxmax() if not summary.empty and summary.high_above.any() else None


def display_rows(rows):
    return rows[['date', 'province', 'region', 'paired', *REQUIRED, 'high', 'high_inside',
                 'high_above', 'high_below', 'point_high', 'above_by']].sort_values(['date', 'region'])
