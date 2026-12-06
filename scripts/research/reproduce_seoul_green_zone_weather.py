"""Match Seoul's historical comparison days on public reanalysis weather."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
from statistics import fmean

import numpy as np
import pandas as pd
from scipy.optimize import linear_sum_assignment


ROOT = Path(__file__).resolve().parents[2]
YEARS = (2018, 2019)
PHASES = ('placebo', 'before', 'after')
ERA5 = 'CDS/reanalysis-era5-single-levels'


def load_weather(path, dates, districts, features):
    columns = ['sgg_code', 'date', 'timezone', 'valid_hours', 'source', 'source_sha256',
               'quality_flag', 'is_interpolated', *features]
    frame = pd.read_parquet(path, columns=columns)
    frame = frame.loc[frame.sgg_code.isin(districts) & frame.date.isin(pd.to_datetime(dates))].copy()
    frame['date'] = frame.date.dt.strftime('%Y-%m-%d')
    valid = (frame.timezone.eq('Asia/Seoul') & frame.valid_hours.eq(24) & frame.source.eq(ERA5)
             & frame.quality_flag.eq('reanalysis') & frame.is_interpolated.eq(False)
             & np.isfinite(frame[list(features)]).all(axis=1))
    frame = frame.loc[valid]
    if frame.duplicated(['sgg_code', 'date']).any():
        raise ValueError('Expected at most one weather record per district and date')
    grouped = frame.groupby('date')
    complete = grouped.size().eq(len(districts))
    weather = grouped[list(features)].mean().loc[complete].sort_index()
    raw_digests = sorted(frame.loc[frame.date.isin(weather.index), 'source_sha256'].dropna().unique())
    return weather, raw_digests


def match(first, last, caliper):
    distance = np.sqrt(np.mean((first.to_numpy()[:, None, :] - last.to_numpy()[None, :, :])**2, axis=2))
    # A dummy assignment costs more than changing every feasible pair distance.
    penalty = (len(first) + 1) * (1 + caliper)
    costs = np.hstack([np.where(distance <= caliper, distance, 3 * penalty),
                       np.full((len(first), len(first)), penalty)])
    left, right = linear_sum_assignment(costs)
    return [(first.index[i], last.index[j], float(distance[i, j])) for i, j in zip(left, right) if j < len(last)]


def matching_days(daily, weather, protocol):
    features = protocol['features']
    transformed = weather.copy()
    for name, transform in features.items():
        if transform == 'log1p':
            if transformed[name].lt(0).any():
                raise ValueError(f'Negative weather feature: {name}')
            transformed[name] = np.log1p(transformed[name])
        elif transform != 'identity':
            raise ValueError(f'Unknown weather feature transform: {transform}')
    date_phase = {row['date']: row['phase'] for row in daily}
    phase = pd.Series(date_phase).reindex(transformed.index)
    scale = transformed.loc[phase.isin(['placebo', 'before'])].std(ddof=0)
    if not (np.isfinite(scale) & scale.gt(0)).all():
        raise ValueError('Each matching feature needs variable, finite pre-period observations')
    scaled = transformed / scale
    year = scaled.index.str[:4].astype(int)
    weekend = pd.to_datetime(scaled.index).weekday >= 5
    pairs, diagnostics = {}, {}
    for key in PHASES:
        first, last = (scaled.loc[phase.eq(key) & (year == y)] for y in YEARS)
        selected = []
        for is_weekend in (False, True):
            in_phase = phase.eq(key) & (weekend == is_weekend)
            selected.extend(match(scaled.loc[in_phase & (year == YEARS[0])],
                                  scaled.loc[in_phase & (year == YEARS[1])], protocol['caliper_rms_sd']))
        pairs[key] = [dict(date_2018=a, date_2019=b, distance=distance) for a, b, distance in sorted(selected)]
        matched_first, matched_last = zip(*[(a, b) for a, b, _ in selected]) if selected else ([], [])
        before = last.mean() - first.mean()
        after = scaled.loc[list(matched_last)].mean() - scaled.loc[list(matched_first)].mean()
        diagnostics[key] = dict(available_2018=len(first), available_2019=len(last), pairs=len(selected),
                                mean_distance=fmean(distance for _, _, distance in selected) if selected else None,
                                imbalance={name: dict(eligible=float(before[name]) if np.isfinite(before[name]) else None,
                                                      matched=float(after[name]) if np.isfinite(after[name]) else None)
                                           for name in features})
    return pairs, diagnostics, scale.to_dict()


def contrast(daily, pairs, outcome, reference, early, late, minimum):
    groups = (f'{outcome}_center', f'{outcome}_{reference}')
    by_phase = {phase: [pair for pair in pairs[phase] if all(
        daily[pair[f'date_{year}']][group] is not None for year in YEARS for group in groups)]
        for phase in (early, late)}
    before, after = len(by_phase[early]), len(by_phase[late])
    result = dict(status='insufficient_days', net=None, before_days=before, after_days=after)
    if min(before, after) < minimum:
        return result
    differences = {}
    for year in YEARS:
        changes = []
        for group in groups:
            start, end = (fmean(daily[pair[f'date_{year}']][group] for pair in by_phase[phase])
                          for phase in (early, late))
            changes.append(100 * (end / start - 1) if outcome.startswith('traffic') else end - start)
        differences[year] = changes[0] - changes[1]
    return dict(result, status='available', net=differences[2019] - differences[2018])


def build(protocol_path, observations_path, weather_path):
    protocol = json.loads(protocol_path.read_text(encoding='utf-8'))
    observations = json.loads(observations_path.read_text(encoding='utf-8'))
    daily = {row['date']: row for row in observations['daily']}
    weather, raw_digests = load_weather(weather_path, list(daily), protocol['districts'], protocol['features'])
    pairs, diagnostics, scale = matching_days(observations['daily'], weather, protocol)
    metrics = {}
    for outcome, references in observations['metrics'].items():
        metrics[outcome] = {}
        for reference in references:
            minimum = protocol['minimum_pairs_per_phase']
            metrics[outcome][reference] = dict(
                main=contrast(daily, pairs, outcome, reference, 'before', 'after', minimum),
                placebo=contrast(daily, pairs, outcome, reference, 'placebo', 'before', minimum))
    weather_rows = {day: {feature: float(value) for feature, value in row.items()}
                    for day, row in weather.iterrows()}
    return dict(protocol=protocol, protocol_sha256=sha256(protocol_path.read_text(encoding='utf-8').encode()).hexdigest(),
                observations_sha256=sha256(observations_path.read_text(encoding='utf-8').encode()).hexdigest(),
                weather_source=ERA5, weather_file_sha256=sha256(weather_path.read_bytes()).hexdigest(),
                weather_raw_sha256=raw_digests, scales=scale, diagnostics=diagnostics,
                pairs=pairs, weather=weather_rows, metrics=metrics)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--protocol', type=Path, default=ROOT/'data/policy_process_validation/seoul-green-zone-weather-protocol.json')
    parser.add_argument('--observations', type=Path, default=ROOT/'clicomap/data/static/seoul_green_zone_daily.json')
    parser.add_argument('--weather', type=Path, default=ROOT/'clicomap/data/processed/weather_sgg_daily.parquet')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    result = build(args.protocol, args.observations, args.weather)
    with args.output.open('x', encoding='utf-8', newline='\n') as stream:
        stream.write(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False)+'\n')
    print('Weather pairs:', {phase: row['pairs'] for phase, row in result['diagnostics'].items()})
    for outcome, references in result['metrics'].items():
        print(outcome, references)


if __name__ == '__main__':
    main()
