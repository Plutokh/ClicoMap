"""Reproducible result, trace and source limits for the road application schedule."""
from copy import deepcopy

from clicomap.planning.documents import fingerprint
from clicomap.planning.road_treatment import SPECIES, compare


KIND = 'road_treatment'
METHOD = ('회당 구간 길이 × 횟수로 살포 작업량을 계산합니다. 유효 기간에 같은 도로가 겹치면 그날 한 번만 셉니다. '
          '일정·구간이 확인되지 않으면 일별 겹침을 고려한 범위를 표시합니다. '
          '배출은 물질별 기준 배출량(kg/km/일) × 저감률 × 유효 거리·일(km·일)로 계산합니다.')
SOURCES = [dict(title='한국환경공단 · 도로 재비산 PM10 이동측정과 공개 항목',
                url='https://www.keco.or.kr/web/lay1/S1T166C1022/contents.do'),
           dict(title='한국환경공단 · 도로별 재비산 PM10 공개 관측',
                url='https://www.cleanroad.or.kr/main/dataOpen.do'),
           dict(title='US EPA · 포장도로 재비산 배출계수와 적용 조건',
                url='https://www.epa.gov/air-emissions-factors-and-quantification/ap-42-fifth-edition-volume-i-chapter-13-miscellaneous-0')]


def _format(bounds):
    low, high = bounds
    return f'{low:,.6g}' if low == high else f'{low:,.6g}~{high:,.6g}'


