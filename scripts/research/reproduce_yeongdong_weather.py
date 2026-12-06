"""Recompute the Yeongdong historical PM2.5 sensitivity from the aligned daily ledger."""
import argparse
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path

import numpy as np
import pandas as pd


BUNDLE = Path(__file__).resolve().parents[2] / 'data/coal_shutdown/2017-06'
MONTHS = ('2016-05', '2016-06', '2017-05', '2017-06')
WEATHER = ('min_temperature_c', 'max_temperature_c', 'mean_wind_m_s', 'max_wind_m_s')
CONTROLS = {'observed_gap': (), 'local_weather': WEATHER, 'weather_and_background': (*WEATHER, 'background')}


def count_days(rows):
    return {month: int(rows.month.eq(month).sum()) for month in MONTHS}


def fit(rows, controls, minimum_days):
    if min(count_days(rows).values()) < minimum_days:
        raise ValueError('Insufficient matched days in one or more months')
    year = rows.date.dt.year.eq(2017).to_numpy(dtype=float)
    june = rows.date.dt.month.eq(6).to_numpy(dtype=float)
    design = np.column_stack([np.ones(len(rows)), year, june, year*june,
                              rows[list(controls)].to_numpy(dtype=float)])
    coefficients, _, rank, _ = np.linalg.lstsq(design, rows.gap.to_numpy(dtype=float), rcond=None)
    if rank != design.shape[1]:
        raise ValueError('The historical sample does not identify this comparison')
    return float(coefficients[3])


def compute(ledger):
    rows = pd.read_csv(BytesIO(ledger), parse_dates=['date'])
    expected = pd.DatetimeIndex([date for month in MONTHS for date in pd.date_range(
        f'{month}-01', periods=pd.Period(month, freq='M').days_in_month)])
    if not pd.DatetimeIndex(rows.date).equals(expected):
        raise ValueError('Unexpected historical dates in the comparison ledger')
    pair = rows.paired_hours
    triple = rows.matched_background_hours
    if (not pair.between(0, 24).all() or not triple.between(0, pair).all()
            or not rows.gap.notna().eq(pair.ge(18)).all()
            or not rows.background.notna().eq(triple.ge(18)).all()
            or not np.allclose(rows.gangneung-rows.samcheok, rows.gap, atol=1e-9, equal_nan=True)):
        raise ValueError('Invalid hourly coverage or station gaps in the comparison ledger')
    for field in WEATHER:
        gap = rows[f'gangneung_{field}']-rows[f'samcheok_{field}']
        if not np.allclose(gap, rows[field], atol=1e-9, equal_nan=True):
            raise ValueError(f'Inconsistent weather contrast for {field}')
    rows['month'] = rows.date.dt.strftime('%Y-%m')
    rows['week'] = (rows.date.dt.day-1)//7+1
    sample = rows.dropna(subset=['gap', *CONTROLS['weather_and_background']])
    blocks = rows[['month', 'week']].drop_duplicates().itertuples(index=False, name=None)
    omitted_weeks = [sample.loc[~(sample.month.eq(month) & sample.week.eq(week))] for month, week in blocks]
    estimates = {}
    for name, controls in CONTROLS.items():
        value = fit(sample, controls, 20)
        sensitivity = [fit(subset, controls, 13) for subset in omitted_weeks]
        estimates[name] = {'gap_change_ug_m3': round(value, 8),
                           'leave_week_out_ug_m3': [round(min(sensitivity), 8), round(max(sensitivity), 8)]}
    return {'ledger_sha256': sha256(ledger).hexdigest(), 'matched_days': len(sample),
            'days_by_month': count_days(sample), 'estimates': estimates}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--bundle', type=Path, default=BUNDLE)
    bundle = parser.parse_args().bundle
    ledger = (bundle/'weather-daily.csv').read_bytes().replace(b'\r\n', b'\n')
    result = compute(ledger)
    recorded = json.loads((bundle/'weather-comparison.json').read_text(encoding='utf-8'))
    if any(recorded.get(key) != value for key, value in result.items()):
        raise ValueError('The archived weather comparison differs from the computed values')
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
