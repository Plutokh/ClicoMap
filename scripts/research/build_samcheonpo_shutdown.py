"""Rebuild the Samcheonpo evidence using the frozen Boryeong comparison method."""

import argparse
from hashlib import sha256
import json
from pathlib import Path

import pandas as pd

from clicomap.data_access.paths import DataPaths, REPOSITORY
from scripts.research.build_boryeong_shutdown import build_daily_inputs, digest, estimate, within
from scripts.research.build_boryeong_wind import (
    bearing_distance, compare_daily, compare_pairs, read_air, read_era5, read_isd, sectors,
)


BUNDLE = REPOSITORY / 'data/coal_shutdown/2018-03-samcheonpo'


def monthly_generation(path):
    lines = pd.read_csv(path, sep='|', encoding='utf-8-sig', skipinitialspace=True)
    lines.columns = lines.columns.str.strip()
    units = lines.loc[lines['사업소'].str.strip().eq('삼천포'), ['일자', '호기', '발전량(MWh)']]
    table = units.pivot(index='일자', columns='호기', values='발전량(MWh)').sort_index()
    if (list(table.index) != list(range(201801, 201813)) or list(table.columns) != list(range(1, 7))
            or table.isna().any().any() or table.lt(0).any().any()):
        raise ValueError('Incomplete Samcheonpo generation ledger')
    records = []
    for month, row in table.iterrows():
        records.append({'month': f'{month // 100}-{month % 100:02d}', 'unit_1_mwh': int(row[1]),
                        'unit_2_mwh': int(row[2]), 'units_3_to_6_mwh': int(row.loc[3:6].sum())})
    return records


def operator_availability(directory, spec):
    names = {'generation': '발전구분', 'emissions': '사업소'}
    audits = []
    for month in pd.period_range(*spec['policy'], freq='M'):
        entry = {'month': str(month)}
        for kind, first in names.items():
            path = directory / f'operator-{kind}-{month.month:02d}.csv'
            table = pd.read_csv(path, encoding='utf-8-sig', skipinitialspace=True)
            if table.columns[0].strip() != first:
                raise ValueError(f'Unexpected {kind} download format for {month}')
            entry[kind] = {'record_count': len(table), 'sha256': digest(path)}
        audits.append(entry)
    return audits


def write_ledger(destination, filename, data):
    contents = data.to_csv(index_label='date', float_format='%.8f', lineterminator='\n').encode('utf-8')
    (destination / filename).write_bytes(contents)
    return sha256(contents).hexdigest()


def build(air_path, monthly_path, extracts, destination, paths):
    protocol = (BUNDLE / 'protocol.json').read_bytes().replace(b'\r\n', b'\n')
    spec = json.loads(protocol)
    air = read_air(air_path, spec)
    station = air['target'].resample('D').agg(observed='mean', valid_hours='count')
    station['observed'] = station['observed'].where(station['valid_hours'] >= spec['minimum_observed_hours'])
    raw, covariate_hashes = build_daily_inputs(station, paths, spec)
    baseline, all_days = estimate(raw, spec)

    era_path = extracts / 'era5.json'
    station_code = spec['wind_station']['code']
    isd_paths = [extracts / f'isd-{station_code}-{year}.csv' for year in (2017, 2018)]
    winds = {'isd': read_isd(isd_paths, station_code), 'era5': read_era5(era_path)}
    geometry = {}
    for site in ('target', 'reference'):
        bearing, distance = bearing_distance(spec['plant'], spec[site])
        geometry[site] = {'bearing_deg': bearing, 'distance_km': distance}
    alignment = {name: sectors(wind, geometry, spec) for name, wind in winds.items()}
    daily, ledger = compare_daily(all_days, alignment['era5'], spec, spec)
    pairs, ledgers = {}, []
    for name, wind in alignment.items():
        pairs[name], pair_ledger = compare_pairs(air, wind, spec, spec, name)
        ledgers.append(pair_ledger)
    ledger['observation_hours'] = station['valid_hours']
    ledger['scheduled_shutdown'] = within(ledger.index, spec['policy'])
    # A regional reading remains useful when the operator ledger has no value for the same date.
    ledger['unit_1_daily_generation_mwh'] = float('nan')
    ledger['unit_2_daily_generation_mwh'] = float('nan')
    for pollutant in ('tsp', 'sox', 'nox'):
        ledger[f'daily_stack_{pollutant}_kg'] = float('nan')

    destination.mkdir(parents=True, exist_ok=True)
    report = {
        'version': spec['version'], 'protocol_sha256': sha256(protocol).hexdigest(),
        'hashes': {'airkorea_2018_zip': digest(air_path), 'generation_monthly': digest(monthly_path),
                   'hourly_era5': digest(era_path), 'isd': {path.name: digest(path) for path in isd_paths},
                   **covariate_hashes},
        'operation': {'monthly': monthly_generation(monthly_path), 'operator_availability': operator_availability(extracts, spec)},
        'geometry': geometry, 'air_observation_hours': {site: int(count) for site, count in air.count().items()},
        'valid_isd_slots': int(alignment['isd']['usable'].sum()),
        'baseline_fit_days': baseline['fit_days'], 'baseline_coefficients': baseline['coefficients']['without'],
        'baseline_heldout_scores': baseline['evaluation']['baseline'],
        'daily': daily, 'pairs': pairs,
        'ledgers': {'inputs.csv': write_ledger(destination, 'inputs.csv', raw),
                    'daily.csv': write_ledger(destination, 'daily.csv', ledger),
                    'pairs.csv': write_ledger(destination, 'pairs.csv', pd.concat(ledgers))},
    }
    (destination / 'results.json').write_bytes(
        (json.dumps(report, ensure_ascii=False, allow_nan=False, indent=2) + '\n').encode('utf-8'))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('airkorea_zip', type=Path)
    parser.add_argument('monthly_csv', type=Path)
    parser.add_argument('extracts_folder', type=Path)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    build(args.airkorea_zip, args.monthly_csv, args.extracts_folder, args.output, DataPaths.from_environment())
