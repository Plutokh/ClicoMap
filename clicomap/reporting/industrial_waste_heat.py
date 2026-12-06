"""Present conserved heat, backup fuel, and same-boundary metering evidence."""

from copy import deepcopy

from clicomap.assistant.conversation_models import _envelope, _input, _metric
from clicomap.planning.industrial_waste_heat import INPUTS, KIND, POLICIES, assess, missing
from clicomap.reporting.calculation_record import EquationValue


METHOD = '회수한 폐열에서 배관 손실을 뺀 뒤 같은 시간대의 수요에 한 번만 배분합니다. 보일러의 대체 열량을 효율로 나눠 LNG와 NOx를 계산합니다.'
SOURCES = [
    dict(title='포스코 2016 보고서 76쪽 · 광양제철소 폐열 회수 및 저압증기 사용',
         url='https://www.posco.co.kr/homepage/docs/kor6/jsp/dn/irinfo/posco_report_2016.pdf#page=76'),
    dict(title='포스코 · 광양 3열연공장 가열로 에너지 회수 개선',
         url='https://newsroom.posco.com/kr/%EA%B4%91%EC%96%91-3%EC%97%B4%EC%97%B0%EA%B3%B5%EC%9E%A5-%EC%84%A4%EB%B9%84-%ED%95%A9%EB%A6%AC%ED%99%94%EC%82%AC%EC%97%85-%EC%A4%80%EA%B3%B5/'),
    dict(title='국가미세먼지정보센터 · 연소 배출과 공정 배출의 구분',
         url='https://www.air.go.kr/contents/view.do?contentsId=3&menuId=26'),
    dict(title='국가미세먼지정보센터 · 시설별 연료사용·발열량 및 보일러 효율 기록',
         url='https://air.go.kr/contents/view.do?contentsId=7&menuId=37'),
]
TITLES = {
    'recovery':'산업 폐열 회수율과 LNG·NOx',
    'outage':'폐열 공급 중단과 LNG 백업',
    'allocation':'공통 증기 배관의 사용처별 배분',
    'ledger':'열 계약량과 계량 실적 대조',
}
LABELS = {
    'base_heat':('기준 회수율 인도열','MWh'),
    'alt_heat':('비교 회수율 인도열','MWh'),
    'delta_heat':('회수율 변경 인도열 차이','MWh'),
    'base_fuel':('기준 회수율 LNG 절감','MWh'),
    'alt_fuel':('비교 회수율 LNG 절감','MWh'),
    'delta_fuel':('회수율 변경 LNG 절감량 차이','MWh'),
    'base_nox':('기준 회수율 보일러 NOx 회피','kg'),
    'alt_nox':('비교 회수율 보일러 NOx 회피','kg'),
    'delta_nox':('회수율 변경 NOx 회피량 차이','kg'),
    'potential':('공통 배관에서 대체 가능한 열출력 상한','MW'),
    'a_power':('사용처 A 배분 대상 열출력','MW'),
    'b_power':('사용처 B 배분 대상 열출력','MW'),
    'unused':('같은 시간 사용하지 못한 가용열','MW'),
    'out_lost':('중단으로 줄어든 폐열 인도량','MWh'),
    'out_lost_upper':('중단 시간의 폐열 인도 가능량 상한 변화','MWh'),
    'out_heat_low':('중단으로 줄어드는 폐열 하한','MWh'),
    'out_heat_high':('중단으로 줄어드는 폐열 상한','MWh'),
    'out_fuel':('중단 중 추가 LNG 투입열량','MWh'),
    'out_nox':('중단 중 추가 보일러 NOx','kg'),
    'out_remain':('중단을 포함한 LNG 절감량','MWh'),
    'contract':('계약서 예상 인도열','MWh'),
    'actual':('동일 범위 계량 인도열','MWh'),
    'contract_delta':('계량 인도열 − 계약 예상열','MWh'),
    'attainment':('계약 예상 대비 실제 인도열','%'),
    'meter_delta':('공통 배관 계량 − 사용처 계량 합','MWh'),
}
ORDER = {
    'recovery':('delta_fuel','delta_nox','delta_heat','alt_fuel','base_fuel','alt_nox','base_nox','base_heat','alt_heat','potential'),
    'outage':('out_lost','out_fuel','out_nox','out_remain','out_lost_upper','out_heat_low','out_heat_high','potential'),
    'allocation':('potential','a_power','b_power','unused'),
    'ledger':('contract_delta','attainment','actual','meter_delta','contract'),
}
LIMITS = [
    '광양 공개자료는 제철 공정에 폐열 회수설비를 적용한 사례입니다. 이 질문의 회수율·가용열·계량값·NOx 계수는 해당 사례의 공개 실적으로 채우지 않습니다.',
    '열출력(MW)은 같은 시간대의 대표 유효 출력입니다. 중단시간은 수요와 겹치는 부분만 반영하고 그 시간의 부하가 입력한 대표 부하와 같다고 봅니다.',
    '부족한 열을 기존 보일러가 같은 효율로 공급할 수 있는 조건에서 연료·배출 절감을 평가합니다. 온도·압력·공급시간 적합 여부는 별도 확인합니다.',
    '표시한 NOx는 대체한 공급처 LNG 보일러의 직접 배출만 다룹니다. 열원 제철 공정과 배관·펌프 운전의 배출은 같은 범위의 별도 자료가 필요합니다.',
    '계약은 예상량이고 계량은 같은 기간·인도 경계의 전달 열량입니다. 차이가 나면 경계·계량기 상태와 누락일을 확인하며 자동으로 배관 손실이나 중복으로 확정하지 않습니다.',
]


