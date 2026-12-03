"""Compare dated station observations around the April 2023 Gangneung fire."""

from copy import deepcopy
from datetime import date, datetime, time, timedelta
from hashlib import sha256
import json
from math import fsum
from pathlib import Path

from clicomap.planning.documents import fingerprint

from .worked_model import EquationValue, _n


KIND = 'gangneung_fire_review'
VERSION = 'gangneung-fire-observations-v1'
PATH = Path(__file__).resolve().parents[1] / 'data/static/gangneung_fire_observation.json'
SHA256 = '8fdf14e30da1e07e539ed95855a0bf7feda9310e358054d4f54d68407548ce8d'
EVENT = '2023-04-11'
FIRST, LAST = '2023-04-09', '2023-04-17'
START = datetime.fromisoformat('2023-04-11T08:30:00+09:00')
MAIN_END = datetime.fromisoformat('2023-04-11T16:30:00+09:00')
ARCHIVE_END = datetime.fromisoformat('2023-04-14T14:00:00+09:00')
SITES = {'632131': '주문진읍', '632132': '옥천동'}
PM = {'pm10': 'PM10', 'pm25': 'PM2.5'}
UNITS = 'µg/m³'
OVERVIEW = '산불 전후 관측'
AFTER = '두 진화 기준의 다음 이틀'
EVENING = '시간 제외 비교'
ALIGNMENT = '위성·지상 자료 시각'
EVIDENCE = '근거와 해석 범위'
NOTES = '자료·입력 기준'
WORKINGS = '수치 대입과 검산'
METHOD = ('두 지점에서 같은 시간에 관측된 값이 모두 유효하면 지점 평균을 구하고, 선택한 시간에 같은 가중치를 줍니다. '
          '한 시간 값은 종료 시각으로 읽습니다. 산불 발생·주불 진화의 경계를 걸치는 시간은 주불 구간 평균에서 제외합니다. '
          '위성 관측 시각은 UTC를 KST로 바꾸며 그 순간을 포함한 한 시간의 지상 관측과 대조합니다.')
LIMITS = [
    '북강릉의 황사 목측과 산불이 4월 11–14일에 겹칩니다. 시간대와 날짜 평균의 차이에서 연기·황사·장비 배출의 기여량을 각각 추정할 수 없습니다.',
    '위성 화점은 한 차례 통과 때 탐지한 위치입니다. 동일 시각의 행 개수를 산불 건수로 쓰거나, 인접 픽셀의 복사량을 합쳐 배출량으로 쓰지 않습니다.',
    '강릉 지상 풍향은 관측소의 순간 조건입니다. 난곡동 화점에서 각 측정소까지의 연기 경로와 도달 시각은 별도 자료가 필요합니다.',
    '분석에 포함한 지점은 도시대기 두 곳입니다. 복구장비 전환 효과에는 기종, 가동·연료 원장, 장비별 계수와 대조 조건이 필요합니다.',
]
SOURCES = (
    ('산림청 · 산불 발생·통계 종료 시각', 'https://www.forest.go.kr/kfs/images/data/down/sb_all.pdf'),
    ('강원도의회 · 4월 11일 16:30 주불 진화', 'https://council.gangwon.kr/viewer/minutes.do?mem_sch=&schwrd=&uid=1396'),
    ('기상청 북강릉 104 · 황사 목측 날짜', 'https://www.weather.go.kr/w/hazard/dust/dust-obs-days.do?type=2&stnId=104&year=2023'),
    ('에어코리아 · 시간 농도', 'https://airkorea.or.kr/web/last_amb_hour_data?pMENU_NO=123'),
    ('NASA FIRMS · NOAA-20 VIIRS 화점', 'https://firms.modaps.eosdis.nasa.gov/data/country/viirs-jpss1/2023/viirs-jpss1_2023_Republic_of_Korea.csv'),
    ('NOAA ISD · 강릉 471050 관측 풍향·풍속', 'https://noaa-global-hourly-pds.s3.amazonaws.com/2023/47105099999.csv'),
)
PERIODS = {
    'before': ('발생 전 이틀', '4월 9–10일'),
    'fire': ('주불 구간', '4월 11일 09:00–16:00'),
    'after_main': ('주불 진화 다음 이틀', '4월 12–13일'),
    'after_archive': ('산림청 통계 종료 다음 이틀', '4월 15–16일'),
}
ELAPSED = {
    **PERIODS,
    'after_main': ('주불 진화 뒤 48시간', '4월 11일 16:30–13일 16:30'),
    'after_archive': ('산림청 통계 종료 뒤 48시간', '4월 14일 14:00–16일 14:00'),
}


