"""Recalculate published paired road PM10 summaries within the selected scope."""
from collections import defaultdict
from statistics import mean, median

from clicomap.data_access import road_cleaning_study as data
from clicomap.planning.documents import fingerprint


KIND = 'road_cleaning_study'
PAIRS = '도로별 청소 전후 측정'
GROUPS = '청소차 유형별 관측 요약'
METHOD = ('도로별 관측 감소율 = (청소 전 농도 − 청소 후 농도) ÷ 청소 전 농도 × 100. '
          '구간별 감소율 평균은 모든 구간에 같은 가중치를 줍니다. 평균 농도의 변화율은 전체 청소 전 평균을 분모로 씁니다.')
SCOPE = '제3차 미세먼지 계절관리제 · 2021년 12월~2022년 3월'
LIMITATIONS = [
    '청소 시작 10~30분 전과 종료 30~60분 후에 이동차량으로 측정한 도로 재비산 PM10입니다.',
    '선정된 35구간의 전후 비교입니다. 대조 구간과 교통·기상 보정 자료가 없어 청소의 인과 효과와 청소차 간 우열은 확인할 수 없습니다.',
    '이 자료로 효과 지속기간, 주변 대기 PM2.5, 건강편익이나 약제 살포 효과를 계산할 수 없습니다.',
]


def _reduction(before, after):
    return (before-after)/before*100


def _summary(vehicle, rows):
    before = mean(row['before'] for row in rows)
    after = mean(row['after'] for row in rows)
    rates = [_reduction(row['before'], row['after']) for row in rows]
    return {'청소차': vehicle, '구간 수': len(rows), '전 평균 (µg/m³)': round(before, 2), '후 평균 (µg/m³)': round(after, 2),
            '구간별 감소율 평균 (%)': round(mean(rates), 2), '평균 농도 변화율 (%)': round(_reduction(before, after), 2),
            '구간별 감소율 중앙값 (%)': round(median(rates), 2), '최소 (%)': round(min(rates), 2), '최대 (%)': round(max(rates), 2)}


def build(fields, question):
    source = data.read(data.PATH)
    window = fields.get('window')
    rows = [row for row in source['measurements']
            if all(not fields.get(key) or fields[key] == row[key] for key in ('province', 'district', 'road', 'vehicle'))
            and (not window or window[0] <= row['date'] <= window[1])]
    if not rows:
        raise ValueError('요청한 지역·도로·기간·청소차에 해당하는 측정 행이 없습니다. 연결한 현장 조사는 2021년 12월~2022년 3월 서울·인천·경기·대전 35구간입니다.')

    paired, by_vehicle = [], defaultdict(list)
    for row in rows:
        by_vehicle[row['vehicle']].append(row)
        paired.append({'측정일': row['date'], '시도': row['province'], '시군구': row['district'], '도로': row['road'],
                       '거리(km)': row['km'], '청소차': row['vehicle'], '청소 전 (µg/m³)': row['before'],
                       '청소 후 (µg/m³)': row['after'], '공표 감소율 (%)': row['published_pct'],
                       '재계산 감소율 (%)': round(_reduction(row['before'], row['after']), 2), '붙임 2 행': row['row']})
    total = _summary('선택 범위 전체', rows)
    area = ' '.join(fields[key] for key in ('province', 'district', 'road') if fields.get(key)) or '공개 조사 전체'
    before, after = total['전 평균 (µg/m³)'], total['후 평균 (µg/m³)']
    message = (f'{area}의 {len(rows)}구간에서 청소 전 평균 {before:g}, 청소 후 평균 {after:g} µg/m³가 관측됐습니다. '
               f"구간별 감소율의 평균은 {total['구간별 감소율 평균 (%)']:g}%입니다.")
    if len(rows) > 1:
        message += f" 평균 농도를 비교한 감소율은 {total['평균 농도 변화율 (%)']:g}%입니다."
    message += ' 같은 시간대의 대조 구간 자료가 없어 청소만의 효과와 지속시간은 확인할 수 없습니다.'

    def input_row(label, value, basis='조회 조건', origin='사용자 질문'):
        return dict(label=label, value=value, unit='', basis=basis, source=origin)

    result = dict(kind=KIND, title=f'{area} · 도로 청소 전후 PM10', summary=message,
                  inputs=[input_row('대상 도로', area), input_row('조회 기간', ' ~ '.join(window) if window else SCOPE),
                          input_row('청소차 유형', fields.get('vehicle') or '모든 유형'),
                          input_row('측정 시점', '시작 10~30분 전 · 종료 30~60분 후', '실측 설계', '환경부 붙임 2')],
                  metrics=[dict(label='청소 전 평균', value=before, unit='µg/m³', basis='공개 도로 재비산 PM10'),
                           dict(label='청소 후 평균', value=after, unit='µg/m³', basis='공개 도로 재비산 PM10'),
                           dict(label='구간별 감소율 평균', value=total['구간별 감소율 평균 (%)'], unit='%', basis='구간별 단순 평균')],
                  tables={PAIRS: paired, GROUPS: [total, *(_summary(key, group) for key, group in sorted(by_vehicle.items()))]}, rows=[],
                  document=dict(region=fields.get('region'), method=METHOD, data_versions={'측정표 SHA-256': data.SHA256,
                               '원문 SHA-256': source['source']['sha256']}, source_snapshot={'sources': [
                                   dict(title='환경부·한국환경공단 · 집중관리도로 청소 전후 측정 (붙임 2)', url=source['source']['url'])]}),
                  limitations=LIMITATIONS.copy(), adapter_request=dict(fields=fields.copy(), question=question))
    result['seal'] = fingerprint(result)
    return result


def validate_result(result):
    request = result['adapter_request']
    if build(request['fields'], request['question']) != result:
        raise ValueError('공개 도로 청소 전후 측정과 조회 기록이 일치하지 않습니다.')