def number(value):
    return f'{value:,.4f}'.rstrip('0').rstrip('.')


def _active(work):
    side='alt' if 'alt' in work else 'base'
    return side,work.get(side,{}),work.get(side+'_outage',{})


def _values(work,focus):
    out={}
    for name in ('base','alt'):
        for key,source in (('heat','heat'),('fuel','fuel_saved'),('nox','nox_saved')):
            if source in work.get(name,{}):
                out[name+'_'+key]=work[name][source]
    for key,source in (('heat','heat'),('fuel','fuel_saved'),('nox','nox_saved')):
        if source in work.get('changes',{}):
            out['delta_'+key]=work['changes'][source]
    _,case,stopped=_active(work)
    for key in ('potential','unused'):
        if key in case:
            out[key]=case[key]
    for row in case.get('sites',()):
        out[row['site'].lower()+'_power']=row['potential']
    for key,source in (('out_fuel','additional_fuel'),('out_nox','additional_nox'),('out_remain','after_fuel_saved'),
                       ('out_heat_low','lost_heat_low'),('out_heat_high','lost_heat_high')):
        if source in stopped:
            out[key]=stopped[source]
    if 'lost_heat' in stopped:
        out['out_lost' if 'heat' in case else 'out_lost_upper']=stopped['lost_heat']
    if focus=='ledger':
        return {key:work['ledger'][key] for key in ORDER['ledger'] if key in work['ledger']}
    return out


