"""Join frozen TOPIS and AirKorea data for the predeclared Seoul enforcement comparison."""
from hashlib import sha256
from itertools import zip_longest
import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd


ROOT = Path(__file__).resolve().parents[2]
HOURS = [f'{hour}시' for hour in range(24)]
TRAFFIC = ('traffic', 'traffic_hours', 'traffic_other_hours')


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def traffic(path, month):
    year, number = map(int, month.split('-'))
    sheet = f'{year}년 {number}월'
    data = pd.read_excel(path, sheet_name=sheet, engine='calamine')
    if list(data.columns) != ['일자', '요일', '지점명', '지점번호', '방향', '구분', *HOURS]:
        raise ValueError('TOPIS hourly schema changed')
    data = data.loc[data['일자'].notna()].copy()
    days = pd.to_datetime(data['일자'].astype('int64').astype(str), format='%Y%m%d').dt.strftime('%Y-%m-%d')
    values = data[HOURS].apply(pd.to_numeric)
    if not days.str.startswith(month).all() or ((values.lt(0) | values.mod(1).ne(0)) & values.notna()).any().any():
        raise ValueError('Invalid TOPIS date or hourly count')
    sums = values.sum(axis=1, min_count=24)
    rows = pd.DataFrame(dict(date=days, code=data['지점번호'], name=data['지점명'], direction=data['방향'],
                             movement=data['구분'], traffic=sums.where(sums.gt(0))))
    rows['traffic_hours'] = values[HOURS[6:21]].sum(axis=1).where(rows.traffic.notna())
    rows['traffic_other_hours'] = rows.traffic-rows.traffic_hours
    if rows.duplicated(['date', 'code', 'direction', 'movement']).any():
        raise ValueError('Duplicate TOPIS station-direction date')
    return rows


def traffic_groups(frame, prefixes, timeline):
    def paired_dates(dates):
        return {day[5:] for day in dates if day[:4] == '2018'} & {day[5:] for day in dates if day[:4] == '2019'}

    windows = [set(days.month_day) for _, days in timeline.groupby('phase')]
    common = paired_dates(timeline.index)
    candidates, selected = {}, {group: [] for group in prefixes}
    for group, prefix in prefixes.items():
        entries = []
        for code, site in frame.loc[frame.code.str.startswith(prefix, na=False) & frame.date.isin(timeline.index)].groupby('code'):
            if site.name.nunique() != 1 or site[['direction', 'movement']].drop_duplicates().shape[0] != 2:
                continue
            daily = site.groupby('date')[list(TRAFFIC)]
            if not daily.size().eq(2).all():
                continue
            counts = daily.sum(min_count=2).dropna()
            paired = paired_dates(counts.index)
            minimum = min(len(paired & dates) for dates in windows)
            if minimum >= 21:
                entries.append((minimum, len(paired), code, site.name.iloc[0], counts, paired))
        candidates[group] = sorted(entries, key=lambda item: (-item[0], -item[1], item[2]))
    for peers in zip_longest(*candidates.values()):
        for group, entry in zip(candidates, peers, strict=True):
            if entry is None:
                continue
            _, _, code, name, counts, paired = entry
            next_days = common & paired
            if min(len(next_days & dates) for dates in windows) >= 21:
                selected[group].append((code, name, counts))
                common = next_days
    if any(not items for items in selected.values()):
        raise ValueError('No coverage-matched comparable traffic detectors')
    for group, sites in selected.items():
        for measure in TRAFFIC:
            columns = [counts[measure] for _, _, counts in sites]
            timeline[f'{measure}_{group}'] = pd.concat(columns, axis=1).mean(axis=1, skipna=False)
    return {group: [dict(code=code, name=name) for code, name, _ in sites] for group, sites in selected.items()}


def air(path, month, stations):
    columns = ['망', '측정소코드', '측정소명', '주소', '측정일시', 'NO2', 'PM25']
    rows = pd.read_excel(path, engine='calamine', usecols=columns)
    rows['code'] = pd.to_numeric(rows['측정소코드']).astype('Int64').astype(str)
    rows = rows.loc[rows.code.isin(stations)].copy()
    if not rows['망'].eq('도시대기').all() or set(rows.code) != set(stations):
        raise ValueError('Expected fixed urban background stations')
    time = rows['측정일시'].astype('int64').astype(str)
    rows['date'] = pd.to_datetime(time.str[:8], format='%Y%m%d').dt.strftime('%Y-%m-%d')
    hours = time.str[8:].astype(int)
    if (not hours.between(1, 24).all() or not rows.date.str.startswith(month).all()
            or rows.assign(hour=hours).duplicated(['code', 'date', 'hour']).any()):
        raise ValueError('AirKorea hour must be a unique KST 01–24 record')
    for pollutant in ('NO2', 'PM25'):
        rows[pollutant] = pd.to_numeric(rows[pollutant])
        if (rows[pollutant].dropna().lt(0) | ~np.isfinite(rows[pollutant].dropna())).any():
            raise ValueError('Invalid concentration')
    rows['NO2'] *= 1000
    daily = rows.groupby(['date', 'code'])[['NO2', 'PM25']].agg(['mean', 'count'])
    station_meta = rows[['code', '측정소명', '주소']].drop_duplicates()
    return daily, station_meta


