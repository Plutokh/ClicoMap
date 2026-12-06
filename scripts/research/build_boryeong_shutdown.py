"""Build a reproducible out-of-period evaluation for the 2018 Boryeong shutdown."""

import argparse
from hashlib import file_digest, sha256
from io import BytesIO
import json
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.linear_model import Ridge
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from clicomap.data_access.paths import DataPaths, REPOSITORY


ROOT = REPOSITORY / 'data/coal_shutdown/2018-03-boryeong'
FIELDS = ['temperature_2m_c', 'dewpoint_temperature_2m_c', 'u10_ms', 'v10_ms', 'pblh_m', 'precipitation_mm']


def digest(path):
    with path.open('rb') as stream:
        return file_digest(stream, 'sha256').hexdigest()


def read_station(path, spec):
    columns = ['날짜', '시도', '측정소명', '측정소코드', 'PM2.5']
    source = pd.read_excel(path, sheet_name=0, engine='calamine', usecols=columns)
    codes = source['측정소코드'].astype(int).astype(str)
    if set(codes) != {spec['target']['station']} or len(source) != 365 * 24:
        raise ValueError('The original AirKorea 2018 Daecheon station record is incomplete')
    if set(zip(source['시도'], source['측정소명'], strict=True)) != {('충남 보령시', '대천2동')}:
        raise ValueError('AirKorea station identity is inconsistent')
    dates = pd.date_range('2018-01-01', periods=365, name='date')
    clock = source['날짜'].astype('string').str.extract(r'^(\d{4}-\d{2}-\d{2}) (\d{2})$')
    if clock.isna().any().any():
        raise ValueError('Unexpected AirKorea day or hour-ending clock')
    raw_values = source['PM2.5'].astype('string').str.strip().replace({token: None for token in ('-', '', '-999', '-999.0')})
    pm = pd.to_numeric(raw_values)
    if (pm.dropna() < 0).any() or not np.isfinite(pm.dropna()).all():
        raise ValueError('AirKorea PM2.5 contains invalid values')
    series = pd.Series(pm.to_numpy(dtype=float, na_value=np.nan), index=pd.MultiIndex.from_arrays([
        pd.to_datetime(clock[0]), pd.to_numeric(clock[1]).astype(int)], names=['date', 'hour']))
    expected = pd.MultiIndex.from_product([dates, range(1, 25)], names=['date', 'hour'])
    if not series.index.equals(expected):
        raise ValueError('Unexpected AirKorea day or hour-ending clock')
    daily = series.groupby(level='date').agg(observed='mean', valid_hours='count')
    daily['observed'] = daily['observed'].where(daily['valid_hours'] >= spec['minimum_observed_hours'])
    return daily


def read_inputs(path, paths, spec):
    station = read_station(path, spec)
    inputs, evidence = build_daily_inputs(station, paths, spec)
    return inputs, {'airkorea_534481_xls_sha256': digest(path), **evidence}


def build_daily_inputs(station, paths, spec):
    codes = list(spec['regional_references'])
    region_path = paths.processed / 'pm25_sgg_daily.parquet'
    weather_path = paths.processed / 'weather_sgg_daily.parquet'
    common = ['sgg_code', 'date', 'valid_hours', 'timezone', 'quality_flag', 'is_interpolated']
    refs = pd.read_parquet(region_path, columns=[*common, 'pm25', 'is_real'], filters=[('sgg_code', 'in', codes)])
    weather = pd.read_parquet(weather_path, columns=[*common, *FIELDS],
                              filters=[('sgg_code', '==', spec['target']['weather_sgg'])])
    for frame in (refs, weather):
        frame['date'] = pd.to_datetime(frame['date'])
        if frame.duplicated(['date', 'sgg_code']).any() or not frame['timezone'].eq(spec['timezone']).all():
            raise ValueError('Repeated dates or invalid source clock')
    refs = refs[refs['is_real'] & refs['quality_flag'].eq('observed') & ~refs['is_interpolated']
                & refs['valid_hours'].ge(spec['minimum_observed_hours'])]
    donors = refs.pivot(index='date', columns='sgg_code', values='pm25').loc[:, codes]
    donors.columns = [f'pm25_{code}' for code in donors]
    station = station.join(donors)
    station['regional_pm25'] = donors.mean(axis=1, skipna=False)
    weather = weather[weather['quality_flag'].eq('reanalysis') & ~weather['is_interpolated'] & weather['valid_hours'].eq(24)]
    weather = weather.set_index('date')[FIELDS].rename(columns={'temperature_2m_c': 'temperature_c',
                                                               'u10_ms': 'wind_u_ms', 'v10_ms': 'wind_v_ms'})
    temperature, dew = weather['temperature_c'], weather['dewpoint_temperature_2m_c']
    weather['humidity_pct'] = (100 * np.exp(17.625 * dew / (243.04 + dew)
                                           - 17.625 * temperature / (243.04 + temperature))).clip(0, 100)
    for key, output in (('pblh_m', 'log_mixing_height'), ('precipitation_mm', 'log_rain')):
        weather[output] = np.log1p(weather[key].clip(lower=0))
    evidence = {'regional_airkorea_parquet_sha256': digest(region_path), 'era5_parquet_sha256': digest(weather_path)}
    return station.join(weather), evidence


def within(index, period):
    start, end = map(pd.Timestamp, period)
    return (index >= start) & (index <= end)