def _summary(fields,work,values):
    focus=fields['focus']
    if focus=='ledger':
        if 'contract_delta' in values:
            delta=number(values['contract_delta'])
            return (f"같은 정산기간·인도 경계에서 계약 예상 {number(values['contract'])}MWh, 계량 실적 "
                    f"{number(values['actual'])}MWh로 차이는 {delta}MWh입니다. "
                    '공통 계량기와 사용처 합계는 별도 대조합니다.')
        return ('계약 예상 인도열과 실제 계량값을 같은 정산기간·인도 경계·단위로 맞춰 대조합니다. '
                '공통 계량기와 개별 사용처의 수치는 서로 합산하지 않습니다.')
    name,case,stopped=_active(work)
    rate=fields.get(name+'_rate')
    if focus=='outage':
        if 'out_fuel' in values:
            add_nox=f" · 추가 NOx {number(values['out_nox'])}kg" if 'out_nox' in values else ''
            return (f"회수율 {number(rate)}%에서 수요와 중단이 겹친 {number(stopped['overlap_low'])}시간에 "
                    f"LNG 투입열 {number(values['out_fuel'])}MWh가 추가됩니다{add_nox}.")
        if 'out_heat_low' in values:
            return (f"가능한 겹침 {number(stopped['overlap_low'])}–{number(stopped['overlap_high'])}시간에서 "
                    f"폐열 감소는 {number(values['out_heat_low'])}–{number(values['out_heat_high'])}MWh입니다. "
                    '실제 수요와 공급 중단의 겹침 시간을 확인하면 범위를 좁힐 수 있습니다.')
        return '공급 중단 중 수요가 있었던 시간만 백업 열원에 반영합니다. 부족 열량과 기존 보일러의 연료·배출 증가를 구분합니다.'
    if focus=='allocation':
        if 'potential' in values:
            lead=f"회수율 {number(rate)}%에서 같은 배관의 대체 가능 열출력은 최대 {number(values['potential'])}MW입니다."
            if {'a_power','b_power'}<=values.keys():
                lead+=f" A {number(values['a_power'])}MW와 B {number(values['b_power'])}MW를 합한 값입니다."
            return lead
        return '회수율과 배관 손실을 반영한 같은 열원에서 두 사용처 수요에 한 번만 배분한 뒤 사용처별 보일러 절감을 합산합니다.'
    if 'delta_fuel' in values:
        text=(f"회수율 {number(fields['base_rate'])}%와 {number(fields['alt_rate'])}% 조건에서 LNG 투입열 절감 차이는 "
              f"{number(values['delta_fuel'])}MWh입니다.")
        if 'delta_nox' in values:
            text+=f" 수요처 보일러 NOx 회피량 차이는 {number(values['delta_nox'])}kg입니다."
        return text
    if 'base_fuel' in values:
        return f"회수율 {number(fields['base_rate'])}%에서 LNG 투입열량 {number(values['base_fuel'])}MWh를 줄이는 조건입니다."
    return '같은 수요시간의 회수율별 공급 열량과 LNG 사용량을 비교합니다. 수요보다 큰 열은 추가 절감으로 잡지 않습니다.'


def ordered_labels(result):
    return [LABELS[key][0] for key in ORDER[result['document']['focus']]]


