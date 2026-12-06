"""A compact first view of inputs, substitutions and the saved analysis."""

from collections import Counter
from math import fsum

from .model_implementation import forecast_review_pairs
from .worked_model import EquationValue, _matched, _n


def _display(item):
    value = item['value']
    value = _n(value, 5) if type(value) in (int, float) else str(value)
    return f"{value} {item['unit']}".strip()


def _saved(items, limit=4):
    return [EquationValue(item['label'], _display(item)) for item in items
            if item['value'] is not None and isinstance(item['value'], (str, float, int))][:limit]


def _assessment_return(result,columns):
    from clicomap.assistant.policy_assessment_return import facts

    scope=facts(result)
    if not scope:
        return columns
    if 'pair_window_days' in scope:
        return columns
    if 'calendar_active' in scope and result['document'].get('species_ledger'):
        return vehicle_calendar_summary(result,columns)
    inputs,steps,outputs=columns
    doc=result['document']
    plan=doc['request']
    meta=(plan['provenance'] if result['kind']=='pathway' else result['adapter_request']['fields'])['assessment_return']
    linked=[EquationValue('이어받아 다시 계산한 조건',f"{scope['region']} · {scope['period']} · {scope['implementation']}\n원래 계산 기록 {scope['source_revision']}")]
    if scope['budget'] is not None:
        label='공공지원 한도' if result['kind']=='portfolio' else '적용한 예산 총액'
        linked.append(EquationValue(label,f"{_n(scope['budget'],2)}원"))
    checks=[]
    if scope['month'] and (change:=meta.get('budget_change')):
        checks.append(EquationValue('예산 대입',f"{change['month']} 교부 {_n(change['before'],2)} → {_n(change['after'],2)}원\n"
                                    f"{_n(change['after'],2)} + 다른 달 교부 {_n(change['other'],2)} = {_n(scope['budget'],2)}원"))
    requested=[]
    if result['kind']=='pathway':
        for name in meta['pollutants']:
            total=doc['totals'][name]
            if total['low_kg'] is None:
                requested.append(EquationValue(name+' 순감축','효과 자료 필요 · '+', '.join(total['unknown_policies'])))
                continue
            value=_n(total['low_kg'],4)+' kg'
            first=doc['monthly'][0]['effects'][name]
            checks.append(EquationValue(name+' 월별 순감축 누적',f"{doc['monthly'][0]['month']} · 각 경우의 첫 달 감축 {_n(first['known_low_kg'],4)}~{_n(first['known_high_kg'],4)} kg\n"
                                        'min(각 효과 경우에서 월별 감축의 합) = '+value))
            requested.append(EquationValue(name+' 누적 최소 감축',value))
    if requested:
        labels={row.label for row in requested}
        outputs=[*requested,*(row for row in outputs if row.label not in labels)]
    return [*linked,*inputs], [*checks,*steps], outputs


def shore_vessel_summary(result, columns):
    """Keep the first view short while the calculation stage retains every formula."""
    from clicomap.planning.shore_vessel_reference import PM25_PM10_SHARE

    doc = result['document']
    fields = result['adapter_request']['fields']
    vessel = doc['ship_reference']
    x = doc['results']
    inputs, formulas, outputs = ({row.label: row for row in col} for col in columns)
    energy = _n(x['energy'], 5)
    power = _n(doc.get('connected_power_kw', doc['power_kw']))
    hours = _n(doc.get('connected_hours', fields['hours']))
    retained = _n(fields['retained'])
    basis = [EquationValue('육상전력 사용 범위', f'{power} kW전기 · 접속 {hours}시간 · 선내 발전 유지 {retained}%'),
             inputs.get('선내 NOx 대용값') or inputs['현장 NOx 대체량 계수']]
    for row in (inputs.get('전력 공급 NOx 대용값') or inputs.get('전력 공급 NOx 계수'),
                inputs.get('선내 PM·SO₂ 대용값'), inputs.get('선내 CO·VOC 대용값')):
        if row:
            basis.append(row)
    nox_step = (EquationValue('NOx 순감축', f"{_n(x['onsite'], 5)} − {_n(x['grid'], 5)} ≈ {_n(x['net'], 5)} kg")
                if 'net' in x else formulas['현장 NOx 대체량'])
    steps = [EquationValue('대체된 축출력 에너지',
              f"{power} × {hours} × (1 − {retained}/100) = {energy} kWh전기"
              f" → {energy} ÷ ({_n(vessel['efficiency_pct'])}/100) ≈ {_n(vessel['shaft_kwh'], 5)} kWh축"),
             nox_step]
    nox_output = outputs.get('NOx 순감축') or outputs['항만 현장 NOx 대체량']
    results = [outputs['육상전력 사용량'], nox_output]
    if '선내 PM10' in formulas:
        steps += [EquationValue('선내 PM10·PM2.5', formulas['선내 PM10'].expression
                                + f" · PM2.5는 PM10의 {PM25_PM10_SHARE:.0%} ≈ {outputs['선내 PM2.5 직접 대체량'].expression}"),
                  formulas['선내 SO₂']]
        results += [EquationValue('선내 직접 PM2.5 · PM10', outputs['선내 PM2.5 직접 대체량'].expression
                                  + ' · ' + outputs['선내 PM10 직접 대체량'].expression),
                    outputs['선내 SO₂ 직접 대체량']]
    if 'SO₂ 기준 순감축' in outputs:
        basis[1:] = [inputs['발전단 SOx 대용값'], inputs['선내 PM·SO₂ 대용값']]
        steps = [steps[0], formulas['선내 SO₂'], formulas['전력 공급 SOx'], formulas['SO₂ 기준 순감축']]
        results = [nox_output, outputs['선내 SO₂ 직접 대체량'], outputs['전력 공급 SOx'], outputs['SO₂ 기준 순감축']]
        return basis, steps, results
    if '선내 CO·VOC' in formulas:
        steps.append(formulas['선내 CO·VOC'])
        results.append(outputs['선내 CO·VOC 직접 대체량'])
    return basis, steps, results


def _monthly_terms(values, *, digits, limit=3):
    nonzero=[value for value in values if value]
    groups=list(Counter(nonzero).items())
    terms=[f'{count} × {_n(value,digits)}' if count>1 else _n(value,digits) for value,count in groups[:limit]]
    if extra:=groups[limit:]:
        terms.append(f"나머지 {sum(count for _,count in extra)}개월 합계 {_n(fsum(value*count for value,count in extra),digits)}")
    return ' + '.join(terms) or '0'


def _action_totals(trace, *, monthly=False):
    actions = [row for row in trace['rows'] if row['quantity'] or row['cost'] or row['contribution_kg']]
    if monthly:
        inputs = [EquationValue(row['name'], f"{_n(row['quantity'], 0)}{row['unit']} · 설치 {_n(row['installation'], 0)}원 · "
                                f"운영 {_n(row['operation'], 0)}원" + (
                                    f" · 연 감축계수 {_n(row['annual_rate'])}kg/{row['unit']}" if row['annual_rate'] is not None else ''))
                  for row in actions]
    else:
        inputs = [EquationValue(row['name'], f"{_n(row['quantity'], 0)}대 · {_n(row['unit_cost'], 0)}원/대" + (
                                    f" · {_n(row['unit_kg'], 5)}kg/대" if row['unit_kg'] is not None else ''))
                  for row in actions]
    if monthly and len(inputs) > 3:
        inputs = inputs[:3] + [EquationValue('추가 정책', f'{len(actions)-3}개 · 아래 정책별 원장')]
    cost = trace['spend'] if monthly else trace['cost']
    reduction = trace['total'] if monthly else trace['total_kg']
    expense = ' + '.join(_n(row['cost'], 0) for row in actions[:3])
    effects = ' + '.join(_n(row['contribution_kg']) for row in actions[:3])
    if len(actions) > 3:
        expense += ' + 나머지 정책 지출'
        effects += ' + 나머지 정책 기여'
    inputs.insert(0, EquationValue('검토 예산', _n(trace['budget'], 0)+'원'))
    if monthly and actions and all('monthly_operation' in row and 'monthly_contribution' in row for row in actions):
        expenses=[]
        contributions=[]
        for row in actions[:3]:
            fixed=_n(row['installation'],0)
            operations=_monthly_terms(row['monthly_operation'],digits=3)
            expenses.append(f'({fixed} + {operations})' if row['operation'] else fixed)
            effect=_monthly_terms(row['monthly_contribution'],digits=5)
            contributions.append(f'({effect})' if ' + ' in effect else effect)
        if more:=actions[3:]:
            expenses.append(f"나머지 정책 지출 {_n(fsum(row['cost'] for row in more),0)}")
            contributions.append(f"나머지 정책 기여 {_n(fsum(row['contribution_kg'] for row in more),5)}")
        expense,effects=' + '.join(expenses),' + '.join(contributions)
    elif not monthly:
        expense = ' + '.join(f"{row['quantity']:,} × {row['unit_cost']:,}" for row in actions)
        effects = ' + '.join(f"{row['quantity']:,} × {_n(row['unit_kg'], 5)}" for row in actions)
    equations = [EquationValue('정책별 지출 합계', f'{expense or "0"} ≈ {_n(cost, 0)}원'),
                 EquationValue(f"{trace['primary']} 감축 기여 합계", f'{effects or "0"} ≈ {_n(reduction)} kg')]
    remaining = trace['cash'] if monthly else trace['remaining']
    if monthly:
        reasons = list(dict.fromkeys(row['reason'] for row in trace['rows']))
    else:
        equations.append(_matched('예산 잔액', f"{_n(trace['budget'], 0)} − {_n(cost, 0)}",
                                  trace['budget']-cost, remaining, '원', 0))
        reasons = list(dict.fromkeys(reason for items in trace['constraints'].values() for reason in items))
    outputs = [EquationValue('계산에 쓴 지출', _n(cost, 0)+'원'),
               EquationValue(f"{trace['primary']} 최소 경우 감축량", _n(reduction)+' kg'),
               EquationValue('마지막 월 가용 잔액' if monthly else '예산 잔액', _n(remaining, 0)+'원')]
    if not monthly and (goals := trace.get('goals')):
        inputs.insert(1,EquationValue('최소 순감축 목표',
                                     ' · '.join(f'{species} {_n(target)}kg 이상' for species,target,_ in goals)))
        for species,target,minimum in goals[:3]:
            goal,achieved = _n(target),_n(minimum)
            equations.append(EquationValue(f'{species} 감축 목표 대조',
                                           f'{achieved} − {goal} ≈ {_n(minimum-target)} kg'))
            outputs.append(EquationValue(f'{species} 조건부 최소 순감축', f'{achieved}kg · 목표 {goal}kg'))
    if reasons:
        outputs.append(EquationValue('추가 발주 점검' if monthly else '선택을 제한한 조건', ' · '.join(reasons[:2])))
    return inputs, equations, outputs


def _road(result):
    from clicomap.planning.road_treatment import MAX_DAY, SPECIES, _schedule
    from clicomap.planning.road_treatment_cost import MATERIAL_INPUTS, uses_material
    from clicomap.planning.road_treatment_reference import COST_COLUMN, resolve

    fields, reference = resolve(result['adapter_request']['fields'])
    inputs = [EquationValue('도로 전체 길이', f"{_n(fields['total_km'])} km")]
    if fields.get('region_name'):
        inputs[0] = EquationValue('대상 도로', f"{fields['region_name']} · {_n(fields['total_km'])} km")
    equations, outputs = [], []
    metrics = {row['label']: row['value'] for row in result['metrics']}
    rows = result['tables']['대안별 작업과 효과']
    daily = result['tables']['일차별 살포·유효 거리']

    def paired(label, values, unit):
        return EquationValue(label, f'A안 {values[0]} · B안 {values[1]} {unit}')

    work = []
    schedule_proofs = []
    for option in 'AB':
        length, visits = (fields[option][key] for key in ('km', 'visits'))
        days = _schedule(fields[option])
        relation = {'same': '같은 구간', 'disjoint': '비중첩 구간'}.get(fields[option].get('segment_relation'))
        details = [f'{_n(length)} km/회 × {visits}회']
        if days:
            listed = ', '.join(map(str, days[:8]))
            details.append(listed+'일차'+(f' 외 {len(days)-8}회' if len(days) > 8 else ''))
        if rule := fields[option].get('schedule_rule'):
            start, interval = rule['start_day'], rule['interval_days']
            details.append(f'{interval}일 간격')
            steps = ','.join(map(str, range(visits))) if visits <= 5 else f'0, 1, …, {visits-1}'
            schedule_proofs.append(f'{option}안 {start}+({steps})×{interval} → {listed}일차')
        if relation:
            details.append(relation)
        if (area := fields[option].get('area_m2_per_visit')) is not None:
            details.append(f'입력 면적 {_n(area, 6)} m²/회')
        inputs.append(EquationValue(option+'안 실제 입력', ' · '.join(details)))
        saved = metrics[option+'안 살포 거리 합계']
        _matched('살포 거리 합계', '', length * visits, saved, 'km')
        work.append(f'{_n(length)} × {visits} = {_n(saved)}')
    equations.append(paired('살포 거리 합계', work, 'km'))
    outputs.append(paired('살포 거리 합계', [_n(metrics[r['대안']+' 살포 거리 합계']) for r in rows], 'km'))
    if schedule_proofs:
        equations.append(EquationValue('반복 살포일 전개', ' · '.join(schedule_proofs)))

    if duration := fields.get('duration'):
        basis = '공개 참고 · 도심도로 1~2일' if reference and reference['used_for_duration'] else '가정'
        inputs.append(EquationValue('살포 1회 유효 기간', f'{duration}일 · {basis}'))
        coverage_proofs = []
        for row in rows:
            option = fields[row['대안'][0]]
            length, visits = option['km'], option['visits']
            bounds = []
            proofs = []
            for bound in ('하한', '상한'):
                if option.get('days') or option.get('schedule_rule'):
                    distances = Counter(entry[f'유효 거리 {bound}(km)'] for entry in daily if entry['대안'] == row['대안'])
                    distances.pop(0, None)
                    total = fsum(km * days for km, days in distances.items())
                    terms = [f'{_n(km)}×{days}' for km, days in sorted(distances.items())]
                    expression = '+'.join(terms) if len(terms) <= 4 else f'일별 유효거리 {sum(distances.values())}일 합계'
                else:
                    days = duration
                    relation = option.get('segment_relation')
                    if relation == 'disjoint' or bound == '상한':
                        days = duration * visits if relation != 'same' else duration + min(MAX_DAY-1, (visits-1)*duration)
                    total, expression = length * days, f'{_n(length)}×{days}'
                saved = metrics[f"{row['대안']} 유효 거리·일 {bound}"]
                _matched('유효 거리·일', '', total, saved, 'km·일')
                bounds.append(saved)
                proofs.append(expression)
            shown = row['유효 거리·일(km·일)']
            coverage_proofs.append(f'{proofs[0]} = {shown}' if bounds[0] == bounds[1] else f'({proofs[0]} ~ {proofs[1]}) = {shown}')
        equations.append(paired('유효 거리·일 · 중복 반영', coverage_proofs, 'km·일'))
        outputs.append(paired('유효 거리·일', [row['유효 거리·일(km·일)'] for row in rows], 'km·일'))
        if sensitivity := result['tables'].get('공개 참고 약효 민감도'):
            near_end = reference['duration_days'][1]
            values = [row['유효 거리·일(km·일)'] for row in sensitivity if row['유효 기간(일)']==near_end]
            outputs.append(paired(f'약효 {near_end}일일 때 유효 거리·일', values, 'km·일'))

    uses_width = any('area_m2_per_visit' not in fields[role] for role in 'AB')
    material_inputs = [f'{label} {_n(fields[key], 6)} {unit}' for key, (label, unit, _) in MATERIAL_INPUTS.items()
                       if key in fields and (key != 'spray_width_m' or uses_width)]
    if material_inputs:
        inputs.append(EquationValue('약품비에 쓴 값 · 가정', ' · '.join(material_inputs)))
    for label, unit, source_key, factor in (
        ('반복 포함 살포 면적', 'm²', '살포 거리 합계(km)', 'spray_width_m'),
        ('약품 사용량', 'L', '반복 포함 살포 면적(m²)', 'dose_l_m2'),
        ('약품비', '원', '약품 사용량(L)', 'price_krw_l'),
    ):
        column = f'{label}({unit})'
        if not any(column in row for row in rows):
            continue
        expressions = []
        for row in rows:
            if column not in row:
                expressions.append('면적 확인 필요')
                continue
            manual_area = fields[row['대안'][0]].get('area_m2_per_visit') if factor == 'spray_width_m' else None
            before = row['횟수'] if manual_area is not None else row[source_key]
            multiplier = 1000 if factor == 'spray_width_m' and manual_area is None else 1
            rate = manual_area if manual_area is not None else fields[factor]
            value = row[column]
            term = f'{_n(before, 6)}'+('×1,000' if multiplier == 1000 else '')+f'×{_n(rate, 6)}'
            _matched(label, '', before * multiplier * rate, value, unit)
            expressions.append(term+' = '+_n(value, 6))
        equations.append(paired(label, expressions, unit))
        outputs.append(paired(label, [_n(row[column], 6) if column in row else '면적 확인 필요' for row in rows], unit))

    if reference:
        dose = reference['dose_g_m2']
        inputs.append(EquationValue('염화칼슘 면적당 투입량', f'{dose:g} g/m² · 국내 도로 실증'))
        label = '염화칼슘 필요량'
        column = label+'(kg)'
        if any(column in row for row in rows):
            proofs, values = [], []
            for row in rows:
                if column not in row:
                    proofs.append('살포 면적 확인 필요')
                    values.append('살포 면적 확인 필요')
                    continue
                area, mass = row['반복 포함 살포 면적(m²)'], row[column]
                formula = f'{_n(area, 6)} × {dose:g} ÷ 1,000'
                _matched(label, formula, area*dose/1000, mass, 'kg')
                proofs.append(formula+' = '+_n(mass, 6))
                values.append(_n(mass, 6))
            equations.append(paired(label, proofs, 'kg'))
            outputs.append(paired(label, values, 'kg'))
        if purchase := reference.get('purchase_price'):
            paid, quantity = purchase['paid_krw'], purchase['purchase_kg']
            inputs.insert(1, EquationValue('구리시 납품 실제 지급 · 대용', f'{paid:,}원 / {quantity:,}kg · 동일 규격 가정'))
            proofs, values = [], []
            for row in rows:
                if COST_COLUMN not in row:
                    proofs.append('살포 면적 확인 필요')
                    values.append('살포 면적 확인 필요')
                    continue
                mass, saved = row[column], row[COST_COLUMN]
                formula = f'{_n(mass, 6)} × ({paid:,} ÷ {quantity:,})'
                _matched('공개 단가 적용 자재비', formula, mass * (paid / quantity), saved, '원')
                proofs.append(formula+' = '+_n(saved, 2))
                values.append(_n(saved, 2))
            if any(COST_COLUMN in row for row in rows):
                equations.insert(1, paired('공개 단가 적용 자재비', proofs, '원'))
                outputs.insert(1, paired('공개 단가 적용 자재비', values, '원'))

    cost_items = [(key, label, unit) for key, label, unit in (
        ('per_km_krw', '거리 살포비', '원/km'), ('per_visit_krw', '출동비', '원/회')) if key in fields]
    if cost_items:
        rates = ' · '.join(f'{_n(fields[key], 6)} {unit}' for key, _, unit in cost_items)
        scope = fields.get('distance_includes_material')
        if uses_material(fields) and 'per_km_krw' in fields:
            rates += ' · '+('약품비 포함' if scope is True else '약품비 별도' if scope is False else '약품비 포함 여부 확인')
        inputs.append(EquationValue('가정한 작업비 단가', rates))
        combined = '입력 비용 합계(원)' in rows[0]
        if any('비용 확인' in row for row in rows):
            affected = ', '.join(row['대안'] for row in rows if '비용 확인' in row)
            outputs.append(EquationValue('합계 보류', affected+' 약품비가 포함 작업비보다 큼'))
        groups = [('입력 비용 합계', cost_items)] if combined else [(item[1], [item]) for item in cost_items]
        for label, group in groups:
            costs = []
            for row in rows:
                quantities = {'per_km_krw': row['살포 거리 합계(km)'], 'per_visit_krw': row['횟수']}
                terms = [f'{_n(quantities[key])}×{_n(fields[key], 6)}' for key, _, _ in group]
                components = [quantities[key] * fields[key] for key, _, _ in group]
                if combined and scope is False:
                    components.append(row['약품비(원)'])
                    terms.append(_n(row['약품비(원)'], 6))
                total = fsum(components)
                checked = _matched(label, '+'.join(terms), total, row[label+'(원)'], '원', 6)
                costs.append(checked.expression+' = '+_n(total, 6))
            equations.append(paired(label, costs, '원'))
            outputs.append(paired(label, [_n(row[label+'(원)'], 6) for row in rows], '원'))

    for species in SPECIES:
        baseline, rate = fields.get(species+'_baseline'), fields.get(species+'_reduction')
        if duration is None or baseline is None or rate is None:
            continue
        inputs.append(EquationValue(species+' 기준 배출·저감률 · 가정', f'{_n(baseline, 6)} kg/km/일 · {_n(rate, 6)}%'))
        label = species+' 조건부 감축'
        proofs = []
        for row in rows:
            for bound in ('하한', '상한'):
                coverage = metrics[f"{row['대안']} 유효 거리·일 {bound}"]
                saved = metrics[f"{row['대안']} {species} 감축 {bound}"]
                _matched(label, '', coverage * baseline * rate / 100, saved, 'kg')
            proofs.append(f"{_n(baseline, 6)}×{_n(rate, 6)}/100×({row['유효 거리·일(km·일)']}) ≈ {row[label+'(kg)']}")
        equations.append(paired(label, proofs, 'kg'))
        outputs.append(paired(label, [row[label+'(kg)'] for row in rows], 'kg'))
    return inputs, equations, outputs


