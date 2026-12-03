"""Substitute the counts of the active burden/peak comparison, never the base case."""
from fractions import Fraction

from clicomap.assistant.forecast_response_weight_question import caption, label, plan_label
from clicomap.planning.forecast_response_weight import review

from .worked_model import EquationValue, _matched


def _score(title, expression, computed, saved):
    if computed != saved:
        raise ValueError('가중 점수의 실제 입력과 비교표 결과가 다릅니다.')
    return EquationValue(title, expression, caption(Fraction(saved))+' 점')


def _pending(value):
    if 'candidates' in value:
        cases = sorted(value['candidates'], key=lambda row: (not row['feasible'], row['index']))
        choices = [f'후보 {row["index"]}번' for row in cases]
    else:
        choices = list(value.get('choices', ()))
    return dict(prompt=value['prompt'], prompt_choices=choices)


def _cash(doc, source, report, case, model, *, day=None):
    from .forecast_notice_day_evidence import candidate_replays
    from .forecast_advance_record import from_ledger

    current = source['advance']
    _, base, cash, _ = next(candidate_replays(doc, current, report, case, (model,), evidence_day=day))
    return from_ledger(doc, source, report, case, base, cash)


def _columns(doc, report, case, chosen, name, *, robust):
    weight = report['weight']
    high, missed, ordinary = report['high'], chosen['missed'], chosen['ordinary']
    spent = chosen.get('spending', chosen.get('spent_krw'))
    inputs = [EquationValue('지역·평가기간', f"{doc['region_name']} · {doc['start']}~{doc['end']}"),
              EquationValue('같은 조건에서 비교할 대상', name),
              EquationValue('고정 총예산 · 입력비용 가정', f'{report["budget"]:,}원'),
              EquationValue('선택 예보의 실제 집계', f'관측 고농도 {high}일 · 대응 {high-missed}일 · 평상시 대응 {ordinary}일')]
    equations = [EquationValue('고농도 미대응일', f'{high} − {high-missed} = {missed}일')]
    outputs = [EquationValue('고농도 미대응 / 평상시 대응', f'{missed}일 / {ordinary}일')]
    metrics = [dict(label='고농도 미대응일', value=missed, unit='일')]
    if weight is not None:
        w = caption(weight)
        inputs.append(EquationValue('사용자 가정 · 미대응 부담 배수', w+'배 · 평상시 대응 1일은 1점'))
        equations.append(_score('선택 예보의 부담 점수', f'{missed} × {w} + {ordinary} = {caption(chosen["score"])}점',
                                missed*weight+ordinary, chosen['score']))
        outputs.append(EquationValue('선택 예보의 부담 점수', caption(chosen['score'])+'점'))
        metrics.append(dict(label='선택 예보의 부담 점수', value=caption(chosen['score']), unit='점'))
        if robust:
            maximum = max(row['score'] for row in case['forecasts'])
            expression = 'max('+', '.join(caption(row['score']) for row in case['forecasts'])+')'
            equations.append(_score('이 후보의 예보별 최대 부담', expression+' = '+caption(case['score'])+'점', maximum, case['score']))
            outputs.append(EquationValue('후보 점수 · 예보별 최댓값', caption(case['score'])+'점'))
            metrics.insert(0, dict(label='후보 최대 부담 점수', value=caption(case['score']), unit='점'))
        leaders = report['leaders']
        if leaders:
            floor = min(row['score'] for row in report['eligible']) if robust else min(row['score'] for row in report['rows'])
            equations.append(_score('목표를 충족한 후보의 최저 점수', f'min(충족 후보 점수) = {caption(floor)}점', floor, leaders[0]['score']))
            outputs.append(EquationValue('최저 점수 / 공동 최저', caption(floor)+f'점 / {len(leaders)}개'))
        else:
            outputs.append(EquationValue('기존 대응 목표', '이 예산에서 모든 목표를 충족한 후보가 없음'))
    peak = chosen.get('peak')
    if peak is not None:
        outputs.append(EquationValue('미대응일의 최고 실제 관측', f'{peak["observed"]:g}µg/m³ · {peak["date"]}'))
        metrics.append(dict(label='놓친 최고 관측 농도', value=peak['observed'], unit='µg/m³'))
    elif missed == 0:
        outputs.append(EquationValue('미대응일 관측 비교', '모든 고농도일에 대응 · 미대응일 없음'))
    outputs.append(EquationValue('선택 예보의 순집행액 · 점수와 별도', f'{spent:,}원'))
    metrics.append(dict(label='선택 예보의 순집행액', value=spent, unit='원'))
    return (inputs, equations, outputs), metrics


