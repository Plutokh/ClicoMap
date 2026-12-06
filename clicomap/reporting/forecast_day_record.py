"""Explain the selected day's actual forecast gate, settlement and cash checkpoint."""
from datetime import date, timedelta

from clicomap.planning.forecast_decision import RESPONSE_ACTIONS, RESPONSE_RULES

from .forecast_advance_commitment import STATUS
from .worked_model import EquationValue, _matched, _n


_SYMBOLS = dict(gt='>', ge='≥', lt='<', le='≤')
_INVERSE = dict(gt='≤', ge='<', lt='≥', le='>')


def _condition(value, condition):
    boundary, op = condition['threshold'], condition['operator']
    passes = dict(gt=value > boundary, ge=value >= boundary, lt=value < boundary, le=value <= boundary)[op]
    symbol = _SYMBOLS[op] if passes else _INVERSE[op]
    return f'{_n(value)} {symbol} {_n(boundary)} µg/m³ · '+('충족' if passes else '미충족')


def notice(doc, scope, report, selection):
    from .forecast_weight_record import _cash
    from .forecast_notice_cash_evidence import STAGES, preferred, account_labels, stage_options

    detail = report['day_review']
    groups = detail['evidence']
    default = preferred(groups, detail.get('action')) if detail.get('cash') or detail.get('action') else next((key for key in groups if any(
        row['ledger']['status'] == 'notice_cancelled' for row in groups[key]['models'])), next(iter(groups)))
    action = selection.get('action', default[1])
    key = detail['day'], action
    if key not in groups:
        raise ValueError('같은 날짜에서 비교한 조치를 선택해 주세요.')
    group = groups[key]
    models = {item['model']: item for item in group['models']}
    preferred_model = next((item['model'] for item in group['models'] if item['ledger']['status'] == 'notice_cancelled'), next(iter(models)))
    model = selection.get('model', preferred_model)
    if model not in models:
        raise ValueError('이 날짜에 비교한 예보를 선택해 주세요.')
    item = models[model]
    row = item['ledger']
    run = _cash(doc, report['calculation_source'], report, detail['case'], model, day=detail['day'])
    actual = next(entry for entry in run['service_rows'] if (entry['day'], entry['action']) == key)
    if actual != row:
        raise ValueError('당일 예보·예산 근거와 재계산한 시행 원장이 다릅니다.')
    name = f'후보 {detail["case"]["index"]} · {detail["day"]} · {RESPONSE_ACTIONS[action]} · {item["model_label"]}'
    condition = next(entry['trigger'] for entry in run['request']['actions'] if entry['action'] == action) or doc['decision']
    checks = row.get('cash_evidence') or {}
    stages, default_stage = stage_options(group['models'])
    field = 'cash_stage_' + action
    stage = selection.get(field, default_stage)
    if stage is not None and stage not in stages:
        raise ValueError('같은 조치에서 기록한 잔액 확인 시점을 선택해 주세요.')
    checkpoint = checks.get(stage)
    inputs = [EquationValue('현재 날짜·조치·예보', name),
              EquationValue('선택 후보의 전체기간 총예산', f'{report["budget"]:,}원'),
              EquationValue('당초 예보 · 마지막 사용 관측', f'{RESPONSE_RULES[group["field"]]} {_n(item["signal"])}µg/m³ · {row["as_of"]}까지'),
              EquationValue('확정일 · 해당 건 실제 확보 예약금', f'{row["decision_day"]} · {row["hold_krw"]:,}원'),
              EquationValue('시행일 재확인 예보', f'{_n(item["recheck"])}µg/m³ · {item["recheck_as_of"]}까지' if item['recheck'] is not None else '이 판정에서는 재확인 단계에 도달하지 않음')]
    equations = [EquationValue('최초 발동 기준', _condition(item['signal'], condition))]
    if item['recheck'] is not None:
        equations.append(EquationValue('시행일 재확인 기준', _condition(item['recheck'], condition)))
    if row['status'] == 'responded':
        equations.append(_matched('해당 조치 시행비', f'1일 × {row["daily_cost_krw"]:,} = {row["spent_krw"]:,}원',
                                  row['daily_cost_krw'], row['spent_krw'], '원', 0))
    else:
        equations.append(_matched('미시행·취소 후 남은 비용', f'{row["hold_krw"]:,} − {row["refund_krw"]:,} = {row["spent_krw"]:,}원',
                                  row['hold_krw']-row['refund_krw'], row['spent_krw'], '원', 0))
    if row['refund_krw']:
        cancelled = row.get('cancelled_on') or row['day']
        days = report['calculation_source']['advance']['terms'][action].refund_delay_days
        credited = (date.fromisoformat(cancelled)+timedelta(days=days)).isoformat()
        if credited != row['refund_credit_day']:
            raise ValueError('당일 적용한 환급 지연과 입금 예정일이 다릅니다.')
        equations.append(EquationValue('환급 입금일 · 달력일', f'{cancelled} + {days}일 = {credited}'))
    outputs = [EquationValue('실제 원장의 모의 판정', STATUS[row['status']]+(f' · {row["cancelled_on"]} 공지' if row.get('cancelled_on') else '')),
               EquationValue('해당 시행일·조치의 순집행액', f'{row["spent_krw"]:,}원'),
               EquationValue('사후 관측 · 판단 입력과 구분', f'{_n(detail["observed"])}µg/m³ · '+('고농도 기준일' if detail['high'] else '기준 밖'))]
    if row['refund_krw']:
        outputs.insert(2, EquationValue('모의 환급액 · 입금 예정일', f'{row["refund_krw"]:,}원 · {row["refund_credit_day"]}'))
    if checkpoint:
        record = checkpoint
        balance = sum(record[field] for field in ('available_krw', 'held_self_krw', 'held_other_krw', 'pending_refund_krw', 'spent_krw'))
        expression = ' + '.join(f'{record[field]:,}' for field in ('available_krw', 'held_self_krw', 'held_other_krw', 'pending_refund_krw', 'spent_krw'))
        equations.append(_matched('확인 시점의 지급액 검산 · 가용+내 예약+다른 예약+환급대기+정산',
                                  expression+f' = {record["paid_krw"]:,}원', balance, record['paid_krw'], '원', 0))
        inputs.append(EquationValue(STAGES[stage]+' · 사용 가능 계정', record['date']+' · '+account_labels(record['accounts'])))
        outputs.append(EquationValue('당시 가용액 / 추가 필요액', f'{record["available_krw"]:,}원 / {record["required_krw"]:,}원'))
    elif stage is not None:
        inputs.append(EquationValue('선택한 잔액 확인 시점', STAGES[stage]))
        outputs.append(EquationValue('선택 시점의 자금 기록', '해당 예보는 이 단계에 도달하지 않음 · '+STATUS[row['status']]))
    run.update(label=name, method_id='forecast_day', columns=(inputs, equations, outputs),
               stats=dict(observed_events=int(detail['high']), events_served=int(detail['high'] and row['status'] == 'responded'),
                          response_days=int(row['status'] == 'responded'), spent_krw=row['spent_krw']),
               metrics=[dict(label='해당 조치 순집행액', value=row['spent_krw'], unit='원'),
                        dict(label='모의 판정', value=STATUS[row['status']], unit='')],
               scenario_selection=dict(action=action, model=model),
               scenario_controls=dict(action={key[1]: RESPONSE_ACTIONS[key[1]] for key in groups},
                                      model={key: value['model_label'] for key, value in models.items()}),
               scenario_labels=dict(action='계산 기록의 조치'), service_rows=[row])
    if row['refund_krw']:
        run['metrics'].insert(0, dict(label='모의 환급 입금일', value=row['refund_credit_day'], unit=''))
        run['metrics'].append(dict(label='모의 환급액', value=row['refund_krw'], unit='원'))
    if stage is not None:
        run['scenario_selection'][field] = stage
        run['scenario_controls'][field] = {key: STAGES[key] for key in stages}
        run['scenario_labels'][field] = '계산 기록의 잔액 확인 시점'
    if detail.get('cash') and checkpoint:
        run['chart'] = dict(kind='cash_gate', available=checkpoint['available_krw'], required=checkpoint['required_krw'],
                            when=checkpoint['date']+' '+STAGES[stage])
    elif row['hold_krw']:
        run['chart'] = dict(kind='settlement', hold=row['hold_krw'], refund=row['refund_krw'], spent=row['spent_krw'])
    else:
        run['chart'] = dict(kind='signal', signal=item['signal'], threshold=condition['threshold'])
    run['detail_tables'] = {'선택 날짜의 예보·예약·환급 원장': [dict(예보=value['model_label'], 예보값=value['signal'],
        판정=STATUS[value['ledger']['status']], 예약금=value['ledger']['hold_krw'], 환급액=value['ledger']['refund_krw'],
        순집행액=value['ledger']['spent_krw']) for value in group['models']],
        '선택 조치의 확인 시점별 자금': [dict(단계=STAGES[key], **value) for key, value in checks.items()]}
    return run


