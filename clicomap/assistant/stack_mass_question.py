"""Match a facility's before/after concentration, flow and operating hours."""
from copy import deepcopy
from math import isfinite
import re

from clicomap.planning.documents import fingerprint

from .conversation_state import archive_result
from .extraction_grounding import ALIASES, NUM, number_value


KIND = 'stack_mass'
SOURCE = 'https://www.epa.gov/sites/default/files/2020-11/documents/protocol_report_2015.pdf'
SUBJECT = r'굴뚝|배출구|집진|배출\s*가스'
FIELDS = {
    'concentration': ('농도', r'mg\s*/\s*(?:N?m3)', 'mg/m³', 1_000_000),
    'flow': ('유량', r'(?:N?m3)\s*/\s*(?:h(?:r)?|시간)', 'm³/h', 100_000_000),
    'hours': ('가동시간', r'시간|h', 'h', 8_784),
}
CONFIRMED = '전후 농도와 유량의 온도·압력·수분·산소 기준이 같아요'
METHOD = '각 기간 배출량(kg) = 같은 기준의 농도(mg/m³) × 유량(m³/h) × 가동시간(h) ÷ 1,000,000'


def build(fields, question):
    basis = fields.get('matched_basis')
    if basis is not True or fields.get('pollutant') not in {*ALIASES, '입경 미지정 먼지'}:
        raise ValueError('물질과 농도·유량의 환산 기준을 확인해 주세요.')
    rows, inputs = [], []
    for side, label in (('before', '교체 전'), ('after', '교체 후')):
        values = {}
        for key, (name, _, unit, maximum) in FIELDS.items():
            value = fields[side + '_' + key]
            if type(value) not in (float, int) or not isfinite(value) or not 0 <= value <= maximum:
                raise ValueError(f'{label} {name}의 범위를 확인해 주세요.')
            values[key] = value
            inputs.append(dict(label=label+' '+name, value=value, unit=unit, basis='질문 입력 · 현장 기록 미검증', source='질문·후속 응답'))
        mass = values['concentration'] * values['flow'] * values['hours'] / 1_000_000
        rows.append(dict(기간=label, 농도_mg_m3=values['concentration'], 유량_m3_h=values['flow'], 가동시간_h=values['hours'], 배출량_kg=mass))
    before, after = (row['배출량_kg'] for row in rows)
    difference = before - after
    direction = '차이가 없습니다.' if difference == 0 else f"{abs(difference):,.4g}kg {'감소' if difference > 0 else '증가'}했습니다."
    summary = f"{fields['pollutant']} 배출은 교체 전 {before:,.4g}kg, 교체 후 {after:,.4g}kg입니다. {direction} 입력한 각 기간의 유량과 가동시간을 반영했습니다."
    metrics = [dict(label=label, value=value, unit='kg', basis='질문 입력으로 계산')
               for label, value in (('교체 전', before), ('교체 후', after), ('차이 · 양수는 감소', difference))]
    inputs.append(dict(label='농도·유량의 환산 기준', value='전후 동일 기준 확인', unit='', basis='사용자 확인', source='질문·후속 응답'))
    result = dict(kind=KIND, title='굴뚝 배출량 · 교체 전후 비교', summary=summary, metrics=metrics,
                  inputs=inputs, rows=[], tables={'계산식에 사용한 전후 값': rows},
                  document=dict(method=METHOD, source_snapshot={'sources': [dict(title='EPA · 굴뚝 질량 배출량의 농도·유량 기준', url=SOURCE)]}),
                  limitations=['각 기간에 대표 농도와 유량을 적용한 입력값 계산입니다. 기록이 시간대별로 다르면 시간 구간별 곱을 합산해야 합니다.',
                               '생산량·원료 등의 변화는 교체의 인과효과와 별도로 확인해야 합니다. 일반 먼지 결과를 입경별 PM2.5·PM10으로 해석할 수 없습니다.'],
                  adapter_request=dict(fields=deepcopy(fields), question=question))
    result['seal'] = fingerprint(result)
    return result


