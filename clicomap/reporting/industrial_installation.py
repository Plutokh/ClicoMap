"""Build and verify the cost, scope and operating-year record shown to users."""
from copy import deepcopy
from fractions import Fraction
from math import ceil

from clicomap.data_access.industrial_installation import load_reference
from clicomap.planning.documents import fingerprint
from clicomap.planning.industrial_installation_reference import benchmark


KIND = 'industry_reference'
LABELS = {'TSP': '총먼지(TSP)', 'SOx': '황산화물(SOx)', 'NOx': '질소산화물(NOx)', 'THC': '총탄화수소(THC)'}
EXTRA_SPECIES = {'PM2.5', 'PM10', 'VOC', 'NH3', 'CO', 'BC', 'CO2', 'O3'}
NUMERIC_INPUTS = ('installation_krw', 'hours_per_year', 'requested_years')
HOUR_BASES = ('질문에서 지정', '보고서 가동 가정 사용 요청')


def _datum(label, value, unit, basis, source=''):
    return dict(label=label, value=value, unit=unit, basis=basis, source=source)


def result(fields, question):
    case = load_reference()
    if set(fields) - {'facility', 'species', 'hours_basis', 'input_transformations', *NUMERIC_INPUTS}:
        raise ValueError('방지시설 공개 근거의 입력 범위를 확인해 주세요.')
    for row in fields.get('input_transformations', []):
        if (set(row) != {'key', 'quote', 'previous_value', 'multiplier', 'value'}
                or row['key'] not in NUMERIC_INPUTS or not row['quote'] or row['quote'] not in question
                or Fraction(str(row['previous_value'])) * Fraction(row['multiplier']) != Fraction(str(row['value']))
                or fields.get(row['key']) != row['value']):
            raise ValueError('상대 입력의 변환 기록과 실제 적용값이 다릅니다.')
    facility = next((row for row in case['facilities'] if row['name'] == fields.get('facility')), None)
    if facility is None:
        raise ValueError('공개 기록에 있는 방지시설을 선택해 주세요.')
    requested = fields.get('species') or list(facility['tonnes_per_billion'])
    if not isinstance(requested, list) or set(requested) - (LABELS.keys() | EXTRA_SPECIES):
        raise ValueError('조회한 물질의 명칭을 확인해 주세요.')
    rates = facility['tonnes_per_billion']
    available = {name: rates[name] for name in requested if name in rates}
    missing = [name for name in requested if name not in available]
    observed = '2021~2023년 비용·배출 매칭 표본'
    source = case['source']
    inputs = [_datum('시설 유형', facility['name'], '', '원문 설비 분류', source),
              _datum('비용 범위', '공공지원과 민간 자부담을 합친 방지시설·IoT 설치비', '', '당시 실제 설치비', source),
              _datum('연간 가동', case['assumed_days_per_year'] * case['assumed_hours_per_day'], '시간',
                     '보고서 가정 · 247일 × 8시간', source),
              _datum('평균 사용연수', facility['lifetime_years'], '년', '교체 기록에서 추정', source)]
    if 'lifetime_sample' in facility:
        inputs.append(_datum('사용연수 산정 표본', facility['lifetime_sample'], '건', '보고서 교체 기록', source))
    metrics = [_datum('매칭 설치 건수', facility['installations'], '건', observed),
               _datum('건당 평균 총설치비', facility['mean_installation_krw'], '원', observed),
               _datum('평균 처리용량', facility['mean_capacity_m3_min'], 'm³/분', observed)]
    summary = f"{facility['name']}의 설치 실적 {facility['installations']:,}건에서 건당 평균 총설치비는 {facility['mean_installation_krw']:,}원이었습니다."
    years = []
    if set(fields) & set(NUMERIC_INPUTS):
        if not all(name in fields for name in NUMERIC_INPUTS) or fields.get('hours_basis') not in HOUR_BASES:
            raise ValueError('총설치비와 가동시간·평가기간을 확인해 주세요.')
        cost, hours, horizon = (fields[name] for name in NUMERIC_INPUTS)
        projection = benchmark(case, facility, cost, hours, horizon)
        for label, value, unit, basis in (
                ('가정한 총설치비', cost, '원', '질문에서 지정'),
                ('연간 가동시간', hours, '시간', fields['hours_basis']),
                ('가동 시작 후 평가기간', horizon, '년', '질문에서 지정'),
                ('계산에 적용한 사용기간', projection['years_used'], '년', '입력 평가기간과 공개 평균 사용연수 중 짧은 값')):
            inputs.append(_datum(label, value, unit, basis))
        for name in available:
            metrics.append(_datum(LABELS[name]+' 누적 참고 감축', projection['tonnes'][name], 't', '공개 비용효과를 입력 조건으로 환산'))
            years.append(dict(가동후_연차=0, 물질=name, 누적참고감축_t=0))
        checkpoints = {min(year, horizon) for year in range(1, ceil(horizon)+1)} | {projection['years_used']}
        for evaluation in sorted(checkpoints) if available else ():
            current = benchmark(case, facility, cost, hours, evaluation)['tonnes']
            for name in available:
                years.append(dict(가동후_연차=evaluation, 물질=name, 누적참고감축_t=current[name]))
        shown = ', '.join(f"{LABELS[name]} {projection['tonnes'][name]:,.2f}톤" for name in available)
        if available:
            summary += f" 입력한 설치비와 가동조건을 적용하면 {projection['years_used']:g}년 사용 기준 누적 참고 감축은 {shown}입니다."
    elif available:
        shown = ', '.join(f'{LABELS[name]} {rate:g}톤' for name, rate in available.items())
        summary += ' 보고서의 총설치비 10억 원당 수명기간 감축 추정치는 '+shown+'입니다.'
    if missing:
        summary += ' 이 자료에서 '+', '.join(missing)+'의 감축값을 확인하려면 해당 설비의 물질별 추가 자료가 필요합니다.'
    reference = [dict(물질=LABELS[name], 수명기간_톤_총설치비10억원당=rate, 구분='보고서 감축 추정') for name, rate in available.items()]
    limitations = ['보고서 감축량은 배출구 농도 차이 × 처리용량 × 가정한 가동시간 × 평균 사용연수로 추정했습니다.',
                   '참고 계산은 유사 설비 구성과 일정한 시간당 감축을 가정합니다. 설치 이후 사용연수에 도달하면 추가 감축이 없다고 두며, 교체는 별도입니다.',
                   '사업장별 유지관리비, 지역 농도 변화와 건강편익, 총먼지의 PM2.5 분율과 총탄화수소의 VOC 구성은 추가 근거가 필요합니다.']
    envelope = dict(kind=KIND, title=facility['name']+' · 설치비와 감축 근거', summary=summary,
                    metrics=metrics, inputs=inputs, rows=reference,
                    tables={'보고서 비용효과':reference, '가동연차별 참고 감축':years}, limitations=limitations,
                    document=dict(source=source, source_sha256=case['source_sha256'], facility=deepcopy(facility),
                                  matched=case['matched_installations'], missing=missing),
                    adapter_request=dict(fields=deepcopy(fields), question=question))
    envelope['seal'] = fingerprint(envelope)
    return envelope


def validate_result(record):
    request = record['adapter_request']
    if result(request['fields'], request['question']) != record:
        raise ValueError('방지시설 공개 근거 또는 계산 기록이 재현 결과와 다릅니다.')
