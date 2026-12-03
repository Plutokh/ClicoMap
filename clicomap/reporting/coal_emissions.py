"""Separate coal-transfer dust, stack mass and a wind-direction screen."""

from math import isfinite

from clicomap.assistant.stack_measurements import FIELDS as STACK_FIELDS, field_unit, flow_per_hour
from clicomap.assistant.stack_mass_question import build as build_stack

from clicomap.planning.power_dispatch import INTENT as DISPATCH
from clicomap.planning.power_operation import INTENT as OPERATION
from clicomap.planning.power_replacement import INTENT as REPLACEMENT

from . import power_dispatch, power_maintenance, power_operation, power_replacement, power_stack_history
from .shore_cost_boundary import format_value as n
from .worked_model import EquationValue


KIND = 'coal_emissions'
FACILITIES = {'blue':'삼척블루파워',**{site:info[0] for site,info in power_stack_history.FACILITIES.items()},'scenario':'가상 시설'}
TRANSFER = {'open':'노출 낙하 이송','enclosed':'밀폐 하역'}
POLLUTANTS = ('PM10','PM2.5','총먼지')
MODES = {'compare':'석탄 하역 비산먼지와 굴뚝 배출 비교','wind':'하역장에서 주거지로 부는 방향',
         'observations':'하역·굴뚝과 주거지 관측의 대조','metric':'하역과 굴뚝의 공통 비교 지표'}
SIZES = {'PM10':.35,'PM2.5':.053}
SECTOR = 22.5
SIDES = {'before':'기준','after':'대안'}
SPECS = {
    **{f'handling_{side}_{key}':(f'하역 {label} {name}',unit,cap)
       for side,label in SIDES.items() for key,name,unit,cap in
       (('mass','먼지 배출량','kg',1e12),('tonnes','이송량','톤',1e10))},
    **{f'stack_{side}_mass':(f'굴뚝 {label} 먼지 배출량','kg',1e12) for side,label in SIDES.items()},
    **{f'{side}_{key}':(f'굴뚝 {label} {name}',unit,cap)
       for side,label in SIDES.items() for key,(name,_,unit,cap) in STACK_FIELDS.items()},
    'speed':('하역 지점 평균 풍속','m/s',100), 'moisture':('석탄 수분','%',100),
    'silt':('석탄 미세분 함량','%',100),
    'wind_from':('바람이 불어오는 방위','도',360),
    'receptor_bearing':('하역장에서 주거지로 향하는 방위','도',360),
    'receptor_speed':('주거지 검토 시간의 풍속','m/s',100),
}
PROCEDURE = ('하역량·작업 상태, 호기별 굴뚝 농도·유량·가동, 풍향·풍속·강수와 주거지 및 배경 측정소 PM을 한국 표준시의 같은 시간대에 맞춥니다. '
             '지점별 배경을 대조하고 비슷한 기상에서 하역만 변경, 발전만 변경, 둘 다 변경, 둘 다 유지한 시간을 비교합니다. '
             '두 작업이 항상 같이 변했다면 한 달 자료만으로 각 효과를 분리하기 어렵습니다.')
WIND_LIMIT = ('동풍은 동쪽에서 서쪽으로 붑니다. 하역장 기준 주거지의 방향과 맞는 시간을 추리는 데 사용합니다. '
              '농도 변화를 계산하려면 배출원 위치·높이, 시간별 배출과 풍속·혼합고·지형, 배경 관측 또는 배출원별 확산 결과가 필요합니다.')
