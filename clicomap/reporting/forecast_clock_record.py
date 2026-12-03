"""Substitute an actual timing variant and its non-additive joint effects."""
from .forecast_action_rule_replay import short_model
from .forecast_advance_record import from_ledger
from .forecast_comparison_detail import goal
from .forecast_notice_clock import describe
from .forecast_notice_joint_clock import interaction
from .worked_model import EquationValue, _matched


def _variants(detail):
    if detail.get('joint'):
        from .forecast_notice_joint_clock import labels
        return labels(detail), 'base', 'joint'
    return dict(before='기존안', after='시점 변경안'), 'before', 'after'


def build(doc, scope, report, detail, selection):
    variants, baseline, default = _variants(detail)
    focus = detail.get('day_focus')
    models = {row['model']: row for row in detail['models']}
    default_model = focus['model'] if focus and focus.get('model') else next(iter(models))
    model = selection.get('model', default_model)
    side = selection.get('method', focus['side'] if focus else default)
    if model not in models or side not in variants:
        raise ValueError('현재 시점 비교에 계산된 예보와 변경안을 선택해 주세요.')
    saved = detail['calculation_runs'][model][side]
    case = next(case for case in report['cases'] if case['index'] == detail['case'])
    run = from_ledger(doc, report['calculation_source'], report, case, saved['comparison'], saved['ledger'],
                      terms=saved['terms'], focus=detail.get('evidence_day'))
    actual = models[model]
    cash_columns = run['columns']
    names = '후보 '+str(case['index'])+' · '+short_model(model)+' · '+variants[side]
    if detail.get('evidence_day'):
        names += ' · '+detail['evidence_day']
    period = detail.get('evidence_day') or f"{doc['start']}~{doc['end']}"
    inputs = [EquationValue('현재 시점 비교', names), EquationValue('지역·기간·동일 예산',
        f"{doc['region_name']} · {period} · {report['budget']:,}원"),
        EquationValue('유지한 대응 목표', goal(report))]
    clocks = saved['comparison']['action_clocks']
    for action, horizon in clocks.items():
        from clicomap.planning.forecast_decision import RESPONSE_ACTIONS
        term = saved['terms'][action]
        cost = next(row['daily_cost_krw'] for row in run['request']['actions'] if row['action'] == action)
        inputs.append(EquationValue(RESPONSE_ACTIONS[action]+' · 이번 변경안의 적용 가정',
            f'{horizon}일 전 관측 · {term.lead_days}일 전 확정 · 일당 {cost:,}원 · 예약 {term.hold_krw:,}원 / 환급 {term.refund_krw:,}원'))
    inputs.extend(row for row in cash_columns[0] if row.label == '적용 지급일 · 계정·금액')
    equations = list(cash_columns[1][:3])
    outputs = list(cash_columns[2][:3])
    funding_metrics = []
    if detail.get('evidence_day'):
        from .forecast_notice_clock_day import selected
        from .forecast_advance_commitment import STATUS
        from .forecast_day_record import _condition
        _, default_action, _ = selected(detail)
        action = selection.get('action', default_action)
        if action not in actual['day_records']:
            raise ValueError('현재 날짜의 시점 비교에 있는 조치를 선택해 주세요.')
        proof = actual['day_records'][action][side]
        ledger = proof['ledger']
        outputs = [EquationValue('해당일 전체 조치의 순집행액', f'{run["stats"]["spent_krw"]:,}원')]
        applied = next(row.get('trigger') for row in run['request']['actions'] if row['action'] == action) or doc['decision']
        inputs.append(EquationValue('해당일 적용 예보·관측 마감',
            f"{detail['evidence_day']} · {ledger['as_of']}까지 · {proof['signal']:.4f}µg/m³"))
        equations.insert(0, EquationValue('해당 조치의 실제 발동 기준 대조', _condition(proof['signal'], applied)))
        outputs.insert(0, EquationValue('해당 조치의 모의 판정 · 적용값과 대조', STATUS[ledger['status']]))
        outputs.append(EquationValue('선택 조치 비용 / 해당일 전체 비용', f"{ledger['spent_krw']:,}원 / {run['stats']['spent_krw']:,}원"))
        outputs.append(EquationValue('실제 관측 · 사후 비교', f'{detail["day_observed"]:.4f}µg/m³'))
        from .forecast_notice_clock_day import checkpoint
        from .forecast_notice_cash_evidence import STAGES
        stage, check = checkpoint(proof)
        if check is not None:
            fields = ('available_krw', 'held_self_krw', 'held_other_krw', 'pending_refund_krw', 'spent_krw')
            amount = sum(check[field] for field in fields)
            expression = ' + '.join(f'{check[field]:,}' for field in fields)+f' = {check["paid_krw"]:,}원'
            equations.append(_matched('해당 조치의 실제 지급액 검산', expression, amount, check['paid_krw'], '원', 0))
            inputs.append(EquationValue('실제 자금 확인 시점', check['date']+' · '+STAGES[stage]))
            outputs.append(EquationValue('해당 시점 가용액 / 추가 필요액', f'{check["available_krw"]:,}원 / {check["required_krw"]:,}원'))
            shortage = max(0, check['required_krw']-check['available_krw'])
            equations.append(EquationValue('해당 확인 시점의 자금 부족액',
                f'max(0, {check["required_krw"]:,} − {check["available_krw"]:,}) = {shortage:,}원'))
            funding_metrics = [dict(label=STAGES[stage]+' 가용액', value=check['available_krw'], unit='원'),
                dict(label=STAGES[stage]+' 추가 필요액', value=check['required_krw'], unit='원'),
                dict(label='해당 확인 시점 자금 부족액', value=shortage, unit='원')]
    else:
        expected = actual['scenarios'][side] if detail.get('joint') else actual[side]
        if (run['stats']['events_served'], run['stats']['response_days']-run['stats']['events_served'], run['stats']['spent_krw']) != (
                expected['high'], expected['ordinary'], expected['spent_krw']):
            raise ValueError('시점 비교표와 선택 변경안의 실제 원장 값이 다릅니다.')
        old = actual['scenarios'][baseline] if detail.get('joint') else actual[baseline]
        equations.append(EquationValue('선택안−기존안 고농도 대응일',
            f'{expected["high"]} − {old["high"]} = {expected["high"]-old["high"]:+d}일'))
        equations.append(EquationValue('선택안−기존안 순집행액',
            f'{expected["spent_krw"]:,} − {old["spent_krw"]:,} = {expected["spent_krw"]-old["spent_krw"]:+,}원'))
        if detail.get('joint'):
            checked = interaction(actual['scenarios'])
            if checked != actual['interaction']:
                raise ValueError('두 조치 동시 변경의 실제 상호작용 항이 다릅니다.')
            values = actual['scenarios']
            for field, title, unit in (('high', '고농도 대응', '일'), ('spent_krw', '순집행액', '원')):
                numbers = [values[key][field] for key in ('joint', 'first', 'second', 'base')]
                expression = ' − '.join(f'{n:,}' for n in numbers[:3])+f' + {numbers[3]:,} = {checked[field]:+,}{unit}'
                equations.append(EquationValue('동시 변경−개별 변경 합 · '+title, expression))
            outputs.append(EquationValue('각각의 변화를 더한 값과의 차이',
                f'고농도 {checked["high"]:+d}일 · 평상시 {checked["ordinary"]:+d}일 · {checked["spent_krw"]:+,}원'))
        else:
            gained, lost = actual['gained'], actual['lost']
            if old['high']+gained-lost != actual['after']['high']:
                raise ValueError('새로 대응/빠진 날짜와 총 대응일 변화가 다릅니다.')
            equations.append(EquationValue('변경 후 대응 · 새로 대응−빠진 날짜',
                f'{old["high"]} + {gained} − {lost} = {actual["after"]["high"]}일'))
            inputs.insert(2, EquationValue('변경 전 → 변경 후', ' → '.join(describe(detail))))
        met = actual['goals'][side] if detail.get('joint') else actual['meets_'+side]
        if detail['has_target']:
            outputs.append(EquationValue('선택 예보·변경안의 기존 목표', '충족' if met else '미충족'))
        run['metrics'][:0] = [dict(label='선택안−기존안 고농도 대응', value=expected['high']-old['high'], unit='일'),
                              dict(label='선택안−기존안 순집행액', value=expected['spent_krw']-old['spent_krw'], unit='원')]
    run.update(label=names, method_id='forecast_clock', columns=(inputs, equations, outputs), cash_columns=cash_columns,
        scenario_selection=dict(method=side, model=model),
        scenario_controls=dict(method=variants, model={key: value['name'] for key, value in models.items()}),
        scenario_labels=dict(method='계산 기록의 시점 변경안'),
        detail_tables={'선택 변경안의 실제 시행·예약·환급 원장': run['service_rows'],
                       '날짜별 가용액·예약·환급 대기': run['daily']})
    rows = actual['scenarios'] if detail.get('joint') else {key: actual[key] for key in variants}
    run['chart'] = dict(kind='values', title='같은 예산에서 시점별 고농도 대응일 · 정책의 농도 효과와 구분', unit='일',
                       labels=[variants[key] for key in variants], values=[rows[key]['high'] for key in variants])
    if detail.get('evidence_day'):
        from clicomap.planning.forecast_decision import RESPONSE_ACTIONS
        run['scenario_selection']['action'] = action
        run['scenario_controls']['action'] = {key: RESPONSE_ACTIONS[key] for key in actual['day_records']}
        run['chart'] = dict(kind='values', title=detail['evidence_day']+' · 해당 조치의 변경안별 집행', unit='백만원',
            labels=list(variants.values()), values=[actual['day_records'][action][key]['ledger']['spent_krw']/1e6 for key in variants])
        run['metrics'] = [dict(label='해당일 모의 판정', value=STATUS[ledger['status']], unit=''), *funding_metrics,
                          dict(label='해당일 선택 조치 순집행액', value=ledger['spent_krw'], unit='원')]
    episode_view = selection.get('panel') == '고농도 흐름' if 'panel' in selection else detail.get('episode_view')
    if episode_view and not detail.get('evidence_day'):
        from .forecast_notice_clock import episode_labels
        from .forecast_episode_record import apply
        run = apply(doc, run, detail['episodes'], episode_labels(detail, model))
    return run
