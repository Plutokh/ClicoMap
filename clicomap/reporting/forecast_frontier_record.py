"""Show actual costs and the matched forecast inequalities behind Pareto choices."""
from .forecast_action_rule_replay import short_model
from .forecast_comparison_detail import goal
from .forecast_notice_frontier import LABELS, _dominates
from .forecast_weight_record import _cash
from .worked_model import EquationValue


def build(doc, scope, report, detail, selection):
    frontier = detail['result']
    cases = frontier['rows']
    index = selection.get('case', detail.get('case') or (frontier['best'] or frontier['frontier'] or tuple(cases))[0])
    if index not in cases:
        raise ValueError('현재 절충 비교에 있는 후보를 선택해 주세요.')
    row = cases[index]
    models = row['by_model']
    priority = frontier['priority']
    default = (min(models, key=lambda key: models[key]['high']) if priority == 'high' or not row['feasible'] else
               max(models, key=lambda key: models[key]['ordinary' if priority == 'ordinary' else 'cost']))
    model = selection.get('model', default)
    if model not in models:
        raise ValueError('같은 절충 비교에 포함된 예보를 선택해 주세요.')
    selected = models[model]
    case = next(case for case in report['cases'] if case['index'] == index)
    run = _cash(doc, report['calculation_source'], report, case, model)
    if (run['stats']['events_served'], run['stats']['response_days']-run['stats']['events_served'], run['stats']['spent_krw']) != (
            selected['high'], selected['ordinary'], selected['cost']):
        raise ValueError('절충 비교표의 성과·비용과 해당 예보의 집행 원장이 다릅니다.')
    cash_columns = run['columns']
    name = f'후보 {index} · '+(short_model(model) if model else '저장된 예보 조합')+' · '+' / '.join(row['dates'])
    inputs = [EquationValue('지역·평가기간', f"{doc['region_name']} · {doc['start']}~{doc['end']}"),
        EquationValue('고정 예산 · 현재 후보·예보', f'{report["budget"]:,}원 · '+name),
        EquationValue(f'저장된 예보 {len(report["models"] or (None,))}개 공통 목표', goal(report)),
        EquationValue('절충 비교 기준·예보 범위', LABELS.get(priority, '고농도 대응·평상시 시행·순집행액을 함께 비교')+
                      ' · '+' / '.join(short_model(key) if key else '저장된 예보 조합' for key in models)),
        *cash_columns[0][2:4]]
    inputs.extend(row for row in cash_columns[0] if row.label == '적용 지급일 · 계정·금액')
    equations = list(cash_columns[1][:3])
    high = [item['high'] for item in models.values()]
    ordinary = [item['ordinary'] for item in models.values()]
    costs = [item['cost'] for item in models.values()]
    if row['bounds'] != {key: (min(item[key] for item in models.values()), max(item[key] for item in models.values())) for key in LABELS}:
        raise ValueError('예보별 성과 범위와 실제 후보 값이 다릅니다.')
    equations.append(EquationValue('예보별 고농도 대응 최솟값', 'min('+', '.join(map(str, high))+f') = {min(high)}일'))
    equations.append(EquationValue('예보별 평상시 대응 최댓값', 'max('+', '.join(map(str, ordinary))+f') = {max(ordinary)}일'))
    settings = report['settings']
    all_forecasts = case['forecasts']
    attained = ((settings.min_high is None or min(report['high']-v['missed'] for v in all_forecasts) >= settings.min_high)
                and (settings.max_ordinary is None or max(v['ordinary'] for v in all_forecasts) <= settings.max_ordinary))
    if attained != row['feasible']:
        raise ValueError('목표 판정과 모든 예보의 실제 대응일이 다릅니다.')
    if not attained:
        why = '기존 목표 미충족 · 절충 후보에서 제외'
        failures = row['failures']
        limiting = next(iter(failures)) if failures else None
        if failures:
            equations.append(EquationValue('실제 제외 제약 · '+(short_model(limiting) if limiting else '저장된 예보 조합'), ' · '.join(failures[limiting])))
    elif row['dominators']:
        witness = cases[row['dominators'][0]]
        if not _dominates(witness['profile'], row['profile']):
            raise ValueError('같은 예보의 세 기준에서 다른 후보가 우세하다는 근거가 없습니다.')
        other = witness['by_model'][model]
        weak = sum(a <= b for a, b in zip(witness['profile'], row['profile'], strict=True))
        strict = sum(a < b for a, b in zip(witness['profile'], row['profile'], strict=True))
        equations.append(EquationValue(f'후보 {witness["index"]} 대 현재 후보 · 선택 예보',
            f'{other["high"]} ≥ {selected["high"]}일 · {other["ordinary"]} ≤ {selected["ordinary"]}일 · {other["cost"]:,} ≤ {selected["cost"]:,}원'))
        equations.append(EquationValue('비교한 모든 예보·항목의 우세 검산', f'{weak}/{len(row["profile"])}항목에서 나쁘지 않음 · {strict}항목에서 엄격히 개선'))
        why = f'후보 {witness["index"]}가 비교한 예보·항목에서 우세 · 절충 후보에서 제외'
    else:
        dominators = [i for i, item in cases.items() if item['feasible'] and _dominates(item['profile'], row['profile'])]
        if dominators:
            raise ValueError('다른 후보가 모든 기준에서 우세한데 절충 후보로 표시했습니다.')
        equations.append(EquationValue('다른 목표 충족 후보가 전 항목에서 우세한 수', '0개'))
        why = '절충 후보 · 선택한 우선 기준에서 공동 최저' if index in frontier['best'] else '절충 후보 · 다른 후보와 장단점이 있음'
    outputs = [EquationValue('현재 후보의 판정', why),
        EquationValue('선택 예보의 고농도 / 평상시 대응', f'{selected["high"]}일 / {selected["ordinary"]}일'),
        EquationValue('선택 예보의 실제 순집행액 · 입력비용 가정', f'{selected["cost"]:,}원'),
        EquationValue('각 예보의 비용 범위 · 단일 원장과 구분', f'{min(costs):,}~{max(costs):,}원'),
        EquationValue('남은 절충 후보', ' · '.join(map(str, frontier['frontier']))+'번' if frontier['frontier'] else '기존 목표 충족 후보 없음')]
    run.update(label=name, method_id='forecast_frontier', columns=(inputs, equations, outputs), cash_columns=cash_columns,
        scenario_selection=dict(case=index, model=model),
        scenario_controls=dict(case={i: f'후보 {i} · '+' / '.join(value['dates']) for i, value in cases.items()},
                               model={key: short_model(key) if key else '저장된 예보 조합' for key in models}),
        metrics=[dict(label='현재 후보의 판정', value=why, unit=''), dict(label='절충 후보 수', value=len(frontier['frontier']), unit='개'),
                 dict(label='선택 예보 순집행액', value=selected['cost'], unit='원')],
        detail_tables={'현재 후보의 예보별 성과·비용': [dict(예보=short_model(key) if key else '저장된 예보 조합', **value) for key, value in models.items()],
                       '선택 예보의 실제 시행·예약·환급 원장': run['service_rows']},
        chart=dict(kind='values', title='같은 예보의 후보별 고농도 대응 · 기존 목표와 별도', unit='일',
                   labels=[f'{i}번' for i in cases], values=[item['by_model'][model]['high'] for item in cases.values()]))
    return run
