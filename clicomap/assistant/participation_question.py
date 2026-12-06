"""Compare explicit facility participation cases against a like-for-like target."""

from copy import deepcopy
from math import isfinite
import re

from .conversation_state import archive_result
from .extraction_grounding import ALIASES, NUM, number_value
from .provider import ProviderError
from .source_selection import select


KIND = 'participation_cases'
CASES = {'low': ('최악', r'최악|보수적|낮은\s*참여'), 'mid': ('보통', r'보통|중간'),
         'high': ('최선', r'최선|가장\s*좋으면|높은\s*참여')}
METHOD = '시나리오별 연간 감축량 = 참여 사업장 수 × 같은 물질의 사업장당 연간 감축량. 연간 감축량을 동일 기간의 감축 목표와 비교합니다.'
N = rf'({NUM})'
SITE = r'(?:곳|개\s*(?:사업장|업체|공장))'
SPLIT = r'\s*(?:[,，·/]|또는|혹은|과|와|및)\s*'
COUNT_LIST = re.compile(rf'{N}\s*{SITE}\s*중\s*{N}\s*{SITE}{SPLIT}{N}\s*{SITE}{SPLIT}'
                        rf'{N}\s*{SITE}\s*(?:이|가|만)?\s*(?:각각\s*)?참여')
VARIABLE_OPERATION = re.compile(r'(?:가동\s*(?:시간|일수|률)|운영\s*시간|감축\s*효과)\s*(?:이|은|가|는)?\s*'
                                r'(?:(?:서로|각기|업체마다|사업장마다)\s*)?(?:다르|다릅|달라|제각각)')
PER_SITE = r'(?:사업장\s*)?(?:한\s*곳당|곳당|사업장당)\s*(?:평균\s*)?연간\s*(?:평균\s*)?'


def _items(text):
    items = {}

    def put(key, value, quote, label):
        if key in items and items[key]['value'] != value:
            raise ValueError(label+'에 여러 값이 있습니다. 한 값을 다시 알려주세요.')
        items[key] = dict(key=key, value=value, quote=quote, label=label)

    if total := re.search(rf'(?:사업장\s*|총\s*|전체\s*){N}\s*{SITE}\s*(?:중|입니다|이에요|으로|으로는)', text):
        put('total', number_value(total[1]), total[0], '대상 사업장 수')
    if counts := COUNT_LIST.search(text):
        put('total', number_value(counts[1]), counts[0], '대상 사업장 수')
        for (key, (label, _)), value in zip(CASES.items(), sorted(map(number_value, counts.groups()[1:])), strict=True):
            put(key, value, counts[0], label+' 참여 사업장 수')
    if variation := VARIABLE_OPERATION.search(text):
        put('variable_operation', True, variation[0], '사업장별 가동·효과 차이')
    for key, (label, pattern) in CASES.items():
        if match := re.search(rf'(?:{pattern})(?:의\s*가정(?:은|이)?|\s*(?:은|는|이|가))?\s*{N}\s*곳', text):
            put(key, number_value(match[1]), match[0], label+' 참여 사업장 수')
    if 'low' not in items and re.search(CASES['low'][1], text):
        if low := re.search(rf'곳\s*중\s*{N}\s*곳만?\s*참여', text):
            put('low', number_value(low[1]), low[0], '최악 참여 사업장 수')
    for species, alias in ALIASES.items():
        suffix = rf'(?:{alias})\s*(?:연간\s*)?(?:감축(?:량|\s*목표)?\s*(?:은|이|:)?\s*)?{N}\s*(kg|톤)'
        scoped = {}
        for key, (label, pattern) in CASES.items():
            for match in re.finditer(rf'(?:{pattern})\s*(?:안|시나리오)?\s*(?:은|는|:)?\s*({PER_SITE}{suffix})', text, re.I):
                scoped[match.start(1)] = key
                put(f'{key}_rate', {'species': species, 'kg': number_value(match[2])*(1000 if match[3] == '톤' else 1)},
                    match[0], label+' 시나리오 사업장당 연간 평균 감축량')
        groups = {'per_site': rf'{PER_SITE}{suffix}',
                  'target': rf'(?:연간\s*{suffix}\s*(?:감축\s*)?목표|연간\s*감축\s*목표\s*(?:는|가|:)?\s*{suffix})'}
        for key, pattern in groups.items():
            for match in re.finditer(pattern, text, re.I):
                if key == 'per_site' and match.start() in scoped:
                    continue
                amount, unit = next((match[i],match[i+1]) for i in range(1, len(match.groups()), 2) if match[i] is not None)
                put(key, {'species': species, 'kg': number_value(amount)*(1000 if unit == '톤' else 1)}, match[0],
                    '사업장당 연간 감축량' if key == 'per_site' else '연간 감축 목표')
    return list(items.values())


