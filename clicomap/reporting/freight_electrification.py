"""Use the same worked figures in analysis, exports and the calculation record."""

from decimal import Decimal

from clicomap.data_access.shore_grid_reference import references
from clicomap.planning.freight_electrification import ARMS, CAPSS, GATE_COUNTS, KTDB, LOSS_2025, PORT, SPECS, SURVEY, TS, assess
from .shore_cost_boundary import format_value as n
from .worked_model import EquationValue


KIND = 'freight_electrification'
TITLE = '항만 화물차 전기차 전환 비교'
METHOD = '같은 운행 서비스를 기준으로 차량군별 연 주행거리, 직접 NOx 감축, 발전 간접 배출을 계산합니다. 충전으로 줄어드는 운행은 별도로 집계합니다.'
EVIDENCE = '등록 통계는 등록지·차종별 대수, 게이트 표본은 특정 항만에서 조사한 반입·반출 기록입니다. 두 자료를 맞추려면 같은 차량 유형과 기간을 기준으로 차량별 게이트 통과와 운행 기록을 연결해야 합니다.'


def _literal(value):
    number = f'{Decimal(str(value)):,f}'
    return number.rstrip('0').rstrip('.') if '.' in number else number


def _proof(fields, work):
    rows = {}

    def add(key,label,value,unit,expression,basis='입력한 운행 조건',*,approx=False):
        sign = '≈' if approx or value!=round(value,6) else '='
        rows[key] = dict(label=label,value=value,unit=unit,expression=f'{expression} {sign} {n(value)} {unit}',basis=basis)

    if fields['view']=='evidence':
        if fields.get('place')=='경기도 평택시':
            for direction,(regional,total) in GATE_COUNTS.items():
                add(direction,f'평택항 {direction} 표본의 경기 기종점 비중',round(100*regional/total,1),'%',
                    f'100 × {regional:,} ÷ {total:,}',SURVEY,approx=True)
            totals = [total for _,total in GATE_COUNTS.values()]
            add('sample','평택항 기종점 표의 조사 건수',sum(totals),'건',' + '.join(f'{total:,}' for total in totals),SURVEY)
        return rows, list(rows.values())

    road_formula = grid_formula = None
    if (road:=work['road']) and work['reference_factor'] is not None:
        road_formula = f"{_literal(road['coefficient'])} × {_literal(fields['speed'])}^({_literal(road['exponent'])})"
        add('road','선택한 CAPSS 직접 NOx 참고계수',work['reference_factor'],'g/km',
            road_formula,'차종·연식 선택과 입력 평균차속',approx=True)
    if work['grid'] is not None and 'grid' not in fields:
        generation = work['power']['generation_g_kwh'] if work['power'] else fields['generation']
        grid_formula = f"{_literal(generation)} ÷ (1 − {_literal(work['loss_pct'])}%)"
        add('grid','충전 소비단 NOx 참고계수',work['grid'],'g/kWh',grid_formula,'발전 원단위와 송배전 손실률 적용',approx=True)
    for key,label in ARMS.items():
        arm = work['arms'][key]
        if arm['operating'] is not None:
            add(key+'_operating',label+' 연간 차량 운행일 합계',arm['operating'],'대·일/년',
                f"{n(arm['count'])} × {n(fields['days'])}")
        if arm['distance'] is not None:
            add(key+'_distance',label+' 연간 대체 주행거리',arm['distance'],'km/년',
                f"{n(arm['count'])} × {n(fields['days'])} × {_literal(arm['km'])}")
        if arm['direct'] is not None:
            factor = f'({road_formula})' if road_formula and key+'_nox' not in fields else _literal(arm['factor'])
            add(key+'_direct',label+' 차량 직접 NOx 감축',arm['direct'],'kg/년',
                f"{_literal(arm['distance'])} × {factor} ÷ 1,000",'같은 거리를 배터리 전기차로 운행')
        if arm['kwh'] is not None:
            add(key+'_kwh',label+' 충전 전력량',arm['kwh'],'kWh/년',f"{_literal(arm['distance'])} × {_literal(fields['electricity'])}")
        if arm['upstream'] is not None:
            factor = f'({grid_formula})' if grid_formula else _literal(work['grid'])
            add(key+'_upstream',label+' 발전 간접 NOx 추가',arm['upstream'],'kg/년',
                f"{_literal(arm['kwh'])} × {factor} ÷ 1,000",'충전기 입력 전력 × 소비단 계수')
        if arm['net'] is not None:
            add(key+'_net',label+' NOx 질량 순감축',arm['net'],'kg/년',f"{n(arm['direct'])} − {n(arm['upstream'])}",approx=True)
        if arm['gross_loss'] is not None:
            add(key+'_gross',label+' 충전 대기에 따른 운행 감소',arm['gross_loss'],'회/년',
                f"{n(arm['count'])} × {n(fields['days'])} × {n(fields['lost_trips'])}",'대체 배차 반영 전')
        if arm['unserved'] is not None:
            add(key+'_unserved',label+' 보충 후 미충족 운행',arm['unserved'],'회/년',
                f"{n(arm['gross_loss'])} × (1 − {n(fields['restored_pct'])}%)",'다른 배차 또는 시간대로 보충한 운행 반영')
        if arm['lost_tonnes'] is not None:
            add(key+'_tonnes',label+' 미충족 화물량',arm['lost_tonnes'],'t/년',
                f"{n(arm['unserved'])} × {n(fields['trip_tonnes'])}",'미충족 회차의 평균 운송량 가정')
    full,priority = work['arms'].values()
    if full['direct'] and priority['direct'] is not None:
        add('capture','장거리 우선안의 전체안 대비 직접 감축',100*priority['direct']/full['direct'],'%',
            f"100 × {n(priority['direct'])} ÷ {n(full['direct'])}")
    if full['distance'] and priority['distance'] is not None and priority['count']:
        add('gain','장거리 우선군의 전환 1대당 주행 대체 배율',priority['km']/full['km'],'배',
            f"{n(priority['km'])} ÷ {n(full['km'])}",'비슷한 가동일에서 평균 차량을 골랐을 때와 비교')
    preferred = {
        'compare': ('full_direct','priority_direct','capture','road','gain','full_distance','priority_distance','full_operating','priority_operating'),
        'emissions': ('priority_direct','priority_upstream','priority_net','road','full_direct','full_upstream','full_net','grid',
                      'full_distance','priority_distance','full_operating','priority_operating'),
        'logistics': ('full_tonnes','priority_tonnes','full_unserved','priority_unserved','full_gross','priority_gross'),
    }[fields['view']]
    return rows, [rows[key] for key in preferred if key in rows][:4]