def build(fields,question):
    fields=deepcopy(fields)
    focus=fields['focus']
    work=assess(fields)
    values=_values(work,focus)
    sources=[*SOURCES[2:]]
    place=fields.get('place',{}).get('name','')
    if place.endswith('광양시'):
        sources=[*SOURCES]
    inputs=[_input(label,fields[key],unit,'사용자 제공 값') for key,(label,unit,_,_) in INPUTS.items() if key in fields]
    if place:
        inputs.insert(0,_input('대상 지역',place,'','사용자 지정 경계'))
    if 'users' in fields:
        inputs.append(_input('사용처 수',fields['users'],'곳'))
    for key,label in (('shared','공통 증기 배관을 공유'),('compatible','공급 시간·온도·압력 적합'),('backup','기존 보일러 전량 백업'),
                      ('same_meter','같은 정산기간·인도 경계')):
        if key in fields:
            inputs.append(_input(label,'확인' if fields[key] else '불일치','','사용자 확인'))
    if 'policy' in fields:
        inputs.append(_input('공급 부족 시 배분',next(label for label,mode in POLICIES.items() if mode==fields['policy'])))
    metrics=[_metric(LABELS[key][0],value,LABELS[key][1],
                     '사용자 제공 계약·계량(원본 미대조)' if focus=='ledger' else '사용자 입력의 같은 부하 조건')
             for key,value in values.items()]
    tables={}
    if focus=='ledger':
        ledger=work['ledger']
        if ledger:
            tables['예상과 계량의 적용자료']=[
                {'항목':INPUTS[key][0],'열량 (MWh)':value,'자료':'계약 예측' if key=='contract' else '사용자 제공 계량값'}
                for key,value in ledger.items() if key.startswith('meter_') and key!='meter_delta' or key=='contract']
    else:
        sites=[]
        for scenario in ('base','alt'):
            for row in work.get(scenario,{}).get('sites',[]):
                sites.append({'회수율':f"{number(fields[scenario+'_rate'])}%",'사용처':row['site'],'부하 (MW)':row['load'],
                              '배분 상한 (MW)':row['potential'],'인도열 (MWh)':row.get('heat'),
                              'LNG 절감 (MWh)':row.get('fuel_saved'),'보일러 NOx 회피 (kg)':row.get('nox_saved')})
        if sites:
            tables['같은 열원에서 사용처별 배분']=sites
        table=[{'회수율':f"{number(fields[scenario+'_rate'])}%",'회수 전 폐열 (MW)':row['gross'],
                '회수 열출력 (MW)':row['recovered'],'배관 가용 (MW)':row['net'],'인도 가능한 열출력 상한 (MW)':row['potential'],
                '사용하지 못한 열출력 (MW)':row['unused']}
               for scenario in ('base','alt') if (row:=work.get(scenario))]
        if table:
            tables['회수·배관·사용 단계']=table
        if focus=='outage':
            table=[{'회수율':f"{number(fields[scenario+'_rate'])}%",'겹침 하한 (시간)':row['overlap_low'],'겹침 상한 (시간)':row['overlap_high'],
                    '공급 감소 또는 상한 (MWh)':row.get('lost_heat'),'백업 LNG 증가 (MWh)':row.get('additional_fuel'),
                    '백업 NOx 증가 (kg)':row.get('additional_nox')}
                   for scenario in ('base','alt') if (row:=work.get(scenario+'_outage'))]
            if table:
                tables['중단·정상 공급 대조']=table
    limits=[item for i,item in enumerate(LIMITS) if i or place.endswith('광양시')]
    if focus=='outage' and 'heat' not in _active(work)[1]:
        limits.append('온도·압력·공급시간이 확인되기 전 중단 범위는 대체 가능한 열의 상한을 기준으로 합니다.')
    return _envelope(KIND,TITLES[focus],_summary(fields,work,values),metrics,[],inputs,
                     dict(focus=focus,work=work,method=METHOD,scope_pending=not any(key in values for key in ORDER[focus] if key!='contract'),
                          source_snapshot={'sources':sources}),
                     limits,adapter_request={'fields':fields,'question':question},tables=tables)


def validate_result(result):
    data=result['adapter_request']
    if build(data['fields'],data['question'])!=result:
        raise ValueError('폐열 배분 결과가 같은 입력의 재계산과 일치하지 않습니다.')