def _check(fields):
    counts = [fields[key] for key in ('total', *CASES) if key in fields]
    if any(type(value) not in (int,float) or not isfinite(value) or int(value) != value or not 0 <= value <= 100_000 for value in counts):
        raise ValueError('대상과 참여 사업장 수를 0 이상의 정수로 알려주세요.')
    if fields.get('total') == 0 or any(fields[key] > fields.get('total', 100_000) for key in CASES if key in fields):
        raise ValueError('참여하는 사업장 수는 전체 대상 범위 안이어야 합니다.')
    values = [fields[key] for key in CASES if key in fields]
    if values != sorted(values):
        raise ValueError('최악·보통·최선의 참여 수는 작은 값부터 알려주세요.')
    for key in ('per_site', 'target', *(f'{case}_rate' for case in CASES)):
        if key in fields:
            record = fields[key]
            if (record['species'] not in ALIASES or type(record['kg']) not in (int,float) or
                    not isfinite(record['kg']) or not 0 <= record['kg'] <= 1e9 or key == 'target' and not record['kg']):
                raise ValueError('같은 물질의 연간 감축량과 목표를 kg 또는 톤으로 알려주세요.')


def _uses_case_rates(fields):
    return fields.get('variable_operation') or any(f'{case}_rate' in fields for case in CASES)


def _question(fields):
    if 'total' not in fields:
        return '전체 대상 사업장이 몇 곳인지 알려주세요.'
    missing = [label for key, (label, _) in CASES.items() if key not in fields]
    if missing:
        return '·'.join(missing)+' 시나리오에서는 사업장이 각각 몇 곳 참여하나요?'
    if _uses_case_rates(fields):
        if 'target' not in fields:
            return '어떤 물질을 1년에 몇 kg 또는 톤 줄이는 것이 목표인가요?'
        species = fields['target']['species']
        missing = [label for case, (label, _) in CASES.items()
                   if fields.get(f'{case}_rate', {}).get('species') != species]
        if missing:
            example = f'{missing[0]} 사업장당 연간 평균 {species} 감축량 20kg'
            cases = '·'.join(missing)
            return f'{cases} 안에서 실제 참여할 사업장들의 사업장당 연간 평균 {species} 감축량을 알려주세요. 예를 들어 “{example}”입니다.'
        return None
    if 'target' not in fields or 'per_site' not in fields:
        return '같은 물질의 연간 감축 목표와 사업장당 연간 감축량을 알려주세요. 예를 들어 연간 NOx 100kg 목표, 사업장 한 곳당 연간 NOx 감축량 20kg입니다.'
    if fields['target']['species'] != fields['per_site']['species']:
        return '목표 물질과 사업장당 효과의 물질이 다릅니다. 같은 물질의 두 연간 값을 알려주세요.'
    return None


def build(fields, question):
    from .conversation_models import _envelope, _input, _metric

    _check(fields)
    if _question(fields):
        raise ValueError('참여 시나리오의 필수 입력을 확인해 주세요.')
    species = fields['target']['species']
    target = fields['target']['kg']
    uses_case_rates = _uses_case_rates(fields)
    inputs = [_input('대상 사업장 수', fields['total'], '곳'),
              _input(species+' 연간 감축 목표', target, 'kg/년')]
    if not uses_case_rates:
        inputs.append(_input(species+' 사업장당 연간 감축량', fields['per_site']['kg'], 'kg/곳/년'))
    rows, metrics = [], []
    for key, (label, _) in CASES.items():
        unit = fields[f'{key}_rate' if uses_case_rates else 'per_site']['kg']
        reduction = fields[key]*unit
        enough = reduction >= target
        rows.append({'시나리오':label,'참여_곳':fields[key],'감축_kg_년':reduction,'목표차이_kg_년':reduction-target,'판정':'충족' if enough else '미충족'})
        metrics.append(_metric(label+' · '+rows[-1]['판정'], reduction, 'kg/년'))
        inputs.append(_input(label+' 참여 수', fields[key], '곳'))
        if uses_case_rates:
            rows[-1]['사업장당_평균_kg_년'] = unit
            inputs.append(_input(label+' 사업장당 연간 평균 감축량', unit, 'kg/곳/년'))
    parts = [f"{row['시나리오']} {row['참여_곳']:g}곳은 {row['감축_kg_년']:,.10g}kg/년({row['판정']})" for row in rows]
    summary = f'{species} 연간 감축 목표 {target:,.10g}kg에 대해 '+', '.join(parts)+'입니다.'
    limit = ('시나리오별로 입력한 참여 사업장의 연간 평균을 사용했습니다. 실제 효과는 각 안의 참여 사업장과 가동에 따라 달라집니다.'
             if uses_case_rates else '사업장당 효과를 동일하게 둔 시나리오입니다. 참여 사업장의 효과가 다르면 사업장별 효과를 합산해야 합니다.')
    return _envelope(KIND, '참여 사업장 수에 따른 연간 감축 목표', summary, metrics, [], inputs,
                     {'method':METHOD,'source_snapshot':{'sources':[]}},
                     [limit],
                     adapter_request={'fields':fields,'question':question}, tables={'참여 시나리오와 목표 판정':rows})


