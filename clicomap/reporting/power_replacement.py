"""Report within-plant changes and the nationwide replacement balance separately."""

import re

from clicomap.data_access import western_stack_history as western
from clicomap.planning.power_dispatch import SPECIES
from clicomap.planning.power_replacement import INPUTS, KEEP_LOCAL, compare

from .shore_cost_boundary import format_value as n
from .worked_model import EquationValue


TITLE = '석탄 감발과 대체 발전의 전국 순배출'
KPX = dict(title='전력거래소 지역별 시간대별 전력거래량',url='https://www.data.go.kr/data/15161044/fileData.do',
           locator='지역·시간대별 MWh · 개별 발전기 전력거래량 미제공')
LIMITS = [
    '같은 시간대의 송전단 MWh를 맞춰 직접 굴뚝 배출만 비교합니다. 실제 대체 급전, 송전 손실의 차이, 지역 농도·건강 영향은 별도 확인이 필요합니다.',
    '월평균 원단위를 선택하면 공표 발전량을 송전단 전력량의 대용으로, 월평균 배출계수를 한계 배출의 대용으로 씁니다. 시간별 출력·기동 변화는 별도 자료가 필요합니다.',
    '공개 자료에서 공란이나 보고상 0만 있는 물질은 계수로 채우지 않습니다. 질문에서 0을 지정하면 사용자 가정으로 표시합니다.',
]
FORMULA = '전국 순감축 = 석탄 직접 감축 − 대체 전력량 × 대체 발전 배출계수'


def reference_for(fields):
    if not (choice:=fields.get('replacement_proxy')):
        return {}
    if fields.get('replacement_fuel')!='LNG' or not re.fullmatch(r'20\d{2}-(?:0[1-9]|1[0-2])\|복합 [1-8]CC',choice):
        raise ValueError('공개 대용값으로 적용할 서인천 복합 호기와 연·월을 확인해 주세요.')
    period,unit = choice.split('|')
    if not western.START<=period<=western.END:
        raise ValueError(f'보관된 호기·월 자료는 {western.START}~{western.END}입니다. 적용할 연·월을 다시 알려주세요.')
    row, = western.observed_period('seo_incheon',period,unit)['rows']
    if not row['mwh']:
        raise ValueError('이 호기·월에 양의 공표 발전량이 없습니다. 다른 호기·월 또는 직접 입력한 계수를 적용할 수 있습니다.')
    factors = {p:row[p.lower()]/row['mwh'] for p in SPECIES if row.get(p.lower())}
    if not factors:
        raise ValueError('이 호기·월에 계산에 쓸 NOx·SOx 공표 질량이 없습니다. 다른 호기·월 또는 직접 입력한 계수를 적용할 수 있습니다.')
    return dict(label=f'서인천 {unit} {period}',row=row,factors=factors)


def pending(fields,ref,energy,moved,uncovered):
    if energy is None:
        if 'replacement_mw' in fields:
            return ('replacement_hours',),'입력한 감발 출력을 적용하는 합계 시간을 알려주세요.'
        return ('replacement_mwh',),'감발 전력량(MWh)을 알려주세요. 또는 감발 출력(MW)과 적용 시간(h)을 함께 적어주세요.'
    if 'replacement_share' not in fields:
        return ('replacement_share',),'줄어든 발전량 중 다른 발전원이 메우는 비율을 알려주세요.'
    if not fields.get('replacement_meter'):
        return ('replacement_meter',),'석탄 감발과 대체 발전 모두 같은 시간대의 송전단 전력량 기준으로 비교할까요?'
    if moved and not fields.get('replacement_fuel'):
        return ('replacement_fuel',),'대체 발전원은 무엇인가요? 예를 들어 LNG 복합입니다.'
    if uncovered:
        return ('replacement_share','replacement_demand'),f'아직 {n(uncovered)}MWh의 공급 경로가 없습니다. 같은 발전원이 전량 대체하나요, 나머지는 수요 절감으로 충당하나요?'
    species = fields.get('dispatch_species',SPECIES)
    recheck = set(fields.get('replacement_local_recheck',()))
    keys = [f'local_{p}' for p in species if f'local_{p}' not in fields or f'local_{p}' in recheck]
    keys += [f'factor_{p}' for p in species if moved and f'factor_{p}' not in fields and p not in ref.get('factors',{})]
    if keys:
        labels = ' · '.join(INPUTS[key][0]+f'({INPUTS[key][1]})' for key in keys)
        prompt = '계산에 필요한 '+labels+'를 알려주세요.'
        if 'factor_NOx' in keys and fields.get('replacement_fuel')=='LNG':
            prompt += ' 참고 원단위를 쓰려면 “서인천 복합 7CC 2025년 1월 원단위를 대용값으로 적용”이라고 답할 수 있습니다.'
        if recheck.intersection(keys):
            prompt += f' 감발량이 바뀌었습니다. 이전 직접 감축량을 유지할 가정이면 “{KEEP_LOCAL}”라고 답해 주세요.'
        return tuple(keys),prompt
    return (),''


