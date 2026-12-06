"""Summarize station-hours on a common set of valid calendar dates."""

from math import fsum


def common_daily(records, sites, pollutants, minimum_hours):
    by_date = {}
    for row in records:
        stations = by_date.setdefault(row['date'], {})
        if row['code'] in stations:
            raise ValueError('측정소와 날짜가 중복됩니다.')
        stations[row['code']] = row
    output = []
    for day, stations in sorted(by_date.items()):
        stats = {}
        for code, name in sites.items():
            if code not in stations:
                raise ValueError('같은 날짜 범위의 측정소 원장을 확인해 주세요.')
            row = stations[code]
            stats[name] = {key: {**row[key], 'mean': row[key]['total'] / row[key]['hours']
                                if row[key]['hours'] >= minimum_hours else None}
                           for key in pollutants}
        pairs = {}
        for key in pollutants:
            values = [stats[name][key]['mean'] for name in sites.values()]
            pairs[key] = None if None in values else fsum(values) / len(sites)
        output.append(dict(date=day, stations=stats, pairs=pairs))
    return output


def common_totals(daily, pollutants):
    totals = {}
    for key in pollutants:
        pairs = [row['pairs'][key] for row in daily if row['pairs'][key] is not None]
        total = fsum(pairs)
        totals[key] = dict(days=len(pairs), sum=total, mean=total / len(pairs) if pairs else None)
    return totals
