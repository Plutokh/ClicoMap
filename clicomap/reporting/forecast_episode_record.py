"""Explain onset, two-day and continued response counts from dated event rows."""
from .forecast_episode_response import MEASURES
from .worked_model import EquationValue


def apply(doc, run, report, labels):
    if 'issue' in report:
        return dict(prompt=report['issue'], prompt_choices=[])
    totals = report['totals']
    rows = report['rows']
    counted = dict(first=sum(row['state'] == 'first' for row in rows),
                   continued=sum(row['state'] == 'continued' for row in rows),
                   within_two=sum(row['state'] == 'first' and row['next_day'] is not None for row in rows))
    if counted != totals:
        raise ValueError('시작일·지속일 집계와 실제 날짜별 관측 분류가 다릅니다.')
    equations = [EquationValue('전날이 기준 밖인 고농도 시작일', f'Σ I(상태=시작일) = {totals["first"]}건'),
                 EquationValue('다음 날까지 관측을 가진 시작일', f'{totals["first"]} − {totals["first"]-totals["within_two"]} = {totals["within_two"]}건')]
    metrics, outputs = [], []
    for key, name in labels.items():
        values = dict(first=sum(row['state'] == 'first' and row['arms'][key]['served'] for row in rows),
                      continued=sum(row['state'] == 'continued' and row['arms'][key]['served'] for row in rows),
                      within_two=sum(row['arms'][key]['within'] is True for row in rows))
        if values != report['cases'][key]:
            raise ValueError('고농도 흐름의 대응 건수와 일별 실제 시행이 다릅니다.')
        outputs.append(EquationValue(name+' · 첫날 / 이틀 안 / 지속일 대응',
            f'{values["first"]}/{totals["first"]}건 · {values["within_two"]}/{totals["within_two"]}건 · {values["continued"]}/{totals["continued"]}일'))
        for field, label in MEASURES.items():
            metrics.append(dict(label=name+' '+label, value=values[field], unit='일' if field == 'continued' else '건',
                                basis=f'{doc["region_name"]} · {doc["start"]}~{doc["end"]} · '+name))
    key = next(iter(labels))
    values = report['cases'][key]
    equations.extend([EquationValue(labels[key]+' · 당일 또는 다음 고농도일 시행', f'Σ I(당일 시행 ∨ 다음 고농도일 시행) = {values["within_two"]}건'),
                      EquationValue('계속 고농도인 관측일', f'Σ I(상태=지속일) = {totals["continued"]}일')])
    run.update(method_id='forecast_episode', columns=([
        EquationValue('지역·동일 평가기간', f"{doc['region_name']} · {doc['start']}~{doc['end']}"),
        EquationValue('입력 비용 가정에 따른 모의 집행 총예산', f'{run["request"]["budget_krw"]:,}원'),
        EquationValue('현재 운영 비교', run['label']),
        EquationValue('관측 분류의 실제 건수', f'시작 {totals["first"]}건 · 지속 {totals["continued"]}일 · 전날 미확인 {report["unknown"]}일'),
        EquationValue('모의 시행을 비교할 예보·변경안', ' / '.join(labels.values()))], equations, outputs),
        metrics=metrics, chart=dict(kind='values', title='관측 시작일의 모의 대응 건수', unit='건',
            labels=list(labels.values()), values=[report['cases'][key]['first'] for key in labels]))
    run.setdefault('detail_tables', {})['시작·지속 관측과 실제 모의 대응일'] = rows
    return run
