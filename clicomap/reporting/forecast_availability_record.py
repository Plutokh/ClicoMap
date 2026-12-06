"""Display actual gates and number substitutions beside the availability answer."""

from clicomap.planning.forecast_availability import TIME_LABELS,instant,show_time

from .forecast_availability import clock_note,status
from .worked_model import EquationValue,_matched,_n


def columns(result):
    fields=result['adapter_request']['fields'];doc=result['document'];work=doc['work'];archived=doc['archive']
    times=fields.get('times',{})
    inputs=[];equations=[];outputs=[]
    if fields.get('region'):
        suffix=' · '+fields['target_date'] if fields.get('target_date') else ''
        inputs.append(EquationValue('예보 대상',fields['region']['name']+suffix))
    if work['comparisons']:
        issue=times['issued_at']['at']
        inputs.append(EquationValue('사용자가 제시한 발표',show_time(issue)))
        for row in work['comparisons']:
            key=row['key'];receipt=times[key]['at'];label=TIME_LABELS[key]
            inputs.append(EquationValue(label,show_time(receipt)))
            lag=(instant(receipt)-instant(issue)).total_seconds()/60
            operator='+' if lag>0 else ''
            difference=f'{operator}{row["minutes"]:,}분'
            equations.append(_matched(label+' − 발표',f'{show_time(receipt)} − {show_time(issue)} = {difference}',
                                      lag,row['minutes'],'분',0))
            outputs.append(EquationValue(label,difference+' · '+status(row),clock_note(row)))
        if work['observation_end']:
            end=work['observation_end'];earlier=work['issue_before_observation_end']
            inputs.append(EquationValue('관측 집계일 종료',show_time(end)))
            equations.append(EquationValue('발표와 집계일 종료 비교',f'{show_time(issue)} {"<" if earlier else "≥"} {show_time(end)}'))
            if earlier:
                outputs.append(EquationValue('완결 일평균','발표 당시 집계일 진행 중'))
        outputs.append(EquationValue('실제 사용 확인','실행별 입력의 버전·수신 원장 필요'))
    elif archived['state']=='matched':
        inputs.append(EquationValue('전망의 마지막 입력 관측',f"{archived['cutoff']} · {_n(archived['prior'],4)} µg/m³"))
        equations.append(EquationValue('보관 원장의 달력 간격',f"{archived['target_date']} − 1일 = {archived['cutoff']}"))
        outputs.extend([EquationValue('보관 전망 · 중심',_n(archived['center'])+' µg/m³'),
                        EquationValue('발표 당시 입력 이용 가능','실제 발표·입수 시분과 잠정·확정 버전 미기록')])
        if archived['observed'] is not None:
            outputs.insert(1,EquationValue('대상일 관측 · 평가용',_n(archived['observed'])+' µg/m³'))
    else:
        equations.append(EquationValue('시각 차이 계산 보류','같은 관측 자료의 입수 시각과 예보 발표 시각이 필요합니다.'))
        outputs.append(EquationValue('발표 당시 입력 이용 가능','해당 전망 행 또는 시각 원장 미보유'))
    return inputs,equations,outputs
