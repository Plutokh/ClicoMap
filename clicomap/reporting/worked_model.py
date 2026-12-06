"""Substitutions from saved model inputs, with the result screen's reference values."""

from dataclasses import dataclass
from math import expm1, fsum, isclose, log


@dataclass(frozen=True)
class EquationValue:
    label: str
    expression: str
    analysis_value: str = ''


def _n(value, digits=3):
    return f'{value:,.{digits}f}'.rstrip('0').rstrip('.') if digits else f'{value:,.0f}'


def _matched(label, expression, computed, saved, unit, digits=3):
    if not isclose(computed, saved, rel_tol=1e-9, abs_tol=1e-7):
        raise ValueError(f'{label} 대입 결과와 저장된 분석 값이 다릅니다.')
    return EquationValue(label, expression, f'{_n(saved, digits)} {unit}')


def _metric(result, label):
    return next(metric['value'] for metric in result['metrics'] if metric['label'] == label)


def _calendar(doc):
    from .calendar_process import build
    from clicomap.scenarios.emission_inventory import SPECIES

    plan = next((item for item in doc['candidates'] if item['id'] == doc['display_plan_id']), None)
    if not plan or plan['quantities'][0] or not plan['quantities'][1]:
        return None
    req = doc['request']
    units = doc['unit_response']
    case = units['scenarios'][0]
    # The result screen also starts at the first activity case and the requested species, or NOx.
    shape = case['activity_shape']
    pollutant = req['goal'] if req['goal'] in SPECIES else 'NOx'
    trace = build(doc, plan, case, pollutant)
    quantity = trace['quantities'][1]
    before_eff, after_eff = trace['reference_efficiency'], trace['policy_efficiency']
    month_index = next((i for i, row in enumerate(trace['rows']) if row['active_days']), 0)
    month = trace['rows'][month_index]
    activity = units['monthly_unit_activity'][month_index]
    annual = trace['annual_reference_gas']
    weight = doc['source_snapshot']['profile']['rows'][activity['month'] - 1]['share_of_12_month_sum']
    days, total_days = activity['active_days'], activity['calendar_days']
    before_gas, after_gas = month['gas_before_m3'], month['gas_after_m3']
    inputs = [EquationValue('평가기간 · 설치 시차', f"{req['start']} ~ {req['end']} · {trace['lead_days']}일 → {trace['active_start']} 가동"),
              EquationValue(f"{month['month']} 기준 가스 · 전국 월별 비중 적용",
                            f'{quantity:,}대 × {_n(annual)} m³/대·년 × {_n(weight * 100, 4)}% × {days}/{total_days}일 ≈ {_n(before_gas)} m³')]
    steps = [EquationValue('같은 열을 공급할 때 교체 후 가스',
                           f'{_n(before_gas)} × {_n(before_eff * 100)}% ÷ {_n(after_eff * 100)}% ≈ {_n(after_gas)} m³')]
    outputs = []
    if trace['reduction_kg'] is not None:
        ref_factor, alt_factor = trace['boiler_factors']
        steps.extend((EquationValue(f'{pollutant} 기준 배출 · 계수 kg/1,000 m³',
                                   f"{_n(before_gas)} × {_n(ref_factor, 6)} ÷ 1,000 ≈ {_n(month['boiler_before_kg'])} kg"),
                      EquationValue(f'{pollutant} 실행안 배출 · 계수 kg/1,000 m³',
                                    f"{_n(after_gas)} × {_n(alt_factor, 6)} ÷ 1,000 ≈ {_n(month['boiler_after_kg'])} kg")))
        base = fsum(row['reference_kg'] for row in trace['rows'])
        alt = fsum(row['scenario_kg'] for row in trace['rows'])
        reduction = fsum(row['reduction_kg'] for row in trace['rows'])
        outputs.append(_matched(f'{pollutant} 순감축 · 전 기간 월별 합계',
                                f'{_n(base)} − {_n(alt)} ≈ {_n(reduction)} kg',
                                reduction, trace['reduction_kg'], 'kg'))
    support = trace['unit_costs'][1]
    outputs.append(_matched('공공지원 예약액 · 공개 지원단가',
                            f'{quantity:,}대 × {support:,}원/대 = {quantity * support:,}원',
                            quantity * support / 10000, plan['public_cost_krw'] / 10000, '만원'))
    if (price := req.get('gas_price_krw_m3')) is not None:
        inputs.append(EquationValue('가스 변동단가 · 사용자 입력', f'{_n(price)} 원/m³'))
        gas_saved = fsum(row['gas_before_m3'] - row['gas_after_m3'] for row in trace['rows'])
        amount = gas_saved * price
        outputs.append(_matched('연료 변동비 절감 · 전 기간',
                                f'{_n(gas_saved)} m³ × {_n(price)} 원/m³ ≈ {_n(amount, 2)}원',
                                amount, plan['energy_by_shape'][shape]['variable_cost_reduction_krw'], '원', 2))
    return inputs, steps, outputs