def build(fields,question):
    from clicomap.assistant.conversation_models import _envelope, _input, _metric

    ref = reference_for(fields)
    energy,moved,uncovered,rows = compare(fields,ref)
    keys,prompt = pending(fields,ref,energy,moved,uncovered)
    inputs = [_input(label,fields[key]) for key,label in (('region','감발 지역'),('replacement_fuel','대체 발전원')) if key in fields]
    inputs.extend(_input(label,fields[key],unit,'이전 입력 · 새 감발량에서 확인 필요' if key in fields.get('replacement_local_recheck',())
                         else '사용자 입력(미검증)') for key,(label,unit,*_) in INPUTS.items() if key in fields)
    if fields.get('replacement_meter'):
        inputs.append(_input('전력량 비교 경계','같은 시간대 송전단 MWh',basis='사용자 확인'))
    if fields.get('replacement_demand') and moved is not None and moved<energy:
        inputs.append(_input('대체 발전 외 잔여분',energy-moved,'MWh','사용자 가정 · 수요 절감'))
    proof,metrics,tables = [],[],{}
    if ref:
        used = [p for p in fields.get('dispatch_species',SPECIES) if f'factor_{p}' not in fields and p in ref['factors']]
        row=ref['row']
        inputs.extend(_input(INPUTS[f'factor_{p}'][0],ref['factors'][p],'kg/MWh','공개 실적의 월평균 대용값',western.SOURCE['url']) for p in used)
        tables['공개 대용값 원장'] = [dict(공개_호기_월=ref['label'],공표_발전량_MWh=row['mwh'],원본_행=row['source_row'],
                                         물질=p,배출량_kg=row[p.lower()],
                                         공표_상태='공란' if row[p.lower()] is None else '수치 있음' if row[p.lower()] else '보고상 0',
                                         적용='월평균 대용값' if p in used else '사용자 값 우선 또는 적용 자료 없음')
                                  for p in fields.get('dispatch_species',SPECIES)]
    if moved is not None:
        power = (f"{n(fields['replacement_mw'])} MW × {n(fields['replacement_hours'])} h = {n(energy)} MWh; "
                 if {'replacement_mw','replacement_hours'}<=fields.keys() else '')
        proof.append(dict(label='대체 전력량',expression=f"{power}{n(energy)} × {n(fields['replacement_share'])} ÷ 100",value=moved,unit='MWh'))
    summary = []
    for row in rows:
        p,local,added,net = (row[k] for k in ('species','local_kg','added_kg','net_kg'))
        if added is not None:
            expression = f"{n(moved)} × {n(row['factor'])}" if moved else '0 (대체 발전 없음)'
            if row['proxy'] and moved:
                record = ref['row']
                expression = f"{n(moved)} × ({n(record[p.lower()])} ÷ {n(record['mwh'])})"
            proof.append(dict(label=f'{p} 대체 발전 추가 배출',expression=expression,value=added,unit='kg'))
        if net is not None:
            label = f'{p} 전국 순감축'
            proof.append(dict(label=label,expression=f'{n(local)} − {n(added)}',value=net,unit='kg'))
            metrics.append(_metric(label,net,'kg','조건부 · 두 발전원의 직접 굴뚝 배출 차이'))
            summary.append(f"{p} {n(abs(net))}kg {'감소' if net>0 else '증가'}" if net else f'{p} 변화 없음')
    if rows:
        tables['물질별 배출 계산'] = [dict(물질=r['species'],석탄_직접감축_kg=r['local_kg'],대체발전_추가_kg=r['added_kg'],전국_순감축_kg=r['net_kg'],
                                     계수_근거='공개 월평균 대용값' if r['proxy'] else '사용자 입력' if r['factor'] is not None else '미입력 또는 해당 없음')
                                 for r in rows]
    if proof:
        tables['숫자 대입과 검산'] = [dict(항목=r['label'],대입식=r['expression'],값=r['value'],단위=r['unit']) for r in proof]
    description = ('입력한 시나리오의 전국 직접 배출은 '+' · '.join(summary)+'.') if summary else (
        '석탄발전에서 줄인 양보다 대체 발전에서 늘어난 양이 크면, 해당 물질의 태안 배출은 줄어도 전국 배출은 증가할 수 있습니다.'
        if '태안' in fields.get('region','') else '석탄 쪽 직접 감축과 대체 발전 추가 배출을 물질별로 계산합니다.')
    if ref and 'SOx' in fields.get('dispatch_species',SPECIES) and 'SOx' not in ref['factors'] and 'factor_SOx' not in fields:
        description += ' 선택한 서인천 자료의 SOx 계수가 비어 있어 이 물질의 순변화는 보류합니다.'
    if fields.get('replacement_review'):
        description += ' 실제 어떤 발전기가 대체했는지 확인하려면 같은 시각의 양쪽 호기 실적과 급전 기록이 필요합니다. 공개 지역 합계와 호기 월합계는 그 대조의 참고자료입니다.'
    doc = dict(method=FORMULA, replacement_pending=[list(keys),prompt],replacement_proof=proof,replacement_rows=rows,
               replacement_reference=ref,source_snapshot={'sources':[KPX,western.SOURCE]})
    if prompt:
        doc['scope_pending'] = prompt
    return _envelope('coal_emissions',TITLE,description,metrics,[],inputs,doc,LIMITS,
                     adapter_request={'fields':fields,'question':question},tables=tables)


