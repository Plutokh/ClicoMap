"""Distinguish onsite records, daily scenarios, and the parties to heat sales."""

from copy import deepcopy

from clicomap.assistant.conversation_models import _envelope, _input, _metric
from clicomap.planning.field_costs import capital_recovery_factor
from clicomap.planning.waste_heat import INPUTS, KIND, POLLUTANTS, WEEK, assess, missing
from clicomap.reporting.calculation_record import EquationValue


METHOD = ('같은 날짜에서 배관 손실 후 가용열과 수영장 열수요 중 작은 값을 합합니다. '
          '대체 열량에 보일러 효율과 거래 단가를 적용해 연료, 지출, 수입을 각각 계산합니다.')
SCHEDULE = dict(title='아산시 스포츠포털 · 배미수영장 운영·휴관일',
                url='https://asan.go.kr/sports/athletic/?PageNo=2&m_mode=view&pds_no=2021081911365691597')
WHITE_PAPER = dict(title='아산시 시정백서 · 소각열 생산 및 판매 현황(137쪽)',
                   url='https://asan.go.kr/main/files/plan_8th/2022%EB%85%84%20%EC%8B%9C%EC%A0%95%EB%B0%B1%EC%84%9C.pdf#page=137')
SOURCES = [SCHEDULE,WHITE_PAPER,
           dict(title='아산시 · 배미 실내수영장 소각장 폐열 활용 계획',
                url='https://media.asan.go.kr/develop/m_news/?PageNo=339&a_no=5&cate=news&m_mode=view&pds_no=2020081911123448859')]
ASAN_STEAM = [
    {'연도':year,'생산 (톤/년)':total,'자체사용 (톤/년)':own,'판매 (톤/년)':sold,'잉여 (톤/년)':unused}
    for year,total,own,sold,unused in [
        (2016,259389,78616,103506,77267),(2017,263907,86672,116991,60244),(2018,266902,84025,105277,77600),
        (2019,257588,92725,95740,69123),(2020,256138,98826,87400,69912),
    ]
]
LABELS = {
    'paired':('같은 날짜에 짝지은 자료','일'),
    'paired_supply':('짝지은 날짜의 송출 전 가용열','MWh'),
    'paired_demand':('짝지은 날짜의 수영장 유효 열수요','MWh'),
    'available':('배관 손실 후 최대 가용열','MWh'),
    'potential':('일별 대체 가능 열의 상한','MWh'),
    'delivery':('폐열 인도량','MWh'),
    'gas_heat':('남은 보일러 유효 열수요','MWh'),
    'fuel_before':('LNG 단독안 연료열량','MWh'),
    'fuel_after':('폐열 연계안 LNG 연료열량','MWh'),
    'fuel_saved':('줄어드는 LNG 연료열량','MWh'),
    'gas_saving':('수요처 LNG 사용료 절감','원'),
    'sales':('공급자 열 판매수입','원'),
    'buyer_delta':('수요처 연료비 절감 − 열 구매비','원'),
    'opex':('연계 추가 비용','원'),
    'supplier_delta':('공급자 열판매 − 연계 운영비','원'),
    'resource_saving':('열원·수요처 합산 운영 순절감','원'),
    'annual_charge':('연간 환산 설비 투자비','원/년'),
    'annual_net':('기준 손실률에서 투자비 차감 후 순절감','원/년'),
    'alt_annual_net':('비교 손실률에서 투자비 차감 후 순절감','원/년'),
    'loss_heat_change':('손실률 변경의 인도량 차이','MWh'),
    'loss_fuel_change':('손실률 변경의 LNG 절감량 차이','MWh'),
    'loss_value_change':('손실률 변경의 연간 순절감 차이','원/년'),
}
TITLES = {
    'heat':'소각 폐열 공급 · 휴관과 LNG 대체',
    'operating':'소각 폐열 공급 · 여름 운영비 비교',
    'investment':'소각 폐열 공급 · 배관 손실과 투자 판단',
    'ledger':'소각 폐열 공급 · 같은 날짜 계량 대조',
    'finance':'소각 폐열 공급 · 열 판매와 연료비 절감',
}
GROUPS = {
    'heat':('delivery','fuel_saved','gas_heat','potential','available','paired_demand','paired'),
    'operating':('resource_saving','gas_saving','opex','delivery','fuel_saved','gas_heat','potential','paired'),
    'ledger':('paired','paired_supply','paired_demand','potential','delivery'),
    'finance':('sales','gas_saving','buyer_delta','supplier_delta','resource_saving','fuel_saved','delivery','potential'),
    'investment':('annual_net','alt_annual_net','loss_value_change','loss_heat_change','gas_saving','resource_saving','delivery','potential','paired'),
}
LIMITS = [
    '가용열은 소각장 자체 사용과 기존 발전·공급 약정을 고려한 이후 값입니다. 일별 상한은 시간대별 불일치와 공급 온도를 확인하기 전까지 평가용 한도입니다.',
    '휴관은 이용 일정입니다. 휴관일 수온 유지부하는 직접 제공받으며, 임시휴관과 법정공휴일은 날짜를 입력한 경우 적용합니다.',
    '시정백서는 소각장 전체의 연간 증기 질량입니다. 수영장 일계량 열량이나 계약단가로 대입하지 않습니다.',
    '거래 수입과 상대방 지급액은 같은 거래이므로 합산 운영 순절감에서 상계합니다. 가스 절감과 연계 운영·기회비용을 비교합니다.',
    '에너지와 배출계수는 동일 발열량 기준이어야 합니다. 표시한 배출은 수요처 보일러에서 줄어드는 직접량이며 소각장·펌프 전력 등 추가 배출은 별도 확인합니다.',
]


