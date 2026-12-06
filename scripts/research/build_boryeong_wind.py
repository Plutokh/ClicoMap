"""Replay the frozen Boryeong wind-direction follow-up from public archives."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
from zipfile import ZipFile

import numpy as np
import pandas as pd

from scripts.research.build_boryeong_shutdown import ROOT, digest, estimate, within


def bearing_distance(origin, site):
    lat1, lat2 = np.deg2rad([origin['latitude'], site['latitude']])
    dlon = np.deg2rad(site['longitude'] - origin['longitude'])
    bearing = np.arctan2(np.sin(dlon) * np.cos(lat2),
                         np.cos(lat1) * np.sin(lat2) - np.sin(lat1) * np.cos(lat2) * np.cos(dlon))
    a = np.sin((lat2 - lat1) / 2) ** 2 + np.cos(lat1) * np.cos(lat2) * np.sin(dlon / 2) ** 2
    return float(np.rad2deg(bearing) % 360), float(6371.0 * 2 * np.arcsin(np.sqrt(a)))


def nearby(angle, center, half_width):
    return ((angle - center + 180) % 360 - 180).abs().le(half_width)


def decode_air(frame, spec):
    clock = frame['측정일시'].astype('string').str.extract(r'^(\d{8})(0[1-9]|1\d|2[0-4])$')
    if clock.isna().any().any():
        raise ValueError('Unexpected AirKorea hour-ending clock')
    slot = pd.to_datetime(clock[0], format='%Y%m%d') + pd.to_timedelta(clock[1].astype(int) - 1, unit='h')
    columns = {spec[name]['code']: name for name in ('target', 'reference')}
    frame = frame.assign(slot=slot, site=frame['측정소코드'].map(columns), pm=pd.to_numeric(frame['PM25']))
    if frame.duplicated(['slot', 'site']).any() or (frame['pm'].dropna() < 0).any():
        raise ValueError('Repeated or invalid AirKorea PM2.5')
    air = frame.pivot(index='slot', columns='site', values='pm')
    expect = pd.date_range('2018-01-01', periods=365 * 24, freq='h', name='slot')
    if not air.index.equals(expect) or frame['site'].value_counts().to_dict() != dict.fromkeys(columns.values(), len(expect)):
        raise ValueError('Incomplete hourly AirKorea station archive')
    return air


def read_air(path, spec):
    codes = [spec[name]['code'] for name in ('target', 'reference')]
    with ZipFile(path) as archive:
        sheets = [name for name in archive.namelist() if name.endswith('.xlsx')]
    if len(sheets) != 12:
        raise ValueError('Expected 12 AirKorea monthly spreadsheets')

    def selected(sheet):
        with ZipFile(path) as archive:
            frame = pd.read_excel(BytesIO(archive.read(sheet)), engine='calamine',
                                  usecols=['측정소코드', '측정일시', 'PM25'])
        return frame[frame['측정소코드'].isin(codes)]

    with ThreadPoolExecutor(max_workers=3) as workers:
        return decode_air(pd.concat(workers.map(selected, sheets), ignore_index=True), spec)


def read_isd(paths, station='47150099999'):
    columns = ['STATION', 'DATE', 'REPORT_TYPE', 'WND']
    frame = pd.concat([pd.read_csv(path, usecols=columns, dtype={'STATION': str}) for path in paths])
    if set(frame['STATION']) != {station} or set(frame['REPORT_TYPE']) != {'FM-12'}:
        raise ValueError('Unexpected station in synoptic wind records')
    wind = frame['WND'].str.split(',', expand=True)
    stamp = pd.DatetimeIndex(pd.to_datetime(frame['DATE'], utc=True)).tz_convert('Asia/Seoul').tz_localize(None)
    if stamp.has_duplicates or (stamp.minute != 0).any() or wind.shape[1] != 5:
        raise ValueError('Unexpected synoptic wind clock or value format')
    direction, speed = pd.to_numeric(wind[0]), pd.to_numeric(wind[3]) / 10
    angle_valid = wind[1].isin(['0', '1', '4', '5']) & direction.between(0, 360)
    speed_valid = wind[4].isin(['0', '1', '4', '5']) & speed.lt(999.9)
    return pd.DataFrame({'from_deg': direction.where(angle_valid).to_numpy(),
                         'speed_ms': speed.where(speed_valid).to_numpy()}, index=stamp).sort_index().loc['2018']


def read_era5(path):
    record = json.loads(path.read_bytes())
    fields = {'wind_direction_10m': 'from_deg', 'wind_speed_10m': 'speed_ms'}
    if record['utc_offset_seconds'] != 9 * 3600 or record['hourly_units']['wind_speed_10m'] != 'm/s':
        raise ValueError('Unexpected ERA5 clock or wind unit')
    frame = pd.DataFrame(record['hourly']).set_index('time').rename(columns=fields)
    frame.index = pd.to_datetime(frame.index)
    if not frame.index.equals(pd.date_range('2018-01-01', periods=365 * 24, freq='h')):
        raise ValueError('Incomplete ERA5 hourly wind')
    valid = frame['from_deg'].dropna().between(0, 360).all() and frame['speed_ms'].dropna().ge(0).all()
    if not valid:
        raise ValueError('Unexpected ERA5 wind range')
    return frame


def sectors(wind, geometry, spec):
    to = (wind['from_deg'] + 180) % 360
    active = wind['speed_ms'].ge(spec['minimum_wind_ms'])
    width = spec['direction_half_width_deg']
    target, reference = (geometry[site]['bearing_deg'] for site in ('target', 'reference'))
    return pd.DataFrame({
        'target_aligned': active & nearby(to, target, width),
        'target_downwind': active & nearby(to, target, width) & nearby(to, (reference + 180) % 360, width),
        'target_upwind': active & nearby(to, reference, width) & nearby(to, (target + 180) % 360, width),
        'usable': to.notna() & wind['speed_ms'].notna(),
    }, index=wind.index)


def subgroup(frame, period, required):
    return frame.loc[within(frame.index, period)].dropna(subset=required)


def accuracy(frame, fields):
    if frame.empty:
        return {'days': 0, 'mae': dict.fromkeys(fields), 'observed_minus_model_mean': dict.fromkeys(fields)}
    residuals = frame[fields].sub(frame['observed'], axis=0)
    return {'days': len(frame), 'mae': residuals.abs().mean().to_dict(),
            'observed_minus_model_mean': (-residuals.mean()).to_dict()}


def block_interval(frame, candidate, spec):
    if len(frame) < 14:
        return None
    delta = (frame[candidate] - frame['observed']).abs() - (frame['without'] - frame['observed']).abs()
    daily = delta.reindex(pd.date_range(delta.index.min(), delta.index.max())).to_numpy()
    options = spec['bootstrap']
    length = options['block_days']
    rng = np.random.default_rng(options['seed'])
    starts = rng.integers(len(daily) - length + 1, size=(options['replicates'], int(np.ceil(len(daily) / length))))
    samples = daily[(starts[:, :, None] + np.arange(length)).reshape(len(starts), -1)[:, :len(daily)]]
    counts = np.isfinite(samples).sum(axis=1)
    means = np.nansum(samples[counts > 0], axis=1) / counts[counts > 0]
    return np.quantile(means, [0.025, 0.975]).tolist()


def compare_daily(baseline, era, old, spec):
    days = baseline[['observed', 'without']].copy()
    totals = era[['usable', 'target_aligned']].resample('D').sum()
    days['aligned_hours'] = totals['target_aligned']
    days['wind_hours'] = totals['usable']
    days['fraction'] = (days['aligned_hours'] / days['wind_hours']).where(
        days['wind_hours'] >= spec['minimum_full_day_wind_hours'])
    early = subgroup(days, old['applied_fit'], ['observed', 'without', 'fraction'])
    ratio = early['fraction'].to_numpy()
    slope = min(0.0, float(np.dot(early['observed'] - early['without'], ratio) / np.dot(ratio, ratio)))
    fixed = float((early['observed'] - early['without']).mean())
    days['fixed'] = (days['without'] + fixed).clip(lower=0)
    days['wind_adjusted'] = (days['without'] + slope * days['fraction']).clip(lower=0)
    fields = ['without', 'fixed', 'wind_adjusted']
    test = subgroup(days, old['applied_holdout'], ['observed', *fields])
    placebo = subgroup(days, old['baseline_holdout'], ['observed', *fields])
    diagnostics = {}
    for name, subset in [('calibration', early), ('may', test.loc['2018-05']), ('june', test.loc['2018-06'])]:
        residual = subset['observed'] - subset['without']
        diagnostics[name] = {'days': len(subset), 'mean_observed_minus_without': residual.mean(),
                             'days_observed_at_or_above_without': int(residual.ge(0).sum()),
                             'mean_aligned_hours': float(subset['aligned_hours'].mean())}
    daily_loss = test[fields].sub(test['observed'], axis=0).abs()
    ranked = (daily_loss['fixed'] - daily_loss['without']).sort_values(ascending=False, kind='stable')
    return {'early_days': len(early), 'fixed_shift': fixed, 'wind_full_exposure_shift': slope,
            'holdout': accuracy(test, fields), 'placebo': accuracy(placebo, fields),
            'holdout_improvement_interval': block_interval(test, 'wind_adjusted', spec),
            'diagnostics': diagnostics, 'holdout_fixed_worsened_days': int(ranked.gt(0).sum()),
            'holdout_fixed_improved_days': int(ranked.lt(0).sum())}, days


def compare_pairs(air, met, old, spec, engine):
    same_clock = air.join(met, how='inner').dropna(subset=['target', 'reference'])
    output = {}
    ledgers = []
    for exposure in ('target_downwind', 'target_upwind'):
        paired = same_clock.loc[same_clock[exposure], ['target', 'reference']].resample('D').agg(['mean', 'count'])
        days = pd.DataFrame({'observed': paired['target']['mean'], 'upstream_or_reverse_site': paired['reference']['mean'],
                             'slots': paired['target']['count']})
        days = days.loc[days['slots'] >= spec['paired_min_slots'][engine]].copy()
        gap = days['observed'] - days['upstream_or_reverse_site']
        fit = (within(days.index, old['baseline_fit'][0]) | within(days.index, old['baseline_fit'][1]))
        early = within(days.index, old['applied_fit'])
        normal_gap = float(gap[fit].mean()) if int(fit.sum()) >= 7 else None
        days['without'] = np.nan if normal_gap is None else (days['upstream_or_reverse_site'] + normal_gap).clip(lower=0)
        early_residual = (float((days.loc[early, 'observed'] - days.loc[early, 'without']).mean())
                          if normal_gap is not None and int(early.sum()) >= 7 else None)
        shift = 0.0 if exposure == 'target_upwind' else (min(0.0, early_residual) if early_residual is not None else None)
        days['adjusted'] = np.nan if shift is None else (days['without'] + shift).clip(lower=0)
        metrics = {}
        for name, period in [('holdout', old['applied_holdout']), ('placebo', old['baseline_holdout'])]:
            subset = days.loc[within(days.index, period)]
            scored = subset.dropna(subset=['without', 'adjusted'])
            metrics[name] = {**accuracy(scored, ['without', 'adjusted']), 'matched_days': len(subset),
                             'matched_slots': int(subset['slots'].sum()), 'mean_target_minus_reference':
                             float((subset['observed'] - subset['upstream_or_reverse_site']).mean()) if len(subset) else None}
        output[exposure] = {
            'normal_days': int(fit.sum()), 'early_days': int(early.sum()), 'normal_gap': normal_gap,
            'early_residual': early_residual, 'shift_used': shift, **metrics,
            'holdout_error_change_interval': block_interval(
                subgroup(days, old['applied_holdout'], ['observed', 'without', 'adjusted']), 'adjusted', spec),
        }
        ledgers.append(days.assign(wind_source=engine, exposure=exposure))
    return output, pd.concat(ledgers)


def build(air_path, era_path, isd_paths, destination):
    protocol = (ROOT / 'wind-protocol.json').read_bytes().replace(b'\r\n', b'\n')
    spec = json.loads(protocol)
    old = json.loads((ROOT / 'protocol.json').read_bytes())
    raw = pd.read_csv(ROOT / 'inputs.csv', index_col='date', parse_dates=['date'])
    _, baseline = estimate(raw, old)
    air = read_air(air_path, spec)
    station = air['target'].resample('D').agg(['mean', 'count'])
    observed = station['mean'].where(station['count'] >= old['minimum_observed_hours'])
    if not np.allclose(observed.reindex(baseline.index), baseline['observed'], rtol=0, atol=1e-7, equal_nan=True):
        raise ValueError('The national archive and the original Boryeong station export disagree on daily PM2.5')
    winds = {'isd': read_isd(isd_paths), 'era5': read_era5(era_path)}
    geometry = {}
    for site in ('target', 'reference'):
        bearing, distance = bearing_distance(spec['plant'], spec[site])
        geometry[site] = {'bearing_deg': bearing, 'distance_km': distance}
    aligned = {engine: sectors(wind, geometry, spec) for engine, wind in winds.items()}
    era_summary, daily = compare_daily(baseline, aligned['era5'], old, spec)
    pair_results, pair_ledgers = {}, []
    for engine, wind in aligned.items():
        pair_results[engine], pairs = compare_pairs(air, wind, old, spec, engine)
        pair_ledgers.append(pairs)
    common = aligned['isd'].loc[aligned['isd']['usable']].join(aligned['era5'], how='inner', lsuffix='_obs', rsuffix='_era')
    quality = {'air_observed_hours': air.count().to_dict(), 'isd_synoptic_records': len(winds['isd']),
               'isd_valid_direction_speed': int(aligned['isd']['usable'].sum()), 'common_valid_slots': len(common),
               'era5_direction_agreement_on_isd_target_slots': float(
                   common.loc[common['target_aligned_obs'], 'target_aligned_era'].mean())}
    dest = Path(destination)
    dest.mkdir(parents=True, exist_ok=True)

    def write_ledger(data, filename):
        ledger = data.to_csv(index_label='date', lineterminator='\n', float_format='%.8f').encode('utf-8')
        (dest / filename).write_bytes(ledger)
        return sha256(ledger).hexdigest()
    output = {
        'version': spec['version'], 'protocol_sha256': sha256(protocol).hexdigest(),
        'source_sha256': {'airkorea_2018_zip': digest(air_path), 'era5_hourly': digest(era_path),
                          'isd': {file.name: digest(file) for file in isd_paths},
                          'original_daily_inputs': sha256((ROOT / 'inputs.csv').read_bytes().replace(b'\r\n', b'\n')).hexdigest()},
        'geometry': geometry, 'quality': quality, 'daily': era_summary, 'pairs': pair_results,
        'ledgers': {'wind-daily.csv': write_ledger(daily, 'wind-daily.csv'),
                    'wind-pairs.csv': write_ledger(pd.concat(pair_ledgers), 'wind-pairs.csv')},
    }
    (dest / 'wind-results.json').write_bytes(
        (json.dumps(output, allow_nan=False, ensure_ascii=False, indent=2) + '\n').encode('utf-8'))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('airkorea_zip', type=Path)
    parser.add_argument('era5_json', type=Path)
    parser.add_argument('isd_csv', nargs=2, type=Path, metavar=('ISD_2017', 'ISD_2018'))
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    build(args.airkorea_zip, args.era5_json, args.isd_csv, args.output)
