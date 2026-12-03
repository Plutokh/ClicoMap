"""Show phase-resolved emissions and independent dust observation dates."""

from datetime import date

from clicomap.data_access import hongseong_dust as dust, western_stack_history as western
from clicomap.planning.power_dispatch import SPECIES
from clicomap.planning.power_operation import SPECS, assess

from .shore_cost_boundary import format_value as n
from .worked_model import EquationValue


TITLE = '발전소 출력 제한과 하루 정지의 배출 비교'
LIMITS = [
    '같은 호기의 일정한 정상 평균출력을 두 안의 기준으로 사용합니다. 출력 제한 중 배출률은 저부하에서 적용할 별도 질량 배출률입니다.',
    '완전 정지 중 연소 배출은 0으로 둡니다. 재가동 추가량은 같은 호기의 정상 배출을 넘는 양으로 한 번 뺍니다. 감발 MWh는 각 제한·정지 시간만 포함합니다.',
    '최소 안정출력과 동일 전력 공급 여부를 확인한 뒤 실행안을 판단하세요. 대체 발전과 지역 대기농도는 별도 계산입니다.',
    '홍성 황사일은 인근 관측 표시입니다. 발전소 굴뚝 배출식과 날짜별 황사 기여분은 별개입니다.',
]


def weather(fields):
    if not fields.get('op_dust'):
        return {},[]
    status = dict(requested=True)
    if 'op_period' not in fields:
        status.update(pending='op_period',note='황사일을 표시할 비교 날짜를 알려주세요. 예를 들어 2025년 1월입니다.')
        return status,[]
    if fields.get('op_dust_source')!='hongseong_177':
        status.update(pending='op_dust_source',note='2025년 사례에서는 인근의 기상청 홍성 177 목측을 별도로 표시할 수 있습니다. 적용할 관측 지점을 확인해 주세요.')
        return status,[]
    archive = dust.load()
    start,end = fields['op_period']
    dates = [day for day in archive['dates'] if start<=day<=end]
    full = '2025-01-01'<=start<=end<='2025-12-31'
    status.update(dates=dates,full=full,station='기상청 홍성 177',start=start,end=end,
                  note=(f'기상청 홍성 177에서 해당 기간에 황사가 기록된 날 {len(dates)}일을 표시했습니다.' if full else
                        f'기상청 홍성 177의 연결 자료는 2025년 범위입니다. 그 범위와 겹친 기간의 관측일 {len(dates)}일만 표시합니다.'))
    return status,[dict(title='기상청 홍성 177 · 2025년 황사 목측 날짜',url=dust.DAILY_URL,raw_sha256=archive['daily_sha256']),
                   dict(title='기상청 홍성 177 · 월별 황사 목측일수',url=dust.MONTHLY_URL,raw_sha256=archive['monthly_sha256'])]


def _pending(fields,work,dust_status):
    keys = tuple(key for key in ('op_normal_mw','op_cut_mw','op_part_h','op_stop_h') if key not in fields)
    if keys:
        labels = ' · '.join(SPECS[key][0]+f'({SPECS[key][1]})' for key in keys)
        return keys,'두 안의 전력량을 비교하기 위해 '+labels+'를 알려주세요.'
    if fields.get('op_dust_adjust')=='pending':
        return ('op_part_h','op_stop_h'), '황사일을 제외한 출력 제한 합계시간과 정지 시간을 대안별로 알려주세요.'
    if work['part_feasible'] is False:
        return ('op_cut_mw',),'출력 제한안의 감발 폭을 다시 지정해 주세요. 제한 후 출력이 양수이며 최소 안정출력 이상이어야 합니다.'
    keys = tuple(f'op_{phase}_{p}' for p in fields.get('dispatch_species',SPECIES) for phase in ('base','part','restart')
                 if f'op_{phase}_{p}' not in fields)
    if keys:
        labels = ' · '.join(SPECS[key][0]+f'({SPECS[key][1]})' for key in keys)
        return keys,'굴뚝 배출 비교에 필요한 '+labels+'을 알려주세요.'
    if key:=dust_status.get('pending'):
        return (key,),dust_status['note']
    return (),''


