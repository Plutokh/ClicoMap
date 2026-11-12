"""Link threshold notices, recorded completions and public road measurements."""
import argparse
from hashlib import sha256
import json
from pathlib import Path

import pandas as pd


WINDOW_DAYS = 90
CUTOFF = pd.Timestamp('2026-10-01 23:59')
REGION_ROAD = ['province', 'district', 'road']


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def clocks(values):
    return pd.to_datetime(values.where(values.str.contains(':', na=False)), format='%Y-%m-%d %H:%M')


def load(source_dir):
    reports = []
    for quarter in ('q1', 'q2', 'q3'):
        notices = pd.read_csv(source_dir/f'{quarter}-notices.csv', dtype=str)
        original = digest(source_dir/f'2026-{quarter}-actions.pdf')
        if (notices.empty or not notices.source_sha256.eq(original).all()
                or not notices.quarter.eq(quarter).all() or notices.notice.duplicated().any()):
            raise ValueError(f'{quarter}: notice extraction does not identify its original report')
        reports.append(notices)
    notices = pd.concat(reports, ignore_index=True)
    notices['alert'] = clocks(notices.alert_at)
    notices['complete'] = clocks(notices.completed_at)
    notices['pm10'] = pd.to_numeric(notices.pm10)
    observations = pd.read_csv(source_dir/'observations.csv', dtype=str)
    observations['stamp'] = pd.to_datetime(observations.date+' '+observations.time, format='%Y-%m-%d %H:%M', errors='coerce')
    observations['km'] = pd.to_numeric(observations.km, errors='coerce')
    observations['pm10'] = pd.to_numeric(observations.pm10, errors='coerce')
    observations = observations.loc[observations.stamp.notna() & observations.stamp.le(CUTOFF)]
    if notices.alert.isna().any() or not notices.alert.dt.strftime('%Y-%m-%d').eq(notices.measured_date).all():
        raise ValueError('Alert and public measurement dates differ')
    return notices, observations


def match_action(row, observations, notices):
    out = {key: row[key] for key in ('quarter', 'notice', *REGION_ROAD, 'measured_date', 'pm10',
                                     'alert_at', 'planned_at', 'completed_at', 'page', 'source_sha256')}
    if pd.isna(row.completed_at):
        return dict(out, status='completion_unregistered')
    if pd.isna(row.complete):
        return dict(out, status='completion_date_only')
    if row.complete < row.alert:
        return dict(out, status='completion_before_alert')
    out['registration_lag_hours'] = (row.complete-row.alert).total_seconds()/3600
    end = row.complete+pd.Timedelta(days=WINDOW_DAYS)
    if end > CUTOFF:
        return dict(out, status='followup_window_incomplete')

    road = observations.loc[observations.province.eq(row.province) & observations.road.eq(row.road)]
    same_value = road.loc[road.date.eq(row.measured_date) & road.pm10.eq(row.pm10) & road.stamp.le(row.alert)]
    eligible = same_value.loc[same_value.district.eq(row.district)]
    if len(eligible) != 1:
        status = 'before_ambiguous' if len(eligible)>1 else 'before_district_mismatch' if len(same_value) else 'before_not_found'
        return dict(out, status=status)
    before = eligible.iloc[0]
    if pd.isna(before.start) or pd.isna(before.end) or pd.isna(before.km) or before.km <= 0:
        return dict(out, status='before_segment_unavailable')
    out.update(before_at=str(before.stamp), before_km=before.km, before_temperature=before.temp,
               before_humidity=before.humidity, start=before.start, end=before.end)
    repeats = road.loc[road.district.eq(row.district) & road.start.eq(before.start) & road.end.eq(before.end)
                       & road.stamp.gt(row.complete) & road.stamp.le(end) & road.pm10.notna()]
    tolerance = max(.02, before.km*.01)
    matches = repeats.loc[repeats.km.sub(before.km).abs().le(tolerance+1e-9)]
    if not len(matches):
        return dict(out, status='repeat_distance_changed' if len(repeats) else 'repeat_not_found')
    first = matches.loc[matches.stamp.eq(matches.stamp.min())]
    if len(first) != 1:
        return dict(out, status='repeat_ambiguous')
    after = first.iloc[0]
    same_road = notices.loc[notices.province.eq(row.province) & notices.district.eq(row.district) & notices.road.eq(row.road)]
    later_alerts = same_road.alert.gt(row.alert) & same_road.alert.le(after.stamp)
    return dict(out, status='matched', after_at=str(after.stamp), after_km=after.km,
                after_pm10=after.pm10, difference=after.pm10-before.pm10,
                after_temperature=after.temp, after_humidity=after.humidity,
                lag_days=(after.stamp-row.complete).total_seconds()/86400,
                intervening_alerts=int(later_alerts.sum()))


def summarize(rows):
    matched = rows.loc[rows.status.eq('matched')]
    lag = rows.registration_lag_hours.dropna()
    return dict(entries=len(rows), registered=int(rows.completed_at.notna().sum()),
                timed=int(len(lag)), within_24h=int(lag.le(24).sum()),
                median_registration_hours=float(lag.median()) if len(lag) else None,
                matched=len(matched), status={k:int(v) for k,v in rows.status.value_counts().items()},
                provinces=rows.province.nunique(),
                median_repeat_days=float(matched.lag_days.median()) if len(matched) else None,
                intervening_alerts=int(matched.intervening_alerts.gt(0).sum()),
                increases=int(matched.difference.gt(0).sum()), decreases=int(matched.difference.lt(0).sum()))


def run(source_dir, output_dir):
    notices, observations = load(source_dir)
    events = [match_action(row, observations, notices)
              for _, row in notices.loc[notices.quarter.isin(['q1', 'q2'])].iterrows()]
    ledger = pd.DataFrame(events)
    for key in ('after_at', 'after_pm10', 'lag_days', 'intervening_alerts', 'difference', 'registration_lag_hours'):
        if key not in ledger:
            ledger[key] = None
    output_dir.mkdir(parents=True, exist_ok=True)
    ledger.to_csv(output_dir/'matched-actions.csv', index=False, lineterminator='\n')
    protocol = source_dir/'match-protocol.json'
    report = dict(protocol=json.loads(protocol.read_bytes()),
                  protocol_sha256=digest(protocol), observations=len(observations),
                  sources={f.name:digest(f) for f in (source_dir/'observations.csv', source_dir/'observation-sources.json',
                                                     *sorted(source_dir.glob('q?-notices.csv')),
                                                     *sorted(source_dir.glob('2026-q?-actions.pdf')))},
                  total=summarize(ledger), by_quarter={q:summarize(d) for q,d in ledger.groupby('quarter')},
                  ledger_sha256=digest(output_dir/'matched-actions.csv'))
    (output_dir/'action-match-results.json').write_text(
        json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False)+'\n', encoding='utf-8', newline='\n')
    print(json.dumps(dict(total=report['total'], by_quarter=report['by_quarter']), ensure_ascii=False, indent=2))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source-dir', required=True, type=Path)
    parser.add_argument('--output-dir', required=True, type=Path)
    args = parser.parse_args()
    run(args.source_dir, args.output_dir)
