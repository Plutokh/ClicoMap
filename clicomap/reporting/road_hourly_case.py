"""Replay time-aligned road, traffic and nearby ambient observations."""
from statistics import mean, median

from clicomap.data_access import road_hourly_case as data
from clicomap.planning.documents import fingerprint


KIND = 'road_hourly_case'
DATE = '2018-09-08'
DEFAULT_STATION = '111251'
POLLUTANTS = {'pm10': 'PM10', 'pm25': 'PM2.5'}
HOURLY = '도로변과 측정소 시간별 원값'
TRAFFIC = '방향별 교통량과 통행속도'
CONTRAST = '공통 시간대의 전후 비교'
SENSITIVITY = '비교 측정소와 시간 대응의 민감도'
PRIOR = '비교 측정소의 직전 7일 같은 시간대'
PRIOR_DAILY = '직전 7일의 일별 전후 변화'
METHOD = ('현장의 청소차 통과 표기인 09시를 경계로 전·후 평균을 냅니다. 두 곳을 비교할 때는 입경별로 두 값이 함께 있는 '
          '시각을 사용해 각각의 변화(후−전)를 구합니다. 변화 차이 = 도로변 변화 − 비교 측정소 변화입니다.')
LIMITS = [
    '도로변 수치는 관악장애인복지관 주차장에 배치한 베타선 측정차량의 대기 농도입니다. 보고서의 별도 이동 측정 재비산 PM10과 지표·측정 방식이 다릅니다.',
    '09시는 보고서의 청소차 통과 시각 표기입니다. 통과 전후 표본을 나눌 때 이 시각을 제외하고, (E)는 관측 공백으로 남깁니다.',
    '측정소는 같은 날 주변 농도 변화를 보는 비교 지점입니다. 청소 영향이 없었는지와 비교 지점의 평행 추세는 확인되지 않았습니다.',
    '원표 시각 라벨이 가리키는 관측 시간 구간의 일치를 확인하지 못해, 같은 라벨을 기준으로 비교하고 측정소 라벨을 ±1시간 옮겨 민감도를 봅니다.',
    '교통량·통행속도와 기상 등 다른 영향이 함께 움직일 수 있습니다. 하루 기록으로 청소의 인과 효과나 지속시간을 추정할 수 없습니다.',
]


def _times(hours):
    return ' · '.join(f'{hour:02d}시' for hour in hours)


def _clock(value):
    return f'{value:02d}:00'


def _compare(road, reference, before, after, offset):
    samples = [[hour for hour in hours if road[hour] is not None and reference[hour+offset] is not None]
               for hours in (before, after)]
    if not all(samples):
        return None
    road_values = [mean(road[hour] for hour in hours) for hours in samples]
    reference_values = [mean(reference[hour+offset] for hour in hours) for hours in samples]
    road_delta = road_values[1]-road_values[0]
    station_delta = reference_values[1]-reference_values[0]
    return dict(before=samples[0], after=samples[1], road_delta=road_delta, station_delta=station_delta,
                contrast=road_delta-station_delta)