def _voc(result):
    from clicomap.assistant.voc_intake import VOLUME_FIELD, VOLUME_LABELS
    from .voc import quantity_conversions

    doc = result['document']
    if doc['request']['mode'] != 'material_scenario' or len(doc['rows']) != 1:
        return None
    row = doc['rows'][0]
    inputs, steps, outputs = [], [], []
    fields = result['adapter_request']['fields']
    reference = fields.get(VOLUME_FIELD)
    paints = doc['reference_snapshot'].get('paint_content_references', {})
    air_reference = doc['reference_snapshot'].get('airborne_reference')
    conversions = quantity_conversions(result)

    def add(name, operands, formula, calculated, recorded):
        checked=_matched(name,formula,calculated,recorded,'kg',6)
        inputs.append(EquationValue(name,operands))
        steps.append(EquationValue(name,formula+' ≈ '+checked.analysis_value,checked.analysis_value))
        outputs.append(EquationValue(name,checked.analysis_value,checked.analysis_value))

    contained, released = {}, {}
    for side, label in (('base', '기준'), ('policy', '대안')):
        saved = row[side]
        snapshot = saved['input_snapshot']
        quantity, content, percent = (snapshot[key] for key in ('quantity', 'content', 'airborne_pct'))
        if quantity is None or content is None:
            return None
        volume = snapshot['basis'] == 'volume'
        units = ('L', 'g/L') if volume else ('kg', '질량%')
        divisor = 1000 if volume else 100
        paint = paints.get(fields.get(side+'_content_ref'))
        source = f" · 시험 참고 KTR {paint['report']}" if paint else ''
        if reference in VOLUME_LABELS and (volume or side in conversions):
            source += ' · '+VOLUME_LABELS[reference]
        operands = f'{_n(quantity,6)} {units[0]} · {_n(content,6)} {units[1]}{source}'
        operand = _n(quantity,6)
        if conversion := conversions.get(side):
            from clicomap.planning.voc import convert_quantity

            raw,unit,density=(conversion[key] for key in ('quantity','unit','density'))
            if not isclose(convert_quantity(raw,unit,density),quantity):
                raise ValueError(f'{label} 제품의 사용량 환산값과 저장된 분석 값이 다릅니다.')
            symbol='×' if unit=='L' else '÷'
            operand=f'({_n(raw,6)} {symbol} {_n(density,6)})'
            operands=f'{_n(raw,6)} {unit} · 밀도 {_n(density,6)} kg/L → '+operands
        mass = quantity * content / divisor
        contained[side]=mass
        add(f'{label} 함유 VOC',operands,f'{operand} × {_n(content,6)} ÷ {divisor:,}',mass,
            _metric(result,f'{label} 함유 VOC'))
        if percent is not None:
            air = mass * percent / 100
            released[side]=air
            basis='공개 EPA AP-42 무방지 도장 가정' if air_reference and fields.get(side+'_airborne') is None else '입력 분율'
            add(f'{label} 공기방출 VOC',f'함유 {_n(mass,6)} kg · {_n(percent,6)}% ({basis})',
                f'{_n(mass,6)} × {_n(percent/100,8)}',air,saved['conditional_air_voc_kg'])
    base,alt=contained['base'],contained['policy']
    add('함유 VOC 기준−대안','기준 함유량 − 대안 함유량',f'{_n(base,6)} − {_n(alt,6)}',
        base-alt,doc['result']['conditional_contained_voc_change_kg'])
    if len(released)==2:
        base,alt=released['base'],released['policy']
        add('공기방출 VOC 기준−대안','기준 방출량 − 대안 방출량',f'{_n(base,6)} − {_n(alt,6)}',
            base-alt,_metric(result,'공기방출 VOC 감소'))
    return inputs, steps, outputs


