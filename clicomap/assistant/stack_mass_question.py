"""Match a facility's before/after concentration, flow and operating hours."""
from copy import deepcopy
from math import isfinite
import re

from clicomap.planning.documents import fingerprint

from .conversation_state import archive_result
from .extraction_grounding import ALIASES, NUM, number_value
from .provider import ProviderError
from .source_selection import select
from .stack_measurements import CONCENTRATION, FIELDS, RECORD_SOURCE, field_unit, flow_per_hour, normalize_unit, same_volume_basis


KIND = 'stack_mass'
SOURCE = 'https://www.epa.gov/sites/default/files/2020-11/documents/protocol_report_2015.pdf'
SUBJECT = r'굴뚝|배출구|집진|배출\s*가스'
CONFIRMED = '전후 농도와 유량의 온도·압력·수분·산소 기준이 같아요'
SAME_FLOW = '교체 전후 유량을 동일한 양수로 가정'
BASIS_CONFIRMATION = 'stack_basis_confirmation'
OXYGEN_LABELS = {'before': '산소보정 전', 'after': '산소보정 후'}
METHOD = '각 기간 배출량(kg) = 같은 기준의 농도(mg/m³) × 유량(m³/h) × 가동시간(h) ÷ 1,000,000'
THRESHOLD = '기준 배출량과 같아지는 교체 후 가동시간 = 교체 전 가동시간 × (교체 전 농도 × 유량) ÷ (교체 후 농도 × 유량)'


def _measurement_keys(fields):
    quantities = ('concentration',) if fields.get('evaluation')=='hours_boundary' and fields.get('same_flow') else ('concentration','flow')
    return tuple(f'{side}_{quantity}' for side in ('before','after') for quantity in quantities)


def _basis_issue(fields):
    keys = _measurement_keys(fields)
    if not same_volume_basis(fields,keys):
        return '농도와 유량의 체적 기준이 섞여 있습니다. m³·Sm³·Nm³ 중 같은 기준으로 맞춘 전후 값을 알려주세요.'
    oxygen = {fields[key+'_oxygen'] for key in keys if key+'_oxygen' in fields}
    if len(oxygen)>1 or not oxygen <= OXYGEN_LABELS.keys():
        return '산소보정 전 값과 보정 후 값이 섞여 있습니다. 농도와 유량을 같은 산소보정 기준으로 맞춰 주세요.'
    return None


def _source_snapshot(fields):
    sources = [dict(title='EPA · 굴뚝 질량 배출량의 농도·유량 기준',url=SOURCE)]
    if any('Sm³' in field_unit(fields,key) for key in _measurement_keys(fields) if key in fields):
        sources.append(dict(title='국가법령정보센터 · 대기분야 측정기록부 1-1',url=RECORD_SOURCE))
    return {'sources':sources}


def _method(fields):
    key = next((f'{side}_concentration' for side in ('before','after') if f'{side}_concentration' in fields),None)
    return METHOD.replace('m³',field_unit(fields,key).split('/')[1]) if key else METHOD


def _measurement(fields, key):
    value = fields[key]
    label,_,_,maximum = FIELDS[key.split('_',1)[1]]
    unit = field_unit(fields,key)
    if type(value) not in (float,int) or not isfinite(value) or value<0:
        raise ValueError(f'{label}의 단위와 범위를 확인해 주세요.')
    applied = flow_per_hour(value,unit)[0] if key.endswith('_flow') else value
    if applied>maximum:
        raise ValueError(f'{label}의 단위와 범위를 확인해 주세요.')
    return value, unit, applied