def _read():
    raw = PATH.read_bytes()
    if sha256(raw).hexdigest() != SHA256:
        raise ValueError('보관한 강릉 관측 자료의 지문이 일치하지 않습니다.')
    return json.loads(raw)


def _time_rows(archive):
    rows = []
    dust = set(archive['dust']['dates'])
    for day, readings in sorted(archive['pm']['days'].items()):
        midnight = datetime.combine(date.fromisoformat(day), time(), START.tzinfo)
        for hour, stations in sorted(readings.items(), key=lambda pair: int(pair[0])):
            end = midnight + timedelta(hours=int(hour))
            rows.append(dict(date=day, hour=int(hour), start=(end-timedelta(hours=1)).isoformat(),
                             end=end.isoformat(), dust=day in dust, stations=stations))
    return rows


def _totals(rows):
    by_species = {key: [] for key in PM}
    for row in rows:
        for index, key in enumerate(PM, 1):
            values = [row['stations'][code][index] for code in SITES]
            if None not in values:
                by_species[key].append(fsum(values) / len(SITES))
    totals = {}
    for key, values in by_species.items():
        total = fsum(values)
        totals[key] = dict(sum=total, hours=len(values), mean=total/len(values) if values else None)
    return totals


def _periods(rows, clock):
    by_period = {
        'before': [row for row in rows if FIRST <= row['date'] <= '2023-04-10'],
        'fire': [row for row in rows if START.isoformat() <= row['start'] and row['end'] <= MAIN_END.isoformat()],
        'after_main': [row for row in rows if '2023-04-12' <= row['date'] <= '2023-04-13'],
        'after_archive': [row for row in rows if '2023-04-15' <= row['date'] <= '2023-04-16'],
    }
    if clock == 'elapsed':
        for key, cut in (('after_main', MAIN_END), ('after_archive', ARCHIVE_END)):
            end = cut + timedelta(hours=48)
            by_period[key] = [row for row in rows if cut.isoformat() <= row['start'] and row['end'] <= end.isoformat()]
    return by_period


def _alignment(archive, rows):
    times = {item['kst'] for item in archive['satellite']['rows']}
    if len(times) != 1:
        raise ValueError('같은 위성 통과 시각의 화점 집합을 확인해 주세요.')
    detected = datetime.fromisoformat(times.pop())
    local_hour = detected.replace(minute=0, second=0, microsecond=0)
    compare = next(row for row in rows if row['start'] == local_hour.isoformat())
    utc = datetime.fromisoformat(archive['satellite']['rows'][0]['utc'])
    end = datetime.fromisoformat(compare['end'])
    return dict(detected=detected.isoformat(), utc=utc.isoformat(),
                detected_rows=len(archive['satellite']['rows']),
                type0_rows=sum(item['type'] == 0 for item in archive['satellite']['rows']),
                instant=f'{utc:%H:%M} UTC → {detected:%H:%M} KST',
                aq_window=f'{local_hour:%H:%M}~{end:%H:%M}',
                weather_at=f'{local_hour:%H:%M} KST', interval=compare,
                wind=archive['wind']['rows'].get(local_hour.isoformat()))


def _shown(value):
    return round(value, 2) if value is not None else None


def _means(totals):
    return ' · '.join(f"{title} {_n(totals[code]['mean'], 2)}" if totals[code]['hours'] else f'{title} 유효 관측 없음'
                      for code, title in PM.items())