def _health(result):
    doc = result['document']
    assessment = doc.get('assessment')
    if not assessment:
        return None
    if sensitivity:=doc.get('sensitivity'):
        return _health_sensitivity(result,sensitivity)
    selected = doc['context']['selected_region']
    regions = {item['id']: item for item in doc['evidence']['regions']}
    rows = [row for row in assessment['rows'] if selected in ('ALL', row['region'])]
    if not rows:
        return None
    request = assessment['request']
    risk = request['risk']
    population = {(row['region'], row['year']): row for row in request['population']}
    hr, increment = risk['central'], risk['increment_ug_m3']
    beta = log(hr) / increment
    vsl, price_year = request['valuation']['central'], request['price_year']
    deaths, benefits = [], []
    for row in rows:
        pop = population[row['region'], row['year']]
        rate = pop['baseline_per_100000_year']
        delta = row['delta_pm25_ug_m3']
        baseline = pop['population'] * rate / 100000
        events = baseline * -expm1(beta * delta)
        factor = (1 + request['discount_rate']) ** (row['year'] - price_year)
        deaths.append(events)
        benefits.append(events * vsl / factor / 100)
        if len(deaths) == 1:
            receptor = regions[row['region']]
            inputs = [_matched(f"{receptor['name']} · 공개 모사의 인구가중 PM2.5 차이",
                               f'{delta:+g} µg/m³ · 대안−기준', -delta, -receptor['delta_pm25_pwc_ug_m3'],
                               'µg/m³ 감소량'),
                      EquationValue(f"{request['age_min']}세 이상 인구 · 기저 사망률 이전",
                                    f"{pop['population']:,}명 · 연 {_n(rate)}명/10만 명"),
                      EquationValue('역학연구 중심 위험비', f'PM2.5 {_n(increment)} µg/m³당 {_n(hr, 6)}배')]
            steps = [EquationValue('기준 기대 사망 · 인구 × 연 기저율',
                                   f"{pop['population']:,} × {_n(rate)} ÷ 100,000 ≈ {_n(baseline, 2)}명/년"),
                     EquationValue('농도당 로그 위험 계수 β', f'ln({_n(hr, 6)}) ÷ {_n(increment)} ≈ {_n(beta, 7)}'),
                     EquationValue('회피 사망 · 농도차의 지수 응답',
                                   f'{_n(baseline, 2)} × (1 − exp({_n(beta, 7)} × ({delta:+g}))) ≈ {_n(events, 2)}명/년')]
    total_deaths, total_benefits = fsum(deaths), fsum(benefits)
    region_scope = f'{len(rows)}개 권역 합계' if selected == 'ALL' else regions[selected]['name']
    benefit_formula = (f'권역별 회피 사망 × {_n(vsl, 4)}백만원 ÷ 할인계수 ÷ 100의 합'
                       if len(rows) > 1 or factor != 1 else
                       f'{_n(total_deaths, 4)}명 × {_n(vsl, 4)}백만원/명 ÷ 100 ≈ {_n(total_benefits, 2)}억원')
    outputs = [_matched(f'조건부 회피 사망 · {region_scope}', f'{_n(total_deaths, 2)}명/년',
                        total_deaths, _metric(result, '조건부 회피 사망'), '명/년', 2),
               _matched(f'조건부 연간 편익 · {price_year}년 가격', benefit_formula,
                        total_benefits, _metric(result, '조건부 편익'), '억원', 2)]
    return inputs, steps, outputs