def _build_hours_boundary(fields, question):
    from .conversation_models import _envelope, _input, _metric

    common_flow = fields.get('same_flow') is True
    keys = ['before_concentration','after_concentration']
    if not common_flow:
        keys += ['before_flow','after_flow']
    if 'before_hours' in fields:
        keys.append('before_hours')
    values, inputs = {}, []
    for field in keys:
        side,key = field.split('_',1)
        label = FIELDS[key][0]
        value, unit, values[field] = _measurement(fields,field)
        suffix = f" · {OXYGEN_LABELS[fields[field+'_oxygen']]}" if field+'_oxygen' in fields else ''
        inputs.append(_input(('교체 전 ' if side=='before' else '교체 후 ')+label+suffix,value,unit))
    if common_flow:
        inputs.append(_input('전후 유량','같은 양수로 가정','','사용자 확인'))
    inputs.append(_input('농도·유량의 환산 기준','전후 동일 기준 확인','','사용자 확인'))
    before,after = (values[side+'_concentration']*(1 if common_flow else values[side+'_flow']) for side in ('before','after'))
    ratio = before/after if after>0 else None
    hours = values['before_hours']*ratio if ratio is not None and 'before_hours' in values else None
    metrics = []
    if ratio is None:
        summary = '교체 후 시간당 배출량은 0입니다. 이 조건에서는 가동시간을 늘려도 총배출량이 증가하지 않습니다.'
        metrics.append(_metric('교체 후 시간당 배출량',0,'kg/h'))
    else:
        metrics.append(_metric('교체 후 가동시간 경계 배수',ratio,'배'))
        if hours is None:
            summary = (f'교체 후 총배출량은 가동시간이 교체 전의 {ratio:,.6g}배를 넘으면 증가합니다. '
                       '시간 단위의 경계를 보려면 교체 전 가동시간을 알려주세요.')
        else:
            metrics.append(_metric('교체 후 가동시간 경계',hours,'시간'))
            summary = f'교체 후 가동시간이 {hours:,.6g}시간을 넘으면 교체 전보다 총배출량이 늘어납니다. 경계에서는 두 배출량이 같습니다.'
    return _envelope(KIND,'굴뚝 총배출량이 같아지는 가동시간',summary,metrics,[],inputs,
                     {'method':THRESHOLD,'source_snapshot':_source_snapshot(fields),
                      'hours_boundary':dict(ratio=ratio,hours=hours)},
                     ['각 기간의 농도와 유량을 입력한 수준으로 고정한 가동시간 비교입니다.'],
                     adapter_request={'fields':fields,'question':question},tables={})


def build(fields, question):
    basis = fields.get('matched_basis')
    if basis is not True or fields.get('pollutant') not in {*ALIASES, '입경 미지정 먼지'}:
        raise ValueError('물질과 농도·유량의 환산 기준을 확인해 주세요.')
    if issue := _basis_issue(fields):
        raise ValueError(issue)
    if fields.get('evaluation')=='hours_boundary':
        return _build_hours_boundary(fields,question)
    rows, inputs = [], []
    for side, label in (('before', '교체 전'), ('after', '교체 후')):
        values = {}
        for key, (name, _, _, _) in FIELDS.items():
            field = side+'_'+key
            value, unit, values[key] = _measurement(fields,field)
            input_basis = '질문 입력 · 현장 기록 미검증'
            if field+'_oxygen' in fields:
                input_basis += ' · '+OXYGEN_LABELS[fields[field+'_oxygen']]
            inputs.append(dict(label=label+' '+name, value=value, unit=unit, basis=input_basis, source='질문·후속 응답'))
        mass = values['concentration'] * values['flow'] * values['hours'] / 1_000_000
        rows.append(dict(기간=label, 농도_mg_m3=values['concentration'], 유량_m3_h=values['flow'], 가동시간_h=values['hours'], 배출량_kg=mass))
    before, after = (row['배출량_kg'] for row in rows)
    difference = before - after
    direction = '차이가 없습니다.' if difference == 0 else f"{abs(difference):,.4g}kg {'감소' if difference > 0 else '증가'}했습니다."
    summary = f"{fields['pollutant']} 배출은 교체 전 {before:,.4g}kg, 교체 후 {after:,.4g}kg입니다. {direction} 입력한 각 기간의 유량과 가동시간을 반영했습니다."
    if fields.get('include_mass_reduction') and before>0:
        if difference:
            change = '감소' if difference>0 else '증가'
            summary += f' 교체 전 배출량 대비 {abs(difference/before):.1%} {change}했습니다.'
        else:
            summary += ' 교체 전 대비 배출량 변화율은 0%입니다.'
    metrics = [dict(label=label, value=value, unit='kg', basis='질문 입력으로 계산')
               for label, value in (('교체 전', before), ('교체 후', after), ('차이 · 양수는 감소', difference))]
    if fields.get('include_concentration_reduction') is True:
        first,last = (row['농도_mg_m3'] for row in rows)
        if first>0:
            percentage = 100*(first-last)/first
            metrics.append(dict(label='농도 변화율 · 양수는 감소', value=percentage, unit='%', basis='교체 전 농도 대비'))
            summary += f' 농도 감소율은 교체 전 대비 {percentage:,.5g}%입니다. 양수는 감소를 뜻합니다.'
        else:
            summary += ' 교체 전 농도가 0이어서 농도 변화율은 정의되지 않습니다.'
    inputs.append(dict(label='농도·유량의 환산 기준', value='전후 동일 기준 확인', unit='', basis='사용자 확인', source='질문·후속 응답'))
    result = dict(kind=KIND, title='굴뚝 배출량 · 교체 전후 비교', summary=summary, metrics=metrics,
                  inputs=inputs, rows=[], tables={'계산식에 사용한 전후 값': rows},
                  document=dict(method=_method(fields), source_snapshot=_source_snapshot(fields)),
                  limitations=['각 기간에 대표 농도와 유량을 적용한 입력값 계산입니다. 기록이 시간대별로 다르면 시간 구간별 곱을 합산해야 합니다.',
                               '생산량·원료 등의 변화는 교체의 인과효과와 별도로 확인해야 합니다. 일반 먼지 결과를 입경별 PM2.5·PM10으로 해석할 수 없습니다.'],
                  adapter_request=dict(fields=deepcopy(fields), question=question))
    result['seal'] = fingerprint(result)
    return result


