"""Compare monitor observations over paired days and stratify by archived wind."""

from datetime import date, timedelta
from math import atan2, degrees, fsum, hypot


GROUPS = {'coastal': ('해안 산업 인접', '534421', '534433'),
          'inland': ('도심·내륙 비교', '534422', '534435')}
CITIES = {'44210': '서산', '44270': '당진'}
DIRECTIONS = {'북풍': 0, '북동풍': 45, '동풍': 90, '남동풍': 135,
              '남풍': 180, '남서풍': 225, '서풍': 270, '북서풍': 315}
LABELS = dict(city_seosan='관측 비교 지역 · 서산', city_dangjin='관측 비교 지역 · 당진', period='비교 기간',
              season='사용자가 부른 시기', group='비교 측정소', wind='제외할 바람', wind_city='바람 기준 지역',
              intent='확인할 내용', filter_intent='바람 조건 적용')
MIN_HOURS, HALF_WIDTH, MIN_WIND = 18, 45, .5


def station_day(values):
    if values is None:
        return dict(total=None, hours=0, reported=0, start_row=None, end_row=None, mean=None)
    total, hours, reported, start_row, end_row = values
    return dict(total=total, hours=hours, reported=reported, start_row=start_row, end_row=end_row,
                mean=total/hours if hours >= MIN_HOURS else None)


def wind_day(values):
    if values is None:
        return dict(hours=0, u=None, v=None, speed=None, from_deg=None)
    u, v, count = values
    if count != 24:
        return dict(hours=count, u=None, v=None, speed=None, from_deg=None)
    u, v = u/count, v/count
    speed = hypot(u, v)
    return dict(hours=count, u=u, v=v, speed=speed, from_deg=degrees(atan2(-u, -v)) % 360 if speed >= MIN_WIND else None)


def _average(rows):
    n = len(rows)
    totals = [fsum(row['stations'][side]['mean'] for row in rows) for side in ('seosan','dangjin')]
    means = [value/n if n else None for value in totals]
    return dict(days=n, totals=totals, seosan=means[0], dangjin=means[1], gap=means[1]-means[0] if n else None)


def _group(archive, stamps, group, excluded, wind_city):
    _, seosan, dangjin = GROUPS[group]
    rows = []
    for stamp in stamps:
        raw = archive['daily'].get(stamp, {})
        stations = dict(seosan=station_day(raw.get(seosan)), dangjin=station_day(raw.get(dangjin)))
        wind = wind_day(archive['wind'].get(stamp, {}).get(wind_city))
        offset = None if wind['from_deg'] is None or excluded is None else abs((wind['from_deg']-excluded+180)%360-180)
        paired = all(site['mean'] is not None for site in stations.values())
        rows.append(dict(date=stamp, stations=stations, wind=wind, paired=paired, offset=offset,
                         excluded=None if offset is None else offset <= HALF_WIDTH,
                         gap=stations['dangjin']['mean']-stations['seosan']['mean'] if paired else None))
    paired = [row for row in rows if row['paired']]
    comparable = [row for row in paired if row['wind']['from_deg'] is not None]
    remaining = [row for row in comparable if row['excluded'] is False]
    overall, before, after = _average(paired), _average(comparable), _average(remaining)
    change = None if after['gap'] is None else after['gap']-before['gap']
    return dict(rows=rows, overall=overall, before=before, after=after, change=change,
                excluded=sum(row['excluded'] is True for row in comparable), unknown=len(paired)-len(comparable))


def assess(fields, archive):
    period = fields.get('period')
    wind_city = fields.get('wind_city','44210')
    selected = fields.get('group','both')
    direction = fields.get('wind')
    if selected not in ('both',*GROUPS) or wind_city not in CITIES or direction not in (None, *DIRECTIONS):
        raise ValueError('비교할 측정소와 바람 기준을 확인해 주세요.')
    excluded = DIRECTIONS.get(direction)
    stamps = []
    if period is not None:
        start,end = (date.fromisoformat(value) for value in period)
        days = (end-start).days+1
        if not 1 <= days <= 366:
            raise ValueError('비교 기간은 날짜 순서대로 1~366일 범위로 알려주세요.')
        stamps = [(start+timedelta(days=offset)).isoformat() for offset in range(days)]
    work = {group: _group(archive, stamps, group, excluded, wind_city)
            for group in (GROUPS if selected == 'both' else (selected,))}
    return dict(groups=work, period=period, days=len(stamps), pm_days=sum(stamp in archive['daily'] for stamp in stamps),
                wind_days=sum(archive['wind'].get(stamp, {}).get(wind_city, [0,0,0])[2]==24 for stamp in stamps),
                wind_city=wind_city, excluded_direction=direction)
