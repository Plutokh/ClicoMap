"""Diagnostics derived from the paired ledger for the adopted PM2.5 outlook."""
import csv
from io import StringIO

import pandas as pd


PM25_THRESHOLD = 35


def holdout_rows(forecasts, protocol):
    return forecasts.loc[forecasts.date.between(protocol['evaluation_start'], protocol['evaluation_end'])]


def range_flags(rows):
    observed = rows.observed.notna()
    return pd.DataFrame({
        'high_day': rows.observed.gt(rows.training_p80).where(observed, pd.NA).astype('boolean'),
        'below_lower': rows.observed.lt(rows.hybrid_lower).where(observed, pd.NA).astype('boolean'),
        'within_range': rows.observed.between(rows.hybrid_lower, rows.hybrid_upper).where(observed, pd.NA).astype('boolean'),
        'above_upper': rows.observed.gt(rows.hybrid_upper).where(observed, pd.NA).astype('boolean'),
    }, index=rows.index)


def national_range_summary(rows):
    flags = range_flags(rows)
    coverage = flags.within_range.groupby(rows.region).mean().dropna()
    return {
        'regions_at_target': int(coverage.ge(.90).sum()),
        'regions': len(coverage),
        'above': int(flags.above_upper.sum()),
        'below': int(flags.below_lower.sum()),
    }


def regional_daily(rows, protocol, region):
    dates = pd.date_range(protocol['evaluation_start'], protocol['evaluation_end'], name='date')
    selected = rows.loc[rows.region.eq(region), [
        'date', 'observed', 'center', 'hybrid_lower', 'hybrid_upper', 'training_p80',
    ]].set_index('date').reindex(dates)
    return selected.join(range_flags(selected)).reset_index()


def regional_range_summary(daily):
    high = daily.loc[daily.high_day.fillna(False)]
    return {
        'observed': int(daily.observed.count()),
        'forecasts': int(daily.center.count()),
        'within': int(daily.within_range.sum()),
        'above': int(daily.above_upper.sum()),
        'below': int(daily.below_lower.sum()),
        'high': len(high),
        'high_within': int(high.within_range.sum()),
        'high_above': int(high.above_upper.sum()),
        'mae': (daily.center - daily.observed).abs().mean(),
        'high_bias': (high.center - high.observed).mean(),
    }


def threshold_summary(rows):
    paired = rows.dropna(subset=['observed', 'center', 'hybrid_lower', 'hybrid_upper'])
    high = paired.observed.gt(PM25_THRESHOLD)
    predicted_high = paired.center.gt(PM25_THRESHOLD)
    upper_miss = paired.observed.gt(paired.hybrid_upper)
    inside = paired.observed.between(paired.hybrid_lower, paired.hybrid_upper)
    return {
        'observed': len(paired),
        'within': int(inside.sum()),
        'mae': paired.observed.sub(paired.center).abs().mean(),
        'high': int(high.sum()),
        'high_dates': paired.loc[high, 'date'].nunique(),
        'high_within': int((high & inside).sum()),
        'high_above': int((high & upper_miss).sum()),
        'high_point': int((high & predicted_high).sum()),
        'false_high_point': int((~high & predicted_high).sum()),
    }


def monthly_seoul_scores(holdout, may, summer=None):
    seoul = holdout.loc[holdout.region.isin(may.region.unique())]
    periods = pd.concat([seoul, may, summer], ignore_index=True)
    return [{'period': month, **threshold_summary(rows)}
            for month, rows in periods.groupby(periods.date.dt.strftime('%Y-%m'))]


def monthly_csv(rows):
    stream = StringIO(newline='')
    writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
    writer.writeheader()
    writer.writerows(rows)
    return stream.getvalue().encode('utf-8-sig')