def build(fields, question):
    options = compare(fields)
    metrics, inputs, overview, timeline = [], [], [], []

    def given(label, value, unit, basis='사용자 입력 · 현장 미검증'):
        inputs.append(dict(label=label, value=value, unit=unit, basis=basis, source='질문과 후속 답변'))

    def metric(label, value, unit, basis):
        metrics.append(dict(label=label, value=value, unit=unit, basis=basis))

    if fields.get('region_name'):
        given('대상 지역', fields['region_name'], '', '질문에서 지정한 지역')
    given('도로 전체 길이', fields['total_km'], 'km')
    if duration := fields.get('duration'):
        given('회당 약제 유효 기간', duration, '일', '사용자 가정 · 각 살포일부터 적용')
    for key, label, unit in (('per_km_krw', '거리당 살포비', '원/km'), ('per_visit_krw', '별도 출동비', '원/회')):
        if key in fields:
            given(label, fields[key], unit, '사용자 입력 단가 · 실제 지급 미검증')
    for species in SPECIES:
        if species+'_baseline' in fields:
            given(species+' 기준 배출량', fields[species+'_baseline'], 'kg/km/일', '사용자 입력 · 공통 기준 배출 가정')
        if species+'_reduction' in fields:
            given(species+' 저감률', fields[species+'_reduction'], '%', '사용자 입력 · 유효 기간 중 일정하다고 가정')

    for key, option in options.items():
        label = key+'안'
        given(label+' 회당 거리', fields[key]['km'], 'km')
        given(label+' 살포 횟수', option['visits'], '회')
        if days := fields[key].get('days'):
            given(label+' 살포 일차', ', '.join(map(str, days)), '일차')
        relation = {'same': '같은 구간', 'disjoint': '서로 겹치지 않는 구간'}.get(fields[key].get('segment_relation'))
        if relation:
            given(label+' 반복 범위', relation, '', '사용자 지정')
        coverage = option['coverage_km_days']
        metric(label+' 살포 거리 합계', option['applied_km'], 'km', '작업량 · 반복 살포 포함')
        if coverage is not None:
            for bound, value in zip(('하한', '상한'), coverage):
                metric(label+' 유효 거리·일 '+bound, value, 'km·일', '일별 겹침 범위 · 약제 유효 기간 가정')
        row = {'대안': label, '횟수': option['visits'], '살포 거리 합계(km)': option['applied_km'],
               '유효 거리·일(km·일)': '유효 기간 필요' if coverage is None else _format(coverage)}
        for name, title in (('distance_cost_krw', '거리 살포비'), ('dispatch_cost_krw', '출동비')):
            if option[name] is not None:
                metric(label+' '+title, option[name], '원', '사용자 단가 기준 · 실제 지급 미검증')
                row[title+'(원)'] = option[name]
        if option['distance_cost_krw'] is not None and option['dispatch_cost_krw'] is not None:
            row['입력 비용 합계(원)'] = option['distance_cost_krw'] + option['dispatch_cost_krw']
            metric(label+' 입력 비용 합계', row['입력 비용 합계(원)'], '원', '살포비와 별도 출동비 합계 · 실제 지급 미검증')
        for species, bounds in option['mass_kg'].items():
            row[species+' 조건부 감축(kg)'] = _format(bounds)
            for bound, value in zip(('하한', '상한'), bounds):
                metric(label+' '+species+' 감축 '+bound, value, 'kg', '균일 기준 배출·저감률·유효 기간 가정')
        overview.append(row)
        for item in option['daily']:
            daily = {'대안': label, '일차': item['day'], '살포 횟수': item['visits'], '살포 거리(km)': item['applied_km']}
            if item['coverage_km'] is not None:
                daily['유효 거리 하한(km)'], daily['유효 거리 상한(km)'] = item['coverage_km']
            for species, bounds in item['mass_kg'].items():
                daily[species+' 조건부 감축(kg)'] = _format(bounds)
            for name, title in (('distance_cost_krw', '거리 살포비(원)'), ('dispatch_cost_krw', '출동비(원)')):
                if item[name] is not None:
                    daily[title] = item[name]
            timeline.append(daily)

    a, b = options['A'], options['B']
    summary = f"살포 거리 합계는 A안 {a['applied_km']:g}km({a['visits']}회), B안 {b['applied_km']:g}km({b['visits']}회)입니다."
    if a['coverage_km_days'] is not None:
        summary += f" 유효 거리·일은 A안 {_format(a['coverage_km_days'])}km·일, B안 {_format(b['coverage_km_days'])}km·일입니다."
    if a['mass_kg']:
        summary += ' ' + ' '.join(f"{species} 조건부 감축은 A안 {_format(bounds)}kg, B안 {_format(b['mass_kg'][species])}kg입니다."
                                 for species, bounds in a['mass_kg'].items())
    elif duration:
        summary += ' PM 감축량을 보려면 해당 도로의 물질별 기준 배출량과 약제 저감률이 필요합니다.'
    if fields.get('observed_only'):
        summary += ' 해당 구간의 실측 효과 자료가 연결되지 않아 약효 범위와 PM 감축량은 표시하지 않습니다.'
    elif not duration:
        summary += ' 살포 1회 효과가 며칠 지속된다고 볼까요?'
    elif a['coverage_km_days'][0] != a['coverage_km_days'][1] or b['coverage_km_days'][0] != b['coverage_km_days'][1]:
        summary += ' 각 안의 살포일과 같은 구간을 반복하는지 알려주면 범위를 좁힐 수 있습니다.'
    if '입력 비용 합계(원)' in overview[0]:
        summary += f" 입력 단가 기준 비용은 A안 {overview[0]['입력 비용 합계(원)']:,.0f}원, B안 {overview[1]['입력 비용 합계(원)']:,.0f}원입니다."
    elif a['distance_cost_krw'] is not None or a['dispatch_cost_krw'] is not None:
        label, key = ('거리 살포비', 'distance_cost_krw') if a['distance_cost_krw'] is not None else ('출동비', 'dispatch_cost_krw')
        summary += f' 입력한 {label}는 A안 {a[key]:,.0f}원, B안 {b[key]:,.0f}원입니다. 다른 비용 항목은 별도 확인이 필요합니다.'
    result = dict(kind=KIND, title='도로 먼지 저감제 · 살포 대안 비교', summary=summary, metrics=metrics, inputs=inputs, rows=[],
                  tables={'대안별 작업과 효과': overview, '일차별 살포·유효 거리': timeline},
                  document=dict(model_version='road-treatment-v1', method=METHOD, region_name=fields.get('region_name'),
                                source_snapshot={'sources': deepcopy(SOURCES)}),
                  limitations=['유효 거리·일은 가정한 적용 범위입니다. 현장 PM10 농도나 PM2.5 배출 감축을 뜻하지 않습니다.',
                               '배출 계산은 같은 도로에서 일정한 배출량과 저감률을 적용한 조건부 값입니다. 강우·교통량·노면과 약제 변화의 효과는 별도 확인이 필요합니다.',
                               '한국환경공단의 이동측정값은 재비산 PM10 농도입니다. 그 값을 PM2.5나 kg/km/일 배출량으로 직접 환산하지 않습니다.'],
                  adapter_request=dict(fields=deepcopy(fields), question=question))
    result['seal'] = fingerprint(result)
    return result


def validate_result(result):
    request = result['adapter_request']
    if build(request['fields'], request['question']) != result:
        raise ValueError('살포 일정과 계산 기록이 일치하지 않습니다.')
