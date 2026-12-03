"""Link forecast/dispatch comparisons to their exact cost and observation records."""
from clicomap.planning.forecast_replay_changes import scenario_key
from clicomap.planning.forecast_decision import RESPONSE_ACTIONS

from .forecast_action_rule_replay import short_model
from .forecast_comparison_detail import pending, goal
from .forecast_weight_record import _cash
from .worked_model import EquationValue, _matched, _n


def _normal(doc, settings, model):
    from .forecast_operation_comparison import groups
    from .forecast_comparison_record import scenario
    group = groups(doc['policy_replay'], settings['models'])[settings['index']]
    index = next(i for i, row in enumerate(doc['policy_replay']['scenarios']) if scenario_key(row) == (model, group['rule'], group['plan']))
    return scenario(doc, index)


def _overview(doc, run, report, notice):
    a, b = report['cases']
    high = report['high']
    only = report['response_overlap'] if notice else dict(first_only=report['first_only'], second_only=report['second_only'])
    if a['served']-b['served'] != only['first_only']-only['second_only']:
        raise ValueError('두 예보의 대응일 차이와 실제 달라진 날짜 집계가 다릅니다.')
    equations = [EquationValue('첫 예보−둘째 예보 고농도 대응일',
        f'{a["served"]} − {b["served"]} = {a["served"]-b["served"]:+d}일'),
        EquationValue('첫 예보만 대응−둘째만 대응 · 같은 날짜 검산',
        f'{only["first_only"]} − {only["second_only"]} = {a["served"]-b["served"]:+d}일'),
        EquationValue('첫 예보−둘째 예보 순집행액',
        f'{a["spending"]:,} − {b["spending"]:,} = {a["spending"]-b["spending"]:+,}원')]
    if notice:
        cost = run['cash_columns'][1][2]
        equations.insert(0, EquationValue('선택 예보의 실제 순집행액 · '+short_model(run['scenario_selection']['model']), cost.expression, cost.analysis_value))
        inputs = [run['cash_columns'][0][0], EquationValue('현재 후보·선택 예보·동일 예산',
            f'후보 {report["case"]} · {short_model(run["scenario_selection"]["model"])} · {report["budget"]:,}원'),
            EquationValue('유지한 기존 목표 · 모든 예보', goal(report)), EquationValue('사용 예보·관측 시점',
            ' · '.join(f'{RESPONSE_ACTIONS[key]} {value}일 전' for key, value in report['clocks'].items()))]
        inputs.extend(run['cash_columns'][0][2:4])
        inputs.extend(row for row in run['cash_columns'][0] if row.label == '적용 지급일 · 계정·금액')
    else:
        inputs = [EquationValue('지역·평가기간', f"{doc['region_name']} · {doc['start']}~{doc['end']}"),
            EquationValue('같은 운영 조건·총예산', report['group']+f' · {report["budget"]:,}원'),
            EquationValue('관측 기준 해당일', f'{high}일')]
        rates = run['request'].get('actions') or [run['request']]
        inputs.append(EquationValue('조치별 일당 · 입력비용 가정', ' / '.join(f'{RESPONSE_ACTIONS[row["action"]]} {row["daily_cost_krw"]:,}원' for row in rates)))
        saved = next(row for row in report['cases'] if row['model'] == run['scenario_selection']['model'])
        actual_cost = sum(row['spent_krw'] for row in run['daily'])
        equations.insert(0, _matched('선택 예보의 일별 실제 집행 합계', f'Σ(일별 집행) = {actual_cost:,}원',
                                     actual_cost, saved['spending'], '원', 0))
    outputs = [EquationValue(row['name']+' · 고농도 / 평상시 대응', f'{row["served"]}/{high}일 / {row["ordinary"]}일') for row in (a,b)]
    outputs.extend(EquationValue(row['name']+' · 순집행액', f'{row["spending"]:,}원') for row in (a,b))
    if notice:
        outputs.append(EquationValue('현재 후보의 기존 목표 · 전체 예보 판정', '목표 충족' if report['candidate_feasible'] else '목표 미충족 · 두 예보 비교와 별도'))
    # Accuracy and response are different quantities; show their actual separate calculations.
    horizons = tuple(report.get('skill') or (doc['input_clock']['horizon'],))
    for horizon in horizons:
        entries = [[row for row in doc['daily'] if row['model'] == model['model'] and row['horizon'] == horizon] for model in (a,b)]
        errors = [sum(abs(row['predicted']-row['observed']) for row in rows)/len(rows) for rows in entries]
        if notice:
            saved = report['skill'][horizon]['scores'][False]['mae']
            for model, error in zip((a,b), errors, strict=True):
                _matched('평균오차 검산', '', error, saved[model['model']], 'µg/m³')
        equations.append(EquationValue(f'{horizon}일 전 관측 · 두 예보 평균절대오차',
            f'Σ|예측−관측| / {len(entries[0])}일 = {_n(errors[0])} / {_n(errors[1])}µg/m³'))
        outputs.append(EquationValue(f'{horizon}일 전 관측 · 첫 예보−둘째 오차 차이', f'{_n(errors[0]-errors[1])}µg/m³'))
    run.update(columns=(inputs, equations, outputs),
        metrics=[dict(label=row['name']+' 고농도일 대응', value=row['served'], unit='일',
                      basis=f'{doc["region_name"]} · {doc["start"]}~{doc["end"]} · '+
                      (f'공지 후보 {report["case"]} · ' if notice else report['group']+' · ')+row['name']) for row in (a,b)]+
            [dict(label='첫 예보−둘째 예보 순집행액', value=a['spending']-b['spending'], unit='원',
                  basis=a['name']+' − '+b['name']+f' · 같은 예산 {report["budget"]:,}원')],
        chart=dict(kind='values', title='같은 조건의 예보별 고농도 대응 · 평균오차와 별도', unit='일',
                   labels=[row['name'] for row in (a,b)], values=[row['served'] for row in (a,b)]))
    return run


