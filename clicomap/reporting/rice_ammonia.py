"""Present actual inputs, study assumptions, and the same seasonal result used in analysis."""

from clicomap.planning.rice_ammonia import FACTORS, LABELS, REFERENCE, SCOPE, UNITS, assess
from .worked_model import EquationValue, _n


KIND = 'rice_ammonia'
TITLE = '논의 요소 시비량과 암모니아'
METHOD = '면적 × 질소 시비량 × 해당 시비량의 NH₃-N 배출분율 × 17/14'
REFERENCE_CHOICE = '국내 담수 논 요소 시험과 같은 조건을 가정해 적용'
LIMITATIONS = [
    '국내 시험에서 무질소 대조를 차감한 한 작기의 배출분율입니다. 해당 시험을 대용할 때 시비량 사이를 보간하지 않습니다.',
    '대상 필지의 토양, 물관리, 비료 제품, 시비 일정이 달라질 경우 해당 조건의 배출분율이 필요합니다.',
    '수확량 유지, 비용, 지역 PM2.5 농도는 각각의 검증 자료로 평가합니다.',
]


def missing(fields, work):
    if unmatched := [row for row in work['rows'] if row['rate'] is None]:
        keys = tuple(row['side']+'_rate' for row in unmatched)
        names = '·'.join(row['name'] for row in unmatched)
        return keys, f'{names} 질소 시비량을 kg N/ha 단위로 알려주세요.', []
    unclear = [row for row in work['rows'] if row['rate'] != 0 and row['factor'] is None]
    if unclear:
        keys = tuple(row['side']+'_factor' for row in unclear)
        if 'reference' not in fields and all(row['rate'] in FACTORS for row in unclear):
            return (*keys, 'reference'), ('국내 담수 논 요소 시험의 재배·시비 조건을 대용할까요? '
                                         '현장 계수가 있으면 NH₃-N 배출분율(%)을 알려주세요.'), [REFERENCE_CHOICE]
        names = '·'.join(row['name'] for row in unclear)
        prompt = names+' 조건의 NH₃-N 배출분율(%)을 알려주세요.'
        if fields.get('reference') is not False:
            prompt += ' 시험 참고값은 요소 45·90·180 kg N/ha에만 있습니다.'
        return keys, prompt, []
    if 'area' not in fields:
        return ('area',), '두 안을 적용할 같은 면적(ha)을 알려주세요.', []
    return (), '', []


