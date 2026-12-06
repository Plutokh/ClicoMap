"""Inputs, substitutions and displayed results for the city's own subsidy share."""

from clicomap.planning.city_boiler_capacity import assess, validate
from .worked_model import EquationValue, _matched


KIND = 'city_boiler_capacity'


def build(fields, question, today):
    from clicomap.assistant.conversation_models import _envelope, _input, _metric

    doc = assess(dict(question=question, **fields))
    notice = doc['notice']
    if notice and notice['published'] > today:
        raise ValueError('조회 기준일에 아직 공개되지 않은 공고입니다.')
    r = doc['request']
    ceiling = doc['applied_city_budget_krw']
    rate = doc['city_unit_krw']
    count = doc['conditional_quantity_upper']
    spend = doc['city_support_at_upper_krw']
    balance = doc['balance_krw']
    source = notice['url'] if notice else ''
    unit_basis = '해당 지역·연도 공고의 공공지원금 × 시비 분담률' if notice else '사용자가 정한 사업 조건'
    inputs = [_input('대상 지역',r['region_name']),
              _input('시비 편성 한도',ceiling,'원', '입력 시비와 해당 연도 공고의 시비 한도 중 작은 값' if notice else '사용자 입력',source),
              _input('가구당 시비 부담액',rate,'원/가구',unit_basis,source)]
    if doc['total_unit_krw'] is not None:
        inputs.extend([_input('가구당 전체 공공지원금',doc['total_unit_krw'],'원/가구',unit_basis,source),
                       _input('전체 공공지원금 중 시비 비율',doc['applied_city_share_pct'],'%',unit_basis,source)])
    if notice:
        inputs.extend([_input('공고 사업비',notice['budget_krw'],'원','공표 총사업비',source),
                       _input('공고 사업비 중 시비',doc['notice_city_budget_krw'],'원','공표 총사업비에 시비 분담률 적용',source),
                       _input('공고 보급물량',notice['announced_units'],'대','공표 전체 계획',source)])
        if r['city_budget_krw'] is not None:
            inputs.append(_input('사용자가 지정한 시비 한도',r['city_budget_krw'],'원','사용자 입력'))
    metrics = [_metric('시비 기준 편성 가능 물량',count,'가구','가구당 1대를 편성한 재정상 상한'),
               _metric('상한 물량의 시비',spend,'원','시비 배정액을 기준으로 한 계산'),
               _metric('시비 한도 잔액',balance,'원','편성 계산상 잔액')]
    title = r['region_name']+' · 보일러 시비 편성 가능 물량'
    summary = (f'시비 {ceiling:,}원에서 가구당 시비 부담액 {rate:,}원을 적용하면 '
               f'**{count:,}가구분**을 편성할 수 있습니다. 시비 소요액 {spend:,}원, 편성 후 잔액 {balance:,}원입니다.')
    if notice:
        summary += f" {r['program_year']}년 공고의 시비 분담률 {doc['applied_city_share_pct']}%와 보급물량 {notice['announced_units']:,}대를 함께 적용했습니다."
    limitations = ['시비 예산의 편성 상한입니다. 설치 완료·지급 실적에는 같은 사업과 기준일의 집계가 필요합니다.',
                   '1가구당 보일러 1대를 편성합니다. 적격 가구 수와 시공 가능 물량은 별도입니다.']
    if doc['applied_city_share_pct'] not in (None,100):
        limitations.append('시비 외 재원의 실제 교부 및 집행 여부는 별도로 확인합니다.')
    if notice and notice.get('rate_is_cap'):
        limitations.append('공고상 가구당 최대 지원액을 모두 편성한 경우입니다. 실제 설치비에 따라 개별 지급액이 달라질 수 있습니다.')
    return _envelope(KIND,title,summary,metrics,[],inputs,doc,limitations,
                     adapter_request=dict(fields=fields,question=question,today=today))


def validate_result(result):
    from clicomap.planning.documents import fingerprint

    validate(result['document'])
    if result.get('seal') != fingerprint({key:value for key,value in result.items() if key!='seal'}) or build(**result['adapter_request']) != result:
        raise ValueError('시비 조건과 표시 결과가 재계산한 값과 다릅니다.')
    return result


def columns(result):
    doc = result['document']
    rate = doc['city_unit_krw']
    ceiling = doc['applied_city_budget_krw']
    count = doc['conditional_quantity_upper']
    affordable = doc['budget_only_quantity_upper']
    inputs = [EquationValue('시비 편성 한도',f'{ceiling:,}원'),EquationValue('가구당 시비 부담액',f'{rate:,}원/가구')]
    formulas = []
    if doc['request']['unit_basis'] in ('notice','total'):
        total, share = doc['total_unit_krw'], doc['applied_city_share_pct']
        inputs.append(EquationValue('가구당 전체 지원금 · 시비 비율',f'{total:,}원 · {share}%'))
        formulas.append(_matched('가구당 시비 부담액',f'{total:,} × {share} ÷ 100', total*share//100, rate, '원/가구', 0))
    formulas.append(_matched('시비 한도 기준 가구 수',f'⌊{ceiling:,} ÷ {rate:,}⌋', ceiling//rate, affordable, '가구', 0))
    if notice := doc['notice']:
        cap = notice['announced_units']
        if (user_budget := doc['request']['city_budget_krw']) is not None:
            published = doc['notice_city_budget_krw']
            inputs[0] = EquationValue('적용 시비 한도',f'입력 {user_budget:,}원 · 공고 시비 {published:,}원 → {ceiling:,}원')
            formulas.insert(0,_matched('두 시비 한도 중 작은 값',f'min({user_budget:,}, {published:,})', min(user_budget,published), ceiling, '원', 0))
        inputs.append(EquationValue('해당 연도 공고 보급물량',f'{cap:,}대 · {doc["request"]["program_year"]}년'))
        formulas.append(_matched('공고 물량까지 적용한 편성 상한',f'min({affordable:,}, {cap:,})', min(affordable,cap), count, '가구', 0))
    formulas.append(_matched('상한 물량의 시비',f'{count:,} × {rate:,}', count*rate, doc['city_support_at_upper_krw'], '원', 0))
    if not doc['notice']:
        cost = doc['city_support_at_upper_krw']
        formulas.append(_matched('시비 한도 잔액',f'{ceiling:,} − {cost:,}', ceiling-cost, doc['balance_krw'], '원', 0))
    outputs = [EquationValue(row['label'],f"{row['value']:,} {row['unit']}") for row in result['metrics']]
    return inputs, formulas, outputs
