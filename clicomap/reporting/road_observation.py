"""Filter and replay public road observations and uniquely matched registrations."""
from collections import defaultdict
from datetime import date, datetime
from statistics import median

from clicomap.data_access import road_cleaning_alerts as alerts, road_dust_observations as observed
from clicomap.planning.documents import fingerprint


KIND = 'road_observation'
MEASUREMENTS = '동일 방향 공개 관측'
SUMMARY = '연도·구간별 관측 요약'
REGISTRATIONS = '등록 조치와 후속 관측'
METHOD = ('공개 원표에서 지역·측정일·도로를 고른 뒤 시작점과 종점이 같은 방향별로 묶습니다. '
          '알림 기록은 지역·도로·날짜·농도가 같은 관측이 하나이고 측정이 알림보다 이른 경우 연결합니다. '
          '후속 값은 등록 완료 이후 같은 방향에서 공개된 첫 관측입니다.')


def _stamp(row):
    return row['date']+' '+row['time']


def _registered_pairs(segments, records):
    candidates = defaultdict(list)
    for rows in segments.values():
        for row in rows:
            candidates[row['road'], row['date'], row['pm10_ug_m3']].append((row, rows))
    for event in records:
        key = event['road'], event['measured_on'], event['pm10_ug_m3']
        matches = candidates.get(key, ())
        if len(matches) != 1:
            continue
        measurement, rows = matches[0]
        timestamp = _stamp(measurement)
        notice, completed = event['notice_at'], event['completed_at']
        if len(notice) == 10 or timestamp >= notice:
            continue
        # A date-only entry gives no ordering within that date. Only subsequent dates qualify.
        following = None
        if completed and completed >= notice[:len(completed)]:
            following = next((row for row in rows if _stamp(row)[:len(completed)] > completed), None)
        lag = None
        if following and len(completed) > 10:
            lag = round((datetime.fromisoformat(_stamp(following))-datetime.fromisoformat(completed)).total_seconds()/86400, 2)
        yield {'도로': measurement['road'], '시작점': measurement['origin'], '종점': measurement['destination'],
               '기준초과 측정': timestamp, '기준초과 PM10 (µg/m³)': measurement['pm10_ug_m3'],
               '알림 등록': notice, '청소 계획 등록': event['planned_at'], '청소 완료 등록': completed,
               '첫 후속 관측': _stamp(following) if following else None,
               '후속 PM10 (µg/m³)': following['pm10_ug_m3'] if following else None, '완료 등록 후 경과(일)': lag,
               '출처': event['source'], '원문 위치': f"{event['quarter']} {event['page']}쪽 {event['row']}번"}