def build(fields, question, *, power_reference=None):
    from clicomap.assistant.conversation_models import _envelope, _input, _metric

    if power_reference is None and fields.get('grid_plant') and fields.get('grid') is None and 'generation' not in fields:
        try:
            power_reference=references().get(fields['grid_plant'])
        except (OSError, ValueError) as error:
            raise ValueError('공표 발전 자료를 확인할 수 없습니다. 충전 소비단의 NOx 계수가 있다면 입력해 주세요.') from error
    work = assess(fields,power_reference=power_reference)
    view = fields['view']
    place = fields.get('place')
    inputs = [_input('대상 지역',place)] if place else []
    inputs.extend(_input(label,fields[key],unit) for key,(label,unit,_) in SPECS.items() if key in fields)
    sources = [CAPSS]
    if view=='evidence':
        sources = [TS]
    if place=='경기도 평택시':
        sources.extend((KTDB,PORT))
        if view=='evidence':
            inputs.append(_input('현장 조사 범위',SURVEY,basis='항만별 일정 차이 있음 · 전국 조사 기간',source=KTDB['url']))
            for direction,(regional,total) in GATE_COUNTS.items():
                inputs.append(_input(direction+' 표본 전체·경기',f'{total:,}건 · {regional:,}건',basis='표 2-12',source=KTDB['url']))
    if road:=work['road']:
        inputs.append(_input('공개 직접배출 참고식',f"2015년 이후 경유 {road['category']} · SCC {road['scc']} · 표 {road['table']}",
                             basis='거리 가중 현장 계수와 별도인 차종·속도 대용값',source=CAPSS['url']))
    if power:=work['power']:
        source = dict(title=power['title'],url=power['url'])
        sources.append(source)
        inputs.append(_input('선택 발전소의 발전단 NOx',power['generation_g_kwh'],'g/kWh',f"2025년 {power['plant']} 대용값",power['url']))
        if 'delivery_loss' not in fields:
            sources.append(dict(title=LOSS_2025['title'],url=LOSS_2025['url']))
            inputs.append(_input('공표 송배전 손실률',LOSS_2025['percent'],'%',LOSS_2025['title'],LOSS_2025['url']))
    rows,shown = _proof(fields,work)
    if view=='evidence':
        summary = EVIDENCE
        if shown:
            summary += ' 2022년 평택항 표본에서 경기 기종점 비중은 반입 68.6%, 반출 67.6%입니다.'
    elif shown:
        summary = ' · '.join(f"{r['label']} {n(r['value'])} {r['unit']}" for r in shown[:3])+'.'
        if view=='logistics' and not {'restored_pct','trip_tonnes'}<=fields.keys():
            summary += ' 화물량 영향은 대체 배차 비중과 미충족 운행 1회당 톤수를 입력하면 계산합니다.'
    else:
        summary = METHOD
    notes = [
        '전체 전환안과 장거리 우선안의 대수는 실제로 전환·투입된다고 놓은 시나리오입니다. 두 안에 같은 연간 운행일을 적용하고 장거리군은 전체 차량의 부분집합으로 봅니다.',
        '직접 NOx는 같은 운행거리의 배기관 배출 차이입니다. 충전 대기로 취소된 운행은 직접 감축에 더하지 않습니다. 운행 감소는 별도이며 대체차량 배출과 화물 지연 비용은 추가 자료가 필요합니다.',
        '발전 간접 배출은 충전기에서 소비한 전력으로 산정합니다. 발전소 선정 대용값은 전국 평균이나 한계발전 배출이 아니며 서로 다른 배출 위치를 농도·건강편익으로 바꾸지 않습니다.',
        '게이트 표본과 항만의 TEU·톤 처리량은 고유 차량 대수·차량별 연간 주행거리·장거리 상위군을 직접 관측하지 않습니다.',
    ]
    tables = {}
    if rows:
        tables['계산 상세'] = [{'지표':row['label'],'대입식':row['expression'],'근거':row['basis']} for row in rows.values()]
    if place=='경기도 평택시':
        tables['공개자료 범위'] = [
            {'자료':'KTDB 2022 해상화물 OD 본조사','단위':'반입·반출 조사 건','활용':'평택항 표본과 기종점, 적재·공차 범위 확인'},
            {'자료':'평택지방해양수산청 PORT-MIS','단위':'TEU 또는 톤','활용':'선박 관련 항만 물동량 범위 확인'},
            {'자료':'TS 검사 기반 주행거리','단위':'등록지·차종·용도별 주행거리','활용':'집계 기준과 해당 항만 운행일 자료 검토'},
        ]
    return _envelope(KIND,TITLE,summary,[_metric(r['label'],r['value'],r['unit'],r['basis']) for r in shown],[],inputs,
        dict(work=work,method=METHOD,proof=shown,scope_pending=not shown,source_snapshot={'sources':sources}),
        notes,adapter_request=dict(fields=fields,question=question),tables=tables)


