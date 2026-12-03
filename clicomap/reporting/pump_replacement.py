"""Replay the two pump alternatives with source and equation columns."""

from decimal import Decimal

from clicomap.planning.pump_replacement import ARMS, CITY, COMMON, DESIGN, DOE, EPA, HEAT_VALUE, SPECS, STATS, assess
from clicomap.scenarios.backup_power import DIESEL_HHV_MJ_L, LB_MMBTU_TO_G_MJ

from .shore_cost_boundary import format_value as n
from .worked_model import EquationValue


KIND = 'pump_replacement'
TITLE = '하수 펌프 교체 · 배출과 정전 가동'
GUIDE = {
    'priority':'같은 기간의 고정식 우선 교체안과 이동식 우선 교체안을 비교합니다. 일상 운전과 시험·비상 운전 중 포함할 범위를 맞춥니다.',
    'monsoon':'장마철에 실제로 사용했거나 같은 장마 기간에 사용할 것으로 입력한 연료를 적용합니다. 연간 평균으로 집중 가동을 가정하지 않습니다.',
    'fuel':'장비 ID별 운전·주유일지나 유량계가 우선입니다. 재고로 계산하려면 장비에 실제 들어온 연료, 기초·기말 재고, 이관·누출 같은 비운전 반출이 모두 필요합니다.',
    'emergency':'정전 때 요구 유량과 전양정을 낼 수 있고 허용시간 안에 기동해 필요한 시간 동안 운전하는 장비만 후보별로 셉니다.',
    'power':'필요 유량과 전양정으로 유체에 전달하는 동력을 계산합니다. 전동기 입력전력에는 운전점의 종합효율이 필요합니다.',
}


def _exact(value):
    return format(Decimal(str(value)).normalize(),',f')


def _proof(fields,work):
    proof = {}

    def add(key,name,formula,value,unit):
        display = n(value)
        sign = '=' if float(display.replace(',',''))==value else '≈'
        proof[key] = dict(label=name, value=value, unit=unit, expression=f'{formula} {sign} {display} {unit}')

    species = fields.get('species','')
    for arm,label in ARMS.items():
        row = work['rows'][arm]
        fuel_expression = None
        if row['used'] is not None:
            used = row['used']
            operands = list(map(_exact,used['operands']))
            match used['basis']:
                case '장비별 재고 수지':
                    expression = f'{operands[0]} + {operands[1]} − {operands[2]} − {operands[3]}'
                case '해당 평가기간의 일평균 사용 가정':
                    expression = ' × '.join(operands)
                case _:
                    expression = operands[0]
            add(arm+'_use',label+' 기존 사용 연료',expression,used['value'],'L')
            fuel_expression = f'({expression})' if len(operands)>1 else expression
        if row['reference']:
            ref = row['reference']
            add(arm+'_rate',label+' '+species+' 공개 배출계수',
                f"{ref['lb_mmbtu']} × (453.59237 ÷ 1,055.05585262) × {DIESEL_HHV_MJ_L}",row['rate'],'g/L')
        if row['base'] is not None:
            rate = _exact(row['rate']) if not row['reference'] else (
                f"({row['reference']['lb_mmbtu']} × {LB_MMBTU_TO_G_MJ:.10f} × {DIESEL_HHV_MJ_L})")
            total = f"{fuel_expression} × {rate} ÷ 1,000"
            add(arm+'_base',label+' 기존 '+species,total,row['base'],'kg')
            if row['saved'] is not None and work['comparable']:
                after = '0' if fields.get(arm+'_electric') else (
                    f"({_exact(fields[arm+'_new_used'])} × {_exact(fields[arm+'_new_factor'])} ÷ 1,000)")
                add(arm+'_saved',label+' 교체 시 '+species+' 감축',f'({total}) − {after}',row['saved'],'kg')
                if arm in work['costs']:
                    add(arm+'_cost',label+' 감축 1kg당 추가 비용',
                        f"{_exact(fields[arm+'_cost'])} ÷ {n(row['saved'])}",work['costs'][arm],'원/kg')
        if row['eligible'] is not None:
            gap = row['available']-fields['reserve']
            add(arm+'_reserve',label+' 교체안 정전 가동 여유',
                f"{n(row['available'])} − {n(fields['reserve'])}",gap,'대')
    if power:=work['power']:
        fluid = f"{_exact(power['density'])} × 9.80665 × {_exact(fields['flow'])} × {_exact(fields['head'])} ÷ 3,600,000"
        add('fluid','유체에 전달하는 수동력',fluid,power['fluid'],'kW')
        if power['electrical'] is not None:
            electrical = f"({fluid}) ÷ ({_exact(fields['eff'])} ÷ 100)"
            add('electrical','전동기 입력전력',electrical,power['electrical'],'kW')
            if power['energy'] is not None:
                add('energy','전기펌프 소비전력량',f"({electrical}) × {_exact(fields['hours'])}",power['energy'],'kWh')
    orders = {
        'fuel':('fixed_use','mobile_use','fixed_base','mobile_base'),
        'emergency':('fixed_reserve','fixed_saved','mobile_reserve','mobile_saved','fixed_base','mobile_base'),
        'power':('fluid','electrical','energy'),
    }
    mode = fields['mode']
    if 'reserve' in fields and mode in ('priority','monsoon'):
        mode = 'emergency'
    order = orders.get(mode,('fixed_saved','mobile_saved','fixed_use','mobile_use'))
    order += ('fixed_base','mobile_base','fixed_use','mobile_use')
    order = tuple(dict.fromkeys(order))
    return proof,[proof[key] for key in order if key in proof][:4]


