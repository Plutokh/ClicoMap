"""Trace the selected notice candidate, budget point and forecast to one cash run."""
from dataclasses import replace

from .forecast_advance_commitment import compare
from .forecast_notice_funding_review import extend_request
from .forecast_notice_review import DATED
from .forecast_notice_search import diagnostic_case
from .worked_model import EquationValue, _matched


def _cash(doc, base, source, notices, amount):
    request = extend_request(base['budget_request'], source['amount'], amount) if amount > source['amount'] else base['budget_request']
    effective = dict(base, budget_request=request)
    report = compare(doc, effective, source['terms'], recheck=source['recheck'], amount=amount,
                     changes=source['changes'], payout_moves=source.get('payout_moves', ()), notice=notices)
    return effective, report


def _points(search):
    budget = search.get('budget_review')
    if budget:
        rows = sorted(budget['cases'], key=lambda row: (not row['intervals'], row['intervals'][:1], row['index']))
        return {row['index']: row for row in rows}
    return {index: row for index, row in enumerate(search['rows'], 1)}


def _stats(cash, settings):
    fee = sum(row['spent_krw'] for row in cash['rows'] if row['status'] == 'notice_cancelled')
    high, ordinary = cash['high'], cash['ordinary']
    feasible = ((settings.min_high is None or high >= settings.min_high)
                and (settings.max_ordinary is None or ordinary <= settings.max_ordinary))
    return dict(high=high, ordinary=ordinary, spent_krw=cash['spent_krw'], fee_krw=fee, feasible=feasible)


def _check(saved, actual):
    for key in ('high', 'ordinary', 'spent_krw', 'fee_krw', 'feasible'):
        if key in saved and actual[key] != saved[key]:
            raise ValueError('공지일 비교표와 선택 예보의 재계산 원장이 다릅니다.')


def _decorate(run, label, case, settings, outcomes, model, *, budget=None):
    inputs, equations, outputs = (list(column) for column in run['columns'])
    run['label'] = label
    inputs[1] = replace(inputs[1], expression=inputs[1].expression+' · '+label)
    selected = outcomes[model]
    actual = run['advance_source']['report']['notice_review']['runs'][DATED]
    cancelled = [row for row in actual['rows'] if row['status'] == 'notice_cancelled']
    hold, refund = (sum(row[key] for row in cancelled) for key in ('hold_krw', 'refund_krw'))
    equations.append(_matched('공지로 취소된 예약의 비용', f'{hold:,} − {refund:,} = {selected["fee_krw"]:,}원',
                              hold-refund, selected['fee_krw'], '원', 0))
    targets = []
    if settings.min_high is not None:
        threshold = settings.min_high
        sign = '≥' if selected['high'] >= threshold else '<'
        targets.append(f'고농도 {selected["high"]}일 {sign} 최소 {threshold}일')
    if settings.max_ordinary is not None:
        threshold = settings.max_ordinary
        sign = '≤' if selected['ordinary'] <= threshold else '>'
        targets.append(f'평상시 {selected["ordinary"]}일 {sign} 상한 {threshold}일')
    if targets:
        outputs.insert(0, EquationValue('선택 예보의 대응 목표 · '+('충족' if selected['feasible'] else '미충족'), ' · '.join(targets)))
    outputs[outputs.index(next(row for row in outputs if row.label == '취소·미시행 비용'))] = EquationValue(
        '취소 비용 · 전체 / 공지로 인한 취소', f'{actual["cancellation_cost_krw"]:,}원 / {selected["fee_krw"]:,}원')
    if budget:
        heading = '이 후보의 공통 충족 최소예산' if case['intervals'] else '충족 구간 없음 · 재계산한 상한'
        outputs.insert(0, EquationValue(heading, f'{run["request"]["budget_krw"]:,}원'))
        run['metrics'].insert(0, dict(label=heading, value=run['request']['budget_krw'], unit='원'))
    if len(outcomes) > 1:
        shared = all(row['feasible'] for row in outcomes.values())
        conservative = dict(high=min(row['high'] for row in outcomes.values()),
                            ordinary=max(row['ordinary'] for row in outcomes.values()),
                            spent_krw=max(row['spent_krw'] for row in outcomes.values()))
        outputs.append(EquationValue(f'{len(outcomes)}개 예보 비교표 · 최저 대응/최고 평상시·비용',
            f'고농도 {conservative["high"]}일 / 평상시 {conservative["ordinary"]}일 / {conservative["spent_krw"]:,}원 · '
            + ('모두 목표 충족' if shared else '공통 목표 미충족')))
        run['metrics'].append(dict(label='예보 공통 목표 판정', value='모두 충족' if shared else '미충족', unit=''))
    run['columns'] = inputs, equations, outputs
    run['metrics'].append(dict(label='공지 취소 비용', value=selected['fee_krw'], unit='원'))
    run['metrics'].insert(0, dict(label='선택 공지일 조합', value=' / '.join(case['dates']), unit=''))
    return run