PERIOD = '하역과 굴뚝을 같은 평가 기간으로 맞췄습니다'
STACK_BASIS = '굴뚝 농도와 유량의 온도·압력·수분·산소 기준이 같습니다'
TOTAL_BASIS = '하역과 굴뚝의 총먼지 채취 및 보고 기준이 같습니다'
SOURCES = (
    {'title':'미국 EPA AP-42 §13.2.4 · 노출 낙하 이송의 먼지 배출계수',
     'url':'https://www.epa.gov/sites/default/files/2020-10/documents/13.2.4_aggregate_handling_and_storage_piles.pdf'},
    {'title':'한국환경공단 CleanSYS · 굴뚝 농도와 유량 측정 범위',
     'url':'https://www.keco.or.kr/web/lay1/S1T166C1021/contents.do'},
    {'title':'미국 EPA 대기확산 · 지표 및 고가 배출원',
     'url':'https://www.epa.gov/scram/air-quality-dispersion-modeling-preferred-and-recommended-models'},
)
LOCAL = (
    {'title':'삼척블루파워 · 밀폐 하역·이송·저장 및 굴뚝 방지설비','url':'https://www.scpower.kr/env_facility'},
    {'title':'한국남부발전 · 삼척빛드림본부 설비와 위치','url':'https://www.kospo.co.kr/kospo/620/subview.do'},
)


def _work(fields):
    for key,(label,_,cap) in SPECS.items():
        if key not in fields:
            continue
        raw = fields[key]
        if type(raw) not in (int,float) or not isfinite(raw) or not 0<=raw<=cap:
            raise ValueError(f'{label}의 값과 단위를 확인해 주세요.')
    rows = []

    def add(source,label,expression,value,unit,basis):
        rows.append(dict(source=source,label=label,expression=expression,value=value,unit=unit,basis=basis))

    handling = fields.get('handling_pm')
    stack = fields.get('stack_pm')
    for code,title,pm in (('handling','하역',handling),('stack','굴뚝',stack)):
        keys = [f'{code}_{side}_mass' for side in SIDES]
        if pm in POLLUTANTS and all(key in fields for key in keys):
            before,after = (fields[key] for key in keys)
            add(code,f'{title} {pm} 배출 변화',f'{n(before)} − {n(after)}',before-after,'kg',
                '사용자 입력 배출량 · 기준−대안 · 양수는 감축')
    if (handling in SIZES and fields.get('transfer')=='open' and fields.get('facility')!='blue'
            and not any(row['source']=='handling' for row in rows)
            and all(key in fields for key in ('handling_before_tonnes','handling_after_tonnes','speed','moisture'))):
        wind,moisture = (fields[key] for key in ('speed','moisture'))
        if .6<=wind<=6.7 and .25<=moisture<=4.8:
            factor = SIZES[handling]*.0016*(wind/2.2)**1.3/(moisture/2)**1.4
            before,after = (fields[f'handling_{side}_tonnes'] for side in SIDES)
            basis = 'AP-42 전용 · 같은 풍속·수분 · 양수는 감축'
            if fields.get('silt') is None or not .44<=fields['silt']<=19:
                basis += ' · 미세분 시험범위 확인 필요'
            add('handling',f'하역 {handling} 배출 변화',
                f'({n(before)} − {n(after)}) × [{SIZES[handling]:g} × 0.0016 × ({n(wind)}/2.2)^1.3 ÷ ({n(moisture)}/2)^1.4]',
                (before-after)*factor,'kg',basis)
    stack_keys = tuple(f'{side}_{key}' for side in SIDES for key in STACK_FIELDS)
    if (stack in POLLUTANTS and fields.get('stack_basis') and not any(row['source']=='stack' for row in rows)
            and all(key in fields for key in stack_keys)):
        stack_fields = {key:fields[key] for key in fields if key in stack_keys or any(
            key==name+suffix for name in stack_keys for suffix in ('_unit','_oxygen'))}
        stack_fields.update(pollutant='입경 미지정 먼지' if stack=='총먼지' else stack,matched_basis=True)
        computed = build_stack(stack_fields,'굴뚝 기준·대안 동일 측정 기준')['tables']['계산식에 사용한 전후 값']
        a,b = (row['배출량_kg'] for row in computed)
        formulas = [f"{n(row['농도_mg_m3'])} × {n(row['유량_m3_h'])} × {n(row['가동시간_h'])}" for row in computed]
        add('stack',f'굴뚝 {stack} 배출 변화',f'({formulas[0]} − {formulas[1]}) ÷ 1,000,000',a-b,'kg',
            '동일 측정 기준으로 확인한 기간별 대표 농도·유량·시간 · 양수는 감축')
    if len(rows)==2 and stack==handling and fields.get('same_period') and (handling!='총먼지' or fields.get('same_total')):
        by_source = {row['source']:row for row in rows}
        one,two = (by_source[key] for key in ('handling','stack'))
        add('compare',f'하역−굴뚝 {handling} 감축 차이',f"{n(one['value'])} − {n(two['value'])}",
            one['value']-two['value'],'kg','같은 입경·기간의 직접 배출량 차이 · 양수는 하역 감축이 더 큼')
    if all(key in fields for key in ('wind_from','receptor_bearing')) and fields.get('receptor_speed')!=0:
        wind,receptor = (fields[key]%360 for key in ('wind_from','receptor_bearing'))
        to = (wind+180)%360
        difference = abs((to-receptor+180)%360-180)
        label = '하풍 검토 구간' if difference<=SECTOR else '하풍 검토 구간 밖'
        add('wind','주거지 방향과 바람 진행 방향 차이',f'각도차 [({n(wind)} + 180) mod 360, {n(receptor)}]',
            difference,'도',f'{label} · 입력 방위 ±{SECTOR:g}°의 방향 선별')
    return [row for row in rows if (row['source']=='wind')==(fields['intent']=='wind')]