def _notice(doc, scope, report, selection):
    from .forecast_action_rule_replay import short_model

    if detail := report.get('day_review'):
        if 'prompt' in detail:
            return _pending(detail)
        from .forecast_day_record import notice

        return notice(doc, scope, report, selection)
    candidates = report['eligible'] or report['cases']
    if not candidates:
        return dict(prompt='현재 조건에서 비교할 공지일 후보가 없습니다.', prompt_choices=[])
    default = candidates[0]
    case = next((row for row in candidates if row['index'] == selection.get('case')), default)
    if selection.get('case') is not None and case['index'] != selection['case']:
        raise ValueError('이 예산에서 검토한 공지일 후보를 선택해 주세요.')
    forecasts = {row['model']: row for row in case['forecasts']}
    default_model = (case['limiting'][0]['model'] if case['limiting'] else
                     max(case['forecasts'], key=lambda row: row.get('peak', {}).get('observed', -1) if row.get('peak') else -1)['model']
                     if scope.get('missed_peak') else next(iter(forecasts)))
    model = selection.get('model', default_model)
    if model not in forecasts:
        raise ValueError('선택한 공지 후보에서 비교한 예보를 선택해 주세요.')
    run = _cash(doc, report['calculation_source'], report, case, model)
    full_columns = run['columns']
    name = f'공지 후보 {case["index"]} · '+(short_model(model) if model else '기준 예보')+' · '+' / '.join(case['dates'])
    columns, metrics = _columns(doc, report, case, forecasts[model], name, robust=True)
    saved = forecasts[model]['spending']
    total = sum(row['spent_krw'] for row in run['service_rows'])
    columns[1].append(_matched('선택 예보 원장의 순집행 합계', f'Σ(시행비+취소비) = {saved:,}원', total, saved, '원', 0))
    if run['stats']['events_served'] != report['high']-forecasts[model]['missed']:
        raise ValueError('실제 시행 원장과 미대응일 집계가 다릅니다.')
    run.update(label=name, method_id='forecast_weight', columns=columns, metrics=metrics, cash_columns=full_columns,
               scenario_selection=dict(case=case['index'], model=model),
               scenario_controls=dict(case={row['index']: f'후보 {row["index"]} · '+' / '.join(row['dates']) for row in candidates},
                                      model={key: short_model(key) if key else '기준 예보' for key in forecasts}))
    rows = [dict(예보=short_model(row['model']) if row['model'] else '기준 예보', 미대응일=row['missed'], 평상시대응일=row['ordinary'],
                 부담점수=caption(row['score']) if row['score'] is not None else '배수 미적용', 순집행액=row['spending']) for row in case['forecasts']]
    run['detail_tables'] = {'후보별 가중 점수 입력·결과': rows, '선택 예보의 시행·예약·취소 원장': run['service_rows']}
    run['chart'] = dict(kind='burden' if report['weight'] is not None else 'missed_peak', rows=case['forecasts'], selected=model)
    return run