def build(fields,question):
    from clicomap.assistant.conversation_models import _envelope, _input, _metric

    work = assess(fields)
    proof,shown = _proof(fields,work)
    mode = fields['mode']
    sources = [DESIGN,STATS]
    tables = {}
    if '진주시' in fields.get('place',''):
        sources.append(CITY)
        tables['진주처리시설 전체 운영 · 공개 실적'] = [
            {'지표':'시설 설계 처리량','값':190000,'단위':'톤/일'},
            {'지표':'2025년 평균 처리량','값':153174,'단위':'톤/일'},
            {'지표':'2026년 1~6월 평균 처리량','값':145487,'단위':'톤/일'},
        ]
    inputs = []
    for key,label in (('place','대상 지역'),('period','비교 기간'),('species','직접배출 물질')):
        if key in fields:
            inputs.append(_input(label,fields[key],basis='사용자 입력'))
    for key,(label,unit,*_) in COMMON.items():
        if key in fields:
            basis = '시설 계약·구매 기록 · 장비 가동량 산정에서 제외' if key=='purchased' else '사용자 입력'
            inputs.append(_input(label,fields[key],unit,basis=basis))
    if fields.get('same_duty'):
        inputs.append(_input('동일 배수 서비스','확인',basis='사용자 확인'))
    if fields.get('criteria_met'):
        inputs.append(_input('정전 가동 집계 조건','유량·전양정·기동·지속',basis='사용자 확인'))
    for arm,label in ARMS.items():
        for key,(name,unit,*_) in SPECS.items():
            if arm+'_'+key in fields:
                inputs.append(_input(label+' '+name,fields[arm+'_'+key],unit,basis='사용자 입력'))
        if fields.get(arm+'_electric'):
            inputs.append(_input(label+' 교체 후 연소','0',basis='운전 조건 · 비연소 전동식'))
        if ref:=work['rows'][arm]['reference']:
            inputs.append(_input(label+' '+fields['species']+' 참고계수',ref['g_per_l'],'g/L',
                                 basis='AP-42 표 3.3-1 · D등급 · 국내 총발열량 환산',source=EPA['url']))
    if any(row['reference'] for row in work['rows'].values()):
        sources.extend((EPA,HEAT_VALUE))
    if mode=='power' or work['power'] is not None:
        sources.append(DOE)
        if fields.get('fresh_water') and 'density' not in fields:
            inputs.append(_input('참고 유체 밀도',1000,'kg/m³',basis='물과 비슷한 밀도 가정'))
    tables['장비별 운전·감축·정전 제약'] = [
        {'교체안':ARMS[arm], '기존 사용(L)':row['used']['value'] if row['used'] else None,
         '사용량 근거':row['used']['basis'] if row['used'] else '장비 입력 필요',
         '기존 직접배출(kg)':row['base'], '교체 후 직접배출(kg)':row['after'],
         '직접 감축(kg)':row['saved'] if work['comparable'] else None,
         '정전 가동 확인(대)':row['available'],
         '정전 제약':('충족' if row['eligible'] else '미달') if row['eligible'] is not None else '별도 확인',
         '추가 비용(원/kg)':work['costs'].get(arm)} for arm,row in work['rows'].items()
    ]
    tables['대입식 원장'] = [{k:item[k] for k in ('label','expression','value','unit')} for item in proof.values()]
    message = GUIDE[mode]
    if mode=='power' and work['power'] is not None:
        power = work['power']
        message = f"입력한 유량과 전양정에서 필요한 수동력은 {n(power['fluid'])}kW입니다."
        if power['electrical'] is not None:
            message += f" 전동기 입력전력은 {n(power['electrical'])}kW입니다."
        if power['energy'] is not None:
            message += f" 입력한 운전시간에는 {n(power['energy'])}kWh를 사용합니다."
    elif mode!='fuel' and work['rank_ready']:
        if work['winners']:
            names = '·'.join(ARMS[arm] for arm in work['winners'])
            lead = work['rows'][work['winners'][0]]['saved']
            message = f"{fields['period']}에 {names} 교체안의 직접 {fields['species']} 감축이 가장 큽니다({n(lead)}kg)."
            if 'reserve' in fields:
                message += ' 정전 가동 조건을 충족하는 안 중에서 비교했습니다.'
        elif not work['allowed']:
            message = f"정전 중 {n(fields['reserve'])}대 조건을 충족하는 교체안이 없습니다."
        else:
            message = f"해당 기간의 조건을 충족하는 대안 중 직접 {fields['species']} 감축이 양수인 안이 없습니다."
    elif mode=='fuel' and any(row['used'] for row in work['rows'].values()):
        message = ' · '.join(f"{ARMS[arm]} {n(row['used']['value'])}L ({row['used']['basis']})"
                             for arm,row in work['rows'].items() if row['used'])+'를 확인했습니다.'
    elif mode=='fuel' and 'purchased' in fields:
        message = f"시설 전체 연료 구매량 {n(fields['purchased'])}L를 기록했습니다. 장비별 실사용량은 별도로 확인합니다."
    if mode=='emergency' and any(row['eligible'] is not None for row in work['rows'].values()):
        message += ' ' + ' · '.join(f"{ARMS[arm]} 교체안 {'충족' if row['eligible'] else '미달'}"
                                   for arm,row in work['rows'].items() if row['eligible'] is not None)+'.'
    if (prior:=fields.get('previous_period')) and prior.get('reserve')==fields.get('reserve'):
        previous = assess(prior)
        if previous['rank_ready'] and work['rank_ready']:
            tables['기간별 우선순위 대조'] = [
                {'기간':period,'고정식 감축(kg)':result['rows']['fixed']['saved'],
                 '이동식 감축(kg)':result['rows']['mobile']['saved'],
                 '감축 우선 대안':'·'.join(ARMS[arm] for arm in result['winners']) or '해당 없음'}
                for period,result in ((prior['period'],previous),(fields['period'],work))
            ]
            if previous['winners'] and work['winners'] and previous['winners']!=work['winners']:
                names = '·'.join(ARMS[arm] for arm in previous['winners'])
                message += f" 앞서 비교한 {prior['period']}의 우선 대안은 {names}이었습니다."
    notes = [
        '처리시설 전체 공개량을 개별 장비 운전량에 배분하지 않습니다. 장비별 운전 범위와 같은 기간에 제출한 연료를 사용합니다.',
        '정전 가동 대수는 입력한 유량·전양정·기동·지속 조건을 충족한 대수입니다. 현장 정전 시험과 공용 전원·배관 고장 검토가 필요합니다.',
        '직접 배출은 장비의 현장 연소입니다. 전력 사용과 발전 배출, 대기농도는 이 값에 합치지 않습니다.',
    ]
    method = '장비별 연료 수지 → 동일 배수 서비스의 직접배출 → 정전 제약을 충족한 대안 비교'
    metrics = [_metric(row['label'],row['value'],row['unit']) for row in shown]
    document = dict(work=work,shown=shown,method=method,scope_pending=not metrics,source_snapshot={'sources':sources})
    return _envelope(KIND,TITLE,message,metrics,[],inputs,document,notes,
                     adapter_request=dict(fields=fields,question=question),tables=tables)


