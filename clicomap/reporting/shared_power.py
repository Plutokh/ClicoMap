"""Seal the tariff comparison, simultaneous load ledger, and source notes."""

from copy import deepcopy

from clicomap.planning.documents import fingerprint
from clicomap.planning.shared_power import DEVICES,SCENARIOS,SCOPES,SLOTS,assess,field_spec


KIND='shared_power'
TITLE='항만 전력과 차량 충전의 공동 인입'
METHOD='시간대별 기존 부하에 선정량과 최대 kW를 더해 인입 한도를 확인합니다. 입력한 단위별 kWh와 전력량 단가로 예산을 확인합니다.'
SOURCES=(
    dict(title='부산항만공사 · 육상전원공급장치 설치·운영 현황',url='https://www.busanpa.com/index.bpa?menuCd=DOM_000000106002001004'),
    dict(title='한국전력 · 계약종별 계절·시간대 요금제 안내',url='https://www.kepco.co.kr/home/media/newsroom/notice/boardView.do?boardMngNo=14&boardNo=2651'),
    dict(title='한국전력 · 최대수요전력 계량 예시',url='https://home.kepco.co.kr/kepco/front/html/CY/D/C/CYDCHP00305.html'),
)
EVIDENCE=(
    '선석과 충전기가 실제로 같은 수전점을 쓰는지 전기 단선도와 계량기 번호로 확인합니다. 기존 부하에 이미 포함된 전력은 다시 더하지 않습니다.',
    '운영자의 같은 시각 계측값을 대조합니다. 예를 들어 계약서가 15분 수요를 사용하면 수전점·선박·충전기 원장을 15분 간격으로 맞춰 동시 최대 kW를 확인합니다. 배전 설비의 순간 한도는 별도입니다.',
    '검토 기간·계약 종류·시간대별 원/kWh 단가를 확인하세요. 기본요금·수요요금은 청구 기간과 요금적용전력 자료가 있어야 계산할 수 있습니다.',
)
LIMITS=(
    '입력 시나리오의 같은 수전점에 대해 계산합니다. 낮과 야간은 서로 겹치지 않으며 같은 일정과 한도가 지정한 운영일 수만큼 반복됩니다.',
    'kW는 기존 및 장치 최대 부하가 같은 구간에 겹치는 경우의 보수적 합입니다. 실제 피크·설비 인증 용량과 비교하려면 동시 계측과 운영 한도 자료가 필요합니다.',
    'kWh는 단위별 입력을 우선합니다. 일정 부하를 명시한 경우에만 최대 kW × 운영시간을 사용합니다. 운영일에 걸친 단위별 비용은 원 단위 반올림 후 선정량을 곱합니다.',
    '예산은 사용자가 정한 추가 전력량 비용과, 범위에 포함한 경우 연결비입니다. 기본요금·수요요금·세금·설비구축비는 이 계산의 범위 밖입니다.',
    '선박·차량의 같은 시간대 수는 접속 세션 수입니다. 고유 선박·차량 수나 현장 실적을 나타내지 않습니다. 직접 감축량에 발전 부문의 배출은 포함하지 않습니다.',
)


def n(value):
    return '자료 확인 중' if value is None else f'{value:,.6f}'.rstrip('0').rstrip('.')


def _mix(plan,slot):
    return ' · '.join(f'{label} {plan["lines"][slot+":"+device]["count"]}{unit}' for device,(label,unit) in DEVICES.items())


def _summary(fields,work):
    plans=work['plans']
    if work['overloaded']:
        return ' · '.join(work['overloaded'])+'의 기존 부하가 인입 한도를 넘습니다. 해당 전력 조건을 확인한 뒤 조합을 비교합니다.'
    if not plans:
        values=[f"{SLOTS[slot]} {n(row['spare'])}kW" for slot,row in work['slots'].items() if row['spare'] is not None]
        if values:
            return '기존 부하를 뺀 여유는 **'+' · '.join(values)+'**입니다. 예산과 감축 입력을 확인하면 최적 조합을 구할 수 있습니다.'
        return '같은 수전점의 시간대별 부하와 실행 조건을 확인하고 있습니다.'
    reference=plans['reference']
    species=fields['species']
    if 'changed' not in plans:
        return f"입력 조건에서 최대 **{species} {n(reference['reduction'])}kg**을 감축합니다. 비용은 **{n(reference['cost'])}원**입니다."
    changed=plans['changed']
    quantities=lambda p:[entry['count'] for entry in p['lines'].values()]
    switch='선택 조합이 바뀝니다.' if quantities(reference)!=quantities(changed) else '선택 조합은 같습니다.'
    text=f"{species} 최대 감축은 기존 **{n(reference['reduction'])}kg**, 변경 단가 **{n(changed['reduction'])}kg**입니다. {switch}"
    if changed['original_repriced']>fields['budget']:
        text+=f" 기존 조합을 그대로 쓰면 **{n(changed['original_repriced'])}원**으로 예산을 넘습니다."
    return text