def validate_result(result):
    request = result['adapter_request']
    if build(request['fields'], request['question']) != result:
        raise ValueError('참여 시나리오의 저장 결과와 입력이 다릅니다.')


def try_respond(previous, text, regions, *, config=None):
    previous = previous or {}
    active = previous.get('route') == KIND and not re.search(r'새\s*질문|처음부터|다른\s*사업', text)
    opening = (re.search(r'사업장|업체|공장', text) and re.search(r'참여', text)
               and (re.search(r'최악|최선|보통|참여\s*시나리오', text) or COUNT_LIST.search(text)))
    if not (opening or active and (re.search(r'곳|감축|목표|참여', text) or VARIABLE_OPERATION.search(text))):
        return None

    from .conversation import new_state
    from .region_intake import resolve

    saved = deepcopy(previous or new_state())
    archive_result(saved)
    fields = deepcopy(saved['fields']) if active else {}
    state = new_state()
    state.update(route=KIND, fields=fields, revision=saved['revision']+1, history=saved['history'],
                 question=(((saved['question']+'\n추가 조건: ') if active else '')+text)[-4000:],
                 messages=[*saved['messages'][-38:],dict(role='user',content=text)])

    def reply(prompt=None, content=None):
        if prompt:
            state['clarification'] = dict(prompt=prompt, choices=[], reason='같은 물질과 기간의 감축 목표를 참여 조건별로 확인합니다.')
        state['messages'].append(dict(role='assistant',content='\n\n'.join(filter(None,(content,prompt)))))
        return state

    try:
        items = _items(text)
        region, issue = resolve(text, regions)
        if issue and opening:
            return reply(str(issue))
        name = next((row['name'] for row in regions if row['code']==region), None)
        if name and fields.get('region_name') not in (None, name):
            fields = {}
            state.update(fields=fields,question=text)
        proposed = {**fields, **{item['key']:item['value'] for item in items}}
        if name:
            proposed['region_name'] = name
        _check(proposed)
        selected = select(text, items, '사업장 참여 수와 연간 감축 목표·사업장당 효과의 물질과 단위를 확인하세요.', config) if items and config is not None else []
    except ProviderError as error:
        state['extraction'] = dict(message=text,interpreter='llm_rejected',failure_code=error.code,ai_updates={},applied_fields={})
        return reply('참여 사업장 수나 연간 감축량을 적용할 수 있게 다시 알려주세요.', str(error))
    except ValueError as error:
        return reply(str(error))
    if selected:
        applied = {item['key']:item['value'] for item in selected}
        state['extraction'] = dict(message=text,interpreter='compatible_llm',ai_updates=applied,applied_fields=applied,
                                   proposals=[dict(key=item['label'],value=item['value'],quote=item['quote'],status='accepted',
                                                   reason='시나리오 이름, 수량, 연간 단위를 원문에서 확인') for item in selected])
    state['fields'] = proposed
    if missing := _question(proposed):
        cases = ' · '.join(f'{label} {proposed[key]:g}곳' for key,(label,_) in CASES.items() if key in proposed)
        return reply(missing, '확인한 참여 시나리오는 '+cases+'입니다.' if cases else None)
    state['result'] = build(proposed,state['question'])
    return reply(content=state['result']['summary'])