def score(frame, fields):
    return {'days': len(frame), **{key: round(float((frame[key] - frame['observed']).abs().mean()), 6) for key in fields}}


def coefficients(model, features):
    scaler, ridge = model.steps[0][1], model.steps[1][1]
    slopes = ridge.coef_ / scaler.scale_
    intercept = ridge.intercept_ - np.dot(slopes, scaler.mean_)
    return {'intercept': float(intercept), 'features': dict(zip(features, slopes.tolist(), strict=True))}


def estimate(data, spec):
    features = spec['baseline_features']
    fit_periods = spec['baseline_fit']
    fit = within(data.index, fit_periods[0]) | within(data.index, fit_periods[1])
    complete = data[features].notna().all(axis=1)
    fit_rows = data.loc[fit & complete].dropna(subset=['observed'])
    if len(fit_rows) < spec['min_fit_days']:
        raise ValueError('Insufficient baseline fit days')
    daily = data.copy()
    models = {}
    for output, inputs in (('regional_only', ['regional_pm25']), ('without', features)):
        model = make_pipeline(StandardScaler(), Ridge(alpha=spec['ridge_alpha']))
        model.fit(fit_rows[inputs], fit_rows['observed'])
        daily.loc[complete, output] = model.predict(data.loc[complete, inputs]).clip(min=0)
        models[output] = coefficients(model, inputs)
    daily['residual'] = daily['observed'] - daily['without']
    baseline_hold = daily.loc[within(daily.index, spec['baseline_holdout'])].dropna(subset=['residual'])
    early = daily.loc[within(daily.index, spec['applied_fit'])].dropna(subset=['residual'])
    late = within(daily.index, spec['applied_holdout'])
    if min(len(baseline_hold), len(early), daily.loc[late, 'residual'].count()) < spec['min_heldout_days']:
        raise ValueError('Insufficient held-out data')
    shift = float(early['residual'].mean())
    daily.loc[late, 'applied'] = (daily.loc[late, 'without'] + shift).clip(lower=0)
    late_hold = daily.loc[late].dropna(subset=['residual'])
    outside = (daily[features].lt(fit_rows[features].min()) | daily[features].gt(fit_rows[features].max())).any(axis=1)
    start, end = map(pd.Timestamp, spec['baseline_holdout'])
    placebo_rule = spec['placebo']
    length = placebo_rule['block_days']
    weeks = []
    for day in pd.date_range(start, end, freq='W-MON'):
        last = day + pd.Timedelta(days=length - 1)
        if last > end:
            break
        usable = baseline_hold.loc[day:last, 'residual']
        if len(usable) >= placebo_rule['minimum_days_per_block']:
            weeks.append({'start': str(day.date()), 'end': str(last.date()), 'days': len(usable), 'delta': float(usable.mean())})
    if len(weeks) < 6:
        raise ValueError('Insufficient placebo weeks')
    effect = float(late_hold['residual'].mean())
    quantiles = np.quantile([week['delta'] for week in weeks], placebo_rule['interval_quantiles'])
    output = {'fit_days': len(fit_rows), 'early_days': len(early), 'applied_shift': shift, 'coefficients': models,
              'evaluation': {'baseline': score(baseline_hold, ('regional_only', 'without')),
                             'applied': score(late_hold, ('without', 'applied')), 'outside_training_range_days': int(outside.loc[late_hold.index].sum())},
              'effect': {'observed_minus_without': effect, 'placebo_sensitivity': [effect - quantiles[1], effect - quantiles[0]]},
              'placebo': {'windows': weeks, 'false_positive_windows': sum(
                  week['delta'] <= -placebo_rule['detection_threshold_ug_m3'] for week in weeks)}}
    return output, daily


def build(input_file, output):
    protocol = (ROOT / 'protocol.json').read_bytes().replace(b'\r\n', b'\n')
    spec = json.loads(protocol)
    inputs, sources = read_inputs(input_file, DataPaths.from_environment(), spec)
    fields = list(inputs.columns)
    ledger = inputs[fields].to_csv(index_label='date', float_format='%.9f', lineterminator='\n').encode('utf-8')
    # Refit from the archived precision so a second machine needs only the compact ledger.
    replay_inputs = pd.read_csv(BytesIO(ledger), index_col='date', parse_dates=['date'])
    evaluation, daily = estimate(replay_inputs, spec)
    columns = ['observed', 'valid_hours', 'regional_pm25', 'temperature_c', 'humidity_pct', 'wind_u_ms',
               'wind_v_ms', 'pblh_m', 'precipitation_mm', 'without', 'applied']
    published = daily.loc[within(daily.index, spec['policy']), columns].reset_index()
    published['date'] = published['date'].dt.strftime('%Y-%m-%d')
    rows = json.loads(published.to_json(orient='records', double_precision=7))
    result = {'version': spec['version'], 'protocol_sha256': sha256(protocol).hexdigest(),
              'inputs_sha256': sha256(ledger).hexdigest(), 'sources_sha256': sources, **evaluation, 'daily': rows}
    output.mkdir(parents=True, exist_ok=True)
    (output / 'inputs.csv').write_bytes(ledger)
    (output / 'results.json').write_text(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False) + '\n',
                                         encoding='utf-8', newline='\n')
    print(json.dumps(evaluation, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('airkorea_534481_xls', type=Path)
    parser.add_argument('--output', type=Path, default=ROOT)
    args = parser.parse_args()
    build(args.airkorea_534481_xls, args.output)