def build(fields,question,*,work=None):
    work=assess(fields) if work is None else work
    slots,plans=work['slots'],work['plans']
    inputs,metrics,scenarios,loads,ledger,capacity=[],[],[],[],[],[]
    for key,value in sorted(fields.items()):
        if key.rsplit(':',1)[-1] not in ('base','limit','hours','tariff','changed','ship_cap','peak','energy','count','effect','fee','days','budget'):
            continue
        label,unit=field_spec(key)
        source=fields.get(key.removesuffix('base')+'source') if key.endswith(':base') else None
        inputs.append(dict(label=label,value=value,unit=unit,basis='사용자 제시 · 원문 미검증' if source else '사용자 시나리오',source=source or '대화 입력'))
    for label,value in (('시나리오 지역',fields.get('region_name')),('직접 감축 물질',fields.get('species')),('예산 범위',SCOPES.get(fields.get('scope')))):
        if value is not None:
            inputs.append(dict(label=label,value=value,unit='',basis='사용자 지정',source='대화 입력'))
    for slot,row in slots.items():
        raw=row['raw']
        if row['spare'] is not None:
            metrics.append(dict(label=SLOTS[slot]+' 기존 부하 차감 후 여유',value=row['spare'],unit='kW',basis='입력한 공동 인입 한도와 기존 부하'))
            capacity.append({'시간대':SLOTS[slot],'기존(kW)':raw.get('base'),'인입 한도(kW)':raw.get('limit'),
                             '기존 부하 차감 후 여유(kW)':row['spare'],'전체 동시 요청(kW)':row['requested']})
    for key in SCENARIOS:
        if key not in plans:
            continue
        plan=plans[key]
        scenarios.append({'단가':plan['label'],'낮':_mix(plan,'day'),'야간':_mix(plan,'night'),
                          fields['species']+' 직접 감축(kg)':plan['reduction'],'비용(원)':plan['cost'],'예산 잔액(원)':fields['budget']-plan['cost']})
        for slot,row in slots.items():
            raw=row['raw']
            peak=plan['peaks'][slot]
            loads.append({'단가':plan['label'],'시간대':SLOTS[slot],'기존(kW)':raw['base'],'필요 인입(kW)':peak,
                          '인입 한도(kW)':raw['limit'],'남는 용량(kW)':raw['limit']-peak})
        for line in plan['lines'].values():
            name,unit=DEVICES[line['device']]
            ledger.append({'단가':plan['label'],'시간대':SLOTS[line['slot']],'기술':name,'선택량':f"{line['count']}{unit}",
                           '사용량(kWh)':line['total_energy'],'비용(원)':line['cost'],fields['species']+' 감축(kg)':line['reduction']})
        metrics.extend((dict(label=plan['label']+' 감축',value=plan['reduction'],unit='kg',basis=fields['species']+' 직접 배출'),
                        dict(label=plan['label']+' 비용',value=plan['cost'],unit='원',basis=SCOPES[fields['scope']])))
    doc=dict(version='shared-power-v1',method=METHOD,source_snapshot={'sources':list(SOURCES)},work=work)
    tables={'요금별 최적 조합':scenarios,'시간대별 전력':loads,'동시 요청 용량':capacity,'선택 조합 원장':ledger}
    result=dict(kind=KIND,title=TITLE,summary=_summary(fields,work),metrics=metrics,inputs=inputs,rows=[],tables=tables,limitations=list(LIMITS),
                document=doc,adapter_request=dict(fields=deepcopy(fields),question=question))
    result['seal']=fingerprint(result)
    return result


def validate_result(result):
    request=result['adapter_request']
    if result!=build(request['fields'],request['question']):
        raise ValueError('공동 인입 조건과 저장된 운영 조합이 일치하지 않습니다.')