def build(fields, question):
    archive = _read()
    rows = _time_rows(archive)
    selected = fields.get('view', OVERVIEW)
    day = fields.get('day', EVENT)
    lower, upper = fields.get('evening', [18, 24])
    masked = fields.get('dust_excluded', False)
    anchor = fields.get('after')
    clock = fields.get('clock', 'calendar')
    if not FIRST <= day <= LAST or not 0 <= lower < upper <= 24 or anchor not in (None, 'after_main', 'after_archive'):
        raise ValueError('날짜는 2023년 4월 9~17일, 시간은 0~24시 범위에서 알려주세요.')
    if clock not in ('calendar', 'elapsed'):
        raise ValueError('진화 다음 달력 이틀과 진화 직후 48시간 중 하나를 알려주세요.')
    eligible = [row for row in rows if not masked or not row['dust']]
    labels = ELAPSED if clock == 'elapsed' else PERIODS
    raw_periods = _periods(rows, clock)
    periods = {key: _totals(window) for key, window in _periods(eligible, clock).items()}
    daily = {stamp: _totals([row for row in eligible if row['date'] == stamp]) for stamp in archive['pm']['days']}
    all_hours = [row for row in eligible if row['date'] == day]
    retained = [row for row in all_hours if not lower < row['hour'] <= upper]
    before, after = _totals(all_hours), _totals(retained)
    differences = {key: after[key]['mean']-before[key]['mean'] if after[key]['hours'] and before[key]['hours'] else None for key in PM}
    alignment = _alignment(archive, rows)
    local_date = date.fromisoformat(day)
    shell = f'{local_date.month}월 {local_date.day}일 {lower:02d}:00–{upper:02d}:00'
    notes = [
        ('사례·관측', '공개 관측', '강릉 난곡동 산불 · 주문진읍·옥천동', '같은 시각 두 도시대기 지점을 비교'),
        ('발생·주불 진화', '공개 사건 기록', '4/11 08:30 → 4/11 16:30 KST', '주불 기간 경계에 걸치지 않는 1시간 구간만 집계'),
        ('산림청 통계 종료', '공개 사건 기록', '4/14 14:00 KST', '이 날짜 이후의 두 전체 달력일을 따로 집계'),
        ('황사 목측 날짜', '공개 목측', '북강릉 104 · 4/11–14 · '+('선택 제외' if masked else '포함해 표시'),
         '목측일을 빼면 사용 가능한 관측 시간이 변화'),
        ('시간 제외', '사용자 지정' if 'evening' in fields else '선택 가능한 예시', shell,
         '같은 날의 유지된 시간만으로 평균을 다시 계산'),
        ('위성·풍향', '공개 관측', 'VIIRS NOAA-20 통과 · NOAA ISD 강릉 471050',
         '위성은 UTC+9시간. 지상 농도는 포함 시간대, 바람은 그 시간의 시작 관측'),
        ('복구장비 가동·연료', '추가 자료 필요', '기종·가동 원장과 장비별 배출계수 미연결',
         '전후 연료·가동량 × 계수로 직접 배출을 각각 계산하고 대조 조건을 맞춤'),
    ]
    if selected == AFTER:
        notes.append(('진화 이후의 기간', '사용자 지정' if 'clock' in fields else '기본 비교 기간',
                      '진화 시각 뒤 48시간' if clock == 'elapsed' else '진화일 다음 두 전체 달력일',
                      '선택한 기준에서 경계에 걸치지 않는 1시간만 집계'))
    rules = [{'자료·조건': label, '구분': basis, '적용': value, '용도': use} for label, basis, value, use in notes]
    inputs = [dict(label=label, value=value, unit='', basis=basis, source=use) for label, basis, value, use in notes]
    period_table = [{
        '구간': labels[key][0], '날짜·시간(KST)': labels[key][1],
        '황사 목측일에 속한 시간 수': sum(row['dust'] for row in raw_periods[key]),
        'PM10 (µg/m³)': _shown(stats['pm10']['mean']), 'PM2.5 (µg/m³)': _shown(stats['pm25']['mean']),
        '공통 시간 PM10 · PM2.5': f"{stats['pm10']['hours']} · {stats['pm25']['hours']}",
    } for key, stats in periods.items()]
    storm_table = [{'물질': label, '포함 평균 (µg/m³)': _shown(before[key]['mean']), '제외 평균 (µg/m³)': _shown(after[key]['mean']),
                    '제외−포함 (µg/m³)': _shown(differences[key]), '공통 시간 변화': f"{before[key]['hours']} → {after[key]['hours']}"}
                   for key, label in PM.items()]
    wind = alignment['wind']
    capture = [{'항목': 'VIIRS NOAA-20 화점 시각', '관측 시각·값': alignment['instant'],
                '확인할 내용': f"{alignment['detected_rows']}행 · 유형 0 {alignment['type0_rows']}행 · 같은 통과 시각"},
               *({'항목': f'{name} 지상 관측', '관측 시각·값': f"{alignment['aq_window']} KST · 원문 종료 {alignment['interval']['hour']}시",
                  '확인할 내용': f"PM10 {_n(values[1])} · PM2.5 {_n(values[2])} {UNITS} · XLSX {values[0]}행"}
                 for code, name in SITES.items() for values in (alignment['interval']['stations'][code],)),
               {'항목': '강릉 풍향·풍속', '관측 시각·값': alignment['weather_at'],
                '확인할 내용': f"{wind['direction']}° · {wind['speed_m_s']:g}m/s · NOAA ISD {wind['line']}행" if wind else '관측 미연결'}]
    sources = [dict(title=title, url=url) for title, url in SOURCES]
    daylight = [{'날짜': stamp, '황사 목측': '기록 있음' if stamp in archive['dust']['dates'] else '기록 없음',
                 **{f'{label} ({UNITS})': _shown(values[key]['mean']) for key, label in PM.items()}}
                for stamp, values in daily.items()]
    result = dict(kind=KIND, title='강릉 산불 전후 미세먼지와 관측 시각', inputs=inputs, rows=[],
                  summary=_summary(selected, periods, before, after, alignment, shell, masked, anchor, labels),
                  limitations=LIMITS.copy(), tables={OVERVIEW: period_table, AFTER: period_table[2:],
                      EVENING: storm_table, ALIGNMENT: capture, EVIDENCE: rules,
                      '일별 관측': daylight, '원자료': [{'자료': s['title'], '원문': s['url']} for s in sources]},
                  document=dict(model_version=VERSION, region='42150', primary=selected, period=f'{FIRST} ~ {LAST}',
                                chronology=dict(start=START.isoformat(), main=MAIN_END.isoformat(), archive=ARCHIVE_END.isoformat()),
                                days=daylight, periods=periods, comparison=dict(before=before, after=after, delta=differences),
                                alignment=alignment, dust=archive['dust']['dates'], mask=masked, evening=shell, anchor=anchor, clock=clock,
                                method=METHOD, data_versions={label: archive[raw]['sha256'] for raw,label in
                                    (('pm','AirKorea XLSX'), ('satellite','NASA FIRMS CSV'), ('wind','NOAA ISD CSV'), ('dust','기상청 날짜표'))},
                                source_snapshot={'sources': sources, 'extract_sha256': SHA256, 'pm_rows': rows,
                                                 'wind_rows': archive['wind']['rows'], 'hotspots': archive['satellite']['rows']}),
                  adapter_request=dict(fields=deepcopy(fields), question=question))
    _, equations, values = columns(result)
    result['metrics'] = [dict(label=item.label, value=item.expression, unit='', basis='보존한 시간 관측·사건 기록') for item in values]
    result['tables'][WORKINGS] = [{'단계': item.label, '대입·판정': item.expression} for item in equations]
    result['seal'] = fingerprint(result)
    return result