def _point_forecast(result, record, trace):
    if record is None:
        return None
    center, lower, median, upper = (float(record[key]) for key in ('center', 'q05', 'q50', 'q95'))
    doc = result['document']['forecast']
    inputs = _saved(result['inputs'], 3) + [EquationValue('마지막 입력 관측 · 전일',
        _n(doc['previous'],5)+' µg/m³'),EquationValue('결합에 쓴 중심·분위수',
        f"중심 {_n(center, 5)} · q05 {_n(lower, 5)} · q50 {_n(median, 5)} · q95 {_n(upper, 5)} µg/m³")]
    if doc['observed'] is not None:
        inputs.append(EquationValue('대상일 관측 · 평가용',_n(doc['observed'],5)+' µg/m³'))
    low_expression = f'max(0, {_n(center, 5)} + {_n(lower, 5)} − {_n(median, 5)})'
    high_expression = f'{_n(center, 5)} + {_n(upper, 5)} − {_n(median, 5)}'
    equations = [_matched('범위 하한', low_expression, max(0, center+lower-median), doc['lower'], 'µg/m³'),
                 _matched('범위 상한', high_expression, center+upper-median, doc['upper'], 'µg/m³')]
    if trace and {'intercept', 'prior_pm', 'calendar', 'weather', 'floor'} <= trace.keys():
        terms = [trace[key] for key in ('intercept', 'prior_pm', 'calendar', 'weather', 'floor')]
        terms = [term for term in terms if term] or [0.]
        equations.insert(0, _matched('예상 농도 · 절편·농도·계절·기상·하한', ' + '.join(f'({_n(term, 5)})' for term in terms),
                                     fsum(terms), center, 'µg/m³'))
    elif result['document'].get('center_kind') == 'persistence' or trace and trace.get('method') == 'persistence':
        equations.insert(0, _matched('예상 농도 · 전일 관측 유지', _n(doc['previous']), doc['previous'], center, 'µg/m³'))
    return inputs, equations, _saved(result['metrics'])


def _review(result):
    doc = result['document']
    if doc.get('policy_replay'):
        return _replay(result)
    if 'clock_accuracy' in doc:
        from .forecast_clock_accuracy import columns

        return columns(doc)
    if doc.get('display_intent') == 'decision' and (selected := doc.get('decision_selected')):
        from clicomap.planning.forecast_decision import RESPONSE_RULES, label as decision_label

        onset = doc['focus']['subset'] == 'onset'
        events = selected['onset_n'] if onset else selected['events']
        misses = selected['onset_misses'] if onset else selected['fn']
        event = doc['decision']
        scope = EquationValue('대상 지역 · 평가 기간',f"{doc['region_name']} · {doc['start']} ~ {doc['end']}")
        criterion = EquationValue('경보 조건',f"{decision_label(event)} · {RESPONSE_RULES[event['rule']]} · {selected['n']:,} 지역·일")
        inputs = [scope,*_saved(item for item in result['inputs'] if item['label']!='경보 조건'),criterion]
        rows = [EquationValue('실제 조건 해당 − 해당일 포착', f'{events} − {events - misses} = {misses}일'),
                EquationValue('모의 경보 − 실제 조건 포착', f"{selected['issued']} − {selected['tp']} = {selected['fp']}일")]
        return inputs, rows, _saved(result['metrics'])
    from clicomap.planning.forecast_input_clock import cutoff_window
    from .forecast_review_summary import criteria_label

    focus = doc.get('focus') or {}
    reference = focus.get('reference','hybrid_cqr')
    horizon = doc.get('input_clock', {}).get('horizon',1)
    score_rows = doc.get('focus_scores') or [row for row in doc['scores'] if row['subset']=='all']
    selected = next(row for row in score_rows if row['model']==reference and row.get('horizon',horizon)==horizon)
    basis = criteria_label(doc)
    window = doc['start'],doc['end']
    dates = cutoff_window(window,horizon)
    rows = forecast_review_pairs(doc)
    inputs = [EquationValue('대상 지역 · 평가 기간',f"{doc['region_name']} · {' ~ '.join(window)}"),
              EquationValue(f'달력상 입력 기준 · 대상일 − {horizon}일',' ~ '.join(dates)),
              EquationValue('검토 모형',selected['label']),
              EquationValue('관측 채점 기준',f'{basis} · 전체 유효 {doc["pairs"]:,}건')]
    outputs = _saved(result['metrics'])
    changes = []
    if threshold := doc.get('threshold_review'):
        a,b = threshold['base'],threshold['changed']
        inputs[-1] = EquationValue('건수 비교의 관측 기준',f"{a['label']} → {b['label']} · 공통 {threshold['valid_pairs']}건")
        changes.append(EquationValue('기준 변경 후 해당 관측 건수 차이',f"{b['count']} − {a['count']} = {threshold['difference']:+d}건"))
        outputs.insert(0,EquationValue('건수 비교',f"{a['count']}건 → {b['count']}건 · {threshold['difference']:+d}건"))
    if calendar := doc.get('calendar_review'):
        if calendar['previous_window']:
            inputs.insert(1,EquationValue('변경 전 평가 기간',' ~ '.join(calendar['previous_window'])))
            outputs.insert(0,EquationValue('달력상 마지막 관측일 전후',' ~ '.join(calendar['previous_input_window'])+' → '+' ~ '.join(dates)))
        else:
            outputs.insert(0,EquationValue('달력상 마지막 관측일',' ~ '.join(dates)))
        changes.append(EquationValue('첫째·마지막 대상일에서 차감',
                                      f"{window[0]} − {horizon}일 = {dates[0]} · {window[1]} − {horizon}일 = {dates[1]}"))
    if not rows:
        return inputs,changes + [EquationValue('조건을 충족한 관측','조건에 해당하는 예측·관측 쌍 = 0건')],outputs + [
            EquationValue('이 조건의 오차·포함률','해당 관측이 없어 채점 보류')]
    first = rows[0]
    errors = [row['predicted']-row['observed'] for row in rows]
    absolute = fsum(map(abs,errors))
    hits = sum(row['lower'] <= row['observed'] <= row['upper'] for row in rows)
    n = len(rows)
    inputs.append(EquationValue(f"{first['date']} 예측·관측",f"{_n(first['predicted'])} / {_n(first['observed'])} µg/m³"))
    equations = changes + [EquationValue('선택 모형 · 첫 날 오차',f"{_n(first['predicted'])} − {_n(first['observed'])} ≈ {_n(errors[0])} µg/m³")]
    measure = focus.get('measure','error')
    if measure in ('underprediction','overprediction','bias'):
        direction = '과대' if measure=='overprediction' else '과소'
        events = sum(error>0 if direction=='과대' else error<0 for error in errors)
        equations.extend([EquationValue('평균 편향',f'{_n(fsum(errors))} ÷ {n:,} ≈ {_n(fsum(errors)/n)} µg/m³'),
                          EquationValue(direction+'예측 비율',f'{events:,} ÷ {n:,} × 100 ≈ {_n(100*events/n)}%')])
    elif measure in ('range','coverage'):
        widths = fsum(row['upper']-row['lower'] for row in rows)
        equations.append(EquationValue('평균 예측구간 폭',f'{_n(widths)} ÷ {n:,} ≈ {_n(widths/n)} µg/m³'))
        if measure=='range':
            penalty = fsum(max(row['lower']-row['observed'],0)+max(row['observed']-row['upper'],0) for row in rows)
            equations.append(EquationValue('구간 점수',f'({_n(widths)} + 20 × {_n(penalty)}) ÷ {n:,} ≈ {_n((widths+20*penalty)/n)}'))
    else:
        equations.append(EquationValue('선택 모형의 평균 절대오차',f'{_n(absolute)} ÷ {n:,} ≈ {_n(absolute/n)} µg/m³'))
    equations.append(EquationValue('선택 모형의 예측구간 포함률',f'{hits:,} ÷ {n:,} × 100 ≈ {_n(100*hits/n)}%'))
    return inputs,equations,outputs


_REPLAY_CASH = '날짜별 가용 재원'


def _replay_cash(days, budget):
    scheduled = [day for day in days if 'cumulative_release_krw' in day]
    if not scheduled:
        return None
    blocked = next((day for day in scheduled
                    if day['reason'] == 'release' or 'release' in day.get('actions', {}).values()), None)
    day = blocked or next((day for day in scheduled if day['unreleased_krw']), scheduled[-1])
    available, unreleased, remaining, released = (day[key] for key in (
        'available_krw', 'unreleased_krw', 'remaining_krw', 'cumulative_release_krw'))
    spent = budget - remaining
    formula = f'{released:,} − {spent:,} = {available:,}원'
    return (EquationValue(_REPLAY_CASH, f"{day['date']} 종료 · 누적 지급 {released:,}원 · 누적 지출 {spent:,}원"),
            _matched(_REPLAY_CASH, formula, released-spent, available, '원', 0),
            EquationValue(_REPLAY_CASH, f'가용 {available:,}원 · 미지급 {unreleased:,}원 · 총잔액 {remaining:,}원'))


def _replay(result, run=None):
    from .forecast_comparison_record import default_scenario_index, scenario

    document = result['document']
    if run is None:
        run = scenario(document, default_scenario_index(document))
    request = run['request']
    row = run['stats']
    actions = request.get('actions') or [dict(daily_cost_krw=request['daily_cost_krw'], action=request['action'])]
    from clicomap.planning.forecast_decision import RESPONSE_ACTIONS

    days = run['daily']
    period = run.get('focus_date') or f"{document['start']}~{document['end']}"
    scope = f"{document['region_name']} · {period}"
    inputs = [EquationValue('지역·대응 검토 기간', scope), EquationValue('비교표의 시행안과 예보 기준', run['label']),
              EquationValue('총 예산', _n(request['budget_krw'], 0)+'원')]
    service = row['events_served']
    events = row['observed_events']
    rates = {action['action']: action['daily_cost_krw'] for action in actions}
    counts = row.get('action_counts') or [dict(action=actions[0]['action'], response_days=row['response_days'])]
    inputs.append(EquationValue('선택 사례의 조치별 일당', ' · '.join(
        f"{RESPONSE_ACTIONS[item['action']]} {_n(rates[item['action']], 0)}원/일" for item in counts)))
    inputs.extend(EquationValue(label, value) for label, value in run['conditions'])
    spending = ' + '.join(f"{item['response_days']}일 × {_n(rates[item['action']], 0)}원" for item in counts)
    spent = sum(item['response_days']*rates[item['action']] for item in counts)
    equations = [EquationValue('해당일 대응', f'{events}일 − 미대응 {events-service}일 = {service}일'),
                 _matched('당일 시행 가정 비용', spending+f" = {_n(row['spent_krw'], 0)}원", spent, row['spent_krw'], '원', 0)]
    outputs = [EquationValue('관측 조건 해당일', f'{events}일'), EquationValue('실제 해당일 대응', f'{service}일'),
               EquationValue('가정 비용', f"{_n(row['spent_krw'], 0)}원"), EquationValue('대응일', f"{row['response_days']}일")]
    if cash := _replay_cash(days, request['budget_krw']):
        for column, entry in zip((inputs, equations, outputs), cash):
            column.append(entry)
    equations.extend(run['checks'])
    outputs.extend(run.get('extra_outputs', ()))
    if 'per_alert_budget_krw' in request:
        cap = request['per_alert_budget_krw']
        inputs.insert(3, EquationValue('발령일별 예산 한도', f'{cap:,}원'))
        example = None
        for day in days:
            outcomes = day.get('actions', {actions[0]['action']: day['reason']})
            prior_spent = 0
            for action, status in outcomes.items():
                if status == 'daily_limit':
                    example = day['date'], action, prior_spent
                    break
                if status == 'responded':
                    prior_spent += rates[action]
            if example:
                break
        if example:
            day, action, prior_spent = example
            needed = rates[action]
            equations.append(EquationValue(f'{day} {RESPONSE_ACTIONS[action]} · 당일 한도',
                f'{cap:,} − {prior_spent:,} = {cap-prior_spent:,}원 < {needed:,}원'))
        else:
            largest = max(day['spent_krw'] for day in days)
            equations.append(EquationValue('일별 한도와 최대 당일 지출', f'{cap:,} − {largest:,} = {cap-largest:,}원'))
        outputs.append(EquationValue('일별 한도로 놓친 고농도일', f"{row['events_missed_by_daily_limit']}일"))
    return inputs, equations, outputs


def replay_calendar_summary(result, columns):
    """Keep response, cost and scheduled funding evidence in aligned rows."""
    inputs,formulas,outputs = ({row.label:row.expression for row in group} for group in columns)
    needed = {'지역·대응 검토 기간','선택 사례의 조치별 일당','총 예산','비교표의 시행안과 예보 기준'}
    if (not needed<=inputs.keys() or not {'해당일 대응','당일 시행 가정 비용'}<=formulas.keys()
            or not {'실제 해당일 대응','가정 비용','대응일'}<=outputs.keys()):
        return columns
    event = result['document']['decision']
    if event.get('operator') not in ('gt','ge','lt','le') or event.get('threshold') is None:
        return columns
    operator = {'gt':'초과','ge':'이상','lt':'미만','le':'이하'}[event['operator']]
    availability = inputs.get('적용한 집행 조건')
    scope = [inputs['지역·대응 검토 기간'],f"PM2.5 {_n(event['threshold'])} µg/m³ {operator}",
             inputs['비교표의 시행안과 예보 기준'],availability]
    case = '고농도일 대응'
    cost = '가정 비용'
    costs = [inputs['선택 사례의 조치별 일당'],f"총 예산 {inputs['총 예산']}"]
    if cap:=inputs.get('발령일별 예산 한도'):
        costs.append(f'발령일 한도 {cap}')
    summary = ([EquationValue(case,' · '.join(filter(None,scope))),EquationValue(cost,' · '.join(costs))],
               [EquationValue(case,formulas['해당일 대응']),EquationValue(cost,formulas['당일 시행 가정 비용'])],
               [EquationValue(case,outputs['실제 해당일 대응']+f" · 전체 시행 {outputs['대응일']}"),
                EquationValue(cost,outputs['가정 비용'])])
    if _REPLAY_CASH in outputs:
        for column, entries in zip(summary, (inputs, formulas, outputs)):
            column.append(EquationValue(_REPLAY_CASH, entries[_REPLAY_CASH]))
    return summary


def _joint_days(result):
    fields = result['adapter_request']['fields']
    budget = fields['budget_krw']
    first, second = fields['daily_costs_krw']
    day = first + second
    days, cash = divmod(budget, day)
    equations = [EquationValue('하루 비용', f'{first:,} + {second:,} = {day:,}원/일'),
                 EquationValue('최대 시행일', f'⌊{budget:,} ÷ {day:,}⌋ = {days:,}일'),
                 EquationValue('잔액', f'{budget:,} − {days:,} × {day:,} = {cash:,}원')]
    return _saved(result['inputs']), equations, _saved(result['metrics'])