def build(fields, question):
    bundle = data.read(data.PATH)
    station_code = fields.get('station', DEFAULT_STATION)
    include_early = fields.get('include_early', False)
    offset = fields.get('offset', 0)
    focus = fields.get('pollutant')
    if (station_code not in bundle['stations'] or type(include_early) is not bool or type(offset) is not int or offset not in (-1,0,1)
            or focus is not None and focus not in POLLUTANTS):
        raise ValueError('조회할 비교 측정소, 입경과 시간 대응을 확인해 주세요.')
    pollutants = [focus] if focus else list(POLLUTANTS)
    station = bundle['stations'][station_code]
    field = {row['hour']:row for row in bundle['field']}
    boundary = bundle['passage_hour']
    start, end = bundle['study_hours']
    before = list(range(min(field) if include_early else start, boundary))
    after = list(range(boundary+1,end+1))
    label = station['name']+' · '+station['network']
    event = station['days'][DATE]
    concentrations = []
    traffic = []
    for hour, row in field.items():
        sample = '전' if hour in before else '후' if hour in after else '경계 제외' if hour == boundary else '원표 추가 시각'
        concentrations.append({'현장 시각':_clock(hour), '전후 집계':sample, '측정소 원문 시각':_clock(hour+offset),
                               **{f'도로변 {name}':row[key] for key,name in POLLUTANTS.items()},
                               **{f'측정소 {name}':event[hour+offset-1][index] for index,name in enumerate(POLLUTANTS.values())}})
        traffic.append({'시각':_clock(hour), '교통량 합계(대/시간)':row['cars_total'], '사당 방향(대/시간)':row['cars_sadang'],
                        '서울대입구 방향(대/시간)':row['cars_seoul_university'], '사당 방향(km/h)':row['speed_sadang'],
                        '서울대입구 방향(km/h)':row['speed_seoul_university']})

    contrasts, sensitivity, prior, prior_daily, metrics, sentences = [], [], [], [], [], []
    for index, (key, name) in enumerate(POLLUTANTS.items()):
        if key not in pollutants:
            continue
        road = {hour:row[key] for hour,row in field.items()}
        road_before, road_after = [mean(road[hour] for hour in hours if road[hour] is not None) for hours in (before,after)]
        difference = road_after-road_before
        sentences.append(f'도로변 {name} {road_before:.2f} → {road_after:.2f} µg/m³ ({difference:+.2f})')
        metrics.append(dict(label=f'도로변 {name} 관측 변화',value=round(difference,2),unit='µg/m³',basis='유효 시각의 후 평균 − 전 평균'))
        for code, comparison in bundle['stations'].items():
            values = {hour:pair[index] for hour,pair in enumerate(comparison['days'][DATE],1)}
            for shift in (-1,0,1):
                paired = _compare(road,values,before,after,shift)
                if not paired:
                    continue
                observation = {'물질':name, '측정소':comparison['name'], '측정망':comparison['network'], '측정소 시각 이동(시간)':shift,
                               '유효한 전 시각':_times(paired['before']), '유효한 후 시각':_times(paired['after']),
                               '도로변 변화(µg/m³)':round(paired['road_delta'],2), '측정소 변화(µg/m³)':round(paired['station_delta'],2),
                               '변화 차이(µg/m³)':round(paired['contrast'],2)}
                sensitivity.append(observation)
                if code != station_code or shift != offset:
                    continue
                contrasts.append(observation)
                recent = []
                for day, pairs in comparison['days'].items():
                    if day >= DATE:
                        continue
                    earlier, later = [[pairs[hour+offset-1][index] for hour in paired[group]] for group in ('before','after')]
                    complete = None not in earlier and None not in later
                    daily_change = mean(later)-mean(earlier) if complete else None
                    prior_daily.append({'물질':name,'날짜':day,'측정소':comparison['name'],
                                        '같은 시각 변화(µg/m³)':round(daily_change,2) if complete else None})
                    if complete:
                        recent.append(daily_change)
                prior.append({'물질':name, '측정소':comparison['name'], '완전한 비교일':len(recent),
                              '같은 시각 변화 중앙값(µg/m³)':round(median(recent),2) if recent else None,
                              '최소(µg/m³)':round(min(recent),2) if recent else None, '최대(µg/m³)':round(max(recent),2) if recent else None})
    traffic_delta = mean(field[hour]['cars_total'] for hour in after)-mean(field[hour]['cars_total'] for hour in before)
    metrics.append(dict(label='평균 교통량 변화',value=round(traffic_delta),unit='대/시간',basis='양방향 합계의 후 평균 − 전 평균'))
    summary = ' · '.join(sentences)+f'입니다. 양방향 교통량 평균은 {traffic_delta:+,.0f}대/시간 변했습니다.'
    if contrasts:
        contrast_text = ' · '.join(f"{row['물질']} {row['변화 차이(µg/m³)']:+.2f}" for row in contrasts)
        summary += f" {station['name']} 측정소와의 전후 변화 차이는 {contrast_text} µg/m³입니다."
    summary += ' 청소 효과를 따로 확인할 대조 구간은 확보되지 않았습니다.'

    def input_row(label,value,basis,source):
        return dict(label=label,value=value,unit='',basis=basis,source=source)

    original = bundle['source']
    result = dict(kind=KIND, title='관악구 남부순환로 · 2018년 9월 8일 현장 관측', summary=summary, metrics=metrics, rows=[],
                  inputs=[input_row('현장과 시각',bundle['field_site']+' · 09시 통과 표기','공개 관측','서울연구원 표 5-5'),
                          input_row('전후 집계','전 '+_times(before)+' / 후 '+_times(after),'집계 기준','보고서 본문 시간과 선택 범위'),
                          input_row('비교 측정소',label,'인근 고정 관측','에어코리아 최종확정'),
                          input_row('시각 대응',f'현장 표기 + ({offset:+d})시간 = 측정소 표기','비교 가정','측정 시간 구간 확인 필요')],
                  tables={HOURLY:concentrations,TRAFFIC:traffic,CONTRAST:contrasts,PRIOR:prior,PRIOR_DAILY:prior_daily,SENSITIVITY:sensitivity},
                  document=dict(region='11620',method=METHOD, focus=list(map(POLLUTANTS.get,pollutants)),station=label,offset=offset,
                                data_versions={'가공 자료 SHA-256':data.SHA256,'서울연구원 원본 SHA-256':original['field']['sha256'],
                                               '에어코리아 9월 원본 SHA-256':original['air']['month_sha256']},
                                source_snapshot={'sources':[dict(title='서울연구원 현장조사 · 표 5-5 (PDF 111쪽)',url=original['field']['url']+'#page=111'),
                                                            dict(title='에어코리아 · 2018년 최종확정 시간자료',url=original['air']['url'])]}),
                  limitations=LIMITS.copy(),adapter_request=dict(fields=fields.copy(),question=question))
    result['seal'] = fingerprint(result)
    return result


def validate_result(result):
    request = result['adapter_request']
    if build(request['fields'],request['question']) != result:
        raise ValueError('남부순환로 관측의 원자료와 계산 기록이 일치하지 않습니다.')