def build(fields, question):
    from clicomap.assistant.conversation_models import _envelope, _input, _metric

    work = assess(fields)
    base, policy = work['rows']
    inputs = [_input(LABELS[key], fields[key], UNITS[key]) for key in UNITS if key in fields]
    reference_used = any(row['source'] == '국내 시험 대용값' for row in work['rows'])
    if fields.get('reference'):
        inputs.append(_input(LABELS['reference'], SCOPE, '', '사용자가 선택한 공개자료 적용 가정', REFERENCE['url']))
    for row in (base, policy):
        if row['source'] == '국내 시험 대용값':
            inputs.append(_input(row['name']+' NH₃-N 배출분율', row['factor'], '%',
                                 f"국내 시험 대용값 · {row['rate']:g} kg N/ha", REFERENCE['url']))
    def basis(row):
        return {'국내 시험 대용값':'국내 시험 대용 추정','사용자 입력':'사용자 계수 적용'}.get(row['source'],row['source'])
    metrics = [_metric(row['name']+' NH₃ 배출', row['nh3_kg'], 'kg/작기', basis(row))
               for row in (base, policy) if row['nh3_kg'] is not None]
    change = work['reduction_kg']
    if change is not None:
        metrics.insert(0, _metric('NH₃ 감축량', change, 'kg/작기', '기준−대안 · '+('시험 대용 추정' if reference_used else '요청 조건')))
        key = '감축' if change >= 0 else '증가'
        summary = (f"같은 {_n(fields['area'])}ha에서 한 작기 NH₃ 배출은 기준 {_n(base['nh3_kg'])}kg, "
                   f"대안 {_n(policy['nh3_kg'])}kg으로 {_n(abs(change))}kg {key}합니다.")
    elif metrics:
        row = next(row for row in (base, policy) if row['nh3_kg'] is not None)
        summary = f"{row['name']}의 한 작기 NH₃ 배출은 {_n(row['nh3_kg'])}kg입니다. 비교안의 조건도 확인하면 감축량을 계산합니다."
    else:
        summary = '두 안의 면적과 요소 시비량을 맞추고, 시비량에 맞는 배출분율을 적용합니다.'
    if reference_used:
        summary += ' 국내 담수 논의 시험값을 적용한 추정입니다.'
    rows = [{'대안':row['name'], '시비량(kg N/ha)':row['rate'], 'NH₃-N 분율(%)':row['factor'],
             '계수 출처':row['source'], '투입 질소(kg)':row['nitrogen_kg'], 'NH₃(kg/작기)':row['nh3_kg']}
            for row in (base, policy)]
    keys, prompt, choices = missing(fields, work)
    tables = {'기준·대안 질소와 NH₃': rows}
    if fields.get('reference') or 'reference' in keys:
        tables['국내 담수 논 시험값'] = [
            {'시비량(kg N/ha)':rate, 'NH₃-N 분율(%)':factor, '측정 경계':'무질소 대조 차감 · 한 작기'}
            for rate, factor in FACTORS.items()]
    doc = dict(work=work, method=METHOD, source_snapshot={'sources':[REFERENCE] if fields.get('reference') or 'reference' in keys else []},
               scope_pending=not metrics, pending=dict(keys=list(keys), prompt=prompt, choices=choices))
    return _envelope(KIND,TITLE,summary,metrics,rows,inputs,doc,LIMITATIONS,
                     adapter_request=dict(fields=fields,question=question),tables=tables)


def validate_result(result):
    if build(**result['adapter_request']) != result:
        raise ValueError('요소 시비량, 적용한 계수와 NH₃ 계산 기록을 확인해 주세요.')


def columns(result):
    fields = result['adapter_request']['fields']
    work = result['document']['work']
    steps = []
    for row in work['rows']:
        if row['rate'] == 0 and row['nh3_kg'] is not None:
            steps.append(EquationValue(row['name']+' NH₃', f"{_n(fields['area'])} × 0 kg N/ha → 시비 유래 0 kg NH₃"))
        elif row['nh3_kg'] is not None:
            steps.append(EquationValue(row['name']+' NH₃',
                         f"{_n(fields['area'])} × {_n(row['rate'])} × {_n(row['factor'])}% × 17/14 ≈ {_n(row['nh3_kg'])} kg"))
    if work['reduction_kg'] is not None:
        base, policy = work['rows']
        steps.append(EquationValue('순감축 · 기준−대안',
                     f"{_n(base['nh3_kg'])} − {_n(policy['nh3_kg'])} ≈ {_n(work['reduction_kg'])} kg"))
    inputs = []
    if 'area' in fields:
        inputs.append(EquationValue('공통 면적', f"{_n(fields['area'])} ha"))
    for row in work['rows']:
        rate = '시비량 확인' if row['rate'] is None else f"{_n(row['rate'])} kg N/ha"
        factor = ('시비 유래량 0' if row['rate'] == 0 else '배출분율 확인' if row['factor'] is None
                  else f"{_n(row['factor'])}% · {row['source']}")
        inputs.append(EquationValue(row['name']+' 시비량·계수', rate+' · '+factor))
    outputs = [EquationValue(row['label'], f"{_n(row['value'])} {row['unit']}") for row in result['metrics']]
    if work['reduction_kg'] is None:
        outputs.append(EquationValue('감축량 계산 조건', result['document']['pending']['prompt']))
    return inputs, steps or [EquationValue('산정식', METHOD)], outputs