def validate_result(result):
    power=result['document']['work']['power']
    if build(**result['adapter_request'],power_reference=power) != result:
        raise ValueError('화물차 전환에 사용한 값과 계산 기록이 일치하지 않습니다.')
    return result


def columns(result):
    fields = result['adapter_request']['fields']
    by_name = {row['label']:row for row in result['inputs']}
    groups = (
        ('대상과 연간 운행일',('대상 지역','full_count','priority_count','days')),
        ('운행 거리',('full_km','priority_km')),
        ('직접 배출 계수',('common_nox','full_nox','priority_nox','공개 직접배출 참고식','speed')),
        ('충전 전력과 발전',('electricity','grid','generation','delivery_loss','선택 발전소의 발전단 NOx','공표 송배전 손실률')),
        ('충전 대기와 대체 운행',('lost_trips','initial_trips','restored_pct','trip_tonnes')),
        ('조사 범위',('현장 조사 범위','반입 표본 전체·경기','반출 표본 전체·경기')),
    )
    inputs = []
    order = {'evidence':(0,5), 'logistics':(0,4), 'compare':(0,1,2), 'emissions':(0,1,2,3)}[fields['view']]
    for index in order:
        label,keys = groups[index]
        if fields['view']=='evidence' and index==0:
            label,keys = '대상 지역',('대상 지역',)
        values = []
        for key in keys:
            name = SPECS[key][0] if key in SPECS else key
            if row:=by_name.get(name):
                value = n(row['value']) if type(row['value']) in (int,float) else row['value']
                values.append(f"{name} {value} {row['unit']}".strip())
        if values:
            inputs.append(EquationValue(label, ' · '.join(values)))
    proof = result['document']['proof']
    return (inputs[:5] or [EquationValue('비교 대상',TITLE)],
            [EquationValue(r['label'],r['expression']) for r in proof] or [EquationValue('계산 구조',METHOD)],
            [EquationValue(r['label'],f"{n(r['value'])} {r['unit']}") for r in proof]
            or [EquationValue('검토 상태','계산 조건 확인 중' if fields['view']!='evidence' else EVIDENCE)])