def normal(doc, scope, group, detail, selection):
    from clicomap.assistant.forecast_response_weight_question import label, peak_pair
    from clicomap.assistant.forecast_missed_day_question import REASONS
    from clicomap.planning.forecast_replay_changes import scenario_key
    from .forecast_comparison_record import _day_scope, scenario

    choices = {(row['model'], row['rule']): row for row in peak_pair(group['rows'])}
    key = selection.get('model', next(iter(choices)))
    if key not in choices:
        raise ValueError('당일 근거에서 비교한 예보·경보를 선택해 주세요.')
    position = next(i for i, row in enumerate(doc['policy_replay']['scenarios']) if scenario_key(row) == (*key, group['plan_id']))
    run = _day_scope(scenario(doc, position), detail['day'])
    row, = run['daily']
    cash = row.get('available_krw', row['remaining_krw'])+row['spent_krw']
    original = run['request']
    condition = doc['decision']
    name = detail['day']+' · '+label(choices[key])
    inputs = [EquationValue('현재 날짜·예보·경보', name), EquationValue('마지막 사용 관측일', detail['clock']),
              EquationValue('판단에 사용한 예보값', f'{_n(row["forecast"])}µg/m³'),
              EquationValue('전체 예산 / 당일 집행 전 가용액', f'{original["budget_krw"]:,}원 / {cash:,}원')]
    equations = [EquationValue('공통 고농도 기준과의 비교', _condition(row['forecast'], condition)),
                 _matched('당일 시행비와 집행 후 가용액', f'{cash:,} − {row["spent_krw"]:,} = {cash-row["spent_krw"]:,}원',
                          cash-row['spent_krw'], row.get('available_krw', row['remaining_krw']), '원', 0)]
    outputs = [EquationValue('당일 모의 판정', REASONS[row['reason']]),
               EquationValue('당일 실제 관측 · 사후 비교', f'{_n(detail["observed"])}µg/m³'),
               EquationValue('당일 전체 시행비 · 입력 가정', f'{row["spent_krw"]:,}원')]
    if row.get('actions'):
        outputs.append(EquationValue('조치별 판정', ' · '.join(RESPONSE_ACTIONS[action]+' '+REASONS[status] for action, status in row['actions'].items())))
    run.update(label=name, method_id='forecast_day', columns=(inputs, equations, outputs),
        metrics=[dict(label='당일 모의 판정', value=REASONS[row['reason']], unit=''),
                 dict(label='당일 전체 시행비', value=row['spent_krw'], unit='원')],
        scenario_selection=dict(model=key), scenario_controls=dict(model={key: label(value) for key, value in choices.items()}),
        scenario_labels=dict(model='계산 기록의 예보·경보'), chart=dict(kind='signal', signal=row['forecast'], threshold=condition['threshold']),
        detail_tables={'선택 날짜의 일별 집행 원장': run['daily']})
    return run