def missing(fields,rows):
    mode = fields['intent']
    if mode=='wind':
        if 'receptor_bearing' not in fields:
            return ('receptor_bearing',),'아파트가 하역장 기준 어느 쪽인지 알려주세요. “주거지 방향 서쪽”이나 “주거지 방위 270도”처럼 답할 수 있습니다.'
        if 'wind_from' not in fields:
            return ('wind_from',),'검토할 바람은 어디에서 불어오나요? “동풍”이나 풍향 90도처럼 알려주세요.'
        if fields.get('receptor_speed')==0:
            return ('receptor_speed',),'풍속이 0m/s인 구간은 방향을 선별하기 어렵습니다. 다른 관측 시간의 바람을 알려주세요.'
        return (), ''
    if mode=='observations':
        return (), ''
    by_source = {row['source'] for row in rows}
    if mode=='compare' and 'facility' not in fields and not by_source:
        return ('facility',),'어느 시설의 하역과 굴뚝 자료인가요? 삼척블루파워, 삼척빛드림본부 또는 가상 시설을 구분합니다.'
    for code,title in (('handling','하역'),('stack','굴뚝')):
        if code in by_source:
            continue
        if code+'_pm' not in fields:
            return (code+'_pm',),f'{title} 자료의 먼지는 PM10, PM2.5, 총먼지 중 어느 기준인가요?'
        if code=='handling' and fields.get('transfer')=='open' and fields.get('facility')!='blue':
            if fields[code+'_pm']=='총먼지':
                return ('handling_before_mass','handling_after_mass'),'총먼지 비교에는 현장과 동일한 측정 기준의 하역 전후 배출량(kg)이 필요합니다.'
            if 'speed' in fields and not .6<=fields['speed']<=6.7 or 'moisture' in fields and not .25<=fields['moisture']<=4.8:
                return ('handling_before_mass','handling_after_mass'), '풍속 또는 수분이 AP-42 시험범위를 벗어납니다. 해당 조건에서 확인한 하역 전후 질량을 kg으로 알려주세요.'
            keys = tuple(key for key in ('handling_before_tonnes','handling_after_tonnes','speed','moisture') if key not in fields)
        elif code=='stack' and any(key.endswith('_concentration') or key.endswith('_flow') for key in fields):
            keys = tuple(f'{side}_{key}' for side in SIDES for key in STACK_FIELDS if f'{side}_{key}' not in fields)
            if not keys:
                return ('stack_basis',),'굴뚝 기준·대안 자료의 농도와 유량이 같은 온도·압력·수분·산소 기준인지 확인해 주세요.'
        else:
            keys = tuple(f'{code}_{side}_mass' for side in SIDES if f'{code}_{side}_mass' not in fields)
        if keys:
            return keys, ' · '.join(f'{SPECS[key][0]}({SPECS[key][1]})' for key in keys)+'을 알려주세요.'
    if fields.get('stack_pm')==fields.get('handling_pm') and not fields.get('same_period'):
        return ('same_period',),'같은 입경입니다. 하역과 굴뚝 값의 평가기간도 같은지 확인해 주세요.'
    if fields.get('stack_pm')==fields.get('handling_pm')=='총먼지' and not fields.get('same_total'):
        return ('same_total',),'두 총먼지 값의 채취·보고 기준도 같나요? 이름은 같아도 측정 범위가 다를 수 있습니다.'
    return (), ''