def _summary(view, periods, baseline, filtered, alignment, shell, masked, anchor, labels):
    if view == ALIGNMENT:
        return (f"4월 11일 위성 화점 시각은 {alignment['instant']}입니다. "
                f"주문진읍·옥천동의 {alignment['aq_window']} 관측과 강릉 {alignment['weather_at']} 바람을 대조합니다. "
                '연기가 도달한 시각은 별도 확인이 필요합니다.')
    if view == EVIDENCE:
        return ('산불·황사 영향은 사건 시각, 위성 화점, 풍향과 같은 시간의 농도를 함께 확인합니다. '
                '복구장비 전환의 직접 배출 계산은 기종별 가동·연료 원장과 배출계수를 별도로 연결해야 합니다.')
    if view == AFTER:
        keys = [anchor] if anchor else ['after_main', 'after_archive']
        detail = ' / '.join(f'{labels[key][0]} {labels[key][1]} {_means(periods[key])}' for key in keys)
        return f'{detail} {UNITS}. 북강릉 황사 목측일은 4월 11–14일입니다.'
    if view == EVENING:
        if not any(value['hours'] for value in baseline.values()):
            return f'{shell} 제외를 비교할 유효 관측이 없습니다. 선택 날짜의 황사 목측일 제외 조건과 관측 범위를 확인해 주세요.'
        return (f'{shell} 시간대를 제외하면 {_means(baseline)}에서 {_means(filtered)} {UNITS}로 바뀝니다. '
                '같은 날 관측 시간의 선택에 따른 변화입니다. 산불 연기 유입이나 정책 비교가 개선됐는지는 별도 근거가 필요합니다.')
    filter_note = ' 목측일을 뺀 구간은 유효 관측이 줄거나 평균을 보류합니다.' if masked else ''
    return ('2023년 강릉 산불 기간과 북강릉 4월 11–14일 황사 목측이 겹칩니다. '
            f'주불 구간 {_means(periods["fire"])} {UNITS}를 관측했으며, 전후 관측과 황사 기록을 함께 표시했습니다.'
            f'{filter_note} 산불과 복구장비의 기여량에는 별도 근거가 필요합니다.')


