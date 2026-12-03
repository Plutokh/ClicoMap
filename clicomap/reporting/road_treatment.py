"""Reproducible result, trace and source limits for the road application schedule."""
from copy import deepcopy
from math import fsum

from clicomap.planning.documents import fingerprint
from clicomap.planning.road_treatment import SPECIES, _schedule, compare
from clicomap.planning.road_treatment_cost import MATERIAL_INPUTS, included_costs, inconsistent_included_cost, uses_material
from clicomap.planning.road_treatment_reference import COST_COLUMN, material_cost, resolve as resolve_reference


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
MATERIAL_COLUMNS = {'area_m2': ('반복 포함 살포 면적', 'm²'), 'material_l': ('약품 사용량', 'L'),
                    'material_cost_krw': ('약품비', '원')}
COST_COLUMNS = {'distance_cost_krw': '거리 살포비', 'dispatch_cost_krw': '출동비', 'material_cost_krw': '약품비'}


def _format(bounds):
    low, high = bounds
    return f'{low:,.6g}' if low == high else f'{low:,.6g}~{high:,.6g}'


def build(fields, question):
    request_fields = fields
    fields, reference = resolve_reference(fields)
    options = compare(fields)
    alternative_duration = compare({**fields, 'duration': reference['duration_days'][1]}) if reference and reference['used_for_duration'] else None
    material = uses_material(fields)
    scheduled = any(fields[key].get('schedule_rule') for key in ('A', 'B'))
    metrics, inputs, overview, timeline = [], [], [], []

    def given(label, value, unit, basis='사용자 입력 · 현장 미검증', source='질문과 후속 답변'):
        inputs.append(dict(label=label, value=value, unit=unit, basis=basis, source=source))

    def metric(label, value, unit, basis):
        metrics.append(dict(label=label, value=value, unit=unit, basis=basis))

    if fields.get('region_name'):
        given('대상 지역', fields['region_name'], '', '질문에서 지정한 지역')
    given('도로 전체 길이', fields['total_km'], 'km')
    if duration := fields.get('duration'):
        if alternative_duration:
            given('회당 약제 유효 기간', duration, '일', '공개 참고값 · 도심도로 1~2일의 짧은 경우', reference['source']['url'])
        else:
            given('회당 약제 유효 기간', duration, '일', '사용자 가정 · 각 살포일부터 적용')
    if reference:
        given('염화칼슘 면적당 투입량', reference['dose_g_m2'], 'g/m²', '공개 실증 참고값 · 질량 기준', reference['source']['url'])
    purchase = reference.get('purchase_price') if reference else None
    if purchase:
        given('염화칼슘 납품 환산 단가', purchase['paid_krw'] / purchase['purchase_kg'], '원/kg',
              '구리시 제설용 납품 완납액 ÷ 구매량 · 동일 규격 가정', purchase['source']['url'])
    for key, label, unit in (('per_km_krw', '거리당 살포비', '원/km'), ('per_visit_krw', '별도 출동비', '원/회')):
        if key in fields:
            given(label, fields[key], unit, '사용자 입력 단가 · 실제 지급 미검증')
    for key, (label, unit, _) in MATERIAL_INPUTS.items():
        if key in fields:
            basis = '저장 조건 · 두 안의 직접 입력 면적 사용' if key == 'spray_width_m' and all(
                'area_m2_per_visit' in fields[role] for role in 'AB') else '사용자 입력 · 현장 미검증'
            given(label, fields[key], unit, basis)
    if material and 'distance_includes_material' in fields:
        given('km당 작업비의 약품비 포함 여부', '포함' if fields['distance_includes_material'] else '별도', '', '사용자 지정')
    summed = {key: included_costs(option, fields) for key, option in options.items()}
    if not all(summed.values()):
        summed = dict.fromkeys(options, ())
    cost_conflicts = [key+'안' for key, option in options.items() if inconsistent_included_cost(option, fields)]
    for species in SPECIES:
        if species+'_baseline' in fields:
            given(species+' 기준 배출량', fields[species+'_baseline'], 'kg/km/일', '사용자 입력 · 공통 기준 배출 가정')
        if species+'_reduction' in fields:
            given(species+' 저감률', fields[species+'_reduction'], '%', '사용자 입력 · 유효 기간 중 일정하다고 가정')

    for key, option in options.items():
        label = key+'안'
        given(label+' 회당 거리', fields[key]['km'], 'km')
        given(label+' 살포 횟수', option['visits'], '회')
        if (area := fields[key].get('area_m2_per_visit')) is not None:
            given(label+' 회당 실제 살포 면적', area, 'm²')
        rule = fields[key].get('schedule_rule')
        if rule:
            given(label+' 반복 일정', f"{rule['start_day']}일차부터 {rule['interval_days']}일 간격", '', '사용자 지정')
        if days := _schedule(fields[key]):
            given(label+' 살포 일차', ', '.join(map(str, days)), '일차', '반복 일정에서 전개' if rule else '사용자 입력 · 현장 미검증')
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
        for name, (title, unit) in MATERIAL_COLUMNS.items():
            if name in option:
                row[f'{title}({unit})'] = option[name]
                metric(label+' '+title, option[name], unit, '반복 살포 포함 · 입력 폭·약품량·단가에 따른 값')
        if reference and 'area_m2' in option:
            mass = option['area_m2'] * reference['dose_g_m2'] / 1000
            row['염화칼슘 필요량(kg)'] = mass
            metric(label+' 염화칼슘 필요량', mass, 'kg', '공개 실증의 질량 살포량을 입력 면적에 적용')
            if purchase:
                row[COST_COLUMN] = material_cost(option['area_m2'], reference)
                metric(label+' 공개 단가 적용 자재비', row[COST_COLUMN], '원',
                       '구리시 제설용 납품 단가 전용 · 현장 자재비 추정')
        costs = summed[key]
        if costs:
            row['입력 비용 합계(원)'] = fsum(option[name] for name in costs)
            basis = ' · '.join(COST_COLUMNS[name] for name in costs)+' 합계 · 실제 지급 미검증' if material else '살포비와 별도 출동비 합계 · 실제 지급 미검증'
            metric(label+' 입력 비용 합계', row['입력 비용 합계(원)'], '원', basis)
        if label in cost_conflicts:
            row['비용 확인'] = '입력 약품비가 약품비를 포함한 작업비보다 큼'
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
            for name, (title, unit) in MATERIAL_COLUMNS.items():
                if name in item:
                    daily[f'{title}({unit})'] = item[name]
            if purchase and 'area_m2' in item:
                daily[COST_COLUMN] = material_cost(item['area_m2'], reference)
            if material and costs:
                daily['입력 비용 합계(원)'] = fsum(item[name] for name in costs)
            timeline.append(daily)

    a, b = options['A'], options['B']
    summary = f"살포 거리 합계는 A안 {a['applied_km']:g}km({a['visits']}회), B안 {b['applied_km']:g}km({b['visits']}회)입니다."
    if a['coverage_km_days'] is not None:
        summary += f" 유효 거리·일은 A안 {_format(a['coverage_km_days'])}km·일, B안 {_format(b['coverage_km_days'])}km·일입니다."
    if reference:
        if alternative_duration:
            summary += (f" 국내 도심도로 실증의 1~2일 중 1일을 기본으로 적용했습니다. 2일이면 A안 "
                        f"{_format(alternative_duration['A']['coverage_km_days'])}km·일, B안 "
                        f"{_format(alternative_duration['B']['coverage_km_days'])}km·일입니다.")
        amounts = [f"{row['대안']} {row['염화칼슘 필요량(kg)']:,.6g}kg" for row in overview if '염화칼슘 필요량(kg)' in row]
        if amounts:
            summary += ' 공개 살포량 20g/m²를 적용한 염화칼슘 필요량은 '+', '.join(amounts)+'입니다.'
        if len(amounts)<2:
            summary += ' 염화칼슘 필요량을 계산할 살포 폭이나 회당 살포 면적을 알려주세요.'
        if purchase:
            estimates = [f"{row['대안']} {row[COST_COLUMN]:,.0f}원" for row in overview if COST_COLUMN in row]
            if estimates:
                summary += ' 동일한 자재 규격을 가정한 공개 납품 단가 기준 자재비는 '+', '.join(estimates)+'입니다.'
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
    if material and (not reference or 'dose_l_m2' in fields or 'price_krw_l' in fields):
        material_values = [f"{key}안 {option['material_cost_krw']:,.0f}원" for key, option in options.items() if 'material_cost_krw' in option]
        if material_values:
            summary += ' 입력 조건의 약품비는 '+', '.join(material_values)+'입니다.'
        missing = [f'{label}({unit})' for key, (label, unit, _) in MATERIAL_INPUTS.items()
                   if key not in fields and key != 'spray_width_m']
        if 'spray_width_m' not in fields and not all('area_m2' in option for option in options.values()):
            missing.insert(0, '실제 살포 폭(m) 또는 두 안의 회당 살포 면적(m²)')
        if missing:
            summary += ' 약품비까지 보려면 '+', '.join(missing)+'을 알려주세요.'
        if material_values and a['distance_cost_krw'] is not None and 'distance_includes_material' not in fields:
            summary += ' km당 작업비에 약품비가 포함되는지 확인하면 중복 없이 합산할 수 있습니다.'
        elif cost_conflicts:
            summary += ' '+', '.join(cost_conflicts)+'에서 계산한 약품비가 약품비를 포함한다는 거리 작업비보다 큽니다. 단가 또는 비용 범위를 확인해 주세요.'
        elif fields.get('distance_includes_material') is True and '입력 비용 합계(원)' in overview[0]:
            summary += ' 약품비는 km당 작업비에 포함한 조건으로 합산했습니다.'
    result = dict(kind=KIND, title='도로 먼지 저감제 · 살포 대안 비교', summary=summary, metrics=metrics, inputs=inputs, rows=[],
                  tables={'대안별 작업과 효과': overview, '일차별 살포·유효 거리': timeline},
                  document=dict(model_version='road-treatment-v2' if material or scheduled else 'road-treatment-v1', method=METHOD, region_name=fields.get('region_name'),
                                source_snapshot={'sources': deepcopy(SOURCES)}),
                  limitations=['유효 거리·일은 가정한 적용 범위입니다. 현장 PM10 농도나 PM2.5 배출 감축을 뜻하지 않습니다.',
                               '배출 계산은 같은 도로에서 일정한 배출량과 저감률을 적용한 조건부 값입니다. 강우·교통량·노면과 약제 변화의 효과는 별도 확인이 필요합니다.',
                               '한국환경공단의 이동측정값은 재비산 PM10 농도입니다. 그 값을 PM2.5나 kg/km/일 배출량으로 직접 환산하지 않습니다.'],
                  adapter_request=dict(fields=deepcopy(request_fields), question=question))
    if reference:
        result['document']['treatment_reference'] = reference
        result['document']['source_snapshot']['sources'].append(reference['source'])
        result['limitations'].append('염화칼슘 참고값은 국내 포장도로 실증 조건을 옮긴 예비 추정입니다. 제제의 비용·희석액 부피·현장 PM 질량 저감률은 별도 자료를 적용합니다.')
    if purchase:
        result['document']['source_snapshot']['sources'].append(purchase['source'])
        result['limitations'].append('구리시 제설용 제품과 살포용 제품의 순도·형태 및 투입량 질량 기준이 같다는 가정입니다. '
                                     '공개 단가 대용 자재비는 인력·차량·출동과 분리하고 작업비 합계에는 더하지 않습니다.')
    if alternative_duration:
        sensitivity = []
        for days, alternatives in zip(reference['duration_days'], (options, alternative_duration), strict=True):
            for label, item in alternatives.items():
                row = {'유효 기간(일)': days, '대안': label+'안', '유효 거리·일(km·일)': _format(item['coverage_km_days'])}
                row.update({species+' 조건부 감축(kg)': _format(bounds) for species,bounds in item['mass_kg'].items()})
                sensitivity.append(row)
        result['tables']['공개 참고 약효 민감도'] = sensitivity
    if material:
        result['limitations'].append('약품비는 반복을 포함한 매회 살포 면적에 적용합니다. 출동비는 km당 작업비와 별도인 비용으로 입력합니다.')
    result['seal'] = fingerprint(result)
    return result


def validate_result(result):
    request = result['adapter_request']
    if build(request['fields'], request['question']) != result:
        raise ValueError('살포 일정과 계산 기록이 일치하지 않습니다.')