def build(fields, question):
    region, name = fields['region'], fields['region_name']
    road = fields.get('road')
    window = fields.get('window')
    if window and (len(window) != 2 or any(date.fromisoformat(value).isoformat() != value for value in window) or window[0] > window[1]):
        raise ValueError('조회 기간을 확인해 주세요.')
    catalogue = observed.by_segment(region)
    if not catalogue:
        raise ValueError('연결된 도로 관측은 광주 북구와 서울 강남구입니다. 요청 지역은 한국환경공단 원표에서 확인할 수 있습니다.')
    segment_rows = {}
    for key, rows in catalogue.items():
        if road and key[0] != road:
            continue
        selected = [row for row in rows if not window or window[0] <= row['date'] <= window[1]]
        if selected:
            segment_rows[key] = selected
    if not segment_rows:
        raise ValueError('요청한 도로·기간과 일치하는 공개 관측을 확보한 자료에서 찾지 못했습니다. 도로명이나 기간을 다시 지정해 주세요.')

    summary_rows, measurements = [], []
    for (road_name, origin, destination), rows in segment_rows.items():
        annual = defaultdict(list)
        for row in rows:
            annual[row['date'][:4]].append(row['pm10_ug_m3'])
            measurements.append({'도로': road_name, '시작점': origin, '종점': destination, '측정일시': _stamp(row),
                                 'PM10 (µg/m³)': row['pm10_ug_m3'], '거리(km)': row['length_km'], '기온(℃)': row['temperature_c'],
                                 '습도(%)': row['humidity_pct'], '원표 위치': f"{row['page']} · {row['row']}번"})
        for year, values in annual.items():
            summary_rows.append({'도로': road_name, '시작점': origin, '종점': destination, '연도': int(year), '관측 건수': len(values),
                                 '중앙값 (µg/m³)': median(values), '최소 (µg/m³)': min(values), '최대 (µg/m³)': max(values)})

    registrations = list(_registered_pairs(segment_rows, alerts.registered_for(region)))
    count, groups = len(measurements), len(segment_rows)
    title = f'{name} {road or "도로"} · 재비산 PM10 관측'
    summary = f'공개 측정 {count}건을 도로와 방향이 같은 {groups}개 구간으로 정리했습니다.'
    if groups == 1:
        values = [row['PM10 (µg/m³)'] for row in measurements]
        summary += f' 측정 범위는 {min(values):g}~{max(values):g} µg/m³입니다.'
    if registrations:
        row = registrations[0]
        summary += f" {row['도로']}에서 {row['기준초과 측정']} 관측 {row['기준초과 PM10 (µg/m³)']:g} µg/m³의 알림 기록을 연결했습니다."
        if row['청소 완료 등록']:
            summary += f" 청소 완료 등록은 {row['청소 완료 등록']}입니다."
        if row['첫 후속 관측']:
            days = f"완료 등록 {row['완료 등록 후 경과(일)']:g}일 뒤인 " if row['완료 등록 후 경과(일)'] is not None else ''
            summary += f" 같은 방향의 다음 공개 관측은 {days}{row['첫 후속 관측']}의 {row['후속 PM10 (µg/m³)']:g} µg/m³입니다."
        elif row['청소 완료 등록']:
            summary += ' 조회 기간에 완료 등록 이후의 같은 방향 관측은 없습니다.'
        summary += ' 작업 확인과 대조 구간 자료가 없어 청소의 감축 효과는 산출할 수 없습니다.'
    elif fields.get('action_interest'):
        summary += ' 이 조건에서 관측과 함께 확인할 수 있는 청소 등록 기록을 확보하지 못했습니다.'
    if fields.get('pm25_requested'):
        summary += ' 이 원표에서 공개하는 입경은 PM10입니다. PM2.5 관측은 별도 자료가 필요합니다.'

    def input_row(label, value):
        return dict(label=label, value=value, unit='', basis='조회 조건', source='사용자 질문')

    sources = [dict(title='한국환경공단 · 도로 재비산 PM10 원표', url=observed.PUBLIC_URL),
               dict(title='한국환경공단 · 기준초과 알림/조치 자료실', url=alerts.REGISTER)]
    for url in dict.fromkeys(row['출처'] for row in registrations):
        sources.append(dict(title='한국환경공단 · 연결된 알림/조치 원문 PDF', url=url))
    result = dict(kind=KIND, title=title, summary=summary,
                  inputs=[input_row('대상 지역', name), input_row('도로', road or '지역 내 확보 구간'),
                          input_row('측정일 조회 범위', ' ~ '.join(window) if window else '확보 자료 전체')],
                  metrics=[dict(label='공개 관측', value=count, unit='건', basis='같은 구간별 원표 행의 합계'),
                           dict(label='같은 방향의 도로 구간', value=groups, unit='개', basis='도로명·시작점·종점 일치'),
                           dict(label='연결된 알림 기록', value=len(registrations), unit='건', basis='동일 날짜·도로·농도로 유일하게 연결')],
                  tables={SUMMARY: summary_rows, MEASUREMENTS: measurements, REGISTRATIONS: registrations}, rows=[],
                  document=dict(region=region, region_name=name, method=METHOD, data_versions={'공개 관측 SHA-256': observed.SHA256,
                               '분기별 등록 기록 SHA-256': alerts.SHA256}, source_snapshot={'sources': sources}),
                  limitations=['이동측정 재비산 PM10 자료입니다. 관측 사이의 날짜를 채우거나 도로 방향을 합쳐 농도 차이를 계산하지 않습니다.',
                               '공표된 청소 시각은 시스템 등록 기록입니다. 작업 일지, 후속 시점의 교통·기상, 대조 구간이 필요합니다.',
                               '기준초과로 골라낸 높은 관측과 이후 값을 비교하면 정책과 별개로 차이가 날 수 있습니다.'],
                  adapter_request=dict(fields=fields.copy(), question=question))
    result['seal'] = fingerprint(result)
    return result


def validate_result(result):
    request = result['adapter_request']
    if build(request['fields'], request['question']) != result:
        raise ValueError('도로 공개 관측과 조회 기록이 일치하지 않습니다.')