def _updates(text):
    updates = {}
    for key, (label, unit, _, _) in FIELDS.items():
        word = {'concentration': '농도', 'flow': r'유량|가스량', 'hours': r'가동\s*시간'}[key]
        for side, prefix in (('before', r'(?:교체\s*)?전|기준|기존'), ('after', r'(?:교체\s*)?후|대안')):
            matches = re.findall(rf'(?:^|[\s,])(?:{prefix})\s*(?:{word})\s*(?:은|는|:)?\s*({NUM})\s*(?:{unit})', text, re.I)
            values = {number_value(value) for value in matches}
            if len(values)>1:
                raise ValueError(f'{label}에 서로 다른 값이 있습니다.')
            if values:
                updates[side+'_'+key] = values.pop()
        if key == 'concentration':
            pair = re.search(rf'({NUM})\s*(?:{unit})?\s*에서\s*({NUM})\s*(?:{unit})', text, re.I)
        else:
            pair = re.search(rf'전후\s*(?:{word})\s*(?:은|는|:)?\s*({NUM})\s*(?:{unit})\s*[,，]\s*({NUM})\s*(?:{unit})', text, re.I)
        if pair:
            for side, value in zip(('before', 'after'), pair.groups()):
                updates.setdefault(side+'_'+key, number_value(value))
    return updates


def try_respond(previous, text):
    text_units = text.replace('㎥', 'm3').replace('³', '3')
    active = (previous or {}).get('route') == KIND and not re.search(r'새\s*질문|처음부터', text)
    initial = re.search(SUBJECT, text) and re.search(r'mg\s*/\s*(?:N?m3)', text_units, re.I) and re.search(r'배출\s*량|감축\s*량', text)
    pollutants = [name for name, pattern in ALIASES.items() if re.search(pattern, text, re.I)]
    if not (initial or active and (pollutants or text == CONFIRMED or re.search(r'가동\s*시간|가스량|유량|농도|기준이\s*(?:달라|같)|산소\s*보정', text))):
        return None

    from .conversation import new_state

    saved = deepcopy(previous or new_state())
    archive_result(saved)
    fields = deepcopy(saved['fields']) if active else {}
    state = new_state()
    state.update(route=KIND, fields=fields, question=((saved['question']+'\n') if active else '')+text,
                 revision=saved['revision']+1, history=saved['history'], messages=[*saved['messages'][-38:], dict(role='user', content=text)])
    state['question'] = state['question'][-4000:]

    def say(message, choices=()):
        if not state.get('result'):
            state['clarification'] = dict(prompt=message, choices=list(choices), reason='같은 굴뚝의 전후 조건을 맞춘 뒤 배출량을 계산합니다.')
        state['messages'].append(dict(role='assistant', content=message))
        return state

    if re.search(r'ppm|mg\s*/\s*m[²2]|m3\s*/\s*(?:분|min)', text_units, re.I):
        return say('각 기간 농도는 mg/m³, 유량은 m³/h로 알려주세요. 단위 환산에는 원자료의 기준이 필요합니다.')
    if len(pollutants) > 1 or pollutants and fields.get('pollutant') not in (None, pollutants[0]):
        return say('한 번에 같은 물질의 교체 전후 값을 비교합니다. 다른 물질은 새 질문으로 농도와 함께 알려주세요.')
    if not fields.get('pollutant'):
        fields['pollutant'] = pollutants[0] if pollutants else '입경 미지정 먼지' if '먼지' in text else None
    try:
        updates = _updates(text_units)
    except ValueError:
        return say('앞서 입력한 값은 유지했습니다. 새 수치와 단위를 다시 적어주세요.')
    for key, value in updates.items():
        label, _, unit, maximum = FIELDS[key.split('_', 1)[1]]
        if not 0 <= value <= maximum:
            return say(f'{label}은 0~{maximum:,} {unit} 범위의 값으로 알려주세요.')
    fields.update(updates)
    if any(not key.endswith('_hours') for key in updates) or re.search(r'기준이\s*(?:달라|다르)|보정\s*필요', text):
        fields.pop('matched_basis', None)
    if text == CONFIRMED:
        fields['matched_basis'] = True
    if not fields['pollutant']:
        return say('굴뚝에서 측정한 물질 이름을 알려주세요. 예를 들어 총먼지 또는 질소산화물입니다.')
    for key, (label, _, unit, _) in FIELDS.items():
        missing = [side for side in ('before', 'after') if side+'_'+key not in fields]
        if missing:
            period = '·'.join('교체 전' if side == 'before' else '교체 후' for side in missing)
            return say(f'{METHOD}입니다. {period} {label}({unit})을 알려주세요.')
    if not fields.get('matched_basis'):
        return say('입력한 전후 농도와 유량의 기준이 서로 일치하나요? 온도·압력, 건조/습윤, 산소 보정이 서로 다르면 먼저 같은 기준으로 맞춰야 합니다.', [CONFIRMED])
    state['result'] = build(fields, state['question'])
    return say(state['result']['summary'])


def validate_result(result):
    req = result['adapter_request']
    if build(req['fields'], req['question']) != result:
        raise ValueError('굴뚝 배출량의 입력과 계산 기록이 일치하지 않습니다.')
