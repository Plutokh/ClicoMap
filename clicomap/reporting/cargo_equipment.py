"""Show terminal equipment inputs, substitutions, outcomes and source boundaries."""

from clicomap.planning.cargo_equipment import (
    ACTS, GRANT_CAP, GRANT_SHARE, LOAD_REFERENCE, SPECS, WORKLOAD_INPUTS, assess, missing, notice_for, workload_adjustments,
)

from .shore_cost_boundary import format_value as n
from .worked_model import EquationValue


KIND = 'cargo_equipment'
TITLE = '항만 하역장비 전동화·공회전'
EPA = dict(title='미국 EPA · 항만 배출목록 제6장, 표 6.4',url='https://nepis.epa.gov/Exe/ZyPURL.cgi?Dockey=P1014J1S.TXT')
BE = dict(title='롱비치항 전기 지게차 실증 · Christensen, §5.4.2',url='https://escholarship.org/uc/item/9j64c9qn')
BPA = dict(title='해양수산부 · 2026년 4월 부산항 전기 야드트랙터 도입',
           url='https://www.mof.go.kr/doc/ko/selectDoc.do?bbsSeq=10&docSeq=66186&menuSeq=971')
METHOD = '대상 장비의 연료와 공회전 원장을 나누고, 같은 물질의 배출·전력·공공지출을 비교합니다.'
NOTES = {
    'compare':'같은 부두·1년 기준의 후보입니다. 도입비와 첫해 공공 운영비의 합계를 쓰며 충전 전력량 요금과 전체 자원비용을 따로 확인합니다.',
    'workload':'선택한 경우 전동화 대상 지게차의 연료·전기 사용을 물동량에 비례시킵니다. 공회전 시간, 기본료, 설치비는 이 비례 가정에 포함하지 않습니다.',
    'fuel':'연료 구매는 재고를 조정하고 같은 기간·장비의 급유량에 대조합니다. 두 기간의 감축 검증에는 각각 같은 원장과 하역량·가동시간이 필요합니다.',
    'intensity':'같은 부두와 기간의 하역량으로 직접 배출을 나눕니다. 장비 두 대안의 감축이 부두 전체 기준 배출에 포함돼 있어야 합니다.',
    'grant':'부산항 국산 신규 전기 야드트랙터의 공고 조건으로 계산합니다. 지원 승인·실제 지급액과 충전설비 운영비는 별도입니다.',
}


def _name(actions):
    return ' + '.join(ACTS[key] for key in actions) or '미시행'