def build(fields,question):
    from clicomap.assistant.conversation_models import _envelope, _input, _metric

    mode = fields['intent']
    if mode==OPERATION:
        return power_operation.build(fields,question)
    if mode==REPLACEMENT:
        return power_replacement.build(fields,question)
    if mode==DISPATCH:
        return power_dispatch.build(fields,question)
    if mode==power_maintenance.INTENT:
        return power_maintenance.build(fields,question)
    if mode==power_stack_history.INTENT:
        return power_stack_history.build(fields,question)
    rows = _work(fields)
    pending = missing(fields,rows)[1]
    limits = ['하역에서는 이송·낙하에 따른 지표 가까이의 비산먼지를 검토합니다. 굴뚝에서는 연소 후 집진기를 통과한 먼지와 SO₂·NOx를 분리합니다.',
              '하역이 다른 시간이나 선석으로 옮겨지면 전체 평가창에 옮겨진 작업을 포함합니다. 굴뚝은 발전 출력 비율을 먼지 감축률로 전용하지 않습니다.',
              '총먼지와 입경별 PM을 직접 순위화하지 않습니다. 같은 PM 입경·기간의 기준−대안 kg을 비교할 수 있습니다. 입경별 값끼리 중복 합산하지 않습니다.']
    if mode=='wind' or any(row['source']=='wind' for row in rows):
        limits.append(WIND_LIMIT)
    local = []
    if '삼척시' in fields.get('region','') or fields.get('facility') in ('blue','light'):
        local = list(LOCAL)
        limits.append('삼척블루파워는 밀폐 하역·이송·저장을 공시합니다. 삼척빛드림본부는 별도 사업장입니다. 노출 낙하 식을 해당 현장에 자동 적용하지 않습니다.')
    summary = ' · '.join(f"{row['label']} {n(row['value'])}{row['unit']}" for row in rows)
    if mode=='compare' and not rows:
        summary = limits[0]+(' '+limits[-1] if local else '')
    elif mode=='wind':
        wind = next((row for row in rows if row['source']=='wind'),None)
        summary = (summary+' · '+wind['basis'].split(' · ')[0]+'. ' if wind else '')+WIND_LIMIT
    elif mode=='observations':
        summary = PROCEDURE
    elif mode=='metric':
        summary = ('같은 입경·평가기간의 직접 감축량(kg)을 공통 지표로 쓰세요. '
                   '총먼지와 PM10·PM2.5는 같은 표의 서로 다른 행에 표시합니다. '+summary).strip()
    if fields.get('handling_pm') and fields.get('stack_pm') and fields['handling_pm']!=fields['stack_pm']:
        summary += ' · 두 값의 입경이 달라 더 큰 감축 대안은 판정하지 않습니다.'
    if difference:=next((row['value'] for row in rows if row['source']=='compare'),None):
        summary += f'. 이 조건에서는 {"하역" if difference>0 else "굴뚝"} 감축량이 {n(abs(difference))}kg 더 큽니다.'
    inputs = []
    for key,label,values in (('region','검토 지역',{}),('facility','자료의 사업장',FACILITIES),
                             ('transfer','하역 방식',TRANSFER),('handling_pm','하역 입경',{}),('stack_pm','굴뚝 입경',{})):
        if key in fields:
            inputs.append(_input(label,values.get(fields[key],fields[key])))
    for key,(label,unit,_) in SPECS.items():
        if key in fields:
            inputs.append(_input(label,fields[key],fields.get(key+'_unit',unit)))
    for key,label in (('same_period','공통 평가기간'),('same_total','공통 총먼지 채취 기준'),('stack_basis','굴뚝 환산 기준')):
        if fields.get(key):
            inputs.append(_input(label,'같다고 확인','','사용자 확인'))
    metrics = [_metric(row['label'],row['value'],row['unit'],row['basis']) for row in rows]
    document = dict(method=MODES[mode],rows=rows,source_snapshot={'sources':[*SOURCES,*local]})
    if not rows:
        document['scope_pending'] = pending or MODES[mode]
    tables = {'대입과 검산': [{'항목':r['label'],'대입식':r['expression'],'값':r['value'],'단위':r['unit'],'범위':r['basis']}
                         for r in rows]} if rows else {}
    if mode in ('wind','observations'):
        tables['관측 대조 기준'] = [{'검토':'시각·입경·관측소','방법':PROCEDURE}]
    return _envelope(KIND,MODES[mode],summary or MODES[mode],metrics,[],inputs,document,limits,
                     adapter_request={'fields':fields,'question':question},tables=tables)