def number(value):
    return f'{value:,.4f}'.rstrip('0').rstrip('.')


def _summary(fields,work):
    focus = fields['focus']
    base,alt = work.get('base',{}),work.get('alt',{})
    prefix = ('같은 날짜의 사용자 제공 기록으로 비교했습니다. ' if work['source']=='metered' and work['paired'] else '')
    if focus=='ledger':
        if work['source']=='metered' and work['paired']:
            return (f"{work['expected']}일 중 {work['paired']}일에 소각장 가용열과 수영장 열수요가 같은 날짜에 있습니다. "
                    '짝이 없는 날은 수량 비교에서 제외합니다.')
        published = ('아산시 백서에서 소각장 전체의 연간 스팀은 확인할 수 있습니다. '
                     if fields.get('place',{}).get('name')=='충청남도 아산시' else '')
        return (published+'수영장과 같은 날을 비교하려면 날짜별 송출 전 가용열과 수영장 열량계 사용량을 '
                '같은 경계·단위로 알려주세요.')
    if focus=='finance':
        statements = [(key,label) for key,label in (('sales','공급자 열 판매수입'),('gas_saving','수요처 LNG 사용료 절감'),
                                                   ('buyer_delta','수요처 운영비 순절감')) if key in base]
        if statements:
            return prefix+' · '.join(f'{label} {number(base[key])}원' for key,label in statements)+'. 열 판매수입은 수요처의 지급액입니다.'
        return '수요처에서 줄인 LNG 사용료와 공급자가 받은 열 판매대금을 별도로 계산합니다.'
    if focus=='investment' and 'annual_net' in base:
        comparison = f" → {number(alt['annual_net'])}원/년" if 'annual_net' in alt else ''
        return (f"연환산 투자비 차감 후 순절감 {number(base['annual_net'])}원/년{comparison}. "
                '양수인 안은 입력 조건에서 비용이 절감됩니다.')
    if focus=='investment' and 'potential' in alt:
        key = 'delivery' if 'delivery' in base else 'potential'
        return (f"배관 손실률 {number(fields['loss'])}% → {number(fields['alt_loss'])}%. "
                f"{LABELS[key][0]} {number(base[key])} → {number(alt[key])}MWh. "
                '투자 판단에는 연간 반복 범위와 연계 비용이 필요합니다.')
    if focus=='operating' and 'resource_saving' in base:
        difference=base['resource_saving']
        direction = ('폐열 연계가 저렴합니다.' if difference>0 else
                     'LNG 보일러 단독안이 저렴합니다.' if difference<0 else '두 안의 운영비가 같습니다.')
        return (f"같은 열수요의 운영비 차이는 {number(abs(difference))}원입니다. {direction} "
                '공급자와 수요처의 결제액을 상계한 값입니다.')
    if 'fuel_saved' in base:
        return (f"{prefix}폐열 {number(base['delivery'])}MWh를 공급하면 LNG 연료열량 {number(base['fuel_saved'])}MWh가 줄고 "
                f"남은 보일러 유효 열수요는 {number(base['gas_heat'])}MWh입니다.")
    if 'potential' in base:
        return prefix+f"같은 날의 대체 가능 열은 최대 {number(base['potential'])}MWh입니다. 공급 시간과 온도 조건을 확인해 주세요."
    return '개관일·휴관일의 열수요에 배관 도착 열량을 맞춰 보고, 모자라는 열은 기존 LNG 보일러로 공급하는 안을 비교합니다.'