def _normal(doc, scope, report, selection):
    from .forecast_comparison_record import scenario
    from clicomap.planning.forecast_replay_changes import scenario_key

    if scope.get('missed_day'):
        from clicomap.assistant.forecast_missed_day_question import review as day_review
        from .forecast_day_record import normal

        detail = day_review(doc, report['groups'][0], scope['missed_day'])
        return _pending(detail) if 'prompt' in detail else normal(doc, scope, report['groups'][0], detail, selection)
    groups = report['groups']
    index = selection.get('group', 0)
    if type(index) is not int or not 0 <= index < len(groups):
        raise ValueError('같은 시행 조건에서 비교할 그룹을 선택해 주세요.')
    group = groups[index]
    rows = {(row['model'], row['rule']): row for row in group['rows']}
    key = selection.get('model', next(iter(rows)))
    if key not in rows:
        raise ValueError('같은 시행 조건에 포함된 예보·경보를 선택해 주세요.')
    chosen = rows[key]
    cases = doc['policy_replay']['scenarios']
    target = (*key, group['plan_id'])
    position = next(i for i, row in enumerate(cases) if scenario_key(row) == target)
    run = scenario(doc, position)
    before = run['stats']['observed_events']-run['stats']['events_served']
    if (before, run['stats']['non_events_served'], run['stats']['spent_krw']) != (chosen['missed'], chosen['ordinary'], chosen['spent_krw']):
        raise ValueError('선택된 예보의 원장과 부담 점수 집계가 다릅니다.')
    scoring = dict(group, weight=report['weight'], budget=report['budget'])
    name = plan_label(group)+' · '+label(chosen)
    columns, metrics = _columns(doc, scoring, chosen, chosen, name, robust=False)
    run.update(label=name, method_id='forecast_weight', columns=columns, metrics=metrics,
               scenario_selection=dict(group=index, model=key),
               scenario_controls=dict(group={i: plan_label(item) for i, item in enumerate(groups)}, model={key: label(row) for key, row in rows.items()}),
               scenario_labels=dict(group='계산 기록의 시행 조건', model='계산 기록의 예보·경보'),
               chart=dict(kind='burden' if report['weight'] is not None else 'missed_peak', rows=group['rows'], selected=key))
    run['detail_tables'] = {'같은 시행 조건의 가중 점수': [dict(예보경보=label(row), 미대응일=row['missed'], 평상시대응일=row['ordinary'],
        부담점수=caption(row['score']) if row['score'] is not None else '배수 미적용', 순집행액=row['spent_krw']) for row in group['rows']],
        '선택 예보의 일별 집행 원장': run['daily']}
    return run


def _project(doc, scope, report, selection):
    switches = selection.get('panel') == '전환점' if 'panel' in selection else scope.get('switches')
    if switches:
        from .forecast_switch_record import build

        run = build(doc, scope, report, selection)
    else:
        run = (_notice if scope.get('notice_weight') else _normal)(doc, scope, report, selection)
    if 'prompt' not in run:
        run['weight_source'] = dict(scope=scope, report=report)
        if changes:=scope.get('input_transformations'):
            inputs,equations,outputs=run['columns']
            inputs.extend(EquationValue('질문에서 선택한 상대 변경 · '+row['label'],row['quote']) for row in changes)
            equations[:0]=[EquationValue('입력 변환 · '+row['label'],row['expression']) for row in changes]
        if 'panel' in selection:
            run['scenario_selection']['panel'] = selection['panel']
    return run


def resolve(doc, scope, resolver=None, selection=None):
    if pending:=scope.get('input_pending'):
        return dict(prompt=pending['prompt'],prompt_choices=list(pending['choices']))
    if scope.get('notice_weight'):
        from clicomap.assistant.forecast_notice_response_weight_input import resolve as notice

        if resolver is None:
            from clicomap.assistant.forecast_action_rule_question import resolve as resolver
        status, value, options = notice(doc, scope, resolver)
        if status == 'prompt':
            return dict(prompt=value, prompt_choices=list(options))
    else:
        from clicomap.assistant.forecast_response_weight_question import ASK

        if scope['ratio'] is None and not scope.get('missed_peak'):
            return dict(prompt=scope.get('issue') or ASK, prompt_choices=[])
        value = review(doc['policy_replay'], Fraction(scope['ratio']) if scope['ratio'] is not None else None, rules=scope.get('rules'))
    return _project(doc, scope, value, selection or {})


def select(doc, run, **selection):
    return _project(doc, **run['weight_source'], selection=dict(run['scenario_selection'], **selection))