def validate_result(result):
    request = result['adapter_request']
    if build(request['fields'],request['question'])!=result:
        raise ValueError('하역과 굴뚝의 기록이 저장 입력과 일치하지 않습니다.')
    return result


def current_columns(result,record):
    """Select the same primary proof for the model tab and the replay audit."""
    mode = result['adapter_request']['fields']['intent']
    module = {OPERATION:power_operation,DISPATCH:power_dispatch,REPLACEMENT:power_replacement,
              power_stack_history.INTENT:power_stack_history}.get(mode)
    return module.summary_columns(result,record) if module else record


def columns(result):
    fields = result['adapter_request']['fields']
    if fields['intent']==OPERATION:
        return power_operation.columns(result)
    if fields['intent']==REPLACEMENT:
        return power_replacement.columns(result)
    if fields['intent']==DISPATCH:
        return power_dispatch.columns(result)
    if fields['intent']==power_maintenance.INTENT:
        return power_maintenance.columns(result)
    if fields['intent']==power_stack_history.INTENT:
        return power_stack_history.columns(result)
    rows = result['document']['rows']
    handled = {row['source']:row['basis'] for row in rows}
    handling_mass = ('handling_before_mass','handling_after_mass')
    stack_mass = ('stack_before_mass','stack_after_mass')
    groups = (
        handling_mass if handled.get('handling','').startswith('사용자 입력') else
        (*(() if 'handling' in handled else handling_mass),'handling_before_tonnes','handling_after_tonnes','speed','moisture'),
        stack_mass if handled.get('stack','').startswith('사용자 입력') else
        (*(() if 'stack' in handled else stack_mass),*(key for key in SPECS if key.startswith(('before_','after_')))),
        ('wind_from','receptor_bearing','receptor_speed'),
    )
    inputs = []
    for index,group in enumerate(groups):
        if (fields['intent']=='wind')!=(index==2):
            continue
        applied = []
        for key in group:
            if key not in fields:
                continue
            unit = field_unit(fields,key) if key.startswith(('before_','after_')) else SPECS[key][1]
            value = fields[key]
            rendered = n(value)+unit
            if key.endswith('_flow') and unit.endswith('/min'):
                hourly,h_unit = flow_per_hour(value,unit)
                rendered += f' × 60 → {n(hourly)}{h_unit}'
            applied.append(rendered)
        suffix = fields.get(('handling_pm','stack_pm','wind_from')[index]) if index<2 else ''
        if applied:
            inputs.append(EquationValue(('하역','굴뚝','기상·수용점')[index]+(' · '+suffix if suffix else ''),' · '.join(applied)))
    if rows:
        formulas = [EquationValue(row['label'],f"{row['expression']} = {n(row['value'])} {row['unit']}") for row in rows]
        outputs = [EquationValue(row['label'],f"{n(row['value'])} {row['unit']}"+
                   (' · '+row['basis'].split(' · ')[0] if row['source']=='wind' else '')) for row in rows]
        return inputs,formulas,outputs
    prompt = missing(fields,rows)[1]
    guide = PROCEDURE if fields['intent']=='observations' else result['summary']
    return (inputs or [EquationValue('검토 지역·범위',fields.get('region',MODES[fields['intent']]))],
            [EquationValue('계산 범위',guide)],
            [EquationValue('추가 입력',prompt or '공통 자료를 확보한 뒤 수치 비교')])