def build(fields,question,today):
    from clicomap.assistant.conversation_models import _envelope, _input, _metric

    mode = fields['mode']
    work = assess(fields,today)
    inputs = [_input(name,fields[key],unit,'사용자 제공 · 하역 감소 후 계량값' if key=='charger_after'
                     else '사용자 입력 · 동일 평가범위 확인') for key,(name,unit,_) in SPECS.items() if key in fields]
    sources = [EPA]
    metrics,summary,tables = [],[],{}
    species = fields.get('species','대상 물질')

    def metric(label,key,unit):
        if work.get(key) is not None:
            metrics.append(_metric(label,work[key],unit))

    if 'region' in fields:
        inputs.insert(0,_input('대상 지역',fields['region']))
    if mode=='grant':
        if notice := notice_for(fields,today):
            source = dict(title='부산항만공사 '+notice[2],url=notice[3])
            sources.append(source)
            if today>='2026-04-27':
                sources.append(BPA)
            inputs.extend([
                _input('장비 공공부담률',GRANT_SHARE*100,'%','공고의 해양수산부 25%·부산항만공사 25%',source['url']),
                _input('공공지원 상한',GRANT_CAP,'원/대','공고 상한 · 충전설비는 전액 민간 부담',source['url']),
            ])
            summary.append('해양수산부와 부산항만공사의 공공지원은 장비비의 50%, 대당 1억 5천만원까지입니다.')
            closing = ' 접수가 종료된 공고입니다.' if today>notice[1] else ''
            summary.append(f'공고 접수기간은 {notice[0]}~{notice[1]}입니다.'+closing)
        metric('공공지원 산정액','public','원')
        metric('민간 장비 부담','private','원')
        metric('민간 장비·충전설비 부담','private_with_charger','원')
    elif mode=='fuel':
        metric('재고 조정 사용량','used','L')
        metric('장비 일지 대비 차이','gap','L')
        summary.append('기초 재고와 구매를 더하고 기말 재고를 빼서 같은 장비의 주유 일지와 대조합니다.')
    else:
        if 'species' in fields:
            inputs.append(_input('평가 물질',species))
        if fields.get('load_proxy') and 'fork_load' not in fields:
            inputs.append(_input('기존 지게차 부하율',LOAD_REFERENCE*100,'%','EPA 경유 지게차 기본값 · 현장 대용',EPA['url']))
        if fields.get('daily_proxy') and 'charger_kwh' not in fields:
            sources.append(BE)
            inputs.append(_input('하루 배터리 방전량',work['proxy'],'kWh/대·일',
                                 '롱비치 '+fields['daily_proxy']+' 지게차 실증 · 충전기 입력 환산 전'
                                 + (' · 감소 전 기준용' if 'charger_after' in fields else ''),BE['url']))
        if mode=='compare':
            used = 'net' if fields.get('net') else 'direct'
            metric('지게차 '+species+(' 순감축' if used=='net' else ' 직접 감축'),used,'kg/년')
            metric('야드트랙터 '+species+' 직접 감축','idle','kg/년')
            tables['첫해 공공지출과 연간 감축'] = [
                {'대안':_name(row['actions']),'첫해 공공지출(원)':row['cost'],'예산 잔액(원)':row['balance'],
                 '감축(kg/년)':row['kg']} for row in work['plans']]
            summary.append('지게차의 연료 대체와 야드트랙터 공회전 단축을 따로 계산해 같은 첫해 공공예산에 대조합니다.')
            if fields.get('per_operator') and work['best'] is None:
                summary.append('업체별 장비 ID와 기간을 맞추고, 같은 장비가 겹치지 않게 합산해 주세요.')
            if work['best'] is not None:
                choices = ', '.join(_name(row) for row in work['best'])
                summary.append(f'예산 안에서 {species} 감축이 가장 큰 대안은 {choices}입니다.' if 'species' in fields
                               else f'입력한 예산으로 가능한 대안은 {choices}입니다.')
                if work['best']==[['fork','idle']]:
                    basis = '순감축' if used=='net' else '직접 감축'
                    metrics.append(_metric(f'동시 시행 {species} {basis}',work['plans'][-1]['kg'],'kg/년'))
        elif mode=='workload':
            metric('전기 지게차 충전기 입력','energy','kWh/년')
            metric('전력량 요금','bill','원/년')
            if fields.get('net') and fields.get('workload_net') and work['net'] is not None:
                metric('지게차 '+species+' 순감축','net','kg/년')
                summary.append(f"지게차의 부두 직접 감축은 {n(work['direct'])}kg/년, 전력 공급 배출은 {n(work['supply'])}kg/년입니다.")
            else:
                metric('지게차 '+species+' 직접 감축','direct','kg/년')
            if any(key in fields for key in WORKLOAD_INPUTS):
                if 'charger_after' in fields:
                    summary.append('하역량 감소 후의 연간 충전기 계량값을 적용했습니다.')
                if 'fuel_cut' in fields or 'charge_cut' in fields:
                    summary.append('지게차 연료와 충전량에 항목별 감소율을 적용했습니다.')
                summary.append('야드트랙터의 공회전 시간은 그대로 계산합니다.')
            else:
                summary.append('물동량에 비례하는 가동분을 조정합니다. 야드트랙터 공회전은 별도 시간 조건을 유지합니다.')
        else:
            metric('합계 직접 '+species+' 감축','total','kg/년')
            metric('하역량당 직접 '+species+' 감축','intensity','g/톤')
            metric('대안 적용 후 부두 전체 '+species,'after','kg/년')
            if work['after'] is not None and 'cargo_tons' in fields:
                tables['부두 전체 배출과 하역량당 배출'] = [
                    {'시나리오':label,'직접 배출(kg/년)':value,'직접 배출(g/톤)':value*1000/fields['cargo_tons']}
                    for label,value in (('기준',fields['terminal_base']),('두 정책 적용',work['after']))]
            summary.append('두 사업의 직접 감축량과 부두 전체의 직접 배출량을 각각 산정합니다.')
    if metrics:
        summary.append(' · '.join(f"{row['label']} {n(row['value'])}{row['unit']}" for row in metrics)+'.')
    note = NOTES[mode]
    if mode=='workload' and any(key in fields for key in WORKLOAD_INPUTS):
        note = '감소 후 계량값은 그대로 적용합니다. 별도로 입력한 연료·충전량 감소율은 해당 항목에 적용합니다. 기본료, 설치비와 야드트랙터 공회전은 이 조정 범위와 별도입니다.'
    return _envelope(KIND,TITLE,' '.join(summary) or NOTES[mode],metrics,[],inputs,
                     dict(work=work,scope_pending=not metrics,method=METHOD,source_snapshot={'sources':sources}),
                     [note],adapter_request=dict(fields=fields,question=question,today=today),tables=tables)


