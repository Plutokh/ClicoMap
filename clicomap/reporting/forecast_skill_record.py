"""Recompute the requested forecast metric from the exact paired observations."""
from .forecast_action_rule_replay import short_model
from .forecast_paired_uncertainty import METRICS
from .worked_model import EquationValue, _matched, _n


def values(rows, metric):
    if metric == 'mae':
        return [abs(row['predicted']-row['observed']) for row in rows], 'Σ|예측−관측|', 'µg/m³'
    if metric == 'coverage':
        return [100*int(row['lower'] <= row['observed'] <= row['upper']) for row in rows], '100 × 범위 내 관측일', '%'
    if metric == 'underprediction':
        return [100*int(row['predicted'] < row['observed']) for row in rows], '100 × 과소예측일', '%'
    if metric == 'interval':
        return [row['upper']-row['lower']+20*(max(row['lower']-row['observed'], 0)+max(row['observed']-row['upper'], 0)) for row in rows], 'Σ[상한−하한+20×구간 밖 거리]', '점'
    raise ValueError('이 비교에서 확인할 예보 지표를 선택해 주세요.')


def apply(doc, run, scope, report, selection):
    settings = scope.get('notice_operation', scope)
    pair = [row['model'] for row in report['cases']]
    available = tuple(report.get('skill') or (doc['input_clock']['horizon'],))
    requested = settings.get('skill_horizon')
    horizon = selection.get('horizon', requested if requested in available else available[0])
    high = selection.get('sample', settings.get('skill_high', False))
    metric = settings.get('skill_metric', 'mae')
    if horizon not in available or type(high) is not bool:
        raise ValueError('현재 비교의 관측 시점과 평가 표본을 선택해 주세요.')
    rows = {model: [row for row in doc['daily'] if row['model'] == model and row['horizon'] == horizon and (not high or row['event'])] for model in pair}
    if not rows[pair[0]]:
        return dict(prompt='선택한 관측 시점과 고농도 조건에 해당하는 날짜가 없습니다. 전체 관측일로 확인해 주세요.', prompt_choices=[])
    identities = [{(row['region'], row['date'], row['observed']) for row in rows[model]} for model in pair]
    if identities[0] != identities[1] or any(len(rows[m]) != len(identities[i]) for i, m in enumerate(pair)):
        raise ValueError('정확도 비교의 날짜·지역·관측이 일치하지 않습니다.')
    evidence = report['skill'][horizon]['scores'][high]['evidence'] if 'skill' in report else report['evidence']
    saved = next(row for row in evidence['rows'] if row['metric'] == metric)
    labels = {key: label for key, label, _ in METRICS}
    count = len(rows[pair[0]])
    means, equations = {}, []
    for model in pair:
        terms, symbolic, unit = values(rows[model], metric)
        means[model] = sum(terms)/count
        numerator = f'{int(sum(terms)/100)} × 100' if metric in ('coverage', 'underprediction') else _n(sum(terms))
        equations.append(EquationValue(short_model(model)+' · '+symbolic,
            f'{numerator} / {count} = {_n(means[model])}{unit}'))
    a, b = pair
    difference = means[a]-means[b]
    equations.append(_matched('같은 날짜의 첫 예보−둘째 예보', f'{_n(means[a])} − {_n(means[b])} = {_n(difference)}{saved["unit"]}',
                              difference, saved['change'], saved['unit']))
    sample = rows[a][0]
    if metric == 'mae':
        equations.insert(0, EquationValue(sample['date']+' · 첫 예보의 한 날짜 오차',
            f'|{_n(sample["predicted"])} − {_n(sample["observed"])}| = {_n(abs(sample["predicted"]-sample["observed"]))}µg/m³'))
    interval = saved['range']
    outputs = [EquationValue(short_model(model)+' · '+labels[metric], f'{_n(means[model])}{unit}') for model in pair]
    outputs.append(EquationValue('첫 예보−둘째 예보 차이', f'{_n(difference)}{saved["unit"]}'))
    outputs.append(EquationValue('차이의 95% 재표집 범위 · 일별 농도 범위와 구분',
        f'{_n(interval[0])}~{_n(interval[1])}{saved["unit"]}' if interval is not None else '현재 표본에서는 재표집 범위 산정 조건을 충족하지 않음'))
    run.update(method_id='forecast_skill', columns=([
        EquationValue('지역·동일 평가기간', f"{doc['region_name']} · {doc['start']}~{doc['end']}"),
        EquationValue('평가 관측 · 예보 시점', f'{horizon}일 전 관측 · '+('관측 고농도일' if high else '전체 관측일')+f' · {count}일'),
        EquationValue('대조 지표', labels[metric]),
        EquationValue('원문에서 비교한 두 예보', ' / '.join(map(short_model, pair))),
        EquationValue('연결한 운영 비교', run['label']),
        EquationValue('운영 비교에 적용한 고정 예산', f'{run["request"]["budget_krw"]:,}원 · 예보 오차의 입력에는 넣지 않음')], equations, outputs),
        metrics=[dict(label=short_model(model)+' '+labels[metric], value=means[model], unit=unit,
                      basis=f'{doc["region_name"]} · {doc["start"]}~{doc["end"]} · {horizon}일 전 관측 · '+
                            ('관측 고농도' if high else '전체')+f' {count}일 · '+short_model(model)) for model in pair]+
                [dict(label='첫 예보−둘째 예보 차이', value=difference, unit=saved['unit'],
                      basis=' − '.join(map(short_model, pair))+f' · {horizon}일 전 관측 · {count}일')],
        chart=dict(kind='values', title=labels[metric]+' · 같은 관측일', unit=unit,
                   labels=list(map(short_model, pair)), values=[means[model] for model in pair]))
    run['scenario_selection'].update(horizon=horizon, sample=high)
    run['scenario_controls'].update(horizon={h: f'{h}일 전 관측' for h in available}, sample={False: '전체 관측일', True: '고농도일'})
    run.setdefault('scenario_labels', {}).update(horizon='계산 기록의 관측 시점', sample='계산 기록의 평가 표본')
    run['detail_tables']['지표 계산에 사용한 예보·관측'] = [dict(예보=short_model(m), **{key: row[key] for key in
        ('date', 'predicted', 'observed', 'lower', 'upper', 'event')}) for m in pair for row in rows[m]]
    return run