def _stack(result):
    from clicomap.assistant.stack_mass_question import OXYGEN_LABELS
    from clicomap.assistant.stack_measurements import field_unit, flow_per_hour

    fields = result['adapter_request']['fields']
    conversions = []

    def flow_source(side):
        key = side+'_flow'
        raw, unit = fields[key], field_unit(fields,key)
        value, hourly_unit = flow_per_hour(raw,unit)
        if unit!=hourly_unit:
            period = '교체 전' if side=='before' else '교체 후'
            conversions.append(EquationValue(period+' 유량 환산',f'{_n(raw,8)} × 60 = {_n(value,8)} {hourly_unit}'))
        return value, f'{_n(raw,8)} {unit}'

    basis = '전후 동일 · 사용자 확인'
    oxygen = [fields[key] for key in ('before_concentration_oxygen','before_flow_oxygen','after_concentration_oxygen','after_flow_oxygen') if key in fields]
    if oxygen:
        basis += ' · '+OXYGEN_LABELS[oxygen[0]]+' 표기'

    if boundary := result['document'].get('hours_boundary'):
        before,after = (fields[side+'_concentration'] for side in ('before','after'))
        common_flow = fields.get('same_flow') is True
        inputs = [EquationValue('전후 농도', f"{_n(before)} → {_n(after)} {field_unit(fields,'before_concentration')}")]
        if common_flow:
            inputs.append(EquationValue('유량', '교체 전후 동일한 양수 · 사용자 가정'))
            rates = f'{_n(before)} ÷ {_n(after)}'
        else:
            (first, raw_before), (last, raw_after) = (flow_source(side) for side in ('before','after'))
            inputs.append(EquationValue('전후 유량', f'{raw_before} → {raw_after}'))
            rates = f'({_n(before)} × {_n(first)}) ÷ ({_n(after)} × {_n(last)})'
            before,after = before*first,after*last
        ratio = boundary['ratio']
        if ratio is None:
            equations = [_matched('교체 후 시간당 배출량', '교체 후 농도 × 유량 ÷ 1,000,000 = 0', after/1_000_000,0,'kg/h')]
        else:
            equations = [_matched('가동시간 경계 배수',rates,before/after,ratio,'배',6)]
        if boundary['hours'] is not None:
            hours = fields['before_hours']
            inputs.append(EquationValue('교체 전 가동시간',f'{_n(hours)} 시간'))
            equations.append(_matched('교체 후 가동시간 경계',f'{_n(hours)} × {_n(ratio,6)}',hours*ratio,boundary['hours'],'시간',5))
        inputs.append(EquationValue('농도·유량 측정 기준', basis))
        return inputs,conversions+equations,_saved(result['metrics'])
    inputs = [EquationValue('오염물질', fields['pollutant'])]
    equations = []
    for side,row in zip(('before','after'),result['tables']['계산식에 사용한 전후 값'],strict=True):
        concentration, flow, hours = (row[key] for key in ('농도_mg_m3', '유량_m3_h', '가동시간_h'))
        label = row['기간']
        unit = field_unit(fields,side+'_concentration')
        _, raw_flow = flow_source(side)
        inputs.append(EquationValue(label, f'{_n(concentration)} {unit} · {raw_flow} · {_n(hours)} h'))
        equations.append(_matched(label, f'{_n(concentration)} × {_n(flow)} × {_n(hours)} ÷ 1,000,000',
                                  concentration * flow * hours / 1_000_000, row['배출량_kg'], 'kg'))
    before, after = (row['배출량_kg'] for row in result['tables']['계산식에 사용한 전후 값'])
    equations.append(EquationValue('감축량', f'{_n(before)} − {_n(after)} = {_n(before - after)} kg'))
    if concentration := next((item for item in result['metrics'] if item['unit']=='%'),None):
        first,last = (row['농도_mg_m3'] for row in result['tables']['계산식에 사용한 전후 값'])
        equations.append(_matched(concentration['label'],f'({_n(first)} − {_n(last)}) ÷ {_n(first)} × 100',
                                  100*(first-last)/first,concentration['value'],'%',5))
    inputs.append(EquationValue('농도·유량 측정 기준', basis))
    return inputs, conversions+equations, _saved(result['metrics'])