def _values(work):
    numbers = {key:work[key] for key in ('paired','paired_supply','paired_demand') if work.get('paired')}
    numbers.update({key:work.get('base',{})[key] for key in LABELS if key in work.get('base',{})})
    if 'annual_net' in work.get('alt',{}):
        numbers['alt_annual_net'] = work['alt']['annual_net']
    for key,source in (('loss_heat_change','potential'),('loss_fuel_change','fuel_saved'),('loss_value_change','annual_net')):
        if source in work.get('changes',{}):
            numbers[key] = work['changes'][source]
    return numbers


def ordered_labels(result):
    focus = result['document']['focus']
    return [LABELS[key][0] for key in GROUPS[focus]]


def build(fields,question):
    f = deepcopy(fields)
    work=assess(f)
    basis = ('같은 날 사용자 제공 계량 기록 · 원본 미대조' if work['source']=='metered' else '사용자 입력의 대표 일정 시나리오')
    public_ledger = f['focus']=='ledger' and work['source']!='metered'
    inputs = [_input(label,f[key],unit,'사용자 제공 값') for key,(label,unit,_,_) in INPUTS.items() if key in f]
    place = f.get('place',{}).get('name')
    if place:
        inputs.insert(0,_input('대상 지역',place,'','사용자 지정 지역'))
    for key,label in (('start','평가 시작일'),('end','평가 종료일')):
        if key in f:
            inputs.append(_input(label,f[key]))
    if work['source']=='schedule' and 'closed_weekdays' in f:
        given = ', '.join(WEEK[day] for day in f['closed_weekdays']) or '정기휴관 없음'
        if f.get('schedule_reference'):
            inputs.append(_input('정기휴관 요일',given,'','아산시 공개 일정. 예외 휴관은 날짜 확인 필요',SCHEDULE['url']))
        else:
            inputs.append(_input('정기휴관 요일',given))
    if f.get('dates_off'):
        inputs.append(_input('추가 휴관일',', '.join(f['dates_off'])))
    if work['source']=='metered':
        stated_days = sum(row['status']=='사용자 제공 기록' for row in work['days'])
        inputs.append(_input('제공한 날짜별 기록',stated_days,'일',basis))
    for key,label in (('usable','열 공급의 시간·온도 적합'),('surplus','기존 판매·발전 포기 없는 잉여열'),
                      ('repeat_annual','이 기간을 매년 반복 · 나머지 기간 편익 0')):
        if key in f:
            inputs.append(_input(label,'확인' if f[key] else '불일치','','사용자 확인 조건'))
    numbers={} if public_ledger else _values(work)
    metrics = [_metric(LABELS[key][0],value,LABELS[key][1],basis) for key,value in numbers.items()]
    emissions = {} if public_ledger else work.get('base',{}).get('gas_emissions',{})
    metrics.extend(_metric(f'LNG 보일러 {name} 직접 배출 회피',value,'kg',basis) for name,value in emissions.items())
    tables = {}
    if work['days'] and not public_ledger:
        table_title = '날짜별 공급·수요 계량' if work['source']=='metered' else '날짜별 공급·수요 시나리오'
        tables[table_title] = [
            {'날짜':row['date'],'상태':row['status'],'송출 전 가용 (MWh)':row.get('supply'),'수요 (MWh)':row.get('demand'),
             '기준 대체 가능 (MWh)':row.get('base_potential'),'비교 대체 가능 (MWh)':row.get('alt_potential'),
             '열량 자료':basis} for row in work['days']]
    if 'base' in work and not public_ledger:
        tables['배관 손실·연료·비용 대조'] = [
            {'항목':LABELS[key][0],'단위':LABELS[key][1],'기준':work['base'].get(key),'비교':work.get('alt',{}).get(key)}
            for key in LABELS if key in work['base']]
    if emissions:
        tables['보일러 직접 배출 회피'] = [{'항목':name,'기준 (kg)':value,'비교 (kg)':work.get('alt',{}).get('gas_emissions',{}).get(name)}
                                         for name,value in emissions.items()]
    asan = place=='충청남도 아산시'
    if asan and f['focus']=='ledger':
        tables['아산 소각장 전체 공표량 · 수영장 계산 미사용'] = ASAN_STEAM
    qualifiers = list(LIMITS)
    if work['source']=='metered' and not work['complete']:
        qualifiers.append('누락일이 있거나 전체 평가기간이 지정되지 않으면 운영비·투자비를 일부 계량일에 전부 배분하지 않습니다.')
    output_keys = {'heat':('potential','fuel_saved'),'operating':('potential','resource_saving'),'investment':('potential','annual_net'),
                   'finance':('sales','gas_saving'),'ledger':('paired_supply','paired_demand')}[f['focus']]
    document = dict(work=work,method=METHOD,focus=f['focus'],source_snapshot={'sources':SOURCES if asan else []},
                    scope_pending=not any(key in numbers for key in output_keys))
    return _envelope(KIND,TITLES[f['focus']],_summary(f,work),metrics,[],inputs,document,qualifiers,
                     adapter_request={'fields':f,'question':question},tables=tables)