def _updates(text):
    updates = {}
    pollutants = '|'.join((*ALIASES.values(),r'(?:총\s*)?먼지'))

    def put(side, key, value, quote, unit, oxygen=None):
        field = side+'_'+key
        number = number_value(value)
        label = ('교체 전 ' if side=='before' else '교체 후 ')+FIELDS[key][0]
        unit = normalize_unit(unit)
        if oxygen:
            oxygen = 'before' if oxygen=='전' else 'after'
        prior = updates.get(field)
        if prior and (prior['value'],prior['unit'],prior.get('oxygen') or oxygen)!=(number,unit,oxygen or prior.get('oxygen')):
            raise ValueError(f'{label}에 서로 다른 값이나 기준이 있습니다.')
        if not prior or oxygen and not prior.get('oxygen'):
            updates[field] = dict(key=field,value=number,quote=quote,label=label,unit=unit)
            if oxygen:
                updates[field]['oxygen'] = oxygen

    for key, (_, unit, _, _) in FIELDS.items():
        word = {'concentration': rf'(?:(?:{pollutants})\s*)?(?:농도\s*)?', 'flow': r'유량|가스량', 'hours': r'(?:가동|운전)\s*시간'}[key]
        measurement = r'(?:\(?\s*산소\s*보정\s*(?P<oxygen>전|후)\s*\)?)?' if key!='hours' else ''
        for side, prefix in (('before', r'전|기준|기존'), ('after', r'후|대안')):
            pattern = (rf'(?<![가-힣A-Za-z])(?:교체\s*)?(?:{prefix})\s*(?:{word})\s*{measurement}'
                       rf'\s*(?:은|는|이|가|을|를|만|:)?\s*(?P<amount>{NUM})\s*(?P<unit>{unit})')
            for match in re.finditer(pattern,text,re.I):
                put(side,key,match['amount'],match[0],match['unit'],match.groupdict().get('oxygen'))
        if key == 'concentration':
            pair_pattern = rf'(?P<before>{NUM})\s*(?P<before_unit>{unit})?\s*에서\s*(?P<after>{NUM})\s*(?P<after_unit>{unit})'
        else:
            pair_pattern = (rf'전\s*[·/]?\s*후\s*(?:{word})\s*(?:은|는|:)?\s*(?P<before>{NUM})\s*(?P<before_unit>{unit})?\s*'
                            rf'(?:[,，·]|과|와|및)\s*(?P<after>{NUM})\s*(?P<after_unit>{unit})')
        for pair in re.finditer(pair_pattern,text,re.I):
            for side in ('before','after'):
                put(side,key,pair[side],pair[0],pair[side+'_unit'] or pair['after_unit'])
        if key=='flow':
            shared = (rf'(?:교체\s*)?전\s*(?:과|및|[·/])?\s*(?:교체\s*)?후\s*(?:{word})\s*{measurement}'
                      rf'\s*(?:은|는|이|가|:)?\s*(?:같은\s*값인\s*|각각\s*|모두\s*)'
                      rf'(?P<amount>{NUM})\s*(?P<unit>{unit})(?!\s*(?:(?:[,，·]|과|와|및)\s*)?{NUM})')
            for match in re.finditer(shared,text,re.I):
                for side in ('before','after'):
                    put(side,key,match['amount'],match[0],match['unit'],match['oxygen'])
    return list(updates.values())