def _health_sensitivity(result, comparison):
    doc=result['document'];assessment=comparison['assessment'];request=assessment['request']
    selected=doc['context']['selected_region']
    rows=[row for row in assessment['rows'] if selected in ('ALL',row['region'])]
    key=comparison['input']['key']
    name, unit={'exposure':('연평균 인구가중 PM2.5','µg/m³'),
                'risk':('노출 10µg/m³당 위험비','배'),
                'valuation':('통계적 사망위험 가치','백만원/명')}[key]
    prior,value=comparison['original'],comparison['input']['value']
    hr=request['risk']['central'];inc=request['risk']['increment_ug_m3']
    vsl=request['valuation']['central'];beta=log(hr)/inc
    one=rows[0];delta=one['delta_pm25_ug_m3']
    reference_count=one['reference_expected_deaths'];pop=one['population']
    baseline=next(r['baseline_per_100000_year'] for r in request['population'] if r['region']==one['region'])
    after=comparison['scenario'];before=comparison['reference']
    deaths=fsum(r['reference_expected_deaths']*-expm1(beta*r['delta_pm25_ug_m3']) for r in rows)
    benefit=deaths*vsl/100  # The single-year sensitivity holds the reference year and zero discount.
    region=next((record['name'] for record in doc['evidence']['regions'] if record['id']==selected),'5개 권역 합계')
    inputs=[EquationValue('변경 · '+name,f'{_n(prior,4)} → {_n(value,4)} {unit} · 사용자 가정'),
            EquationValue('고정 · 대상과 기간',f"{region} · {request['age_min']}세 이상 뇌혈관 사망 · 연간 · {request['price_year']}년 가격"),
            EquationValue('고정 · 기준 인구와 사망률',f'{pop:,}명'+(' · 첫 권역' if len(rows)>1 else '')+f' · {_n(baseline)}명/10만명·년')]
    if key!='exposure' and len(rows)==1:
        inputs.append(EquationValue('고정 · 공개 모사의 연평균 노출차',f'{delta:+g} µg/m³'))
    if key!='risk':
        inputs.append(EquationValue('고정 · 역학연구 중심 위험비',f'{_n(hr,6)}배/{_n(inc)} µg/m³'))
    if key!='valuation':
        inputs.append(EquationValue('고정 · 사망위험 가치',f'{_n(vsl,4)}백만원/명'))
    if key=='valuation':
        steps=[EquationValue('회피 사망 기대값 유지',f'{_n(before["deaths"],4)} → {_n(deaths,4)}명/년')]
    else:
        steps=[EquationValue('기준 기대 사망'+(' · 첫 권역' if len(rows)>1 else ''),
                               f'{pop:,} × {_n(baseline)} ÷ 100,000 ≈ {_n(reference_count,2)}명/년'),
               EquationValue('농도당 로그 위험 계수',f'ln({_n(hr,6)}) ÷ {_n(inc)} ≈ {_n(beta,7)}'),
               EquationValue('비선형 노출 응답'+(' · 첫 권역' if len(rows)>1 else ''),
                               f'{_n(reference_count,2)} × (1 − exp({_n(beta,7)} × ({delta:+g}))) ≈ {_n(one["avoided_deaths"]["central"],2)}명/년')]
        if len(rows)>1:
            terms=' + '.join(f'({_n(r["avoided_deaths"]["central"],4)})' for r in rows)
            steps.append(EquationValue('권역별 회피 사망을 합산',terms+f' ≈ {_n(deaths,2)}명/년'))
    steps.append(EquationValue('2024년 가격으로 환산',f'{_n(deaths,4)} × {_n(vsl,4)} ÷ 100 ≈ {_n(benefit,2)}억원/년'))
    outputs=[_matched('회피 사망 · 공개 사례 → 가정',f'{_n(before["deaths"],2)} → {_n(after["deaths"],2)}명/년',
                       deaths,_metric(result,'가정의 회피 사망 기대값'),'명/년',2),
             _matched('편익 · 공개 사례 → 가정',f'{_n(before["benefit"],2)} → {_n(after["benefit"],2)}억원/년',
                       benefit,_metric(result,'가정의 편익'),'억원/년',2)]
    return inputs,steps,outputs


def substitutions(result):
    """The recorded calculations that have a compact, worked explanation."""
    if result['kind'] == 'calendar':
        return _calendar(result['document'])
    if result['kind'] == 'voc':
        return _voc(result)
    if result['kind'] == 'regional_iam':
        return _health(result)
    return None