def validate_result(result):
    if build(**result['adapter_request'])!=result:
        raise ValueError('하수 펌프 교체 입력과 계산 기록이 일치하지 않습니다.')
    return result


def columns(result):
    shown = result['document']['shown']
    fields = result['adapter_request']['fields']
    mode = fields['mode']
    is_power = mode=='power'
    if is_power and shown and (power:=result['document']['work']['power']):
        density = n(power['density'])+' kg/m³'
        if 'density' not in fields:
            density += ' (물 참고값)'
        applied = [f"유량 {n(fields['flow'])} m³/h · 전양정 {n(fields['head'])} m · 밀도 {density}"]
        if power['electrical'] is not None:
            applied.append(f"수동력 {n(power['fluid'])} kW · 종합효율 {n(fields['eff'])}%")
        if power['energy'] is not None:
            applied.append(f"입력전력 {n(power['electrical'])} kW · 운전시간 {n(fields['hours'])} h")
        return ([EquationValue(row['label'],value) for row,value in zip(shown,applied,strict=True)],
                [EquationValue(row['label'],row['expression']) for row in shown],
                [EquationValue(row['label'],n(row['value'])+' '+row['unit']) for row in shown])
    power_labels = {COMMON[key][0] for key in ('flow','head','eff','density','hours')}|{'참고 유체 밀도','대상 지역'}
    values = {}
    for row in result['inputs']:
        name = row['label']
        group = next((label for label in ARMS.values() if name.startswith(label+' ')),'공통 조건')
        tail = name.removeprefix(group+' ')
        value = n(row['value']) if isinstance(row['value'],(int,float)) else row['value']
        suffix = ' · 공개 참고' if 'AP-42' in row.get('basis','') else ''
        if name!='시설 전체 계약·구매량' and (not is_power or name in power_labels):
            values.setdefault(group,[]).append(' '.join(filter(None,(tail,str(value),row.get('unit',''))))+suffix)
    return ([EquationValue(key,' · '.join(rows)) for key,rows in values.items()] or
            [EquationValue('평가 대상',TITLE)],
            [EquationValue(row['label'],row['expression']) for row in shown] or
            [EquationValue('수치 계산 보류',GUIDE[mode])],
            [EquationValue(row['label'],n(row['value'])+' '+row['unit']) for row in shown] or
            [EquationValue('검토 상태','계산 조건 확인 중')])