def air_group(frame, stations, pollutant):
    series = frame[pollutant]['mean'].where(frame[pollutant]['count'].ge(18)).unstack('code')
    return series[stations].mean(axis=1, skipna=False)


def comparison(rows, groups, early, late, relative):
    first = rows.loc[rows.phase.eq(early)].pivot(index='month_day', columns='year', values=groups).dropna()
    last = rows.loc[rows.phase.eq(late)].pivot(index='month_day', columns='year', values=groups).dropna()
    if min(len(first), len(last)) < 21:
        return dict(status='insufficient_days', before_days=len(first), after_days=len(last), years={}, net=None)
    values = {}
    for year in (2018, 2019):
        means = {group: [first[group][year].mean(), last[group][year].mean()] for group in groups}
        changes = {group: (100*(end/start-1) if relative else end-start) for group, (start, end) in means.items()}
        values[str(year)] = dict(means=means, changes=changes,
                                 differential=changes[groups[0]]-changes[groups[1]])
    return dict(status='available', before_days=len(first), after_days=len(last), years=values,
                net=values['2019']['differential']-values['2018']['differential'])


def build(protocol_path, raw):
    protocol = json.loads(protocol_path.read_text(encoding='utf-8'))
    receipt = json.loads((raw/'sources.json').read_text(encoding='utf-8'))
    months = [f'{year}-{month:02}' for year in (2018, 2019) for month in protocol['months']]
    by_month = {row['observation_month']:row for row in receipt}
    timeline = []
    for year in (2018, 2019):
        for phase, (start, end) in protocol['windows'].items():
            timeline.extend(dict(date=str(day.date()), year=year, phase=phase, month_day=day.strftime('%m-%d'))
                            for day in pd.date_range(f'{year}-{start}', f'{year}-{end}'))
    timeline = pd.DataFrame(timeline).set_index('date')
    stations = [code for group in protocol['air_groups'].values() for code in group]
    traffic_data, air_data, air_sites, sources = [], [], [], []
    for month in months:
        record = by_month[month]
        path = raw/f'topis_{month.replace("-", "")}.xlsx'
        if path.stat().st_size != record['bytes'] or digest(path) != record['sha256']:
            raise ValueError(f'TOPIS receipt mismatch for {month}')
        traffic_data.append(traffic(path, month))
        year, number = map(int, month.split('-'))
        path = ROOT/'airkorea'/str(year)/f'{year}년 {number}월.xlsx'
        frame, metadata = air(path, month, stations)
        air_data.append(frame)
        air_sites.append(metadata)
        sources.append(dict(month=month, topis=record, airkorea=dict(path=path.relative_to(ROOT).as_posix(),
                            sha256=digest(path), bytes=path.stat().st_size, acquisition='existing official monthly archive')))
    if not pd.concat(air_sites).drop_duplicates().code.is_unique:
        raise ValueError('Air monitor address or name changed')
    data = pd.concat(traffic_data, ignore_index=True)
    covered = pd.concat(air_data).sort_index()
    selected = traffic_groups(data, protocol['traffic_groups'], timeline)
    for group, codes in protocol['air_groups'].items():
        for pollutant in ('NO2', 'PM25'):
            timeline[f'{pollutant.lower()}_{group}'] = air_group(covered, codes, pollutant)
    metrics = {}
    for name in (*TRAFFIC, 'no2', 'pm25'):
        references = ('reference',) if name in TRAFFIC else ('reference', 'neighbors')
        metrics[name] = {}
        for reference in references:
            groups = [f'{name}_center', f'{name}_{reference}']
            metrics[name][reference] = dict(main=comparison(timeline, groups, 'before', 'after', name in TRAFFIC),
                 placebo=comparison(timeline, groups, 'placebo', 'before', name in TRAFFIC))
    rows = timeline.reset_index().astype(object).where(pd.notna(timeline.reset_index()), None).to_dict('records')
    return dict(protocol=protocol, protocol_sha256=sha256(protocol_path.read_text(encoding='utf-8').encode()).hexdigest(),
                sources=sources, traffic_sites=selected,
                air_sites=pd.concat(air_sites).drop_duplicates().to_dict('records'), metrics=metrics, daily=rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--traffic-dir', type=Path, required=True)
    parser.add_argument('--protocol', type=Path, default=ROOT/'data/policy_process_validation/seoul-green-zone-protocol.json')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    result = build(args.protocol, args.traffic_dir)
    with args.output.open('x', encoding='utf-8', newline='\n') as stream:
        stream.write(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False)+'\n')
    print('Stations:', {key:len(value) for key,value in result['traffic_sites'].items()})
    for outcome, references in result['metrics'].items():
        print(outcome, {key: (value['main']['net'], value['placebo']['net']) for key,value in references.items()})


if __name__ == '__main__':
    main()