def columns(result):
    doc = result['document']
    rows = doc['replacement_rows']
    proof = doc['replacement_proof']
    inputs = [EquationValue(row['label'],f"{row['value']} {row['unit']}".strip()) for row in result['inputs']]
    if not proof:
        return inputs,[EquationValue('전국 순감축',FORMULA.split(' = ',1)[1])],[EquationValue('확인할 조건',doc['scope_pending'])]
    equations = [EquationValue(p['label'],f"{p['expression']} ≈ {n(p['value'])} {p['unit']}" if any(r['proxy'] and r['species'] in p['label'] for r in rows)
                               else f"{p['expression']} = {n(p['value'])} {p['unit']}") for p in proof]
    outputs = [EquationValue(p['label'],f"{n(p['value'])} {p['unit']}") for p in proof]
    if doc.get('scope_pending'):
        outputs.append(EquationValue('확인할 조건',doc['scope_pending']))
    return inputs,equations,outputs


def summary_columns(result,record):
    doc = result['document']
    if not doc['replacement_proof']:
        return tuple(list(column[:4]) for column in record)
    source = next(row for row in doc['replacement_proof'] if row['label']=='대체 전력량')
    applied = [EquationValue('대체 전력량',f"{n(source['value'])} MWh · 같은 시간대 송전단")]
    for row in doc['replacement_rows']:
        bits = []
        if row['local_kg'] is not None:
            bits.append(f"석탄 감축 {n(row['local_kg'])} kg")
        if row['factor'] is not None and source['value']:
            bits.append(f"{n(row['factor'])} kg/MWh · {'공개 월평균 대용값' if row['proxy'] else '사용자 입력'}")
        if bits:
            applied.append(EquationValue(row['species'],' · '.join(bits)))
    return applied,record[1],record[2]