def validate_result(result):
    request = result['adapter_request']
    if build(request['fields'], request['question']) != result:
        raise ValueError('강릉 산불의 공개 시각·농도 기록과 대입 결과가 일치하지 않습니다.')


def _formula(value):
    return f"{_n(value['sum'], 3)}÷{value['hours']}" if value['hours'] else '유효 관측 없음'


def columns(result):
    doc = result['document']
    view = doc['primary']
    inputs = result['inputs']
    indices = (0, 3, 4) if view == EVENING else (0, 1, 5) if view == ALIGNMENT else (0, 1, 2, -1) if view == AFTER else (0, 1, 2, 3)
    applied = [EquationValue(inputs[index]['label'], inputs[index]['value']) for index in indices]
    equations, output = [], []
    if view == ALIGNMENT:
        sample = doc['alignment']
        utc, local = (datetime.fromisoformat(sample[key]).strftime('%H:%M') for key in ('utc', 'detected'))
        hourly_start, hourly_end = sample['aq_window'].split('~')
        equations = [EquationValue('UTC → KST', f'{utc} + 9시간 = {local}'),
                     EquationValue('측정 시간 구간', f"{hourly_start} ≤ {local} < {hourly_end} → 원문 종료 {sample['interval']['hour']}시")]
        for code, name in SITES.items():
            vals = sample['interval']['stations'][code]
            output.append(EquationValue(name, f'PM10 {_n(vals[1])} · PM2.5 {_n(vals[2])} {UNITS}'))
        if wind := sample['wind']:
            output.append(EquationValue(f"강릉 {sample['weather_at']} 바람", f"{wind['direction']}° · {wind['speed_m_s']:g}m/s"))
    elif view == EVENING:
        base, after = (doc['comparison'][key] for key in ('before','after'))
        for key, label in PM.items():
            equations.append(EquationValue(f'{label} · 포함 → 제외', f'{_formula(base[key])} → {_formula(after[key])} {UNITS}'))
            first, last = base[key]['mean'], after[key]['mean']
            delta = doc['comparison']['delta'][key]
            output.append(EquationValue(f'{label} · 제외−포함',
                f'{_n(first,2)} → {_n(last,2)} {UNITS} · {delta:+.2f}' if delta is not None else '유효 관측 없음'))
    else:
        labels = ELAPSED if doc['clock'] == 'elapsed' else PERIODS
        keys = (([doc['anchor']] if doc['anchor'] else ['after_main','after_archive']) if view == AFTER
                else ['before','fire','after_main','after_archive'])
        for key in keys:
            stats = doc['periods'][key]
            equations.append(EquationValue(labels[key][0], ' · '.join(f'{label} {_formula(stats[p])}' for p, label in PM.items())))
            output.append(EquationValue(labels[key][0], _means(stats)+' '+UNITS))
    equations.append(EquationValue('기여량 산정 보류', '산불·황사·장비 배출을 분리할 자료 필요'))
    return applied, equations, output