def _dates(doc, run, report, notice, selection):
    changes = report['changed']
    if not changes:
        return dict(prompt='두 예보의 날짜별 조치 판정과 집행 기록에 차이가 없습니다.', prompt_choices=[])
    index = selection.get('method', 0 if notice else None)
    if index is None and not notice:
        run = _overview(doc, run, report, notice)
        run['columns'][2].append(EquationValue('실제 대응이 달라진 날짜', f'{len(changes)}일'))
        run['scenario_selection']['method'] = None
        run['scenario_controls']['method'] = {None: '달라진 날짜 목록', **{i: row['day'] for i, row in enumerate(changes)}}
        run.setdefault('scenario_labels', {})['method'] = '계산 기록의 날짜'
        return run
    if type(index) is not int or not 0 <= index < len(changes):
        raise ValueError('현재 비교에 있는 날짜를 선택해 주세요.')
    model = run['scenario_selection']['model']
    i = [row['model'] for row in report['cases']].index(model)
    if notice:
        (day, action), group = changes[index]
        record = group['models'][i]
        ledger = record['ledger']
        observed = group['observed']
        signal = record['signal']
        from .forecast_advance_commitment import STATUS
        status = STATUS[ledger['status']]
        computed = ledger['daily_cost_krw'] if ledger['status'] == 'responded' else ledger['hold_krw']-ledger['refund_krw']
        expression = f'1일 × {ledger["daily_cost_krw"]:,}' if ledger['status'] == 'responded' else f'{ledger["hold_krw"]:,} − {ledger["refund_krw"]:,}'
        proof = f"{ledger['decision_day']} 확정 · {ledger['as_of']}까지 관측 · {signal:.4f}µg/m³"
        labels = {j: date+' · '+RESPONSE_ACTIONS[action] for j, ((date, action), _) in enumerate(changes)}
        action = RESPONSE_ACTIONS[action]
    else:
        group = changes[index]
        day, observed, action = group['day'], group['observed'], '당일 전체 조치'
        ledger = group['alternatives'][i]
        signal, computed = ledger['forecast'], ledger['spent_krw']
        expression = f'집행 전 {ledger.get("available_krw", ledger["remaining_krw"])+computed:,} − 집행 후 {ledger.get("available_krw", ledger["remaining_krw"]):,}'
        from .forecast_operation_comparison import STATUS
        status = STATUS[ledger['reason']]
        proof = f"{ledger['latest_observation_date']}까지 관측 · {signal:.4f}µg/m³"
        labels = {j: row['day'] for j, row in enumerate(changes)}
    run.update(columns=([
        EquationValue('지역·선택 날짜', f"{doc['region_name']} · {day}"),
        EquationValue('선택 후보·예보·조치', (f'후보 {report["case"]} · ' if notice else '')+short_model(model)+' · '+action),
        EquationValue('동일 총예산 · 기간 전체', f'{report["budget"]:,}원'),
        EquationValue('실제 판단에 사용한 기록', proof)],
        [_matched('선택 기록의 실제 집행액', expression+f' = {computed:,}원', computed, ledger['spent_krw'], '원', 0)],
        [EquationValue('실제 모의 판정', status), EquationValue('선택 기록의 순집행액', f'{ledger["spent_krw"]:,}원'),
         EquationValue('실제 관측 · 사후 비교', f'{observed:.4f}µg/m³')]),
        metrics=[dict(label='선택 날짜의 모의 판정', value=status, unit=''), dict(label='선택 기록의 순집행액', value=ledger['spent_krw'], unit='원')])
    run['scenario_selection']['method'] = index
    run['scenario_controls']['method'] = labels
    run.setdefault('scenario_labels', {})['method'] = '계산 기록의 달라진 날짜'
    run['detail_tables']['선택 날짜의 원장'] = [ledger]
    run['chart'] = dict(kind='values', title=day+' · 선택 기록의 집행액', unit='백만원',
                        labels=[short_model(model)], values=[ledger['spent_krw']/1e6])
    return run