def try_respond(previous, text, *, config=None):
    active = (previous or {}).get('route') == KIND and not re.search(r'새\s*질문|처음부터|다른\s*(?:정책|굴뚝|공장)', text)
    offered = ((previous or {}).get('clarification') or {}).get('choices',())
    normalized_reply = text.rstrip(' .!?。')
    confirmed = active and CONFIRMED in offered and (
        normalized_reply in (CONFIRMED,'네','예','맞아요') or re.fullmatch(
            r'(?:(?:네|예)\s*[,，.]?\s*)?(?:(?:전후|양쪽|둘\s*다)\s*(?:모두\s*)?)?(?:같은|동일한)\s*기준(?:이에요|입니다)',
            normalized_reply))
    hours_boundary = bool(re.search(r'가동\s*시간|운전\s*시간',text)
        and re.search(r'(?:어느|어떤|언제|얼마|경계).{0,45}(?:총\s*)?배출.{0,12}(?:늘|증가|같아)',text))
    initial = re.search(SUBJECT, text) and re.search(CONCENTRATION+r'|ppm', text, re.I) and re.search(
        r'배출\s*량|감축\s*(?:량|률)|총\s*배출|몇\s*(?:kg|㎏|킬로그램)|질량|건조\s*기준|습윤\s*기준', text, re.I)
    pollutants = [name for name, pattern in ALIASES.items() if re.search(pattern, text, re.I)]
    if not (initial or active and (pollutants or confirmed or text==SAME_FLOW or re.search(r'가동\s*시간|가스량|유량|농도|기준이\s*(?:달라|같)|산소\s*보정', text))):
        return None

    from .conversation import new_state

    saved = deepcopy(previous or new_state())
    archive_result(saved)
    fields = deepcopy(saved['fields']) if active else {}
    state = new_state()
    state.update(route=KIND, fields=fields, question=((saved['question']+'\n') if active else '')+text,
                 revision=saved['revision']+1, history=saved['history'], messages=[*saved['messages'][-38:], dict(role='user', content=text)])
    state['question'] = state['question'][-4000:]

    def say(message, choices=(), *, pending=(), origin='model_missing_input'):
        if not state.get('result'):
            state['clarification'] = dict(prompt=message, choices=list(choices), reason='같은 굴뚝의 전후 조건을 맞춘 뒤 배출량을 계산합니다.')
            if pending:
                state['pending_recheck'] = dict(keys=list(pending),prompt=message,origin=origin)
        state['messages'].append(dict(role='assistant', content=message))
        return state

    if re.search(r'ppm|mg\s*/\s*m[²2]', text, re.I):
        return say('농도는 mg/m³ 또는 mg/Sm³처럼 질량 농도로 알려주세요. ppm을 환산하려면 물질과 표준상태가 필요합니다.')
    if len(pollutants) > 1 or pollutants and fields.get('pollutant') not in (None, pollutants[0]):
        return say('한 번에 같은 물질의 교체 전후 값을 비교합니다. 다른 물질은 새 질문으로 농도와 함께 알려주세요.')
    try:
        candidates = _updates(text)
    except ValueError as error:
        return say(f'{error} 적용할 값과 단위를 하나씩 다시 알려주세요.')
    updates = {item['key']:item['value'] for item in candidates}
    annotations = {}
    for item in candidates:
        key = item['key']
        unit = item['unit']
        default_unit = FIELDS[key.split('_',1)[1]][2]
        if unit!=default_unit:
            annotations[key+'_unit'] = unit
        if item.get('oxygen'):
            annotations[key+'_oxygen'] = item['oxygen']
        try:
            _measurement({**updates,**annotations},key)
        except ValueError as error:
            return say(str(error))
    if confirmed and text!=CONFIRMED:
        candidates.append(dict(key='matched_basis',value=True,quote=text,label='전후 농도·유량 환산 기준 동일 확인'))
    if candidates and config is not None:
        try:
            accepted = select(text,candidates,'굴뚝 교체 전후의 농도·유량·가동시간과 환산 기준 확인을 구분하세요.',config)
        except ProviderError as error:
            state['extraction'] = dict(message=text,interpreter='llm_rejected',failure_code=error.code,ai_updates={},applied_fields={})
            if confirmed:
                return say('환산 기준을 확인해 주세요. 전후 측정 기준이 같으면 아래 확인을 선택할 수 있습니다.',[CONFIRMED])
            return say('새 농도·유량·가동시간의 해석을 확인하지 못했습니다. 바꿀 값과 단위를 다시 알려주세요.')
        accepted_updates = {item['key']:item['value'] for item in accepted}
        state['extraction'] = dict(message=text,interpreter='compatible_llm',ai_updates=accepted_updates,applied_fields=accepted_updates,
                                   proposals=[dict(key=item['key'],value=item['value'],quote=item['quote'],status='accepted',
                                                   reason='교체 전후와 측정 단위를 원문에서 확인함') for item in accepted])
    if not fields.get('pollutant'):
        fields['pollutant'] = pollutants[0] if pollutants else '입경 미지정 먼지' if '먼지' in text else None
    if hours_boundary:
        fields['evaluation']='hours_boundary'
    rate = r'감축률|감소율|변화율|(?:줄어든|감소한)\s*비율|몇\s*퍼센트'
    if re.search(rf'농도.{{0,24}}(?:{rate})',text) and re.search(r'질량|배출\s*량',text):
        fields['include_concentration_reduction']=True
    if re.search(rf'(?:질량|배출\s*량).{{0,24}}(?:{rate})',text):
        fields['include_mass_reduction']=True
    for key in updates:
        fields.pop(key+'_unit',None)
        fields.pop(key+'_oxygen',None)
    fields.update(updates, **annotations)
    if {'before_flow','after_flow'}&updates.keys():
        fields.pop('same_flow',None)
    if fields.get('evaluation')=='hours_boundary' and text==SAME_FLOW:
        fields['same_flow']=True
    if any(not key.endswith('_hours') for key in updates) or re.search(r'기준이\s*(?:달라|다르)|보정\s*필요', text):
        fields.pop('matched_basis', None)
    if confirmed:
        fields['matched_basis'] = True
    if not fields['pollutant']:
        return say('굴뚝에서 측정한 물질 이름을 알려주세요. 예를 들어 총먼지 또는 질소산화물입니다.')
    if re.search(r'건조\s*기준',text) and re.search(r'습윤\s*기준',text):
        fields.pop('matched_basis',None)
        return say('농도와 유량을 같은 건조·습윤 기준으로 맞춰 주세요. 수분 자료로 부피를 환산한 뒤 온도·압력과 산소 보정 기준도 맞는지 확인합니다.')
    if issue := _basis_issue(fields):
        fields.pop('matched_basis', None)
        return say(issue)
    boundary = fields.get('evaluation')=='hours_boundary'
    for key, (label, _, unit, _) in FIELDS.items():
        if boundary and (key=='hours' or key=='flow' and fields.get('same_flow')):
            continue
        missing = [side for side in ('before', 'after') if side+'_'+key not in fields]
        if missing:
            if boundary and key=='flow':
                return say('교체 전후 유량을 알려주세요. 두 유량이 같다면 아래 가정으로 가동시간의 배수 경계를 구할 수 있습니다.',[SAME_FLOW],
                           pending=[side+'_flow' for side in missing])
            period = '·'.join('교체 전' if side == 'before' else '교체 후' for side in missing)
            existing_volume = next((field_unit(fields,name).split('/')[-1] for name in _measurement_keys(fields)
                                    if name.endswith('_concentration') and name in fields),None)
            if existing_volume and existing_volume!='m³':
                unit = f'{existing_volume}/h 또는 {existing_volume}/분' if key=='flow' else 'mg/'+existing_volume if key=='concentration' else unit
            return say(f'{_method(fields)}입니다. {period} {label}({unit})을 알려주세요.',pending=[side+'_'+key for side in missing])
    if not fields.get('matched_basis'):
        return say('입력한 전후 농도와 유량의 기준이 서로 일치하나요? 온도·압력, 건조/습윤, 산소 보정이 서로 다르면 먼저 같은 기준으로 맞춰야 합니다.',
                   [CONFIRMED],pending=('matched_basis',),origin=BASIS_CONFIRMATION)
    state['result'] = build(fields, state['question'])
    return say(state['result']['summary'])


def validate_result(result):
    req = result['adapter_request']
    if build(req['fields'], req['question']) != result:
        raise ValueError('굴뚝 배출량의 입력과 계산 기록이 일치하지 않습니다.')