def validate_result(result):
    data = result['adapter_request']
    if build(data['fields'],data['question'])!=result:
        raise ValueError('폐열 연계 결과가 동일 입력의 재계산과 일치하지 않습니다.')


def _matching_expression(fields,work,loss):
    retention = number(1-loss/100)
    paired = [row for row in work['days'] if row.get('used_in_comparison')]
    def daily(row):
        return f"min({number(row['supply'])} × {retention}, {number(row['demand'])})"
    if work['source']=='schedule':
        grouped = [(status,[row for row in paired if row['status']==status]) for status in ('개관','휴관')]
        return ' + '.join(f'{len(rows)} × {daily(rows[0])}' for _,rows in grouped if rows)
    if len(paired)<=3:
        return ' + '.join(daily(row) for row in paired)
    return f"∑({len(paired)}일) min(날짜별 가용열 × {retention}, 날짜별 수요)"


def columns(result):
    f = result['adapter_request']['fields']
    w = result['document']['work']
    base,alt = w.get('base',{}),w.get('alt',{})
    values = _values(w)
    rows = {}

    def add(key,given,equation):
        label,unit = LABELS[key]
        value = values[key]
        out = f'{number(value)} {unit}'
        relation = '=' if value==round(value,4) else '≈'
        rows[key] = (EquationValue(label,given),EquationValue(label,f'{equation} {relation} {out}'),EquationValue(label,out))

    if f['focus']=='ledger' and w['source']!='metered':
        return ([EquationValue('공개 자료 범위','소각시설 연간 공표와 수요처 일계량은 각각 확인')],
                [EquationValue('같은 날짜 대조','송출 전 가용열과 수요처 유효 열량계의 같은 날짜·단위만 대조')],
                [EquationValue('비교 자료 확인',result['summary'])])
    if w['paired']:
        add('paired',f"기간 또는 제출 기록 {w['expected']}일",f"{w['expected']} − {w['expected']-w['paired']} (짝 없는 날)")
        paired = [row for row in w['days'] if row.get('supply') is not None and row.get('demand') is not None]
        for key,side,label in (('paired_supply','supply','송출 전 가용열'),('paired_demand','demand','수영장 유효 열수요')):
            formula = ' + '.join(number(row[side]) for row in paired) if len(paired)<=4 else f'∑({len(paired)}일) {label}'
            add(key,f'같은 날짜 {len(paired)}일의 {label}',formula)
    if base:
        loss=number(f['loss'])
        add('available',f"송출 전 가용 {number(base['supply'])} MWh · 손실률 {loss}%",f"{number(base['supply'])} × (1 − {loss}/100)")
        equation = _matching_expression(f,w,f['loss'])
        if w['source']=='schedule':
            periods = ', '.join(f"{status} {sum(row['status']==status for row in w['days'])}일" for status in ('개관','휴관'))
        else:
            periods = f"같은 날짜의 계량 {w['paired']}일 / {w['expected']}일"
        matched = f'{periods} · 배관 손실률 {loss}%'
        add('potential',matched,equation)
        if 'delivery' in base:
            add('delivery',matched+' · 시간·온도 조건 확인',equation)
            add('gas_heat',f"열수요 {number(base['demand'])} MWh · 폐열 인도량 {number(base['delivery'])} MWh",
                f"{number(base['demand'])} − {number(base['delivery'])}")
        if 'fuel_saved' in base:
            eta=number(f['efficiency']/100)
            heat=number(base['delivery'])
            for key,source in (('fuel_saved','delivery'),('fuel_before','demand'),('fuel_after','gas_heat')):
                add(key,f"{number(base[source])} MWh 유효열 · 보일러 효율 {number(f['efficiency'])}%",
                    f"{number(base[source])} ÷ {eta}")
            for name,pollutant in ((label,key) for key,label in POLLUTANTS.items() if key in f):
                label=f'LNG 보일러 {name} 직접 배출 회피'
                out=f"{number(base['gas_emissions'][name])} kg"
                rows[pollutant]=(EquationValue(label,f"{number(base['fuel_saved'])} MWh 연료 · {number(f[pollutant])} kg/MWh"),
                                 EquationValue(label,f"{heat} ÷ {eta} × {number(f[pollutant])} = {out}"),EquationValue(label,out))
        for key,amount,rate in (('gas_saving','fuel_saved','gas_price'),('sales','delivery','heat_price')):
            if key in base:
                mwh,price = number(base[amount]),number(f[rate])
                side = '연료 투입' if key=='gas_saving' else '수요처 인도'
                exact_amount = f"({number(base['delivery'])} ÷ {number(f['efficiency']/100)})" if key=='gas_saving' else mwh
                add(key,f'{side} {mwh} MWh · {price} 원/MWh',f'{exact_amount} × {price}')
        for key,left,right in (('buyer_delta','gas_saving','sales'),('resource_saving','gas_saving','opex'),
                               ('supplier_delta','sales','opex'),('annual_net','resource_saving','annual_charge')):
            if key in base:
                a,b=number(base[left]),number(base[right])
                add(key,f'{LABELS[left][0]} {a}원 · {LABELS[right][0]} {b}원',f'{a} − {b}')
        if 'opex' in base:
            fixed,unit,sent,op = map(number,(f['fixed_cost'],f['variable_cost'],base['sent'],f.get('opportunity_cost',0)))
            add('opex','고정비 + 인도열 변동비 + 송출열 기회비',
                f"{fixed} + {number(base['delivery'])} × {unit} + {sent} × {op}")
        if 'annual_charge' in base:
            factor=capital_recovery_factor(f['life'],f['discount']/100)
            add('annual_charge',f"초기투자 {number(f['capital'])}원 · 수명 {f['life']}년 · 할인율 {number(f['discount'])}%",
                f"{number(f['capital'])} × CRF({f['life']}, {number(f['discount'])}%) ≈ {number(f['capital'])} × {factor:.8f}")
        if 'alt_annual_net' in values:
            savings,charge = number(alt['resource_saving']),number(alt['annual_charge'])
            add('alt_annual_net',f"배관 손실 {number(f['alt_loss'])}% · 운영 순절감 {savings}원 · 연환산 투자비 {charge}원",
                f'{savings} − {charge}')
        for key,source in (('loss_heat_change','potential'),('loss_fuel_change','fuel_saved'),('loss_value_change','annual_net')):
            if key in values:
                compare = _matching_expression(f,w,f['alt_loss']) if source=='potential' else number(alt[source])
                add(key,f"배관 손실률 {loss}% → {number(f['alt_loss'])}% · 다른 조건 동일",
                    f"({compare}) − {number(base[source])}")
    focus=f['focus']
    order = dict.fromkeys((*GROUPS[focus],*rows))
    record = [rows[key] for key in order if key in rows]
    if (prompt:=missing(f,w)[1]) or not record:
        record.append((EquationValue('확인한 범위',' · '.join(f"{x['label']} {x['value']}{x['unit']}" for x in result['inputs']) or '조건 확인 중'),
                       EquationValue('계산 범위',METHOD),
                       EquationValue('추가 입력' if prompt else '공개 범위',prompt or result['summary'])))
    return tuple(list(col) for col in zip(*record,strict=True))


def summary_columns(result,record):
    return tuple(column[:4] for column in record)