def validate_result(result):
    if result!=build(**result['adapter_request']):
        raise ValueError('항만 하역장비의 입력과 계산 기록이 일치하지 않습니다.')
    return result


def columns(result):
    fields,today = (result['adapter_request'][key] for key in ('fields','today'))
    work = result['document']['work']
    mode = fields['mode']
    inputs,steps = [],[]

    def value(key):
        return n(fields[key])

    def add(columns,label,expression):
        columns.append(EquationValue(label,expression))

    if mode=='grant' and notice_for(fields,today):
        add(inputs,'공고 장비 지원률·상한','50% · 150,000,000 원/대')
        if work['public'] is not None:
            add(inputs,'대수·장비 도입비',f"{value('grant_qty')} 대 · {value('grant_unit')} 원/대")
            add(steps,'공공지원 산정액',f"{value('grant_qty')} × min({value('grant_unit')} × 50%, 150,000,000) = {n(work['public'])} 원")
            add(steps,'민간 장비 부담',f"{value('grant_qty')} × {value('grant_unit')} − {n(work['public'])} = {n(work['private'])} 원")
            if work['private_with_charger'] is not None:
                add(steps,'민간 장비·충전설비 부담',f"{n(work['private'])} + {value('charger_cost')} = {n(work['private_with_charger'])} 원")
    elif mode=='fuel' and work['used'] is not None:
        add(inputs,'기초·구매·기말',f"{value('stock_open')} · {value('purchases')} · {value('stock_close')} L")
        add(steps,'재고 조정 사용량',f"{value('stock_open')} + {value('purchases')} − {value('stock_close')} = {n(work['used'])} L")
        if work['gap'] is not None:
            add(steps,'장비 일지와의 차이',f"{n(work['used'])} − {value('fuel_log')} = {n(work['gap'])} L")
    elif mode in ('compare','workload','intensity'):
        fuel_cut, charge_cut, after_charge = workload_adjustments(fields)
        if mode=='compare' and 'budget' in fields:
            add(inputs,'첫해 공공예산',value('budget')+' 원')
            if (total_cost:=work['plans'][-1]['cost']) is not None:
                add(inputs,'전동화·단속 공공지출',f"{value('fork_cost')} · {value('idle_cost')} 원")
                add(steps,'동시 시행과 예산',f"{value('fork_cost')} + {value('idle_cost')} = {n(total_cost)} 원 · 잔액 {n(work['plans'][-1]['balance'])} 원")
        charge = work['energy']
        if charge is not None and (mode=='workload' or fields.get('net')):
            if after_charge is not None:
                charge_expr = n(after_charge)
                add(inputs,'감소 후 연간 계량',charge_expr+' kWh/년 · 사용자 제공')
            elif 'charger_kwh' in fields:
                charge_expr = value('charger_kwh')
                add(inputs,'충전기 계량',charge_expr+' kWh/년')
            else:
                charge_expr = f"{n(work['proxy'])} × {value('fork_days')} ÷ {value('charge_eff')}%"
                add(inputs,'롱비치 '+fields['daily_proxy']+' 실증 대용',f"{n(work['proxy'])} kWh/대·일 · {value('fork_days')} 대·일/년 · 효율 {value('charge_eff')}%")
            if 'work_cut' in fields and after_charge is None:
                charge_expr = f"({charge_expr}) × (100% − {n(charge_cut)}%)"
            formula = ('사용자 제공 '+n(charge)+' kWh/년' if after_charge is not None else
                       charge_expr+' = '+n(charge)+' kWh/년')
            add(steps,'충전기 입력',formula)
            if mode=='workload' and work['bill'] is not None:
                add(inputs,'전력량 요금 단가',value('tariff')+' 원/kWh')
                add(steps,'전력량 요금',f"{n(charge)} × {value('tariff')} = {n(work['bill'])} 원/년")
        if work['direct'] is not None:
            if 'fork_fuel_factor' in fields:
                add(inputs,'지게차 연료·계수',f"{value('fork_fuel')} L/년 · {value('fork_fuel_factor')} g/L")
                expr = f"{value('fork_fuel')} × {value('fork_fuel_factor')}"
            else:
                load = n(work['load']*100)
                basis = ' · EPA 대용' if 'fork_load' not in fields else ''
                add(inputs,'지게차 축일 조건',f"{value('fork_kw')} kW × {value('fork_hours')} h/년 × {load}%{basis}")
                expr = f"{value('fork_kw')} × {value('fork_hours')} × {load}% × {value('fork_shaft_factor')}"
            if 'work_cut' in fields:
                expr += f" × (100% − {n(fuel_cut)}%)"
                if 'fuel_cut' in fields:
                    add(inputs,'지게차 연료 감소율',n(fuel_cut)+'% · 사용자 입력')
            add(steps,'지게차 직접 감축',expr+' ÷ 1,000 = '+n(work['direct'])+' kg/년')
            if fields.get('net') and (mode=='compare' or mode=='workload' and fields.get('workload_net')) and work['net'] is not None:
                add(steps,'지게차 순감축',f"{n(work['direct'])} − {n(charge)} × {value('grid')} ÷ 1,000 = {n(work['net'])} kg/년")
        if mode!='workload' and work['idle'] is not None:
            add(inputs,'공회전 합계·감축률·계수',f"{value('idle_hours')} h/년 · {value('idle_cut')}% · {value('idle_factor')} g/h")
            add(steps,'공회전 감축',f"{value('idle_hours')} × {value('idle_cut')}% × {value('idle_factor')} ÷ 1,000 = {n(work['idle'])} kg/년")
        if mode=='compare' and work['best']==[['fork','idle']]:
            fork = work['net'] if fields.get('net') else work['direct']
            add(steps,'동시 시행 감축',f"{n(fork)} + {n(work['idle'])} = {n(work['plans'][-1]['kg'])} kg/년")
        if mode=='intensity' and work['intensity'] is not None:
            add(steps,'하역량당 감축',f"({n(work['direct'])} + {n(work['idle'])}) × 1,000 ÷ {value('cargo_tons')} = {n(work['intensity'])} g/톤")
        if mode=='intensity' and work['after'] is not None:
            add(steps,'부두 전체 대안 배출',f"{value('terminal_base')} − {n(work['total'])} = {n(work['after'])} kg/년")
    outputs = [EquationValue(row['label'],n(row['value'])+' '+row['unit']) for row in result['metrics']]
    if not outputs:
        add(outputs,'다음 확인',missing(fields,work,today)[1] or result['summary'])
    return (inputs or [EquationValue('대상',fields.get('region',TITLE))],
            steps or [EquationValue('계산 범위',NOTES[mode])],outputs)