def build(fields,question):
    from clicomap.assistant.conversation_models import _envelope, _input, _metric

    if 'op_period' in fields:
        start,end = map(date.fromisoformat,fields['op_period'])
        if not 0<=(end-start).days<=365:
            raise ValueError('황사를 표시할 기간을 1일부터 최대 366일로 확인해 주세요.')
    work = assess(fields)
    dust_status,sources = weather(fields)
    if '태안' in fields.get('region',''):
        sources = [western.SOURCE,*sources]
    keys,prompt = _pending(fields,work,dust_status)
    metrics,proof,labels = [],[],[]

    def add(label,formula,value,unit,*,visible=False):
        if value is not None:
            proof.append(dict(label=label,expression=formula,value=value,unit=unit))
            if visible:
                metrics.append(_metric(label,value,unit,'사용자 입력에 따른 시나리오 계산'))

    inputs = [_input(label,fields[key]) for key,label in (('region','대상 지역'),('op_unit','대상 호기')) if key in fields]
    inputs.extend(_input(label,fields[key],unit) for key,(label,unit,_) in SPECS.items() if key in fields)
    adjusting = fields.get('op_dust_adjust')=='pending'
    if adjusting:
        labels.append('황사일 제외 계산의 시행시간은 확인 대기 중입니다.')
    else:
        limits = {key:n(fields[key]) for key in SPECS if key in fields}
        if work['part_mwh'] is not None:
            labels.append(f"출력 제한 {n(work['part_mwh'])}MWh")
            add('출력 제한 감발량',f"{limits['op_cut_mw']} × {limits['op_part_h']}",work['part_mwh'],'MWh',visible=True)
        if work['stop_mwh'] is not None:
            labels.append(f"정지 {n(work['stop_mwh'])}MWh")
            add('정지 감발량',f"{limits['op_normal_mw']} × {limits['op_stop_h']}",work['stop_mwh'],'MWh',visible=True)
        if work['equal_hours'] is not None:
            add('정지와 같은 감발량이 되는 제한 시간',f"{n(work['stop_mwh'])} ÷ {limits['op_cut_mw']}",work['equal_hours'],'시간')
        for row in work['rows']:
            p = row['species']
            if row['part_kg'] is not None:
                add(f'{p} 출력 제한 순감축',f"({limits[f'op_base_{p}']} − {limits[f'op_part_{p}']}) × {limits['op_part_h']}",row['part_kg'],'kg',visible=True)
            if row['stop_kg'] is not None:
                add(f'{p} 정지 순감축',f"{limits[f'op_base_{p}']} × {limits['op_stop_h']} − {limits[f'op_restart_{p}']}",row['stop_kg'],'kg',visible=True)
    summary = (' · '.join(labels)+'.') if labels else '출력 제한과 정지의 감발 전력량 및 굴뚝 배출을 따로 계산합니다.'
    if work['part_feasible'] is False:
        summary += ' 출력 제한안이 입력한 운전 한도에 맞지 않습니다.'
    elif work['part_mw'] is not None and not work['checked_floor']:
        summary += ' 최소 안정출력은 아직 확인하지 않았습니다.'
    if not adjusting and work['equal_hours'] is not None:
        if work['part_mwh']==work['stop_mwh']:
            summary += ' 두 안의 감발 전력량이 같습니다.'
        else:
            summary += f" 정지안과 같은 감발량이 되려면 이 감발 폭을 {n(work['equal_hours'])}시간 유지해야 합니다."
    if not adjusting:
        for row in work['rows']:
            ready = []
            for key,label in (('part_kg','출력 제한'),('stop_kg','정지')):
                if (value:=row[key]) is not None:
                    change = f"{n(abs(value))}kg {'감소' if value>0 else '증가'}" if value else '변화 없음'
                    ready.append(f'{label} {change}')
            if ready:
                summary += ' '+row['species']+'는 '+' · '.join(ready)+'.'
    if fields.get('op_dust_adjust')=='applied':
        summary += ' 황사일을 제외한 시행시간은 사용자가 입력한 대안별 합계입니다.'
    if dust_status:
        summary += ' '+dust_status['note']
        if fields.get('op_period'):
            inputs.append(_input('황사 표시 기간',' ~ '.join(fields['op_period']),basis='사용자 지정 날짜'))
    tables = {}
    if proof:
        tables['대안별 수치와 대입식'] = [dict(항목=r['label'],대입식=r['expression'],값=r['value'],단위=r['unit']) for r in proof]
        tables['물질별 같은 전력량 기준'] = [dict(물질=r['species'],출력제한_kg_당_MWh=r['part_kg_mwh'],정지_kg_당_MWh=r['stop_kg_mwh']) for r in work['rows']]
    if dust_status.get('dates'):
        tables['황사 목측일 별도 표시'] = [dict(날짜=day,관측=dust_status['station'],근거='직접 목측 · 인근 참고') for day in dust_status['dates']]
    doc = dict(method=TITLE,operation_proof=proof,operation_pending=[list(keys),prompt],
               operation_work=work,operation_dust=dust_status,source_snapshot={'sources':sources})
    if prompt:
        doc['scope_pending'] = prompt
    return _envelope('coal_emissions',TITLE,summary,metrics,[],inputs,doc,LIMITS,adapter_request={'fields':fields,'question':question},tables=tables)


