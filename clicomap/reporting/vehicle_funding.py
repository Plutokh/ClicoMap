"""Use the same vehicle funding rows for analysis, export and equation replay."""

from clicomap.planning.vehicle_funding import CHARGER, SPECS, assess, missing
from .worked_model import EquationValue


KIND = 'vehicle_funding'
TITLE = '화물차 조기폐차·전기차 지원의 일회성 지출'
METHOD = '사업별 지원 대수에 대당 지원금을 곱합니다. 전기차안에 충전기 시비를 한 번 더해 두 안의 지출 차이를 계산합니다.'
BOUNDARY = '차량 지원금과 입력한 충전기 시비 범위입니다. 다른 재원·운영비·할인율은 별도입니다.'
EFFECT = '배출 감축을 비교하려면 조기폐차 후 대체 운행과 두 대안의 차종별 주행량·배출계수가 필요합니다.'


def build(fields, question):
    from clicomap.assistant.conversation_models import _envelope, _input, _metric

    rows = assess(fields)
    inputs = [_input(label, fields[key], unit) for key, (label, unit, _) in SPECS.items() if key in fields]
    if fields.get('place'):
        inputs.insert(0, _input('대상 지역', fields['place']['name']))
    if scope := fields.get('charger_scope'):
        inputs.append(_input('충전기 공사비 부담 범위', CHARGER[scope]))
    summary = '\n'.join(f'- {row["label"]} · {row["value"]:,}원' for row in rows)
    if not summary:
        summary = '대안별 차량 지원과 충전기 공사비의 부담 범위를 확인하고 있습니다.'
    elif missing(fields)[0]:
        summary = '확인된 일회성 지출 항목입니다.\n\n'+summary
    if rows and 'years' in fields:
        summary = f"평가 기간 {fields['years']}년의 지원 물량에 일회성 단가를 적용했습니다.\n\n"+summary
    return _envelope(KIND, TITLE, summary, [_metric(row['label'], row['value'], '원') for row in rows],
                     [], inputs, dict(method=METHOD, work=rows, source_snapshot={'sources': []}),
                     [BOUNDARY, EFFECT, '지원 대수와 단가는 사용자가 제시한 조건입니다. '
                      '대수는 평가 기간에 지원하는 전체 수량이며 기간을 곱하지 않습니다.'],
                     adapter_request=dict(fields=fields, question=question), tables={'일회성 지출 계산': rows})


def columns(result):
    rows = result['document']['work']
    if not rows:
        return ([EquationValue(row['label'], f'{row["value"]} {row["unit"]}'.strip()) for row in result['inputs']],
                [EquationValue('계산 대기', missing(result['adapter_request']['fields'])[1])],
                [EquationValue('비교 범위', BOUNDARY)])
    return ([EquationValue(row['label'], row['applied']) for row in rows],
            [EquationValue(row['label'], row['equation']) for row in rows],
            [EquationValue(row['label'], f'{row["value"]:,}원') for row in rows])


def validate_result(result):
    request = result['adapter_request']
    if build(request['fields'], request['question']) != result:
        raise ValueError('차량 지원 대수와 공사비의 일회성 지출 기록이 일치하지 않습니다.')
    return result