def _notice(doc, choice, source, base, selection):
    from .forecast_action_rule_replay import short_model
    from .forecast_advance_record import build

    search = source['notice_search']
    cases = _points(search)
    edge = search.get('budget_edge')
    first = next(iter(cases)) if search.get('budget_review') else (
        diagnostic_case(search)+1 if search['relaxations'] or search.get('diagnosis') else 1)
    index = selection.get('case') or (edge['case'] if edge else first)
    if index not in cases or edge and index != edge['case']:
        raise ValueError('현재 비교표의 공지일 후보를 선택해 주세요.')
    case = cases[index]
    budget = search.get('budget_review')
    if edge:
        side = selection.get('edge_side') or 'after'
        if side not in ('before', 'after'):
            raise ValueError('경계 앞뒤 중 확인할 예산을 선택해 주세요.')
        amount = edge['amounts'][int(side == 'after')]
    else:
        side = None
        amount = case['intervals'][0][0] if budget and case['intervals'] else budget['upper'] if budget else (
            choice['action_rule_review']['advance'].get('notice_case_amount') or source['amount'])
    model_inputs = search.get('model_inputs') or {None: base}
    model = selection.get('model')
    if model is None and None not in model_inputs:
        limiting = next((row['model'] for row in edge['comparisons'] if row['limiting']), None) if edge else None
        model = limiting or next(iter(model_inputs))
    if model not in model_inputs:
        raise ValueError('현재 비교표에 포함된 예보를 선택해 주세요.')
    notices = tuple(replace(row, announced=when) for row, when in zip(search['notices'], case['dates'], strict=True))
    outcomes = {}
    selected_report = selected_base = None
    for key, model_base in model_inputs.items():
        effective, replayed = _cash(doc, model_base, source, notices, amount)
        cash = replayed['notice_review']['runs'][DATED]
        actual = outcomes[key] = _stats(cash, search['settings'])
        if budget:
            intervals = case['by_model'][key]['intervals'] if 'by_model' in case else case['intervals']
            expected = any(first <= amount <= last for first, last in intervals)
            if expected != actual['feasible']:
                raise ValueError('공지 후보의 예산 충족 구간과 일별 재계산이 다릅니다.')
        else:
            _check(case['by_model'][key] if 'by_model' in case else case, actual)
        if key == model:
            selected_base, selected_report = effective, replayed
    run = build(doc, choice, selected_report, selected_base, method=DATED)
    model_label = short_model(model) if model is not None else '기준 예보'
    label = f'공지 후보 {index} · '+model_label
    if edge:
        label += ' · 경계 '+('직전' if side == 'before' else '직후')
    elif budget:
        label += ' · '+('공통 충족 최소' if case['intervals'] else '검토 상한 · 미충족')
    else:
        label += ' · '+('목표 충족' if case['feasible'] else '목표 미충족')
    run = _decorate(run, label, case, search['settings'], outcomes, model, budget=budget if not edge else None)
    if edge:
        run['metrics'].insert(0, dict(label='경계 '+('직전' if side == 'before' else '직후')+' 총예산', value=amount, unit='원'))
    controls = {'model': {key: short_model(key) if key else '기준 예보' for key in model_inputs}} if len(model_inputs) > 1 else {}
    if edge:
        controls['edge_side'] = {part: f'경계 {"직전" if part == "before" else "직후"} · {value:,}원'
                                 for part, value in zip(('before', 'after'), edge['amounts'], strict=True)}
    else:
        controls['case'] = {key: f'후보 {key} · '+ ' / '.join(row['dates']) for key, row in cases.items()}
    run['scenario_selection'] = dict(case=index, model=model, edge_side=side)
    run['scenario_controls'] = controls
    return run


def resolve(doc, choice, report, base, **selection):
    if report.get('notice_search'):
        run = _notice(doc, choice, report, base, selection)
    else:
        from .forecast_advance_record import build, options
        from .forecast_action_rule_replay import short_model

        sources = report['model_review']['implementation_records']
        model = selection.get('model') or next(iter(sources))
        if model not in sources:
            raise ValueError('현재 비교표에 포함된 예보를 선택해 주세요.')
        chosen = sources[model]
        run = build(doc, choice, **chosen, method=selection.get('method'))
        run['scenario_selection'] = dict(model=model, method=run['advance_method'])
        run['scenario_controls'] = dict(model={key: short_model(key) for key in sources}, method=options(chosen['report']))
        if 'prompt' not in run:
            run['label'] = short_model(model)+' · '+run['label']
            for row in report['model_review']['rows']:
                before, after = row['before'], row['after']
                if report['target'] is not None:
                    value = f'{after["minimum"]:,}원' if after['minimum'] is not None else '현재 범위 목표 미충족'
                    label = row['label']+' 목표 최소예산'
                else:
                    value = (f'고농도 {before["high"]}→{after["high"]}일 / 평상시 {before["ordinary"]}→{after["ordinary"]}일 / '
                             f'순집행 {before["spent_krw"]:,}→{after["spent_krw"]:,}원')
                    label = row['label']+' 비교 전→후'
                run['metrics'].append(dict(label=label, value=value, unit='', basis='예보별 비교표 · '+row['label']))
    run['scenario_source'] = dict(choice=choice, report=report, base=base)
    return run


def select(doc, run, **selection):
    return resolve(doc, **run['scenario_source'], **dict(run['scenario_selection'], **selection))