def _cash_view(doc, settings, detail, selection):
    if 'prompt' in detail:
        return pending(detail, kind='operation')
    rows = {row['model']: row for row in detail['cash']}
    model = selection.get('model', next(iter(rows)))
    if model not in rows:
        raise ValueError('현재 예산 사용 내역의 예보를 선택해 주세요.')
    row = rows[model]
    run = _normal(doc, settings, model)
    prior = row['prior']
    spent = sum(item['amount'] for item in prior)
    if spent != row['high_spent']+row['ordinary_spent']:
        raise ValueError('선택 날짜 이전 지출과 고농도·평상시 지출 합계가 다릅니다.')
    equations = [_matched('선택 날짜 이전 집행 합계', f'{row["high_spent"]:,} + {row["ordinary_spent"]:,} = {spent:,}원', spent,
                          row['paid']-row['available'], '원', 0),
        _matched('해당일 집행 전 전체 계정 가용액', f'{row["paid"]:,} − {spent:,} = {row["available"]:,}원', row['paid']-spent, row['available'], '원', 0),
        _matched('아직 지급되지 않은 총예산', f'{detail["budget"]:,} − {row["paid"]:,} = {row["unreleased"]:,}원',
                 detail['budget']-row['paid'], row['unreleased'], '원', 0)]
    run.update(method_id='forecast_operation', columns=([
        EquationValue('지역·집행 전 기준일', f"{doc['region_name']} · {detail['day']}"),
        EquationValue('현재 예보·같은 시행안', short_model(model)+' · '+detail['group']),
        EquationValue('총예산 / 누적 지급액', f'{detail["budget"]:,}원 / {row["paid"]:,}원')], equations,
        [EquationValue('당일 집행 전 가용액 · 전체 계정', f'{row["available"]:,}원'),
         EquationValue('해당일 전체 집행액 · 이전 지출에서 제외', f'{row["today_spent"]:,}원'),
         EquationValue('미지급 예산', f'{row["unreleased"]:,}원')]),
        metrics=[dict(label='집행 전 전체 계정 가용액', value=row['available'], unit='원')],
        scenario_selection=dict(model=model), scenario_controls=dict(model={key: value['name'] for key, value in rows.items()}),
        detail_tables={'선택 날짜 이전 실제 지출': prior},
        chart=dict(kind='values', title='선택 날짜 이전 집행과 가용액 · 전체 계정', unit='백만원',
                   labels=['이전 고농도일 지출', '이전 평상시 지출', '가용액', '미지급'],
                   values=[row[k]/1e6 for k in ('high_spent', 'ordinary_spent', 'available', 'unreleased')]))
    return run


def build(doc, scope, report, detail, selection):
    notice = 'notice_operation' in scope
    settings = scope.get('notice_operation', scope)
    if not notice and 'cash' in detail:
        return _cash_view(doc, settings, detail['cash'], selection)
    comparison = (dict(detail['result'], settings=report['settings'], candidate_feasible=detail['case']['feasible'])
                  if notice else report['report'])
    pair = [row['model'] for row in comparison['cases']]
    model = selection.get('model', pair[0])
    if model not in pair:
        raise ValueError('현재 비교에 지정한 예보를 선택해 주세요.')
    if notice:
        run = _cash(doc, report['calculation_source'], report, detail['case'], model)
        run['cash_columns'] = run['columns']
    else:
        run = _normal(doc, settings, model)
    run.update(method_id='forecast_operation', scenario_selection=dict(model=model),
        scenario_controls=dict(model={row['model']: row['name'] for row in comparison['cases']}),
        detail_tables={'두 예보의 동일 조건 대응·비용': comparison['cases']})
    if notice:
        run['label'] = f'공지 후보 {comparison["case"]} · '+short_model(model)+' · 같은 조건의 두 예보 비교'
    view = selection.get('panel', settings['view'])
    if view == 'skill':
        from .forecast_skill_record import apply
        run = apply(doc, run, scope, comparison, selection)
    elif view == 'dates':
        run = _dates(doc, run, comparison, notice, selection)
    elif view == 'episodes':
        from .forecast_episode_record import apply
        run = apply(doc, run, comparison['episodes'], {row['model']: row['name'] for row in comparison['cases']})
    else:
        run = _overview(doc, run, comparison, notice)
    if 'prompt' not in run:
        run['scenario_selection']['panel'] = view
    return run