def columns(result):
    fields=result['adapter_request']['fields']
    work=result['document']['work']
    focus=fields['focus']
    values=_values(work,focus)
    rows={}

    def add(key,given,formula):
        label,unit=LABELS[key]
        value=values[key]
        output=f'{number(value)} {unit}'
        relation='=' if value==round(value,4) else '≈'
        rows[key]=(EquationValue(label,given),EquationValue(label,f'{formula} {relation} {output}'),EquationValue(label,output))

    def power_formula(name):
        loadsum=sum(fields.get('load_'+site,0) for site in 'ab'[:fields['users']])
        return f"min({number(fields['source'])} × {number(fields[name+'_rate'])}/100 × (1 − {number(fields['loss'])}/100), {number(loadsum)})"

    if focus=='ledger':
        ledger=work['ledger']
        if 'contract' in values:
            add('contract','사용자 제공 계약서 예상값',number(ledger['contract']))
        if 'actual' in values:
            actual=number(ledger['actual'])
            proven=(' + '.join(number(ledger[key]) for key in ('meter_a','meter_b') if key in ledger)
                    if 'meter_total' not in ledger else actual)
            add('actual','같은 인도 지점과 기간의 사용처 검침',proven)
            if 'contract_delta' in values:
                expected=number(ledger['contract'])
                add('contract_delta',f'계약 {expected} MWh · 계량 {actual} MWh',f'{actual} − {expected}')
                if 'attainment' in values:
                    add('attainment','같은 정산기간·인도열',f'100 × {actual} ÷ {expected}')
            if 'meter_delta' in values:
                header=number(ledger['meter_header'])
                add('meter_delta',f'공통 {header} MWh · 사용처 합 {actual} MWh',f'{header} − {actual}')
    else:
        name,case,stopped=_active(work)
        if case:
            total=number(case['potential'])
            basis=f"회수 전 {number(fields['source'])} MW · 회수율 {number(fields[name+'_rate'])}% · 배관 손실 {number(fields['loss'])}%"
            add('potential',basis,power_formula(name))
            add('unused',f"배관 가용 {number(case['net'])} MW · 총 대체상한 {total} MW",f"{number(case['net'])} − {total}")
            for row in case.get('sites',[]):
                site=row['site'].lower()
                demand=number(row['load'])
                policy=fields.get('policy')
                if policy=='proportional' and len(case['sites'])==2 and sum(item['load'] for item in case['sites']):
                    demand_sum=number(sum(item['load'] for item in case['sites']))
                    allocation=f'{total} × {demand} ÷ {demand_sum}'
                elif policy in ('a','b') and policy!=site and len(case['sites'])==2:
                    other=next(number(item['load']) for item in case['sites'] if item['site'].lower()==policy)
                    allocation=f'min({demand}, {total} − min({total}, {other}))'
                else:
                    allocation=f'min({total}, {demand})'
                add(site+'_power',f'공통 열출력 {total} MW · {row["site"]} 수요 {demand} MW',allocation)
        for scenario in ('base','alt'):
            if scenario+'_heat' not in values:
                continue
            active_case=work[scenario]
            hours=number(fields['hours'])
            add(scenario+'_heat',f"회수율 {number(fields[scenario+'_rate'])}% · 수요 발생 {hours}시간",
                f"{power_formula(scenario)} × {hours}")
            if scenario+'_fuel' in values:
                terms=[(number(row['potential']),number(fields.get('eta_'+row['site'].lower(),fields.get('eta_common'))/100),row)
                       for row in active_case['sites']]
                fuel_terms=[f'{power} × {hours} ÷ {eta}' for power,eta,_ in terms]
                add(scenario+'_fuel','사용처별 배분 출력과 LNG 보일러 효율',' + '.join(fuel_terms))
                if scenario+'_nox' in values:
                    factors=[number(fields.get('nox_'+row['site'].lower(),fields.get('nox_common'))) for _,_,row in terms]
                    add(scenario+'_nox','사용처별 회피 연료열과 NOx 계수',
                        ' + '.join(f'({fuel}) × {factor}' for fuel,factor in zip(fuel_terms,factors)))
        for key in ('fuel','nox','heat'):
            if 'delta_'+key in values:
                base,alt=number(values['base_'+key]),number(values['alt_'+key])
                add('delta_'+key,f"회수율 {number(fields['base_rate'])}% → {number(fields['alt_rate'])}%",
                    f'{alt} − {base}')
        if stopped:
            for key,activity,overlap in (('out_lost','heat','overlap_low'),('out_lost_upper','potential_heat','overlap_low'),
                                         ('out_heat_low','heat' if 'heat' in case else 'potential_heat','overlap_low'),
                                         ('out_heat_high','heat' if 'heat' in case else 'potential_heat','overlap_high'),
                                         ('out_fuel','fuel_saved','overlap_low'),('out_nox','nox_saved','overlap_low')):
                if key in values:
                    duration=number(stopped[overlap])
                    add(key,f"겹침 {duration}시간 · 수요 평가 {number(fields['hours'])}시간",
                        f"{number(case[activity])} × {duration} ÷ {number(fields['hours'])}")
            if 'out_remain' in values:
                add('out_remain','정상 절감에서 중단 중 LNG 추가분 차감',f"{number(case['fuel_saved'])} − {number(values['out_fuel'])}")
    ranked=dict.fromkeys((*ORDER[focus],*rows))
    record=[rows[key] for key in ranked if key in rows]
    if (prompt:=missing(fields,work)[1]) or not record:
        record.append((EquationValue('확인한 범위',' · '.join(f"{item['label']} {item['value']}{item['unit']}" for item in result['inputs']) or '조건 확인 중'),
                       EquationValue('계산 원리',METHOD),
                       EquationValue('추가 입력' if prompt else '공개 범위',prompt or result['summary'])))
    return tuple(list(col) for col in zip(*record,strict=True))


def summary_columns(result,record):
    return tuple(column[:4] for column in record)