def _capacity(result):
    doc = result['document']
    rate = doc['rate']['value_krw']
    ceiling = min(row['ceiling_krw'] for row in doc['fund_ledger'])
    maximum = doc['conditional_quantity_upper']
    affordable = doc['budget_only_quantity_upper']
    notice = doc.get('local_program_notice')
    capped = notice and notice.get('rate_is_cap')
    rate_label = '대당 최대 지원액' if capped else '대당 지원금'
    inputs = [EquationValue('적용한 재원 한도', _n(ceiling, 0)+'원'),
              EquationValue(rate_label+' · 공고' if notice else rate_label, _n(rate, 0)+'원/대')]
    if (cap := doc['request'].get('eligible_quantity_cap')) is not None:
        inputs.append(EquationValue('지원 가능 가구 상한', _n(cap, 0)+'가구'))
    equations = [_matched('최대 단가를 편성한 가구 수' if capped else '예산으로 지원 가능한 최대 가구',
                          f'⌊{ceiling:,} ÷ {rate:,}⌋', ceiling//rate, affordable, '가구', 0),
                 _matched('상한 물량에 쓴 지원금', f'{maximum:,} × {rate:,}', maximum*rate,
                          doc['public_support_at_upper_krw'], '원', 0)]
    if notice:
        announced = notice.get('announced_units')
        scope = f" · {notice['scope']}" if notice.get('scope') else ''
        if announced is not None:
            inputs.append(EquationValue('공식 공고 보급물량', f"{announced:,}대 · {notice['region_name']} {doc['request']['program_year']}년{scope}"))
        if 'budget_krw' in notice:
            inputs.append(EquationValue('공식 공고 예산', f"{notice['budget_krw']:,}원"))
        if prior := notice.get('prior_support'):
            inputs.append(EquationValue(f"{prior['year']}년 공표 지원 실적",
                                        f"{prior['households']:,}가구 · {prior['unit_krw']:,}원/가구 · 비교 참고"))
        if outcome := doc.get('reported_support_outcome'):
            inputs.append(EquationValue('해당 연도 공표 지원 실적', f"{outcome['units']:,}대 · 집행 결과 비교"))
        caps = [value for value in (affordable, announced, cap) if value is not None]
        if len(caps)>1:
            equations.insert(1,_matched('공고와 예산을 함께 본 편성 물량' if capped else '공고와 예산을 함께 본 상한',
                                        'min('+', '.join(f'{value:,}' for value in caps)+')',
                                        min(caps), maximum, '대', 0))
    return inputs, equations, _saved(result['metrics'])


def _uptake_plan(result):
    from .policy_portfolio import UPTAKE_TITLE, number

    doc=result['document']
    req=doc['request']
    inputs=[EquationValue('지역과 평가 기간',f"{req['region_name']} · {req['start']}부터 {req['years']}년"),
            EquationValue('효과 시작',f"준비 {req['lead_days']}일 · {doc['unit_response']['resolved']['active_start']}부터")]
    if (applicants:=result['adapter_request']['fields'].get('boiler_applicants')) is not None:
        inputs.append(EquationValue('신청 가구 수',f'{applicants:,.0f}가구 · 실행량과 구분'))
    action=next(row for row in doc['unit_response']['actions'] if row['id']=='lng_boiler')
    inputs.append(EquationValue('공개 대당 지원단가',f"{action['public_cost_krw']:,}원/대"))
    units=doc['unit_response']
    boiler_counts=f"({req['boiler_quantity']:,} − {req['boiler_planned_quantity']:,})"
    gas_before,gas_after=units['reference_total_gas_m3'],units['scenario_total_gas_m3']
    inputs.append(EquationValue('대당 평가기간 연료량',f"기존 {_n(gas_before)} → 교체 {_n(gas_after)}m³ · 동일 열서비스"))
    by_pollutant={row['pollutant']:row for row in units['boiler_detail']}
    equations,outputs=[],[]
    for row in result['tables'][UPTAKE_TITLE]:
        label,unit,before,after,delta=(row[key] for key in ('항목','단위','당초계획','확인실행','변화'))
        if delta is None:
            continue
        formula=f"({number(after)}) − ({number(before)})"
        if label=='공공지원 예약액' and not req['bus_quantity']:
            formula=f"{boiler_counts} × {action['public_cost_krw']:,}"
        if unit=='kg' and (pollutant:=by_pollutant.get(label.split(' ',1)[0])):
            reference=_n(pollutant['reference_ef_kg_1000m3'],6)
            scenario=_n(pollutant['scenario_ef_kg_1000m3'],6)
            formula=f"{boiler_counts} × ({_n(gas_before,6)} × {reference} − {_n(gas_after,6)} × {scenario}) ÷ 1,000"
        display=f"당초 {number(before)} → 확인 {number(after)} {unit} · 변화 {number(delta)} {unit}"
        equals='≈' if unit=='kg' else '='
        equations.append(EquationValue(label+' 변화',f'{formula} {equals} {number(delta)} {unit}',analysis_value=display))
        outputs.append(EquationValue(label,display))
    return inputs,equations,outputs


def _unit_plan(result):
    doc, kind = result['document'], result['kind']
    req = doc['request']
    if doc.get('uptake_comparison'):
        return _uptake_plan(result)
    if winter:=result.get('tables',{}).get('겨울·첫 12개월 감축'):
        row=next(item for item in winter if item['물질']=='NOx' and item['연료분포']=='전국 월별 비중')
        context=result['adapter_request']['fields'].get('start_month')
        inputs=[EquationValue('사업 시작',f"{context} · 월 계산 기준일 {req['start']}" if context else req['start']),
                EquationValue('보일러 대수',f"{req['boiler_quantity']} 대"),
                EquationValue('겨울 범위',row['겨울_시작']+'–'+row['겨울_종료']),
                EquationValue('월별 연료',f"대당 겨울 {_n(row['겨울_대당_기준연료_m3'])} · 첫 12개월 {_n(row['연간_대당_기준연료_m3'])} m³")]
        year,partial=row['연간_감축_kg'],row['겨울_감축_kg']
        gas1,gas2=row['겨울_대당_기준연료_m3'],row['연간_대당_기준연료_m3']
        formula=f"{_n(year)} × {_n(gas1)} ÷ {_n(gas2)} ≈ {_n(partial)} kg" if gas2 else '평가창 내 활동 0 → 0 kg'
        equations=[EquationValue('첫 겨울 NOx 순감축',formula)]
        if gas2:
            v=doc['unit_response']['resolved']; f=doc['source_snapshot']['catalog']['boiler']
            before,after=f['reference_kg_per_1000m3']['NOx'],f['policy_kg_per_1000m3']['NOx']
            equations.insert(0,EquationValue('첫 12개월 NOx 순감축',f"{req['boiler_quantity']} × {_n(gas2)} × ({_n(before)} − {_n(v['reference_efficiency'])} ÷ {_n(v['policy_efficiency'])} × {_n(after)}) ÷ 1,000 ≈ {_n(year)} kg"))
        outputs=[EquationValue(m['label'],f"{m['value']:,.2f} kg") for m in result['metrics']
                 if m['label'] in ('첫 겨울 NOx 순감축','첫 12개월 NOx 순감축')]
        return inputs,equations,outputs
    targets = req.get('minimum_tonnes', {})
    inputs = []
    if kind == 'requirements':
        inputs.append(EquationValue('지역 · 평가 기간', f"{req['region_name']} · {req['years']}년"))
    if targets:
        inputs.append(EquationValue('최소 순감축 목표',
                                   ' · '.join(f'{species} {_n(value*1000)}kg 이상' for species, value in targets.items())))
    ids = [doc.get(key) for key in ('display_plan_id', 'best_id', 'requested_plan_id')]
    ids.extend(doc.get('best_ids', ()))
    plan = next((p for identifier in ids if identifier for p in doc['candidates'] if p['id'] == identifier), None)
    if not plan:
        if kind == 'requirements':
            inputs.append(EquationValue('검토 범위', '연결한 기술의 효과 계수와 명시한 물량 상한'))
            return inputs, [EquationValue('수치 계산 보류', '입력한 목표를 충족하는 필요 물량을 확인하지 못했습니다.')], [
                EquationValue('목표 충족 평가', result['summary'])]
        return None
    equations, outputs = [], _saved(result['metrics'])
    actions = [(action, quantity) for action, quantity in zip(doc['unit_response']['actions'], plan['quantities'], strict=True) if quantity]
    for action, quantity in actions:
        basis = ' · 공개 지원표' if kind == 'requirements' else ''
        inputs.append(EquationValue(action['name'], f"{quantity:,}대 · {_n(action['public_cost_krw'], 0)}원/대{basis}"))
    if (budget := req.get('budget_krw')) is not None:
        inputs.append(EquationValue('총 예산', _n(budget, 0)+'원'))
    cost = sum(quantity * action['public_cost_krw'] for action, quantity in actions)
    spending = ' + '.join(f"{quantity:,} × {_n(action['public_cost_krw'], 0)}" for action, quantity in actions) or '0'
    if cost == plan['public_cost_krw']:
        equations.append(_matched('공공지원 예약액', spending, cost, plan['public_cost_krw'], '원', 0))
    primary = doc.get('primary_pollutant') or req.get('goal', 'NOx')
    pollutants = list(targets) if kind == 'requirements' else list(dict.fromkeys((primary,*targets)))
    for species in pollutants[:3]:
        saved = plan['minimum_reductions'].get(species)
        if saved is None:
            continue
        scenarios = plan['scenario_effects_kg']
        limiting = min(scenarios, key=lambda key: scenarios[key][species])
        parts = [(quantity, action['effects_kg'][limiting][species]) for action, quantity in actions]
        if any(value is None for _, value in parts):
            continue
        expression = ' + '.join(f'{quantity:,} × {_n(value, 6)}' for quantity, value in parts) or '0'
        equations.append(_matched(species+' 감축 · 같은 제한 시나리오', expression,
                                  fsum(qty*value for qty, value in parts), saved*1000, 'kg'))
        if species in targets:
            outputs.append(EquationValue(species+' 조건부 최소 순감축', f'{_n(saved*1000)}kg · 목표 {_n(targets[species]*1000)}kg'))
    return (inputs or _saved(result['inputs']), equations, outputs) if equations else None


def _heating_rate_trace(result, columns):
    """Put the published heating-price substitution next to its analysis value."""
    if result['kind'] != 'calendar' or not columns:
        return columns
    from .calendar_policy import selected

    doc = result['document']
    rate = doc['source_snapshot'].get('public_gas_rate')
    plan = selected(doc)
    if not rate or not plan:
        return columns
    values = plan['energy_by_shape'].get('national_monthly', {})
    title = '연료 변동비 절감 · 전국 월별 비중'
    if monthly := values.get('monthly_costs'):
        price = rate['krw_per_mj']
        amount = values['variable_cost_reduction_krw']
        check = fsum(row['reduction_nm3']*rate['monthly_heat'][row['month']]*price for row in monthly)
        _matched(title, '', check, amount, '원')
        shown = f'{round(amount):,}원'
        first = next((row for row in monthly if row['reduction_nm3']),monthly[0])
        example = (f"{_n(first['reduction_nm3'], 6)} × {first['gross_mj_nm3']:g} × {price:g}"
                   f" ≈ {round(first['savings_krw']):,}원")
        inputs, equations, outputs = columns
        return ([EquationValue('월별 공개 공급열량',
                               f"{rate['heat_supplier']} · {first['month']} {first['gross_mj_nm3']:g}MJ/Nm³"),
                 EquationValue('공표 요금',f"{rate['effective_date']} · {price:g}원/MJ"), *inputs[:2]],
                [EquationValue(f"{first['month']} 절감 부피 × 발열량 × 단가",example),
                 EquationValue(title,f'월별 절감액 {len(monthly)}개월 합계 ≈ {shown}'), *equations[:2]],
                [EquationValue(title,shown), *outputs[:2]])
    amount = values.get('variable_cost_reduction_range_krw')
    if amount is None:
        return columns
    gas, price = values['gas_reduction_m3'], rate['krw_per_mj']
    heat = rate['heat_mj_per_nm3']
    low, high = sorted(gas * price * value for value in heat)
    _matched('연료 변동비 절감 하한', '', low, amount[0], '원')
    _matched('연료 변동비 절감 상한', '', high, amount[1], '원')
    shown = '~'.join(f'{round(value):,}' for value in amount)+'원'
    new_input = EquationValue('주택난방 공개 참고 단가',
                              f"{rate['area']} · {rate['effective_date']} · {price:g}원/MJ")
    equation = EquationValue(title, f"{_n(gas, 6)} Nm³ × {price:g}원/MJ × ({heat[0]:g}~{heat[1]:g}) MJ/Nm³ ≈ {shown}")
    inputs, equations, outputs = columns
    return [new_input, *inputs[:3]], [equation, *equations[:3]], [EquationValue(title, shown), *outputs[:3]]


def _integrated(result):
    doc = result['document']
    if not doc.get('species_ledger'):
        return None
    if result['adapter_request']['fields'].get('short_policy_schedules'):
        from .short_comparison import calendar_columns

        return calendar_columns(doc,result['adapter_request']['fields'])
    request = doc['request']
    candidates = {item['id']: item for item in request['candidates']}
    species = doc['primary_pollutant']
    requested = result.get('adapter_request', {}).get('fields', {}).get('joint_review_species', '').split('|')
    if request.get('decision_species'):
        from .short_comparison import columns

        return columns(doc,list(dict.fromkeys([*filter(None,requested),*request['decision_species']])))
    if result['adapter_request']['fields'].get('short_pair_scope')=='road_industry_v1' and len(requested)>1:
        from .short_comparison import columns

        return columns(doc,requested)
    joint = len(requested) > 1
    if joint:
        ledger = [row for row in doc['species_ledger'] if row['pollutant'] in requested and row['candidate_id'] != 'baseline']
    else:
        ledger = [row for row in doc['species_ledger'] if row['pollutant'] == species and row['reduction_tonnes'] is not None]
    ledger.sort(key=lambda row: row['candidate_id'] not in doc['best_ids'])
    inputs, equations, outputs = [], [], []
    vehicle = candidates.get('vehicle_restriction')
    single_vehicle = request['group']=='short' and vehicle and set(candidates)=={'baseline','vehicle_restriction'}
    time_fraction = None
    if single_vehicle:
        from clicomap.planning.integrated_policy import annual_day_fraction, operating_dates, window

        start,end = window(request)
        days = operating_dates(request,vehicle)
        detail = f'{start} ~ {end} · 달력 {request["days"]}일 · 실제 시행 {len(days)}일'
        fields = result['adapter_request']['fields']
        if rule:=fields.get('traffic_calendar'):
            from clicomap.assistant.traffic_intake import calendar_label

            detail += ' · '+calendar_label(rule,fields.get('traffic_week'))
        inputs.append(EquationValue('시행 일정',detail))
        time_fraction = annual_day_fraction(days)
        denominators = Counter(366 if day.is_leap_year else 365 for day in days)
        fraction = ' + '.join(f'{count}/{year_days}' for year_days,count in denominators.items()) or '0'
    for item in (ledger if joint else ledger[:3]):
        candidate = candidates[item['candidate_id']]
        species = item['pollutant']
        name, saved = item['name'], item['reduction_tonnes']
        if joint:
            name += ' '+species
            outputs.append(EquationValue(name, '감축량 미산출' if saved is None else f'{_n(saved, 6)} t'))
        if saved is None:
            inputs.append(EquationValue(name, '적용할 배출 재고·감축률 확인 필요'))
            continue
        effect = candidate.get('effects', {}).get(species, {})
        reference = item['reference_tonnes']
        if item['method'] == 'unaffected':
            equations.append(EquationValue(name, '명시적 영향 없음 → 0 t'))
        elif item['method'] in ('rate', 'shared_activity'):
            rate = effect['reduction_pct']
            inputs.append(EquationValue(name, f'평가기간 배출 {_n(reference, 6)} t · 감축률 {_n(rate)}%'))
            if time_fraction is not None and candidate is vehicle and item.get('inventory_tpy') is not None:
                stock=item['inventory_tpy']
                inputs.append(EquationValue(f'{species} 연간 기준 배출',f'{_n(stock, 6)} t/년 · CAPSS {request["base_year"]}년'))
                equations.append(_matched(f'{species} 시행일 기준 배출',f'{_n(stock, 6)} × ({fraction})',
                                          stock*time_fraction,reference,'t',6))
            equations.append(_matched(name, f'{_n(reference, 6)} × {_n(rate)} ÷ 100', reference * rate / 100, saved, 't', 6))
        elif item['method'] == 'activity_factors':
            alternative = item['scenario_tonnes']
            inputs.append(EquationValue(name, f'전후 활동량 × 단위 배출계수의 합 · {len(effect["flows"])}개 흐름'))
            equations.append(_matched(name, f'{_n(reference, 6)} − {_n(alternative, 6)}', reference-alternative, saved, 't', 6))
    if single_vehicle:
        assessed = next(row for row in doc['candidates'] if row['id']=='vehicle_restriction')
        if assessed['net_present_cost_million'] is not None:
            cost,operating,saving = (vehicle[key] for key in ('investment','operating','savings'))
            count = vehicle['active_days']
            inputs.append(EquationValue('비용 가정',f'초기비 {_n(cost)}백만원 · 일 운영비 {_n(operating)}백만원 · 일 절감액 {_n(saving)}백만원'))
            equations.append(_matched('순현재비용',f'{_n(cost)} + {_n(count)} × ({_n(operating)} − {_n(saving)})',
                                      cost+count*(operating-saving),assessed['net_present_cost_million'],'백만원',6))
    if joint and outputs and not equations:
        equations.append(EquationValue('수치 계산 보류', '표시할 물질에 적용할 감축 근거가 필요합니다.'))
    return (inputs or _saved(result['inputs']), equations, outputs or _saved(result['metrics'])) if equations else None


def vehicle_calendar_summary(result, columns):
    """Align the supported single-vehicle schedule, emission and cost results."""
    from clicomap.planning.integrated_policy import annual_day_fraction, operating_dates, window

    doc = result['document']
    request = doc['request']
    fields = result['adapter_request']['fields']
    candidates = {item['id']:item for item in request.get('candidates',())}
    if (request.get('group')!='short' or set(candidates)!={'baseline','vehicle_restriction'}
            or not (fields.get('traffic_calendar') or fields.get('traffic_week'))):
        return columns
    vehicle = candidates['vehicle_restriction']
    selected = next(row for row in doc['candidates'] if row['id']=='vehicle_restriction')
    start,end = window(request)
    days = operating_dates(request,vehicle)
    active = len(days)
    species = doc['primary_pollutant']
    inputs,formulas,outputs = [],[],[]

    def add(label,operands,expression,computed,saved,unit,digits=6):
        checked = _matched(label,expression,computed,saved,unit,digits)
        inputs.append(EquationValue(label,operands))
        formulas.append(EquationValue(label,checked.expression+' ≈ '+checked.analysis_value))
        outputs.append(EquationValue(label,checked.analysis_value))

    applied = next((row.expression for row in columns[0] if row.label=='시행 일정'),f'{start} ~ {end}')
    calendar_days = request['days']
    from clicomap.assistant.policy_assessment_calendar import realized_values

    if revised:=realized_values(result):
        from clicomap.planning.calendar_count import count_days,weekday_label

        schedule=count_days(start.isoformat(),end=end.isoformat(),weekdays=revised['calendar_weekdays'],excluded=revised['calendar_excluded'])
        removed=sum(schedule['removed'])
        weekday_excluded=calendar_days-schedule['active']-removed
        source=fields['assessment_return']['calendar_source']['original']
        excluded=', '.join(revised['calendar_excluded']) or '없음'
        applied=(f"이전 {source['start']}~{source['end']} · {len(source['active_dates'])}일 시행\n"
                 f"이번 {start}~{end} · 달력 {calendar_days}일 · {weekday_label(revised['calendar_weekdays'])} · 지정 제외 {excluded}")
        expression=f'{calendar_days} − 요일 제외 {weekday_excluded} − 지정 제외 {removed}'
    else:
        expression=f'{calendar_days} − {calendar_days-active}'
    add('실제 시행일수',applied,expression,active,vehicle['active_days'],'일',0)
    ledger = next((row for row in doc['species_ledger'] if row['candidate_id']==vehicle['id'] and row['pollutant']==species),None)
    if (ledger and ledger['method'] in ('rate','shared_activity') and ledger['inventory_tpy'] is not None
            and ledger['reduction_tonnes'] is not None):
        stock = ledger['inventory_tpy']
        rate = vehicle['effects'][species]['reduction_pct']
        counts = Counter(366 if day.is_leap_year else 365 for day in days)
        fraction = ' + '.join(f'{count}/{year_days}' for year_days,count in counts.items()) or '0'
        add(species+' 감축량',f'CAPSS {request["base_year"]}년 {_n(stock, 6)} t/년 · 순감축 가정 {_n(rate)}%',
            f'{_n(stock, 6)} × ({fraction}) × {_n(rate)} ÷ 100',stock*annual_day_fraction(days)*rate/100,
            ledger['reduction_tonnes'],'t')
    if selected['net_present_cost_million'] is not None:
        initial,operating,savings = (vehicle[key] for key in ('investment','operating','savings'))
        inputs_text = f'초기비 {_n(initial*100,4)}만원 · 시행일당 운영비 {_n(operating*100,4)}만원 · 절감액 {_n(savings*100,4)}만원'
        add('순현재비용',inputs_text,f'{_n(initial*100,4)} + {active} × ({_n(operating*100,4)} − {_n(savings*100,4)})',
            (initial+active*(operating-savings))*100,selected['net_present_cost_million']*100,'만원',4)
    return (inputs,formulas,outputs) if len(inputs)>1 else columns


def _indoor(result):
    doc = result['document']
    req = doc['request']
    first = req['segments'][0]
    volume = req['volume_m3']
    h = doc['result']['hours']
    inputs = [EquationValue('공간 체적', _n(volume)+' m³'),
              EquationValue('계산 시간', f"{_n(h)}시간 · {len(doc['rows'])}개 구간"),
              EquationValue('첫 구간 기준 → 대안 청정 공기량', f"{_n(first['base_cadr_m3h'])} → {_n(first['policy_cadr_m3h'])} m³/h")]
    equations = []
    for side, label in (('base', '기준'), ('policy', '대안')):
        air, deposition, cadr = first[side+'_air_h'], first['deposition_h'], first[side+'_cadr_m3h']
        equations.append(EquationValue(label+' 첫 구간 제거율', f'{_n(air)} + {_n(deposition)} + {_n(cadr)} ÷ {_n(volume)} ≈ {_n(air+deposition+cadr/volume)} /h'))
        integral = fsum(row[side+'_integral_ug_h_m3'] for row in doc['rows'])
        equations.append(_matched(label+' 기간 평균', f'적분합 {_n(integral)} ÷ {_n(h)}', integral/h,
                                  doc['result'][side+'_mean_ug_m3'], 'µg/m³'))
    return inputs, equations, _saved(result['metrics'])


def _shore(result):
    doc = result['document']
    if doc['request']['profile_use'] == 'other_site_proxy':
        request, calculated = doc['request'], doc['results']
        energy, efficiency, density = (doc['electricity_kwh'], request['generator_efficiency'], request['fuel_density_kg_l'])
        segments = doc['segments']
        weighted_sfoc = fsum(segment['energy_share']*segment['sfoc_g_shaft_kwh'] for segment in segments)
        conditions = ' · '.join(f"{_n(row['load_fraction']*100)}% 부하 / 전력 {_n(row['energy_share']*100)}%" for row in segments[:3])
        if len(segments) > 3:
            conditions += f' 외 {len(segments)-3}개 구간'
        inputs = [EquationValue('현장 입력 전력 · 발전 효율', f'{_n(energy)} kWh · {_n(efficiency*100)}%'),
                  EquationValue('연료밀도', _n(density, 5)+' kg/L'),
                  EquationValue('전력량 기준 부하 구간', conditions)]
        terms = ' + '.join(f"{_n(row['energy_share'], 5)} × {_n(row['sfoc_g_shaft_kwh'], 5)}" for row in segments[:3])
        weighted_expression = terms if len(segments) <= 3 else f'{len(segments)}개 구간 가중합'
        equations = [EquationValue('제조사 곡선의 전력량 가중 연료소비율',
                                   weighted_expression+f' ≈ {_n(weighted_sfoc, 5)} g/kWh축'),
                     _matched('대체 발전기 연료', f'{_n(energy)} ÷ {_n(efficiency, 5)} × {_n(weighted_sfoc, 5)} ÷ 1,000 ÷ {_n(density, 5)}',
                              energy/efficiency*weighted_sfoc/1000/density, calculated['fuel_l'], 'L')]
        if calculated['energy_cost_difference_krw'] is not None:
            fuel_price = doc['fuel_price_krw_l']
            power_price = calculated['shore_cost_krw']/energy
            inputs.append(EquationValue('연료·전기 단가 · 사용자 가정', f'{_n(fuel_price)}원/L · {_n(power_price)}원/kWh'))
            cost = calculated['fuel_l']*fuel_price-energy*power_price
            equations.append(_matched('운전 에너지비 차이', f"{_n(calculated['fuel_l'], 5)} × {_n(fuel_price)} − {_n(energy)} × {_n(power_price)}",
                                      cost, calculated['energy_cost_difference_krw'], '원', 0))
        else:
            hours = energy/efficiency/request['rated_shaft_kw']*fsum(row['energy_share']/row['load_fraction'] for row in segments)
            equations.append(_matched('대체 발전기 운전 시간', ' + '.join(_n(row['hours'], 5) for row in segments[:3]) if len(segments) <= 3
                                      else f'부하별 {len(segments)}개 구간의 운전시간 합계', hours, calculated['hours'], 'h'))
        if calculated['net_nox_kg'] is not None:
            onsite, grid = (calculated[key] for key in ('onsite_nox_kg', 'grid_nox_kg'))
            equations.append(_matched('NOx 순대체량', f'{_n(onsite, 5)} − {_n(grid, 5)}', onsite-grid, calculated['net_nox_kg'], 'kg'))
        outputs = [EquationValue(metric['label'], f"{_n(metric['value'], 0)}원" if metric['unit'] == '원' else _display(metric))
                   for metric in result['metrics']]
        return inputs, equations, outputs
    row = result['rows'][0]
    power, cost = row['전력_kWh'], row['요금_원']
    return _saved(result['inputs']) + _saved(result['metrics'], 2), [
        _matched('전력당 보고 요금', f'{_n(cost)} ÷ {_n(power)}', cost/power, row['전력당_보고요금'], '원/kWh')], _saved(result['metrics'])


def _monthly(result):
    doc = result['document']
    rows = doc['monthly']
    installed = fsum(row['installation_krw'] for row in rows)
    operated = fsum(row['operation_krw'] for row in rows)
    spend = doc['nominal_spend_krw']
    equation = _matched('평가 기간의 월별 지출 합계', f'설치 {_n(installed, 2)}원 + 운영 {_n(operated, 2)}원',
                        installed+operated, spend, '원', 2)
    first = next((row for row in rows if row['installation_krw'] or row['operation_krw']), rows[0])
    install, operate = first['installation_krw'], first['operation_krw']
    output = _saved(result['metrics'])
    species = doc['request']['goal']
    if (reduction := doc['totals'][species]['low_kg']) is not None:
        output.insert(1, EquationValue(species+' 누적 최소 감축', _n(reduction)+' kg'))
    inputs = _saved(result['inputs'])
    equations = [equation, EquationValue(first['month']+' 월 지출',
                 f'{_n(install, 2)} + {_n(operate, 2)} ≈ {_n(install+operate, 2)}원')]
    if windows := doc['request']['provenance'].get('support_windows'):
        frozen=doc['request']['frozen_months']
        resize=doc['request']['provenance'].get('support_horizon_change',{})
        given, checks, closed_totals = [], [], []
        operation_inputs, operation_steps, operation_results = [], [], []
        for policy in doc['request']['policies']:
            pid=policy['id']
            if pid not in windows:continue
            allowed=windows[pid]['months']
            label=policy['name']
            heading=label+' 지원 중단 중 발주'
            applied=', '.join(allowed) or '없음'
            wording='신규 지원 가능 월 · '+applied
            if (schedule:=resize.get('schedules',{}).get(pid)) and schedule['previous']!=allowed:
                prior=', '.join(schedule['previous']) or '없음'
                wording=f"{resize['from_months']} → {resize['to_months']}개월 · 지원 가능 월\n기존 {prior} → 적용 {applied}"
            given.append(EquationValue(heading, wording))
            closed=[(i,row) for i,row in enumerate(rows) if i>=frozen and row['month'] not in allowed]
            total=sum(row['new_units'][pid] for _,row in closed)
            check=_matched(heading,f'{len(closed)}개월 × 0',0,total,'대·개소',0)
            checks.append(EquationValue(check.label,check.expression+' = '+check.analysis_value))
            closed_totals.append(EquationValue(check.label,check.analysis_value))
            commissioned=[(i+policy['lead_months'],quantity) for i,quantity in enumerate(doc['orders'][pid]) if quantity]
            life=policy['life_months']
            snapshots = [(i,row, sum(c['quantity'] for c in policy['existing'] if c['age_months']+i<life),
                          sum(quantity for start,quantity in commissioned if 0<=i-start<life)) for i,row in closed]
            snapshot=next((row for row in snapshots if policy['duty'][row[0]] and sum(row[2:])),None)
            if not snapshot and snapshots and windows[pid]['keeps_operation']:
                snapshot=snapshots[0]
            if snapshot:
                index, paused, before, during=snapshot
                rate=policy['duty'][index]
                caption=f"{label} {paused['month']} 준공 시설 가동"
                operation_inputs.append(EquationValue(caption,f'기존 계획 가동률 {_n(100*rate, 2)}%'))
                operation_steps.append(EquationValue(caption,f'기존 {before} + 계획 중 준공 {during} = 수명 내 {before+during}대·개소'))
                operation_results.append(EquationValue(caption,f"신규 발주 {paused['new_units'][pid]}대·개소 · 계획 가동률 {_n(100*rate, 2)}%"))
        return (given+operation_inputs+inputs[:2],checks+operation_steps+equations[:1],
                closed_totals+operation_results+output[:2])
    return inputs, equations, output[:4]


def _cleaning_study(result):
    from .road_cleaning_study import PAIRS

    rows = result['tables'][PAIRS]
    rates = [(1-row['청소 후 (µg/m³)']/row['청소 전 (µg/m³)'])*100 for row in rows]
    rate_sum = fsum(rates)
    metric = next(item for item in result['metrics'] if item['label'] == '구간별 감소율 평균')
    example = rows[0]
    before, after = (example[key] for key in ('청소 전 (µg/m³)', '청소 후 (µg/m³)'))
    equations = [EquationValue('첫 관측 구간의 전후 감소율', f'(1 − {_n(after)} ÷ {_n(before)}) × 100 ≈ {_n(rates[0])}%'),
                 _matched('같은 방식으로 계산한 구간 평균', f'{_n(rate_sum)} ÷ {len(rows)}', round(rate_sum/len(rows), 2),
                          metric['value'], '%', 2)]
    return _saved(result['inputs']), equations, _saved(result['metrics'])


def _hourly_road(result):
    from .road_hourly_case import CONTRAST, HOURLY

    table = result['tables']
    samples = table[HOURLY]
    equations = []
    for species in result['document']['focus']:
        label = f'도로변 {species}'
        means = []
        for period in ('전', '후'):
            values = [row[label] for row in samples if row['전후 집계'] == period and row[label] is not None]
            means.append(fsum(values) / len(values))
        before, after = means
        metric = next(item for item in result['metrics'] if item['label'] == label+' 관측 변화')
        equations.append(_matched(label+' 후 − 전', f'{_n(after, 4)} − {_n(before, 4)}', round(after-before, 2),
                                  metric['value'], 'µg/m³', 2))
    if table[CONTRAST]:
        first = table[CONTRAST][0]
        equations.append(EquationValue(first['물질']+' 비교 지점과의 차이',
            f"{_n(first['도로변 변화(µg/m³)'], 2)} − ({_n(first['측정소 변화(µg/m³)'], 2)}) ≈ {_n(first['변화 차이(µg/m³)'], 2)} µg/m³"))
    return _saved(result['inputs']), equations, _saved(result['metrics'])


def _industrial(result):
    from .industrial_installation import LABELS

    fields = result['adapter_request']['fields']
    if 'installation_krw' not in fields:
        return _public_result(result)
    outputs = {row['label']: row['value'] for row in result['metrics']}
    saved_inputs = {row['label']: row['value'] for row in result['inputs']}
    facility = result['document']['facility']
    cost, activity = fields['installation_krw'], fields['hours_per_year']
    lifetime, hours, years = (saved_inputs[key] for key in ('평균 사용연수', '연간 가동', '계산에 적용한 사용기간'))
    given = [EquationValue('공개 근거의 시설 유형', facility['name']),
             EquationValue('검토 총설치비 · 사용자 지정', _n(cost, 0)+'원 · 공공지원+자부담'),
             EquationValue('연간 가동시간 · 사용자 / 보고서 가정', f'{_n(activity)} / {_n(hours)} 시간'),
             EquationValue('평가기간 / 공개 평균 사용연수', f"{_n(fields['requested_years'])} / {_n(lifetime)} 년")]
    equations = []
    from fractions import Fraction
    for row in fields.get('input_transformations', []):
        labels = {'installation_krw': '총설치비', 'hours_per_year': '연간 가동시간', 'requested_years': '평가기간'}
        unit = {'installation_krw': '원', 'hours_per_year': '시간', 'requested_years': '년'}[row['key']]
        given.append(EquationValue('질문에서 선택한 상대 변경', row['quote']))
        equations.append(EquationValue(labels[row['key']]+' 입력 변환',
            f"{_n(row['previous_value'])} × {_n(float(Fraction(row['multiplier'])))} = {_n(row['value'])} {unit}"))
    bounded_years = _matched('수명을 넘기지 않는 사용기간',
        f"min({_n(fields['requested_years'])}, {_n(lifetime)})", min(fields['requested_years'], lifetime), years, '년')
    equations.append(EquationValue(bounded_years.label, bounded_years.expression+' = '+bounded_years.analysis_value))
    for species, rate in facility['tonnes_per_billion'].items():
        label = LABELS[species]+' 누적 참고 감축'
        if label not in outputs:
            continue
        computed = rate * (cost/1e9) * (activity/hours) * (years/lifetime)
        given.append(EquationValue(LABELS[species]+' 공개 수명기간 감축 추정', f'{_n(rate)} t / 총설치비 10억원'))
        expression = f'{_n(rate)} × ({_n(cost, 0)} ÷ 1,000,000,000) × ({_n(activity)} ÷ {_n(hours)}) × ({_n(years)} ÷ {_n(lifetime)})'
        checked = _matched(label, expression, computed, outputs[label], 't', 5)
        equations.append(EquationValue(checked.label, checked.expression+' ≈ '+checked.analysis_value))
    calculated = _saved(result['metrics'][3:])
    calculated.append(EquationValue('공개 설치 실적의 건당 평균 비용',
        _n(outputs['건당 평균 총설치비'], 0)+'원 · 현재 사업의 견적과 별도'))
    return (given, equations, calculated) if result['metrics'][3:] else _public_result(result)


def _public_result(result):
    inputs, outputs = _saved(result['inputs']), _saved(result['metrics'])
    if not outputs:
        outputs = [EquationValue('조회 결과', '현재 조건에 대응하는 공표 수치가 없습니다.')]
    return inputs, [EquationValue('공표값 조회', '시설·기간·항목이 일치하는 공개 원장 값')], outputs


def _incinerator_finance(result, rows):
    from .yangpyeong_incinerator_cost import MILLION_WON, accounts, cost_per_tonne

    settings = result['adapter_request']['fields']['finance']
    places = settings['places']
    inputs, equations, outputs = _saved(result['inputs'], 4), [], []
    for row in rows[-3:]:
        year, tonnes = row['연도'], row['소각량_톤']
        substitutions, actual, shown = [], [], []
        if tonnes is not None:
            actual.append(f'{_n(tonnes)}톤')
        for label, amount_key, ratio_key, _ in accounts(settings['scope']):
            amount, ratio = row[amount_key], row[ratio_key]
            if amount is None:
                shown.append(label+' 자료 미확보')
                continue
            if amount_key == '유지관리비_원':
                millions = row['유지관리비_백만원']
                actual.append(f'통계 {millions:,}백만원')
                if millions * MILLION_WON != amount:
                    raise ValueError('유지관리비 환산액과 분석 화면의 값이 다릅니다.')
                substitutions.append(f'{millions:,} × {MILLION_WON:,} = {amount:,}원')
            else:
                actual.append(f"결산 {amount:,}원 · PDF {row['운영_결산_PDF쪽']}쪽")
                if ratio is None:
                    substitutions.append(f'원표의 {amount:,}원 → {amount:,}원')
            if ratio is None:
                shown.append(f'{label} {amount:,}원 · 원/톤 보류')
            else:
                if cost_per_tonne(amount, tonnes, places) != ratio:
                    raise ValueError('톤당 비용 대입 결과와 분석 화면의 값이 다릅니다.')
                substitutions.append(f'{amount:,} ÷ {_n(tonnes)} ≈ {ratio:,.{places}f}원/톤')
                shown.append(f'{label} {amount:,}원 · {ratio:,.{places}f}원/톤')
        inputs.append(EquationValue(f'{year}년 원표', ' · '.join(actual) or '일치하는 자료 미확보'))
        equations.append(EquationValue(f'{year}년 단위 환산·톤당 비용', ' / '.join(substitutions)) if substitutions else
                         EquationValue('수치 계산 보류', '같은 연도의 비용 원표가 필요합니다.'))
        outputs.append(EquationValue(f'{year}년 비용 결과', ' / '.join(shown)))
    if len(rows) > 3:
        outputs.append(EquationValue('전체 조회 범위', '나머지 연도는 분석 상세 표에서 확인할 수 있습니다.'))
    return inputs, equations, outputs


def _incinerator(result):
    from .cheongju_incinerator_evidence import ANNUAL_TABLE, SENSITIVITY_TABLE
    from .incinerator_reference import CAPITAL_TABLE, PAYMENT_TABLE
    from .yangpyeong_incinerator_cost import TABLE as FINANCE_TABLE

    tables = result['tables']
    if finance := tables.get(FINANCE_TABLE):
        return _incinerator_finance(result, finance)
    fields = result['adapter_request']['fields']
    annual_priority = (fields.get('annual') or {}).get('priority')
    if not annual_priority and (sensitivity := tables.get(SENSITIVITY_TABLE)):
        valid = [row for row in sensitivity if row['평균_변화'] is not None]
        if valid:
            daily = fields['daily']
            inputs = [EquationValue('청주 조회 조건',f"{daily['start']} ~ {daily['end']} · {'·'.join(daily['furnaces'])}")]
            equations, outputs = [], []
            for row in valid:
                included, kept = row['원값_포함_일수'], row['제외_후_일수']
                before, after, unit = row['원값_포함_평균'], row['제외_후_평균'], row['단위']
                inputs.append(EquationValue(row['호기']+' · 원값 포함 → 0톤 제외', f'{included}일 → {kept}일'))
                equations.extend((
                    _matched(row['호기']+' 원값 포함 평균', f"{_n(row['원값_합계'], 5)} ÷ {included}", row['원값_합계']/included, before, unit, 5),
                    _matched(row['호기']+' 0톤 제외 평균', f"{_n(row['제외_후_합계'], 5)} ÷ {kept}", row['제외_후_합계']/kept, after, unit, 5)))
                outputs.append(EquationValue(row['호기'], f"{_n(before, 5)} → {_n(after, 5)} {unit} · 변화 {_n(row['평균_변화'], 5)} {unit}"))
            return inputs, equations, outputs
        return _saved(result['inputs']), [EquationValue('수치 계산 보류', '0톤인 날짜를 제외한 평균을 구할 수 있는 관측일이 필요합니다.')], [
            EquationValue(row['호기'], f"원값 포함 {row['원값_포함_일수']}일 · 제외 후 {row['제외_후_일수']}일") for row in sensitivity]
    if capital := tables.get(CAPITAL_TABLE):
        inputs, equations, outputs = [], [], []
        for row in capital[-3:]:
            label = f"{row['회계연도']}년"
            budget, spent, carryover = (row[key] for key in ('예산현액_원', '실제지출_원', '다음연도_이월액_원'))
            inputs.append(EquationValue(label+' 공표 예산현액', f'{budget:,}원 · 원표 {row["원표_PDF쪽"]}쪽'))
            equations.append(EquationValue(label+' 차액 검산', f'{budget:,} − {spent:,} − {carryover:,} = {budget-spent-carryover:,}원'))
            outputs.append(EquationValue(label, f'실제 지출 {spent:,}원 · 이월 {carryover:,}원'))
        return inputs, equations, outputs
    payment_totals = tables.get('영월 요청 월별 장부 지급액', [])
    if payment_totals:
        months = result['adapter_request']['fields']['payment_months']
        if len(months) > 2:
            equations, outputs = [], []
            for metric in result['metrics']:
                scope = metric['label'].removesuffix(' 기간 확인 지급 합계')
                matching = [row for row in payment_totals if row['구분'] == scope and row['확인_지급액_원'] is not None]
                amounts = [row['확인_지급액_원'] for row in matching]
                operands = [_n(amount, 0) for amount in amounts[:3]]
                if len(amounts) > 3:
                    operands.append(f'나머지 {_n(sum(amounts[3:]), 0)}')
                if amounts:
                    equations.append(_matched(metric['label'], ' + '.join(operands), sum(amounts), metric['value'], '원', 0))
                output = _display(metric) if metric['value'] is not None else '장부에서 미확인'
                outputs.append(EquationValue(metric['label'], f"{output} · {metric['basis']}"))
            return _saved(result['inputs']), equations or [EquationValue('공표값 조회', '요청 월에 연결된 지급 기록 없음')], outputs
        inputs, equations, outputs = [], [], []
        for row in payment_totals:
            label = f"{row['지급월']} {row['구분']}"
            matches = [item for item in tables[PAYMENT_TABLE] if item['지급월'] == row['지급월'] and item['구분'] == row['구분']]
            saved = row['확인_지급액_원']
            if matches:
                amounts = [item['회차_지급액_원'] for item in matches]
                days = ', '.join(dict.fromkeys(item['실제_지급일'] for item in matches))
                inputs.append(EquationValue(label, f'{days} · {len(matches)}회 지급'))
                expression = ' + '.join(_n(amount, 0) for amount in amounts)
                equations.append(_matched(label, expression, sum(amounts), saved, '원', 0))
                outputs.append(EquationValue(label, _n(saved, 0)+'원'))
            else:
                inputs.append(EquationValue(label, '해당 월 지급 항목 없음'))
                outputs.append(EquationValue(label, '장부에서 미확인'))
        return inputs, equations or [EquationValue('공표값 조회', '요청 월에 연결된 지급 기록 없음')], outputs
    report = tables.get(ANNUAL_TABLE, [])
    if report and annual_priority:
        selected = [row for row in report if row['톤당_유지관리비_원'] is not None]
        if selected:
            inputs, equations, outputs = [], [], []
            for row in selected[-3:]:
                label = str(row['연도'])+'년'
                amount, tonnes = row['유지관리비_백만원']*1_000_000, row['처리량_톤']
                saved = row['톤당_유지관리비_원']
                inputs.append(EquationValue(label, f'{_n(amount, 0)}원 · {_n(tonnes)}톤'))
                equations.append(_matched(label, f'{_n(amount, 0)} ÷ {_n(tonnes)}', round(amount/tonnes), saved, '원/톤', 0))
                outputs.append(EquationValue(label+' 톤당 유지관리비', _n(saved, 0)+'원/톤'))
            return inputs, equations, outputs
    if fields.get('sites') == ['청주'] and fields.get('daily') and not annual_priority:
        return _cheongju_daily(result)
    paid = tables.get('영월 교체·정비 계약금과 지급액', [])
    if paid:
        inputs = _saved(result['inputs'], 2)
        equations, outputs = [], []
        for label in dict.fromkeys(row['구분'] for row in paid):
            scope = [row for row in paid if row['구분'] == label]
            for key, amount_name in (('계약금_원', '계약금'), ('계약기간_누적지급_원', '누적 지급액')):
                amounts = [row[key] for row in scope]
                parts = ' + '.join(_n(amount, 0) for amount in amounts)
                title = label+' '+amount_name
                equations.append(EquationValue(title, f'{parts} = {_n(sum(amounts), 0)}원'))
                outputs.append(EquationValue(title, _n(sum(amounts), 0)+'원'))
        return inputs, equations[:4], outputs[:4]
    costs = tables.get('영월·양평 동일 항목의 유지관리비 비교', [])
    comparable = [row for row in costs if row['공표_유지관리비_원_톤'] is not None]
    if comparable:
        inputs, equations, outputs = [], [], []
        for row in comparable[:4]:
            label = f"{row['시설']} {row['연도']}년"
            amount, tonnes, saved = (row[key] for key in ('공표_유지관리비_원', '소각량_톤', '공표_유지관리비_원_톤'))
            inputs.append(EquationValue(label, f'{_n(amount, 0)}원 · {_n(tonnes)}톤'))
            equations.append(_matched(label, f'{_n(amount, 0)} ÷ {_n(tonnes)}', round(amount / tonnes), saved, '원/톤', 0))
            outputs.append(EquationValue(label+' 톤당 유지관리비', _n(saved, 0)+'원/톤'))
        return inputs, equations, outputs
    return _public_result(result)


def _cheongju_daily(result):
    from .cheongju_incinerator_evidence import DAILY_TABLE, MEASURE_COLUMNS, MONTH_TABLE, PAIR_TABLE, data, matched_days

    tables = result['tables']
    daily = result['adapter_request']['fields']['daily']
    measures = daily.get('measures',[daily['measure']])
    name, unit = data.MEASURES[daily['measure']]
    furnaces = daily['furnaces']
    source_rows = [dict(date=row['날짜'],furnace=row['호기'],status=row['확인상태'],values={key:row[MEASURE_COLUMNS[key]] for key in measures})
                   for row in tables.get(DAILY_TABLE, ())]
    matched = matched_days(source_rows,furnaces)
    given = [EquationValue('청주 조회 조건',f"{daily['start']} ~ {daily['end']} · {'·'.join(furnaces)}"),
             EquationValue('비교 항목',f'{name} ({unit}) · 유효 관측 {len(matched)}일')]
    if not matched:
        return given, [EquationValue('농도 평균 보류','날짜와 호기를 맞춘 유효 기록이 필요합니다.')], [EquationValue('유효 관측', '0일')]
    paired = {row['지표']:row for row in tables.get(PAIR_TABLE, ())}
    if len(measures)>1 and MONTH_TABLE not in tables:
        return _cheongju_multi(daily,furnaces,paired,matched)
    if monthly := tables.get(MONTH_TABLE):
        targets = [(row['월']+' '+row['호기'],row['호기'],row['월'],row['평균'],row['유효_일수']) for row in monthly]
    else:
        comparison = paired.get(name,{})
        targets = [(furnace,furnace,'',comparison.get(f'호기{furnace[0]}_평균'),len(matched)) for furnace in furnaces]
    equations, outputs = [], []
    for title,furnace,month,expected,count in targets:
        values = [rows[furnace]['values'][daily['measure']] for day,rows in matched.items() if day.startswith(month)]
        if len(values) != count:
            raise ValueError('청주 날짜 매칭 건수가 분석 화면과 다릅니다.')
        if not values:
            outputs.append(EquationValue(title,'유효 날짜 없음'))
            continue
        total = fsum(values)
        mean = round(total/count, 3)
        expected = mean if expected is None else expected
        check = _matched(title+' 평균',f'{_n(total, 5)} ÷ {count}',mean,expected,unit,3)
        equations.append(check)
        outputs.append(EquationValue(title+' 평균',check.analysis_value+f' · {count}일'))
    return given, equations, outputs


def _cheongju_multi(daily, furnaces, paired, matched):
    from clicomap.data_access.cheongju_incinerator import MEASURES

    count = len(matched)
    inputs = [EquationValue('청주 조회 조건',f"{daily['start']} ~ {daily['end']} · {'·'.join(furnaces)}"),
              EquationValue('평균 분모',f'선택한 호기의 유효 기록을 맞춘 {count}일')]
    equations, outputs = [], []
    for measure in daily['measures']:
        name, unit = MEASURES[measure]
        parts, results = [], []
        for furnace in furnaces:
            total = fsum(rows[furnace]['values'][measure] for rows in matched.values())
            mean = round(total/count,3)
            expected = paired.get(name,{}).get(f'호기{furnace[0]}_평균',mean)
            check = _matched(name,f'{_n(total,5)} ÷ {count}',mean,expected,unit,3)
            parts.append(f'{furnace} {check.expression}')
            results.append(f'{furnace} {check.analysis_value}')
        shown = ' · '.join(results)
        equations.append(EquationValue(name,' · '.join(parts),shown))
        outputs.append(EquationValue(name,shown))
    return inputs, equations, outputs


def _exhaust(result):
    fields = result['adapter_request']['fields']
    metrics = {item['label']: item for item in result['metrics']}
    if fields['mode'] == 'published':
        rows = result['tables']['공개 계절별 농도·배출계수']
        seasons = {row['계절']: row for row in rows}
        first, last = (seasons[fields.get(key, default)] for key, default in (('from_season', '겨울'), ('to_season', '여름')))
        expressions = []
        for key, label in (('농도', '공표 농도 변화'), ('배출계수', '공표 배출계수 변화')):
            before, after = first[key], last[key]
            expressions.append(_matched(label, f'({_n(after)} ÷ {_n(before)} − 1) × 100', round((after/before-1)*100, 2),
                                        metrics[label]['value'], '%', 2))
        inputs = _saved(result['inputs'], 2) + [EquationValue(row['계절'],
            f"농도 {_n(row['농도'])} {row['농도 단위']} · 계수 {_n(row['배출계수'])} {row['계수 단위']}") for row in (first, last)]
        return inputs, expressions, _saved(result['metrics'])
    flow = fields.get('flow_ratio')
    duration = fields.get('duration_ratio')
    concentration = fields.get('concentration_ratio')
    q = 'Q 비율' if flow is None else _n(flow, 8)
    c = 'C 비율' if concentration is None else _n(concentration, 8)
    t = 'T 비율' if duration is None else _n(duration, 8)
    factors = q if duration is None else f'{q} × {t}'
    inputs = [EquationValue(row['label'],f"기준의 {_n(row['value'], 8)}%") for row in result['inputs']]
    outputs = [EquationValue(row['label'],f"기준의 {_n(row['value'], 5)}%") for row in result['metrics']]
    equations = []
    if '배출이 같아지는 순농도' in metrics:
        metric = metrics['배출이 같아지는 순농도']
        equations.append(EquationValue(metric['label'], f"100 ÷ ({factors}) ≈ {_n(metric['value'], 5)}%"))
    if metric := metrics.get('시간당 배출률'):
        equations.append(EquationValue(metric['label'], f"{c} × {q} × 100 ≈ {_n(metric['value'], 5)}%"))
    if metric := metrics.get('기간 총배출량'):
        equations.append(EquationValue(metric['label'], f"{c} × {q} × {t} × 100 ≈ {_n(metric['value'], 5)}%"))
    if flow is None and not outputs:
        inputs.append(EquationValue('환기량', '기준 대비 비율 입력 필요'))
        equations.append(EquationValue('시간당 배출률(%)', f'{c} × {q} × 100'))
        if duration is not None or fields.get('requested_total'):
            equations.append(EquationValue('기간 총배출량(%)', f'{c} × {q} × {t} × 100'))
        outputs.append(EquationValue('배출률과 총량', '환기량을 확인하면 계산할 수 있습니다.'))
    elif concentration is None and '배출이 같아지는 순농도' in metrics:
        inputs.append(EquationValue('순농도','실제 변화 계산 시 비율 입력'))
        equations.append(EquationValue('시간당 배출률(%)', f'{c} × {q} × 100'))
        if duration is not None or fields.get('requested_total'):
            equations.append(EquationValue('기간 총배출량(%)', f'{c} × {q} × {t} × 100'))
        outputs.append(EquationValue('입력한 시나리오의 배출 변화', '순농도 비율 입력 필요'))
    elif '기간 총배출량' not in metrics and fields.get('requested_total') and concentration is not None:
        equations.append(EquationValue('기간 총배출량(%)', f'{c} × {q} × {t} × 100'))
        outputs.append(EquationValue('기간 총배출량','가동시간 비율 입력 필요'))
    return inputs, equations, outputs


def _transit_distance_steps(parts,format_value):
    steps = []
    if car:=parts.get('car'):
        counts = ' + '.join(map(format_value,car['counts']))
        count = '('+counts+')' if len(car['counts'])>1 else counts
        steps.append(f"회피 거리 {count} × {format_value(car['mean'])} = {format_value(car['distance'])} km")
    if bus:=parts.get('bus'):
        steps.append(f"버스 거리 {format_value(bus['count'])} × {format_value(bus['mean'])} = {format_value(bus['distance'])} km"
                     if bus['count'] else '추가 운행 0회 = 0 km')
    return steps


def _annual_average_trace(result, columns):
    if result['kind'] not in ('portfolio','requirements') or not columns:
        return columns
    from clicomap.assistant.target_basis import legacy_average_rates

    rates=legacy_average_rates(result['adapter_request']['fields'])
    if not rates:
        return columns
    doc=result['document']
    years=doc['request']['years']
    minima=doc['request']['minimum_tonnes']
    inputs,equations,outputs=columns
    rates_text=[]
    conversions=[]
    yearly=[]
    for species,rate in rates.items():
        kg=rate*1000
        rates_text.append(f'{species} {_n(kg)}kg/년')
        note=f'{species} {_n(kg)}kg/년 × {years}년 = {_n(kg*years)}kg'
        if minima[species]*1000>kg*years+1e-8:
            note+=f' · 동시 누적 하한 {_n(minima[species]*1000)}kg 적용'
        conversions.append(note)
        label=species+' 조건부 연평균 순감축'
        if metric:=next((row for row in result['metrics'] if row['label']==label),None):
            yearly.append(EquationValue(label,f"{_n(metric['value'])}kg/년"))
    heading='연평균 최소 감축 목표'
    return ([EquationValue(heading,' · '.join(rates_text)),*inputs],
            [EquationValue(heading,'\n'.join(conversions)),*equations],
            [*yearly,*(row for row in outputs if row.label not in {item.label for item in yearly})])


def _pathway_cost_trace(doc):
    plan=doc['request']
    rate=plan['discount_rate']
    scope='공공지원금' if plan['cost_scope']=='public_support' else '사업비'
    label=f"{'현재가치' if rate else '명목'} {scope}"
    months=[(index,row['spend_krw']) for index,row in enumerate(doc['monthly']) if row['spend_krw']]
    discounted=[cost/(1+rate)**(index/12) for index,cost in months]
    saved=doc['discounted_spend_krw'] if rate else doc['nominal_spend_krw']
    terms=[f'{_n(cost, 2)} ÷ (1 + {_n(rate, 6)})^({index}/12)' if rate else _n(cost, 2)
           for index,cost in months[:2]]
    if len(months)>2:
        terms.append('그 외 월 '+_n(fsum(discounted[2:]),2))
    expression=' + '.join(terms or ['0'])+f' ≈ {_n(saved,2)}원'
    conditions=f"연 할인율 {_n(rate*100,4)}% · {doc['monthly'][0]['month']} 기준 · 지출 {len(months)}개월"
    return (EquationValue(label,conditions),_matched(label,expression,fsum(discounted),saved,'원',2),
            EquationValue(label,f'{_n(saved,2)}원'))


def _pathway_goal_trace(result, columns):
    from clicomap.assistant.pathway_objective_intake import INITIAL_OBJECTIVES
    from clicomap.assistant.pathway_objectives import DECLARED_OBJECTIVES, mode_label
    from clicomap.assistant.pathway_target_removal import current as removed_goals, label as target_label
    from clicomap.assistant.pathway_target_adjustment import current as adjusted_goals, value_after
    from clicomap.assistant.pathway_target_calendar import deadline_formula
    from clicomap.assistant.pathway_target_deadline import current as moved_goals
    from clicomap.assistant.pathway_year_targets import RESIZE, RULES, input_key, is_recurring, rule_key
    from clicomap.planning.policy_pathways import target_window

    inputs, equations, outputs = columns
    doc = result['document']
    plan = doc['request']
    declared=any(plan['provenance'].get(key) for key in (DECLARED_OBJECTIVES,INITIAL_OBJECTIVES))
    diagnostic=doc['status']=='diagnostic_no_feasible_plan'
    change = plan['provenance'].get(RESIZE,{})
    if change.get('to_months')!=plan['months']:
        change={}
    added={(row['species'],row['month'],row['minimum_kg']) for row in change.get('added',())}
    annual=[row for row in doc['targets'] if row['kind']=='yearly']
    removed=removed_goals(plan)
    adjusted=adjusted_goals(plan)
    moved=moved_goals(plan)
    minimum=plan['mode']=='min_cost'
    targets=list(doc['targets']) if declared or removed or minimum else annual.copy()
    def adjustment(row):
        key=rule_key(plan,row['species']) if is_recurring(plan,row) else input_key(plan,row)
        return adjusted.get(key)

    targets.sort(key=lambda row:((row['species'],row['month'],row['minimum_kg']) not in added,
                                 not (adjustment(row) or input_key(plan,row) in moved)))
    goals, sums, findings = [], [], []
    for row in targets:
        window = target_window(row)
        first = doc['monthly'][window.start]['month']
        last = doc['monthly'][window.stop-1]['month']
        kind=row['kind']
        label=f"{window.stop//12}년차 {row['species']}" if kind=='yearly' else f"{last} {'당월' if kind=='monthly' else '누적'} {row['species']}"
        goal = _n(row['minimum_kg'])
        source=''
        if is_recurring(plan,row):
            source=' · 완전한 연차마다 반복'
            if (row['species'],row['month'],row['minimum_kg']) in added:
                source=f" · {change['from_months']} → {change['to_months']}개월 연장으로 추가"
        elif row['month']<plan['frozen_months']:
            source=' · 확정된 과거 목표 유지'
        elif kind=='yearly' and row['species'] in plan['provenance'].get(RULES,{}):
            source=' · 이 연차에 따로 지정'
        period=last if kind=='monthly' else f'{first}~{last}'
        goal_text=f'{period} · 최소 {goal} kg{source}'
        update_equation=''
        if edit:=adjustment(row):
            before, method, amount = edit['before_kg'], edit['operation'], edit['operand']
            base, operand = _n(before),_n(amount)
            operation={
                'set':f'{base} → {operand}', 'add':f'{base} + {operand}', 'subtract':f'{base} − {operand}',
                'multiply':f'{base} × {operand}', 'increase_percent':f'{base} × (1 + {operand}/100)',
                'decrease_percent':f'{base} × (1 − {operand}/100)', 'set_percent':f'{base} × ({operand}/100)',
            }[method]
            _matched(label,operation,value_after(before,method,amount),row['minimum_kg'],'kg')
            goal_text+=f'\n이전 목표 {base} kg → 적용 목표 {goal} kg'
            update_equation=f'목표량 갱신\n{operation} = {goal} kg\n\n' if method!='set' else f'목표량 교체\n{operation} kg\n\n'
        if move:=moved.get(input_key(plan,row)):
            if move['to']!=last:
                raise ValueError('기록의 마감 월이 분석에 적용한 월과 다릅니다.')
            goal_text+=f"\n이전 마감 {move['from']} → 적용 마감 {last}"
            if formula:=deadline_formula(move):
                if move['calendar']['kind'].startswith('clock'):
                    goal_text+=f"\n대화 기준일 {move['calendar']['base']}"
                update_equation+=f'마감 월 계산\n{formula}\n\n'
            if kind=='cumulative':
                update_equation+=f"누적 기간의 월수\n{move['from_index']+1}개월 → {window.stop-window.start}개월\n\n"
            else:
                update_equation+=f"당월 감축량의 계산 시점\n{move['from_index']+1}번째 월 → {window.stop}번째 월\n\n"
        if not goals and declared:
            goal_text+='\n'+mode_label(plan)
            if diagnostic:
                goal_text+=' · 해를 찾지 못한 진단안'
        goals.append(EquationValue(label,goal_text))
        if row['value_kg'] is None:
            sums.append(EquationValue(label, update_equation+'일부 정책의 효과 근거가 필요합니다.'))
            findings.append(EquationValue(label, '목표 달성 판정 보류'))
            continue
        value = _n(row['value_kg'])
        if kind=='yearly':
            months = row['monthly_kg']
            terms = ' + '.join(_n(month) if month>=0 else f'({_n(month)})' for month in months)
            expression = update_equation+f"최소 경우({row['limiting_case']})의 12개월 합계\n{terms} ≈ {value} kg"
            sums.append(_matched(label,expression,fsum(months),row['value_kg'],'kg'))
        else:
            deadline=doc['monthly'][row['month']]
            actual=deadline['effects'][row['species']]['known_low_kg'] if kind=='monthly' else deadline['cumulative_low_kg'][row['species']]
            _matched(label,'',actual,row['value_kg'],'kg')
            gap=f"max(0, {goal} − {value}) = {_n(row['gap_kg'])} kg"
            sums.append(_matched(label,update_equation+'목표 대비 부족량\n'+gap,max(0,row['minimum_kg']-actual),row['gap_kg'],'kg'))
        if row['status']=='pass':
            findings.append(EquationValue(label, f'{value} kg · 목표 {goal} kg 충족'))
        else:
            suffix=' · 진단안' if diagnostic else ''
            findings.append(EquationValue(label, f"{value} kg · {_n(row['gap_kg'])} kg 부족{suffix}"))
    if change and (change['removed'] or change['mode']=='fixed'):
        label='평가기간 조정 후 연차 목표'
        text='기존 목표 연차 유지' if change['mode']=='fixed' else f"기간 밖 반복 목표 {len(change['removed'])}건 제외"
        goals.insert(0,EquationValue(label,f"{change['from_months']} → {change['to_months']}개월 · {text}"))
        sums.insert(0,EquationValue(label,f"{change['to_months']}개월 ÷ 12개월 → 완전한 연차 {change['to_months']//12}개"))
        findings.insert(0,EquationValue(label,f'분석에 적용한 연차 목표 {len(annual)}건'))
    if removed:
        label='해제한 감축 목표'
        goals.insert(0,EquationValue(label,'\n'.join(target_label(plan,row) for row in removed)))
        sums.insert(0,EquationValue(label,'\n'.join(f"감축량 ≥ {_n(row['minimum_kg'])} kg → 하한 제약 해제" for row in removed)))
        findings.insert(0,EquationValue(label,f'계산에 남은 감축 목표 {len(doc["targets"])}건\n{mode_label(plan)}'))
    if minimum:
        for column,row in zip((goals,sums,findings),_pathway_cost_trace(doc),strict=True):
            column.insert(1,row)
    return [*goals,*inputs], [*sums,*equations], [*findings,*outputs]


def build(result, *, worked=None, selection=None, pathway=None, forecast_record=None, forecast_trace=None, forecast_run=None,
          joint_plan=None,shared_order=None,power_case=None,firm_case=None,annual_case=None,boundary_case=None,asset_case=None,neighbor_group=None):
    """Only show equations that can be traced to the record passed from the result screen."""
    if result['kind']=='pathway':
        from clicomap.assistant.pathway_existing_grants import current as grant_edits
        from clicomap.assistant.pathway_monthly_edits import current as monthly_edits
        from clicomap.assistant.pathway_objective_intake import INITIAL_OBJECTIVES
        from clicomap.assistant.pathway_objectives import DECLARED_OBJECTIVES
        from clicomap.assistant.pathway_payment_edits import current as payment_edits
        from clicomap.assistant.pathway_payment_undo import current as payment_undo
        from clicomap.assistant.pathway_target_removal import current as removed_goals
        from .pathway_grant_edits import with_grant_edits
        from .pathway_month_edits import with_month_edits
        from .pathway_payment_edits import with_payment_edits
        from .pathway_payment_undo import with_payment_undo

        doc=result['document']
        provenance=doc['request']['provenance']
        annual_change=provenance.get('recurring_goal_horizon_change',{})
        if ((any(provenance.get(key) for key in (DECLARED_OBJECTIVES,INITIAL_OBJECTIVES)) and doc['targets'])
                or (doc['request']['mode']=='min_cost' and doc['targets'])
                or any(row['kind']=='yearly' for row in doc['targets'])
                or annual_change.get('to_months')==doc['request']['months'] or removed_goals(doc['request'])):
            columns = _action_totals(pathway, monthly=True) if pathway and not provenance.get('support_windows') else _monthly(result)
            columns=_pathway_goal_trace(result,columns)
        elif (provenance.get('support_windows') or monthly_edits(doc['request']) or grant_edits(doc['request'])
              or payment_edits(doc['request']) or payment_undo(doc['request'])):
            columns=_monthly(result)
        else:
            columns=None
        if columns is not None:
            columns=_assessment_return(result,columns)
            for add_trace in (with_month_edits,with_grant_edits,with_payment_edits,with_payment_undo):columns=add_trace(result,columns)
            return columns
    if result['kind']=='calendar' and result.get('tables',{}).get('겨울·첫 12개월 감축'):
        return _heating_rate_trace(result, _unit_plan(result))
    if selection or pathway:
        return _annual_average_trace(result,_heating_rate_trace(result, _action_totals(selection or pathway, monthly=bool(pathway))))
    if forecast_run:
        if 'prompt' in forecast_run:
            doc = result['document']
            return [EquationValue('지역·검토 기간', f"{doc['region_name']} · {doc['start']}~{doc['end']}")], [
                EquationValue('현재 비교의 확인 질문', forecast_run['prompt'])], [EquationValue('비교 진행 상태', '응답 확인 후 계산')]
        if 'columns' in forecast_run:
            return forecast_run['columns']
        return _replay(result, forecast_run)
    if result['kind']=='voc':
        from .worked_model import substitutions

        if voc := worked or substitutions(result):
            return voc
    if not worked and result['kind']=='regional_iam' and result['document'].get('assessment'):
        from .worked_model import substitutions

        worked = substitutions(result)
    if worked:
        given, equations, outputs = worked
        expanded = 6 if result.get('document',{}).get('sensitivity') and result['kind']=='regional_iam' else 4
        columns = (given[:expanded], (equations+[row for row in outputs if row.analysis_value])[:6], [
            EquationValue(row.label, row.analysis_value or row.expression) for row in outputs][:4])
        return _heating_rate_trace(result, columns)
    kind = result['kind']
    computed = None
    if kind == 'city_boiler_capacity':
        from .city_boiler_capacity import columns

        computed = columns(result)
    elif kind == 'boiler_rollout':
        from .boiler_rollout import columns
        computed = columns(result)
    elif kind == 'gas_connection':
        from .gas_connection import columns
        computed = columns(result)
    elif kind == 'community_air':
        from .community_air import columns
        computed = columns(result)
    elif kind == 'carbon_replacement':
        from .carbon_replacement import columns

        computed = columns(result)
    elif kind == 'vapor_recovery':
        from .vapor_recovery import columns

        computed = columns(result)
    elif kind == 'industrial_capture':
        from .industrial_capture import columns

        computed = columns(result)
    elif kind == 'furnace_trial':
        from .furnace_trial import columns

        computed = columns(result)
    elif kind == 'industrial_waste_heat':
        from .industrial_waste_heat import columns

        computed = columns(result)
    elif kind == 'waste_heat':
        from .waste_heat import columns

        computed = columns(result)
    elif kind == 'waste_diversion':
        from .waste_diversion import columns

        computed = columns(result)
    elif kind == 'maintenance_review':
        from .maintenance_review import columns

        computed = columns(result)
    elif kind == 'printing_voc':
        from .printing_voc import columns

        computed = columns(result)
    elif kind == 'school_exposure':
        from .school_exposure import columns
        computed = columns(result)
    elif kind == 'seasonal_heating':
        from .seasonal_heating import columns
        computed = columns(result)
    elif kind == 'building_hvac':
        from .building_hvac import columns
        computed = columns(result)
    elif kind == 'classroom_ventilation':
        from .classroom_ventilation import columns
        computed = columns(result)
    elif kind == 'wood_heating':
        from .wood_heating import columns
        computed = columns(result)
    elif kind == 'policy_evidence_scope':
        from .policy_evidence_scope import columns

        computed = columns(result)
    elif kind == 'forecast_reply_audit':
        from .forecast_reply_audit import columns

        computed = columns(result)
    elif kind == 'policy_lineage':
        from .policy_lineage import columns

        return columns(result)
    elif kind == 'policy_scope_review':
        from .policy_scope_review import columns

        return columns(result)
    elif kind == 'facility_evidence':
        from .facility_evidence import columns

        computed = columns(result)
    elif kind == 'neighbor_pm':
        from .neighbor_pm_record import columns

        computed=columns(result,neighbor_group)
    elif kind=='forecast_availability':
        from .forecast_availability_record import columns

        computed=columns(result)
    elif kind == 'shared_asset':
        from .shared_asset_record import columns

        computed=columns(result,asset_case)
    elif kind == 'boundary_traffic':
        from .boundary_traffic_record import columns

        computed=columns(result,boundary_case)
    elif kind == 'annual_budget':
        from .annual_budget_record import columns

        computed=columns(result,annual_case)
    elif kind == 'firm_allocation':
        from .firm_allocation_record import columns

        computed=columns(result,firm_case)
    elif kind == 'shared_power':
        from .shared_power_record import columns

        computed=columns(result,power_case)
    elif kind == 'shared_stack':
        from .shared_stack_record import columns

        computed = columns(result,shared_order)
    elif kind == 'joint_targets':
        from .joint_targets_record import columns

        computed = columns(result,joint_plan)
    elif kind == 'cross_endpoint':
        from .cross_endpoint_record import columns

        computed = columns(result)
    elif kind == 'asset_lifecycle':
        from .asset_lifecycle_record import columns

        computed = columns(result)
    elif kind == 'cooking_program':
        from .cooking_program_record import columns

        computed = columns(result)
    elif kind == 'alley_policy':
        from .alley_policy import columns

        computed = columns(result)
    elif kind == 'manure_storage':
        from .manure_storage import columns

        computed = columns(result)
    elif kind == 'compost_control':
        from .compost_control import columns

        computed = columns(result)
    elif kind == 'cooking_ventilation':
        from .cooking_ventilation import columns

        computed = columns(result)
    elif kind == 'laundry_voc':
        from .laundry_voc import columns

        computed = columns(result)
    elif kind == 'market_electrification':
        from .market_electrification import columns

        computed = columns(result)
    elif kind == 'solvent_balance':
        from .solvent_balance_record import columns

        computed = columns(result)
    elif kind == 'local_observations':
        from .local_observations import columns
        return columns(result)
    elif kind == 'policy_window':
        from .policy_window import columns

        computed = columns(result)
    elif kind == 'calendar_count':
        from .calendar_count import columns

        computed = columns(result)
    elif kind == 'coating_oxidizer':
        from .coating_oxidizer_record import columns

        computed = columns(result)
    elif kind == 'road_treatment':
        computed = _road(result)
    elif kind == 'forecast':
        computed = _point_forecast(result, forecast_record, forecast_trace)
    elif kind == 'forecast_review':
        computed = _review(result)
    elif kind == 'joint_day_budget':
        computed = _joint_days(result)
    elif kind == 'emergency_response':
        from .emergency_response import columns

        computed = columns(result)
    elif kind == 'freight_electrification':
        from .freight_electrification import columns

        computed = columns(result)
    elif kind == 'coal_transfer':
        from .coal_transfer import columns
        computed = columns(result)
    elif kind == 'pump_replacement':
        from .pump_replacement import columns
        computed = columns(result)
    elif kind == 'quarry_transport':
        from .quarry_transport import columns

        computed = columns(result)
    elif kind == 'excavator_upgrade':
        from .excavator_upgrade import columns

        computed = columns(result)
    elif kind == 'forklift_priority':
        from .forklift_priority import columns

        computed = columns(result)
    elif kind == 'sweeper_transition':
        from .sweeper_transition import columns

        computed = columns(result)
    elif kind == 'delivery_moto':
        from .delivery_moto import columns

        computed = columns(result)
    elif kind == 'bus_lifecycle':
        from .bus_lifecycle import columns

        computed = columns(result)
    elif kind == 'school_bus_transition':
        from .school_bus_transition import columns

        computed = columns(result)
    elif kind == 'lez_window':
        from .lez_window import columns

        computed = columns(result)
    elif kind == 'maintenance_support':
        fields = result['adapter_request']['fields']
        count, limit = fields['business_count'], fields['limit_krw']
        metric = result['metrics'][0]
        equation = _matched(metric['label'], f'{count:,} × {limit:,}', count*limit, metric['value'], '원', 0)
        computed = _saved(result['inputs']), [equation], _saved(result['metrics'])
    elif kind == 'vehicle_funding':
        from .vehicle_funding import columns

        return columns(result)
    elif kind == 'transport_cost':
        row = result['tables']['거리 기준 운반비'][0]
        distance, trips, rate = row['왕복거리_km'], row['왕복횟수'], row['계약단가_원_km']
        equations = [EquationValue('총 운행거리', f'{distance:g} × {trips:,} = {row["운행거리_km"]:,g}km'),
                     EquationValue('거리 기준 운반비', f'{row["운행거리_km"]:,g} × {rate:,} ≈ {row["운반비_원"]:,}원')]
        computed = _saved(result['inputs']), equations, _saved(result['metrics'])
    elif kind == 'stack_mass':
        computed = _stack(result)
    elif kind == 'capacity':
        computed = _capacity(result)
    elif kind in ('portfolio', 'calendar', 'requirements'):
        computed = _annual_average_trace(result,_heating_rate_trace(result,_unit_plan(result)))
    elif kind == 'comparison':
        computed = _integrated(result)
    elif kind == 'indoor':
        computed = _indoor(result)
    elif kind == 'shore':
        computed = _shore(result)
    elif kind == 'bus_priority':
        from .bus_priority import columns
        computed = columns(result)
    elif kind == 'tourist_shuttle':
        from .tourist_shuttle import columns
        computed = columns(result)
    elif kind == 'home_retrofit':
        from .home_retrofit import columns
        computed = columns(result)
    elif kind == 'kerosene_heatpump':
        from .kerosene_heatpump import columns
        computed = columns(result)
    elif kind == 'commute_cycling':
        from .commute_cycling import columns
        computed = columns(result)
    elif kind == 'parking_demand':
        from .parking_demand import columns
        computed = columns(result)
    elif kind == 'transit_evidence':
        from .transit_evidence import columns
        computed=columns(result)
    elif kind == 'transit_demand':
        from clicomap.assistant.transit_demand_question import TABLE
        from clicomap.planning.transit_demand import ALTERNATIVES

        fields=result['adapter_request']['fields']
        rows=result['tables'][TABLE]
        totals=result['document']['totals']
        scope=f"{fields['region_name']} · {fields['years']}년"
        if 'budget_krw' in fields:
            scope+=f" · 제시 예산 {fields['budget_krw']:,.0f}원"
        inputs=[EquationValue('평가 범위',scope)]+[
            EquationValue(row['기간 구분'], ' · '.join(f'{label} {row[label]:,}건' for label in ALTERNATIVES.values()))
            for row in rows]
        equations=[EquationValue(label+' 합계', ' + '.join(f'{row[label]:,}' for row in rows)+f' = {totals[name]:,} 건')
                   for name,label in ALTERNATIVES.items()]
        equations.append(EquationValue('증차 − 할인',f"{totals['bus']:,} − {totals['fare']:,} = {totals['bus']-totals['fare']:,} 건"))
        if budget:=result['document'].get('budget'):
            for row in budget['rows'].values():
                if row['cost'] is not None:
                    inputs.append(EquationValue(row['action']+' 지출',f"{row['cost']:,.0f} 원"))
                if row['remaining'] is not None:
                    equations.append(EquationValue(row['action']+' 예산 잔액',
                        f"{fields['budget_krw']:,.0f} − {row['cost']:,.0f} = {row['remaining']:,.0f} 원"))
        computed=inputs,equations,_saved(result['metrics'],limit=len(result['metrics']))
    elif kind in ('transit_shift','transit_emission'):
        from clicomap.assistant.transit_extension_results import format_value

        fields=result['adapter_request']['fields']
        if kind=='transit_emission':
            from clicomap.planning.transit_demand import activity_distances

            fields,distances=activity_distances(fields)
        values=result['document']['results']
        scope=f"{fields['region_name']} · {fields['years']}년"
        if 'budget_krw' in fields:
            scope+=f" · 제시 예산 {fields['budget_krw']:,.0f}원"
        inputs=[EquationValue('평가 범위',scope)]
        evaluation=result['document'].get('evaluation')
        if evaluation=='share_range':
            count,existing,occupancy=(format_value(fields[k]) for k in ('shift_trips','shift_existing','shift_occupancy'))
            low,high=map(format_value,values['share'])
            remaining=format_value(values['remaining'])
            low_trips,high_trips=map(format_value,values['displaced'])
            basis='사용자 입력' if 'shift_car_share_range' in fields else '미입력 · 가능한 전체 비중'
            inputs.extend([EquationValue('할인 이용·기존 대중교통',f'{count} 인통행 · {existing}%'),
                           EquationValue('평균 탑승 인원',f'{occupancy} 명/대'),
                           EquationValue('승용차 전환 비중 범위',f'{low}~{high}% · {basis}')])
            equations=[EquationValue('기존 대중교통 제외',f'{count} × (1−{existing}/100) = {remaining} 인통행'),
                       EquationValue('하한',f'{remaining} × {low}% ÷ {occupancy} = {low_trips} 건'),
                       EquationValue('상한',f'{remaining} × {high}% ÷ {occupancy} = {high_trips} 건')]
            outputs=[EquationValue(row['label'],f"{format_value(row['value'])} {row['unit']}") for row in result['metrics']]
        elif evaluation=='emission_threshold':
            from clicomap.planning.transit_demand import ALTERNATIVES

            inputs.append(EquationValue('평가 물질',fields['emission_species']))
            equations,outputs=[],[]
            for key,row in values.items():
                label=ALTERNATIVES[key]
                distance,fb=(format_value(fields[f'emission_{key}_{part}']) for part in ('car_km','bus_factor'))
                fc=fields.get(f'emission_{key}_car_factor')
                car=f'{distance} × {format_value(fc)}' if fc is not None else '0'
                source=f'승용차 {distance} km' + (f' × {format_value(fc)} g/km' if fc is not None else '')
                steps=_transit_distance_steps(distances.get(key,{}),format_value)
                source += (' · '+' · '.join(steps)) if steps else ''
                inputs.append(EquationValue(label,f'{source} · 버스 {fb} g/km · 추가 거리 미입력'))
                equations.append(EquationValue(label+' 순감축 0인 거리',' · '.join([*steps,f'({car}) ÷ {fb} = {format_value(row["break_even"])} km'])))
                outputs.append(EquationValue(label,f'회피 {format_value(row["avoided"])} kg · 경계 {format_value(row["break_even"])} km'))
        elif kind=='transit_shift':
            count,underlying,share,occupancy=(format_value(fields[key]) for key in ('shift_trips','shift_existing','shift_car_share','shift_occupancy'))
            inputs += [EquationValue(row['label'],f"{format_value(row['value'])} {row['unit']}") for row in result['inputs'][-4:]]
            equations=[EquationValue('기존 대중교통을 제외한 인통행',f"{count} × (1−{underlying}/100) = {format_value(values['remaining'])} 인통행"),
                       EquationValue('0% 비교 기준',f"{count} × {share}% ÷ {occupancy} = {format_value(values['baseline'])} 건"),
                       EquationValue('승용차 전환 인통행 → 차량통행',f"{format_value(values['remaining'])} × {share}% ÷ {occupancy} = {format_value(values['displaced'])} 건"),
                       EquationValue('가정 변경의 차이',f"{format_value(values['displaced'])} − {format_value(values['baseline'])} = {format_value(values['difference'])} 건")]
            outputs=[EquationValue(row['label'],f"{format_value(row['value'])} {row['unit']}") for row in result['metrics']]
        else:
            inputs.append(EquationValue('평가 물질',fields['emission_species']))
            equations,outputs=[],[]
            for key,row in values.items():
                terms,groups=[],[]
                for vehicle,label in (('car','승용차'),('bus','버스')):
                    distance=format_value(fields[f'emission_{key}_{vehicle}_km'])
                    factor=fields.get(f'emission_{key}_{vehicle}_factor')
                    terms.append(f'{distance} × {format_value(factor)}' if factor is not None else '0')
                    groups.append(f'{label} {distance} km'+(f' × {format_value(factor)} g/km' if factor is not None else ' · 계수 불필요'))
                inputs.append(EquationValue(row['label'],' · '.join(groups)))
                steps=_transit_distance_steps(distances.get(key,{}),format_value)
                if steps:
                    inputs[-1]=EquationValue(row['label'],' · '.join([*groups,*steps]))
                equations.append(EquationValue(row['label']+' 순감축',' · '.join(
                    [*steps,f"({terms[0]} − {terms[1]}) ÷ 1,000 = {format_value(row['net'])} kg"])))
                outputs.append(EquationValue(row['label'],f"승용차 회피 {format_value(row['avoided'])} · 버스 추가 {format_value(row['added'])} · 순감축 {format_value(row['net'])} kg"))
        computed=inputs,equations,outputs
    elif kind == 'annual_activity':
        if any(key in result['document'] for key in ('manure','manure_ratio')):
            from .manure_activity import columns
            return columns(result)
        fields=result['adapter_request']['fields']; value=result['document']['values']
        daily=_n(fields['daily_throughput_kg'],5)
        equations=[EquationValue('연간 처리량',f"{daily} × {fields['annual_operating_days']} = {_n(value['annual_kg'],5)} kg/년")]
        if fields.get('maintenance_excluded'):equations.append(EquationValue('정비일 중복 차감', '추가 차감 0일'))
        if value['policy_kg'] is not None:
            equations.append(EquationValue('정책 기간 처리량',f"{daily} × {fields['policy_operating_days']} = {_n(value['policy_kg'],5)} kg"))
        computed=_saved(result['inputs'],limit=6),equations,_saved(result['metrics'])
    elif kind == 'participation_cases':
        fields = result['adapter_request']['fields']
        rows = result['tables']['참여 시나리오와 목표 판정']
        target = fields['target']['kg']
        common_rate = fields.get('per_site', {}).get('kg')
        has_case_rates = '사업장당_평균_kg_년' in rows[0]
        counts = ' · '.join(f"{row['시나리오']} {_n(row['참여_곳'])}곳" for row in rows)
        inputs = _saved(result['inputs'],limit=2 if has_case_rates else 3)+[EquationValue('참여 시나리오', counts)]
        equations = [EquationValue(row['시나리오'],
                     f"{_n(row['참여_곳'])} × {_n(row.get('사업장당_평균_kg_년', common_rate))} = "
                     f"{_n(row['감축_kg_년'])} kg/년 · 목표 {_n(target)} kg/년") for row in rows]
        computed = inputs, equations, _saved(result['metrics'])
    elif kind == 'road_distance_range':
        from .road_distance_range import columns
        return columns(result)
    elif kind == 'voc_sensitivity':
        from .voc_sensitivity import columns
        return columns(result)
    elif kind == 'stack_coverage':
        from .stack_coverage import columns
        return columns(result)
    elif kind == 'traffic_compliance':
        from .traffic_compliance import columns
        return columns(result)
    elif kind == 'regional_traffic':
        from .regional_traffic import columns
        return columns(result)
    elif kind == 'industrial_city':
        from .industrial_city import columns
        return columns(result)
    elif kind == 'capss_basis':
        from .capss_basis import columns
        return columns(result)
    elif kind == 'facility_ranking':
        from .facility_ranking import columns

        return columns(result)
    elif kind == 'burner_priority':
        from .burner_priority import columns
        return columns(result)
    elif kind == 'shore_utilization':
        from .shore_utilization import columns
        return columns(result)
    elif kind == 'coal_emissions':
        from .coal_emissions import columns
        return columns(result)
    elif kind == 'rice_ammonia':
        from .rice_ammonia import columns
        return columns(result)
    elif kind == 'backup_power':
        from .backup_power import columns
        return columns(result)
    elif kind == 'shore_berth':
        from .shore_berth import columns
        return columns(result)
    elif kind == 'shore_priority':
        from .shore_priority import columns
        return columns(result)
    elif kind == 'port_budget':
        from .port_budget import columns
        return columns(result)
    elif kind == 'cargo_equipment':
        from .cargo_equipment import columns
        return columns(result)
    elif kind == 'shipyard_dust':
        from .shipyard_dust import columns
        return columns(result)
    elif kind == 'stockpile_control':
        from .stockpile_control import columns
        return columns(result)
    elif kind == 'port_truck_queue':
        from .port_truck_queue import columns
        return columns(result)
    elif kind == 'port_ice_load':
        from .port_ice_load import columns
        return columns(result)
    elif kind == 'wheelwash':
        from .wheelwash import columns
        return columns(result)
    elif kind == 'construction_dust':
        from .construction_dust import columns
        return columns(result)
    elif kind == 'earthwork_support':
        from .earthwork_support import columns
        return columns(result)
    elif kind == 'playground_exposure':
        from .playground_exposure import columns
        return columns(result)
    elif kind == 'corridor_restriction':
        from .corridor_restriction import columns
        return columns(result)
    elif kind == 'carfree':
        from .carfree import columns
        return columns(result)
    elif kind == 'school_idling':
        from .school_idling import columns
        return columns(result)
    elif kind == 'flood_cleanup':
        from .flood_cleanup import columns
        return columns(result)
    elif kind == 'road_link_review':
        from .road_link_review import columns
        return columns(result)
    elif kind == 'sweeping_trial':
        from .sweeping_trial import columns
        return columns(result)
    elif kind == 'sweeping_service':
        from .sweeping_service import columns
        return columns(result)
    elif kind == 'recycled_aggregate':
        from .recycled_aggregate import columns
        return columns(result)
    elif kind == 'shore_cost_boundary':
        from .shore_cost_boundary import columns
        return columns(result)
    elif kind == 'shore_load':
        fields = result['adapter_request']['fields']
        doc = result['document']
        if pending := doc.get('scope_pending'):
            if fields.get('availability_review'):
                return (_saved(result['inputs']), [EquationValue('수치 계산 보류',pending)],
                        [EquationValue('결과 상태','접속과 부하 조건을 확인하면 사용량·배출량을 계산')])
            shown = _saved(result['metrics'])
            return (_saved(result['inputs']), [EquationValue('전력량·요금 계산 전 확인',pending)],
                    shown or [EquationValue('평가 범위','정박 선박의 육상전력')])
        if doc.get('rate_comparison'):
            from clicomap.assistant.shore_load_question import build as build_shore, rate_cases

            calculations, outputs = [], []
            for variant in rate_cases(fields):
                _, equations, values = build(build_shore(variant,result['adapter_request']['question']))
                label=f"{variant['connection_rate_pct']:g}%"
                calculations.extend(EquationValue(f'{label} · {row.label}',row.expression) for row in equations)
                outputs.extend(EquationValue(f'{label} · {row.label}',row.expression) for row in values)
            return _saved(result['inputs']),calculations,outputs
        x = doc['results']
        power = doc['power_kw']
        hours = doc.get('aggregate_hours', fields['hours'])
        fleet = fields.get('fleet_count')
        aggregate = fleet or fields.get('fleet_aggregate')
        expanded = 'demand' in x
        inputs = [EquationValue('평균 부하와 기준', f"{_n(fields['load'])} kW · "+('전기' if fields['load_basis']=='electric' else '축출력'))]
        equations = []
        if fields['load_basis'] == 'shaft':
            equations.append(EquationValue('축출력의 전기 환산', f"{_n(fields['load'])} × {_n(fields['efficiency'])}% = {_n(power)} kW"))
        if expanded:
            period = ' · 연간 합계' if fields.get('hours_scope') == 'annual_total' else ''
            connected = doc['connected_hours']
            connection_power = doc.get('connected_power_kw',power)
            if aggregate:
                scope = '척당 동일 가정' if fields['fleet_load_scope']=='uniform' else '접안시간 가중 평균으로 입력'
                load = f'{_n(power)} kW · {scope}'
                if connection_power is not None and connection_power!=power:
                    load += f' · 접속 평균 {_n(connection_power)} kW'
                inputs[0] = EquationValue('선박군 평균 부하',load)
                label = fields.get('port_name', '대상 선박')
                intake = f'{label} {_n(fleet)}척 · 합계 {_n(hours)} 선박·시간' if fleet else f'선박군 전체 합계 {_n(hours)} 선박·시간'
                if fields['hours_fleet_scope']=='per_vessel':
                    intake = f"{label} {_n(fleet)}척 × 척당 {_n(fields['hours'])}시간 = {_n(hours)} 선박·시간"
                inputs.append(EquationValue('접안 중 전력 사용시간',intake+period))
            else:
                inputs.append(EquationValue('접안 중 전력 사용시간', f"{_n(hours)}시간{period}"))
            equations.append(EquationValue('접안 중 선내 전력수요', f"{_n(power)} × {_n(hours)} = {_n(x['demand'])} kWh"))
            if connected is not None:
                basis = {'actual':'실제라고 입력','declared':'별도 입력','all_scenario':'전체 시간 접속 가정','time_share':'시간 비율 시나리오'}
                interval = f"{_n(connected)}{' 선박·' if aggregate else ''}시간"
                if fields.get('shore_hours_fleet_scope')=='per_vessel':
                    interval=f"{_n(fleet)}척 × 척당 {_n(fields['shore_hours'])}시간 = {interval}"
                inputs.append(EquationValue('육상전력 접속시간',f"{interval} · {basis[fields['connection_basis']]}"))
                if 'connection_rate_pct' in fields:
                    rate = fields['connection_rate_pct']
                    inputs.append(EquationValue('접안시간 대비 접속률',f'{_n(rate)}% · 사용자 가정'))
                    equations.append(EquationValue('접속시간 환산',f"{_n(hours)} × {_n(rate)} ÷ 100 = {interval}"))
            if 'engine_load_pct' in fields:
                inputs.append(EquationValue('배출계수 적용 기준',f"보조엔진 운전 부하율 {_n(fields['engine_load_pct'])}%"))
        else:
            connected = hours
            connection_power = power
            period = '/년' if fields.get('hours_annual') or fields.get('hours_basis')=='scenario' and fields.get('possible_hours_annual') else ''
            if 'possible_hours' in fields:
                cap = f"{_n(fields['possible_hours'])}시간"+('/년' if fields.get('possible_hours_annual') else '')
                inputs.append(EquationValue('접속 가능시간',cap+' · 사용자 입력'))
            inputs.append(EquationValue('접속시간', f"{_n(hours)}시간{period} · "+('실제라고 입력' if fields['hours_basis']=='actual' else '시나리오')))
        if 'energy' in x:
            kept = _n(fields['retained'])
            inputs.append(EquationValue('계속 선내 발전', f"{kept}%"))
            equations.append(EquationValue('육상전력 사용량', f"{_n(connection_power)} × {_n(connected)} × (1−{kept}/100) = {_n(x['energy'])} kWh"))
        for key, factor, label in (('onsite', 'ship_nox', '현장 NOx 대체량'), ('grid', 'grid_nox', '전력 공급 NOx')):
            if key in x:
                reference = doc.get('grid_reference') if key=='grid' and factor not in fields else None
                vessel = doc.get('ship_reference') if key=='onsite' and factor not in fields else None
                if reference:
                    generation = _n(reference['generation_g_kwh'])
                    loss = _n(reference['loss_pct'])
                    applied = reference['consumer_g_kwh']
                    loss_basis = '한전 전국평균' if reference['loss_is_public'] else '사용자 입력'
                    inputs.append(EquationValue('전력 공급 NOx 대용값',
                        f"{reference['year']}년 {reference['plant']} {generation} g/kWh · 손실 {loss}% ({loss_basis})"))
                    equations.append(EquationValue('소비단 NOx 환산',
                        f"{generation} ÷ (1 − {loss}/100) ≈ {_n(applied, 8)} g/kWh"))
                elif vessel:
                    applied = vessel['nox_g_shaft_kwh'] / (vessel['efficiency_pct']/100)
                    inputs.append(EquationValue('선내 NOx 대용값', f"EPA Tier {vessel['tier']} · "
                        f"{_n(vessel['nox_g_shaft_kwh'])} g/kWh축 · 발전효율 {_n(vessel['efficiency_pct'])}%"))
                    equations.append(EquationValue('전기 생산 기준 NOx 환산',
                        f"{_n(vessel['nox_g_shaft_kwh'])} ÷ ({_n(vessel['efficiency_pct'])}/100) = {_n(applied, 6)} g/kWh"))
                else:
                    applied = fields[factor]
                    normalized = f"{_n(applied)} g/kWh"
                    if unit := fields.get(factor+'_source_unit'):
                        normalized = f"{_n(fields[factor+'_source_value'])} {unit} = {normalized}"
                    inputs.append(EquationValue(label+' 계수',normalized))
                if reference or vessel:
                    equations.append(EquationValue(label, f"{_n(x['energy'])} × {_n(applied, 8)} ÷ 1,000 ≈ {_n(x[key], 5)} kg"))
                else:
                    equations.append(EquationValue(label, f"{_n(x['energy'])} × {_n(applied)} ÷ 1,000 = {_n(x[key])} kg"))
        if 'net' in x:
            equations.append(EquationValue('NOx 순감축', f"{_n(x['onsite'])} − {_n(x['grid'])} = {_n(x['net'])} kg"))
        if full := doc.get('full_replacement'):
            equations.append(EquationValue('전량 전환과의 순감축 차이',
                             f"{_n(full['net'])} − {_n(x['net'])} = {_n(full['difference'])} kg"))
        outputs = _saved(result['metrics'],limit=5)
        if 'tariff_krw_kwh' in fields:
            price = fields['tariff_krw_kwh']
            inputs.append(EquationValue('전력량 단가',f'{_n(price,5)} 원/kWh · 사용자 입력'))
            if 'electricity_charge' in x:
                label, charge = '육상전력 전력량 요금 추정', x['electricity_charge']
                checked = _matched(label,f"{_n(x['energy'],5)} × {_n(price,5)}", x['energy']*price,charge,'원',2)
                equations.append(EquationValue(label,checked.expression+' = '+checked.analysis_value))
                if not any(row.label==label for row in outputs):
                    outputs.append(EquationValue(label,checked.analysis_value))
            else:
                outputs.append(EquationValue('전력량 요금','육상전력 사용량 확인 뒤 계산'))
        if (vessel := doc.get('ship_reference')) and 'VOC' in (rows := {row['pollutant']: row for row in vessel['rows']}):
            from clicomap.planning import shore_vessel_reference as profile

            co, voc = rows['CO'], rows['VOC']
            co_factor = _n(co['factor_g_shaft_kwh'])
            voc_factor = _n(voc['factor_g_shaft_kwh'], 4)
            shaft = _n(vessel['shaft_kwh'], 5)
            co_mass, voc_mass = _n(co['onsite_kg'], 5), _n(voc['onsite_kg'], 5)
            inputs.append(EquationValue('선내 CO·VOC 대용값',
                          f"EPA 표 3.8 · CO {co_factor} · HC {profile.HC_G_PER_SHAFT_KWH} g/kWh축 · HC→VOC × {profile.VOC_HC_RATIO}"))
            equations.append(EquationValue('선내 CO·VOC',
                             f"{shaft} × {co_factor} ÷ 1,000 ≈ {co_mass} kg CO · "
                             f"{shaft} × {voc_factor} ÷ 1,000 ≈ {voc_mass} kg VOC"))
            outputs.append(EquationValue('선내 CO·VOC 직접 대체량', f'CO {co_mass} kg · VOC {voc_mass} kg'))
        if (vessel := doc.get('ship_reference')) and vessel['sulfur_pct'] is not None:
            from clicomap.planning import shore_vessel_reference as profile

            pct = _n(vessel['sulfur_pct'], 6)
            sulfur_basis = ' · 규제해역 법정 상한 가정' if vessel.get('sulfur_reference') else ''
            inputs.append(EquationValue('선내 PM·SO₂ 대용값', f"황 {pct} 질량%{sulfur_basis} · EPA 연료소비율 {profile.FUEL_G_PER_SHAFT_KWH} g/kWh축"))
            shaft = _n(vessel['shaft_kwh'], 5)
            rows = {row['pollutant']: row for row in vessel['rows']}
            pm10 = _n(rows['PM10']['factor_g_shaft_kwh'], 8)
            so2 = _n(rows['SO₂']['factor_g_shaft_kwh'], 8)
            equations.extend([
                EquationValue('대체된 축출력 에너지', f"{_n(x['energy'])} ÷ ({_n(vessel['efficiency_pct'])}/100) ≈ {shaft} kWh축"),
                EquationValue('PM10·PM2.5 축출력 계수',
                              f"{profile.PM10_BASE} + {profile.FUEL_G_PER_SHAFT_KWH} × {pct}/100 × {profile.SULFUR_TO_SULFATE}"
                              f" × {profile.SULFATE_MASS_RATIO} ≈ {pm10} g/kWh축 · PM2.5는 이 값의 {profile.PM25_PM10_SHARE:.0%}"),
                EquationValue('SO₂ 축출력 계수',
                              f"{profile.FUEL_G_PER_SHAFT_KWH} × {pct}/100 × {profile.SULFUR_TO_SO2} × {profile.SO2_MASS_RATIO} ≈ {so2} g/kWh축"),
            ])
            for species in ('PM2.5', 'PM10', 'SO₂'):
                row = rows[species]
                mass = _n(row['onsite_kg'], 5)
                equations.append(EquationValue('선내 '+species, f"{shaft} × {_n(row['factor_g_shaft_kwh'], 8)} ÷ 1,000 ≈ {mass} kg"))
                outputs.append(EquationValue('선내 '+species+' 직접 대체량', f'{mass} kg'))
        if sox := doc.get('grid_sox'):
            grid = doc['grid_reference']
            factor, loss = _n(grid['generation_sox_g_kwh'], 6), _n(grid['loss_pct'])
            supplied = _n(sox['supplied_kg'], 5)
            loss_basis = '한전 전국평균' if grid['loss_is_public'] else '사용자 입력'
            inputs.append(EquationValue('발전단 SOx 대용값',
                f"{grid['year']}년 {grid['plant']} {factor} g/kWh · 손실 {loss}% ({loss_basis})"))
            equations.append(EquationValue('전력 공급 SOx',
                f"{_n(x['energy'])} × [{factor} ÷ (1 − {loss}/100)] ÷ 1,000 ≈ {supplied} kg"))
            outputs.append(EquationValue('전력 공급 SOx', supplied+' kg'))
            if sox['net_kg'] is not None:
                net = _n(sox['net_kg'], 5)
                equations.append(EquationValue('SO₂ 기준 순감축',
                    f"{_n(sox['onsite_kg'], 5)} − {supplied} ≈ {net} kg"))
                outputs.append(EquationValue('SO₂ 기준 순감축', net+' kg'))
        computed = inputs, equations, outputs
    elif kind == 'pathway':
        computed = _monthly(result)
    elif kind == 'regional_iam' and not result['document'].get('assessment'):
        required = result['tables']['이번 질문에 필요한 연결']
        context=result['document']['context']
        if review:=context.get('evidence_review'):
            methods={
                'observed_health_claim': ('관측 농도 변화', '같은 위치에서 비교 기간 농도 − 기준 기간 농도'),
                'paired_observations': ('월별 동시 변화', '두 값이 함께 기준 미만인 날짜 수 ÷ 두 자료가 모두 유효한 날짜 수'),
                'spatial_attribution': ('측정소별 정책 농도 차이', '같은 기상에서 적용 농도 − 미적용 농도'),
                'population_comparison': ('시간가중 노출', 'Σ(장소·시간대별 농도 × 체류 시간) ÷ Σ(체류 시간)'),
                'health_inputs': ('건강 결과별 영향', 'Σ(노출 집단 인구 × 기저율 × 동일 건강지표의 노출 변화에 따른 위험 감소 비율)'),
                'background_sensitivity': ('배경농도에 따른 정책 효과 차이',
                    '(미적용 − 적용) 높은 배경 − (미적용 − 적용) 낮은 배경 · 동일 기상 조건'),
                'wind_attribution': ('같은 시각의 관측 격차',
                    '하풍 PM2.5 관측 − 상풍 PM2.5 관측 · 풍향·풍속과 기상이 비슷하고 두 지점 모두 유효한 시각'),
                'concentration_attribution': ('지역별 정책 농도 차이',
                    '같은 기상·외부 유입의 미적용 농도 − 적용 농도 · 독립 관측과 시행 강도로 검증'),
                'manure_attribution': ('배기조의 질량 배출량',
                    'Σ[(배기 NH₃ 농도 − 유입 농도) × 같은 시각의 유량 × 측정 간격]'),
                'contract_expenditure': ('계약 총액과 기간별 집행액',
                    '변경 후 총계약액 = 원계약액 + 계약 증감분\n실제 집행액 = Σ(요청 기간에 실제 지급한 금액)'),
                'funding_exposure': ('농촌 최소 지원 제약',
                    '농촌 지원금 ÷ 전체 지원금 ≥ 최소 배정 비중' if review.get('funding_basis')=='total_allocation'
                    else '농촌 사업별 지원금 ÷ 해당 사업비 ≥ 최소 보조율'),
            }
            title,formula=methods[review['purpose']]
            return (
                _saved([row for row in result['inputs'] if row['value']!='미지정'],limit=8),
                [EquationValue(title,formula),EquationValue('비교에 필요한 자료', '\n'.join(
                    row['필요자료'] for row in required))],
                [EquationValue(row['단계'],row['현재상태']) for row in required],
            )
        if source:=context.get('policy_handoff'):
            from clicomap.assistant.policy_assessment_handoff import source_scope_matches

            active_labels=['대상 지역','평가 기간','사업·예산·실행 조건','대상 집단',
                           '이번에 제시한 예산','이번에 제시한 실행 조건']
            if not any(row['label']=='이번에 제시한 예산' for row in result['inputs']):
                active_labels.append(source['budget_label'])
            inputs=[EquationValue(row['label'],f"{_display(row)}\n{row['basis']}") for row in result['inputs']
                    if row['label'] in active_labels and row['value']!='미지정']
            scenarios=source['scenarios']
            base=next((row for row in scenarios if row['policies'] and source_scope_matches(context,row)),
                      next((row for row in scenarios if row['policies']),scenarios[0]))
            label='이전 분석에서 계산한 배출·비용'
            cost=base['spend_krw']
            amount=f'{_n(cost,2)}원' if cost is not None else '이전 계산에서 비용 근거 필요'
            formula='Σ 월별 사업 지출' if source['kind']=='pathway' else source['cost_label']
            equation=f"{base['name']} · {formula} = {amount} · 계산 기록 {source['revision']}\n배출량은 물질별 감축 질량(kg)입니다."
            if not source_scope_matches(context,base):
                equation+='\n현재 조건과 범위가 다른 이전 계산입니다.'
            if context.get('outcome_focus')=='ozone':
                return inputs+[EquationValue('이번 평가 기준','오존 농도')], [
                    EquationValue(label,equation),
                    EquationValue('오존 농도 차이','대안별 오존 모의 농도 − 미시행 오존 모의 농도\n동일 기상·경계조건으로 비교'),
                ], [
                    EquationValue('이전 계산의 '+source['cost_label'],amount),
                    EquationValue('이번 정책의 오존 농도','해당 지역·기간의 오존 모의와 관측 자료 필요'),
                ]
            exposure='Σ(지역별 농도 차이 × 해당 인구) ÷ Σ(해당 인구)\n같은 기상·경계조건의 정책 적용·미적용 농도 입력 필요'
            equations=[EquationValue(label,equation),EquationValue('PM2.5 인구가중 노출',exposure)]
            outputs=[EquationValue('이전 계산의 '+source['cost_label'],amount)]
            first=next((item for item in base['pollutants'] if item['name']=='PM2.5' and item['low_kg'] is not None),None)
            if first:
                outputs.append(EquationValue('이전 계산의 직접 PM2.5 감축 범위',
                                             f"{_n(first['low_kg'],4)}~{_n(first['high_kg'],4)} kg"))
            outputs.append(EquationValue('이번 정책의 PM2.5 노출','정책과 같은 지역·기간의 대기모의 및 인구 자료 필요'))
            if context.get('outcome_focus')=='health':
                equations.append(EquationValue('노출 변화에서 건강영향으로','같은 대상의 인구·기저 발생률과 건강 지표에 맞는 역학계수 적용'))
                outputs.append(EquationValue('이번 정책의 건강편익','건강편익 기준 순위에는 정책별 노출과 대상 집단의 기저위험 근거가 필요합니다.'))
            return inputs,equations,outputs
        if context.get('outcome_focus')=='ozone':
            return _saved([item for item in result['inputs'] if item['value']!='미지정']), [
                EquationValue('오존 농도 차이','대안별 오존 모의 농도 − 미시행 오존 모의 농도\n동일 기상·경계조건으로 비교'),
            ], [EquationValue(item['단계'],item['현재상태']) for item in required]
        return _saved([item for item in result['inputs'] if item['value'] != '미지정']), [
            EquationValue('수치 계산 보류', '같은 지역과 기간의 정책 적용·미적용 농도 응답이 필요합니다.')], [
            EquationValue(item['단계'], item['현재상태']) for item in required]
    elif kind == 'incinerator_reference':
        return _incinerator(result)
    elif kind == 'exhaust_balance':
        computed = _exhaust(result)
    elif kind == 'policy_effect_validation':
        from .policy_effect_validation import effect_text

        document = result['document']
        case = document['cases'][document['selected']]
        stats, unit = case['stats'], case['unit']
        if case['style'] == 'shutdown':
            effect = case['analysis']['effect']
            lower, upper = effect['placebo_sensitivity']
            equations = [
                EquationValue('독립 평가일 대입식', case['calculation']),
                EquationValue('관측 − 미시행 추정', f"{stats['observed']:.3f} − {stats['without']:.3f} = "
                              f"{effect['observed_minus_without']:+.3f} {unit} · 위약 민감도 {lower:+.2f}~{upper:+.2f}"),
            ]
            return _saved(result['inputs']), equations, _saved(result['metrics'])
        if case['style'] == 'shutdown_comparison':
            equations = [EquationValue('평가일의 풍향 보정 대입식', case['calculation'])]
            return _saved(result['inputs']), equations, _saved(result['metrics'])
        equations = [EquationValue('사례 적용 추정',case['calculation']),
                     EquationValue('평균 미적용 − 평균 적용',f"{stats['without']:.3f} − {stats['applied']:.3f} → {effect_text(stats['modeled_reduction'], unit)}")]
        return _saved(result['inputs']), equations, _saved(result['metrics'])
    elif kind == 'road_cleaning_study':
        computed = _cleaning_study(result)
    elif kind == 'road_hourly_case':
        computed = _hourly_road(result)
    elif kind == 'industry_reference':
        return _industrial(result)
    elif kind == 'industry_provenance':
        from .industrial_provenance import columns

        return columns(result)
    elif kind == 'sasang_road_review':
        from .sasang_road_review import columns

        return columns(result)
    elif kind == 'jeju_dust_review':
        from .jeju_dust_review import columns

        return columns(result)
    elif kind == 'gangneung_fire_review':
        from .gangneung_fire_review import columns

        return columns(result)
    elif kind == 'road_observation':
        return _public_result(result)
    if computed and kind in ('pathway','comparison','portfolio'):
        return _assessment_return(result,computed)
    return computed or (_saved(result['inputs']), [EquationValue('계산 기록', '개별 수치 대입식 연결이 필요한 결과입니다.')],
                        _saved(result['metrics']))
