"""Compare confirmed hourly AirKorea observations on the original Yeongdong study sites."""
import argparse
from hashlib import sha256
import json
from pathlib import Path

import numpy as np
import pandas as pd


FIELDS = {'PM25': 'PM2.5', 'NO2': '이산화질소', 'SO2': '아황산가스'}
SITE_LABELS = {'632132': ('강원 강릉시', '옥천동'), '632161': ('강원 삼척시', '남양동1')}
MONTHLY_MIN_DAYS = 20
DAILY_MIN_HOURS = 18


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def read_month(source, month):
    path = source/f'airkorea-stations-{month}.bin'
    receipt = json.loads(path.with_suffix('.source.json').read_text(encoding='utf-8'))
    if (receipt['sha256'] != digest(path) or receipt['form']['mang_code'] != '3'
            or set(receipt['form']['station_list_'].split(',')) != set(SITE_LABELS)
            or receipt['form']['from_date'] != month+'-01'):
        raise ValueError(f'AirKorea source changed for {month}')
    columns = ['날짜', '시도', '측정소명', '측정소코드', *FIELDS.values()]
    data = pd.read_excel(path, sheet_name=0, engine='calamine', usecols=columns)
    data['station'] = pd.to_numeric(data['측정소코드']).astype('int64').astype(str)
    sites = {station: set(zip(frame['시도'], frame['측정소명'])) for station, frame in data.groupby('station')}
    if sites != {station: {identity} for station, identity in SITE_LABELS.items()}:
        raise ValueError(f'AirKorea historic station identity mismatch for {month}')
    time = data['날짜'].astype('string').str.extract(r'^(\d{4}-\d{2}-\d{2}) (\d{2})$')
    data['date'] = pd.to_datetime(time[0], format='%Y-%m-%d')
    data['hour'] = pd.to_numeric(time[1])
    if (not data.date.dt.strftime('%Y-%m').eq(month).all() or not data.hour.between(1, 24).all()
            or data.duplicated(['station', 'date', 'hour']).any()):
        raise ValueError(f'AirKorea hour-ending clock changed for {month}')
    for key, field in FIELDS.items():
        raw = data[field].astype('string').str.strip()
        measured = raw.mask(raw.isin(['', '-', '-999', '-999.0']))
        value = pd.to_numeric(measured, errors='coerce')
        if (measured.notna() & (~np.isfinite(value) | value.lt(0))).any():
            raise ValueError(f'Unexpected concentration token in {month}, {key}')
        data[key] = value
    return data[['station', 'date', 'hour', *FIELDS]], {**receipt, 'source_rows': len(data)}


def daily_pairs(data, month, pollutant, factor, near, reference):
    period = pd.Period(month, freq='M')
    dates = pd.date_range(period.start_time, period.end_time.normalize(), name='date')
    expected = pd.MultiIndex.from_product([dates, range(1, 25)], names=['date', 'hour'])
    hourly = data.pivot(index=['date', 'hour'], columns='station', values=pollutant).reindex(expected)
    separate = hourly.groupby(level='date').count()
    paired = hourly.dropna(subset=[near, reference]).groupby(level='date')
    counts = paired.size().reindex(dates, fill_value=0)
    average = paired[[near, reference]].mean().reindex(dates).where(counts.ge(DAILY_MIN_HOURS), np.nan, axis=0)*factor
    return pd.DataFrame({'date': dates, 'pollutant': pollutant,
                         'near': average[near].to_numpy(), 'reference': average[reference].to_numpy(),
                         'near_hours': separate[near].to_numpy(), 'reference_hours': separate[reference].to_numpy(),
                         'paired_hours': counts.to_numpy(), 'valid_day': counts.ge(DAILY_MIN_HOURS).to_numpy()})


def period_row(group):
    usable = group.loc[group.valid_day]
    n = len(usable)
    return dict(days=n, possible_days=len(group), eligible=n >= MONTHLY_MIN_DAYS,
                near=float(usable.near.mean()) if n else None,
                reference=float(usable.reference.mean()) if n else None,
                gap=float(usable.gap.mean()) if n else None)


def change(months, year, start, end):
    before, after = [months[f'{year}-{month:02d}'] for month in (start, end)]
    if not (before['eligible'] and after['eligible']):
        return None
    return {key: after[key]-before[key] for key in ('near', 'reference', 'gap')}


def summarize(ledger):
    summary = {}
    for pollutant, data in ledger.groupby('pollutant', sort=False):
        month_key = data.date.dt.strftime('%Y-%m')
        months = {name: period_row(days) for name, days in data.groupby(month_key)}
        filtered = data.loc[~(data.date.dt.month.eq(6) & data.date.dt.day.le(5))]
        sensitivity = {name: period_row(days) for name, days in filtered.groupby(filtered.date.dt.strftime('%Y-%m'))}
        spring = {str(year): change(months, year, 5, 6) for year in (2016, 2017)}
        lagged = {str(year): change(sensitivity, year, 5, 6) for year in (2016, 2017)}
        summer = {str(year): change(months, year, 6, 7) for year in (2016, 2017)}

        def seasonal_delta(estimate):
            prior, current = estimate['2016'], estimate['2017']
            return current['gap']-prior['gap'] if prior is not None and current is not None else None

        summary[pollutant] = dict(months=months, may_to_june=spring, june_to_july=summer,
                                  seasonal_gap_change=seasonal_delta(spring),
                                  excluding_first_five_june_days=lagged,
                                  seasonal_gap_change_excluding_first_five=seasonal_delta(lagged))
    return summary


def build(input_dir, protocol_path, output_dir):
    protocol = json.loads(protocol_path.read_text(encoding='utf-8'))
    sites = {entry['role']: key for key, entry in protocol['sites'].items()}
    assert sites == {'near': '632132', 'reference': '632161'}
    parts, sources = [], []
    for month in protocol['months']:
        data, receipt = read_month(input_dir, month)
        sources.append(receipt)
        for key, item in protocol['pollutants'].items():
            parts.append(daily_pairs(data, month, key, item['factor'], sites['near'], sites['reference']))
    ledger = pd.concat(parts, ignore_index=True).sort_values(['date', 'pollutant'])
    ledger['gap'] = ledger.near-ledger.reference
    if ledger.duplicated(['date', 'pollutant']).any():
        raise ValueError('Duplicate daily pairs')
    output_dir.mkdir(parents=True, exist_ok=True)
    filename = output_dir/'daily-observations.csv'
    ledger.to_csv(filename, index=False, float_format='%.10f', lineterminator='\n')
    protocol_bytes = protocol_path.read_bytes().replace(b'\r\n', b'\n')
    result = dict(protocol_sha256=sha256(protocol_bytes).hexdigest(), ledger_sha256=digest(filename),
                  sources=sources, summary=summarize(ledger))
    (output_dir/'replay.json').write_bytes((json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False)+'\n').encode())


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input-dir', type=Path, required=True)
    parser.add_argument('--protocol', type=Path, required=True)
    parser.add_argument('--output-dir', type=Path, required=True)
    args = parser.parse_args()
    build(args.input_dir, args.protocol, args.output_dir)