def columns(result):
    doc = result['document']
    proof = doc['operation_proof']
    inputs = [EquationValue(row['label'],f"{row['value']} {row['unit']}".strip()) for row in result['inputs']]
    if not proof:
        formulas = [EquationValue('출력 제한', '감발 MW × 제한시간'),EquationValue('정지 순감축', '정상 kg/h × 정지시간 − 재가동 추가 kg')]
        return inputs,formulas,[EquationValue('확인할 조건',doc.get('scope_pending',TITLE))]
    equations = [EquationValue(p['label'],f"{p['expression']} {'≈' if p['label'].endswith('제한 시간') else '='} {n(p['value'])} {p['unit']}") for p in proof]
    outputs = [EquationValue(p['label'],f"{n(p['value'])} {p['unit']}") for p in proof]
    if date_info:=doc['operation_dust'].get('dates'):
        outputs.append(EquationValue('홍성 177 황사 목측 · 별도 표시',', '.join(date_info)))
    return inputs,equations,outputs


def summary_columns(result,record):
    doc = result['document']
    if not doc['operation_proof']:
        return record
    fields = result['adapter_request']['fields']
    work = doc['operation_work']
    inputs = []
    if work['part_mwh'] is not None:
        inputs.append(EquationValue('출력 제한',f"감발 {n(fields['op_cut_mw'])} MW · {n(fields['op_part_h'])}시간"))
    if work['stop_mwh'] is not None:
        inputs.append(EquationValue('정지',f"정상 {n(fields['op_normal_mw'])} MW · {n(fields['op_stop_h'])}시간"))
    for row in work['rows']:
        p = row['species']
        pieces = [f"{label} {n(fields[key])} {unit}" for phase,label,unit in (('base','정상','kg/h'),('part','저부하','kg/h'),('restart','재가동 추가','kg'))
                  if (key:=f'op_{phase}_{p}') in fields]
        if pieces:
            inputs.append(EquationValue(p,' · '.join(pieces)))
    equations,outputs = record[1:]
    if dust_dates:=doc['operation_dust'].get('dates'):
        inputs.append(EquationValue('홍성 177 황사 목측 · 별도 표시',', '.join(dust_dates)))
    priority = ('순감축','감발량')
    equations = [r for tag in priority for r in equations if tag in r.label and not r.label.endswith('제한 시간')]
    selected = equations[:6]
    by_result = {row.label:row for row in outputs}
    return inputs,selected,[by_result[step.label] for step in selected]
