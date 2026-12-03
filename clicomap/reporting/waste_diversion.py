"""Show diversion costs, weighbridge reconciliation, and displaced emissions."""

from copy import deepcopy

from clicomap.assistant.conversation_models import _envelope, _input, _metric
from clicomap.planning.waste_diversion import BILLING, COST_SCOPE, INPUTS, KIND, MASS_FIELDS, RATES, assess, missing
from clicomap.reporting.calculation_record import EquationValue


METHOD = '반출·반입·처리 물량을 나누고, 왕복 거리와 계약 기준으로 비용을 산정합니다. 같은 물질의 시설·도로 배출을 위치별로 비교합니다.'
SOURCES = [
    dict(title='판교 환경에너지시설 과업지시서 · 반출·반입 계근 및 정산 사례',
         url='https://www.g2b.go.kr/pn/pnp/pnpe/UntyAtchFile/downloadFile.do?bidPbancNo=R25BK00894891&bidPbancOrd=000&fileSeq=2&fileType=#page=3'),
    dict(title='한국환경공단 올바로 · 인계·인수 기록',url='https://www.allbaro.or.kr/06_wsi/wsi_organization.vm'),
    dict(title='국가미세먼지정보센터 · 배출량 산정방법',url='https://www.air.go.kr/contents/view.do?contentsId=4&menuId=27'),
    dict(title='국가미세먼지정보센터 · 배출원 분류',url='https://air.go.kr/contents/view.do?contentsId=3&menuId=26'),
]
LIMITATIONS = [
    '공개 과업지시서는 판교 시설의 소각 후 불연물·슬래그 매립 사례입니다. 계근 절차만 참고하며, 생활폐기물 정기점검 반출의 실적·단가·계수를 대입하지 않습니다.',
    '기간·반출 건·폐기물 종류가 같은 계근자료를 비교합니다. 반입과 처리의 차이는 재고·이월·반려 등을 대조할 항목입니다.',
    '기준 비용은 동일 처리량에 대해 줄일 수 있는 운전비입니다. 고정비, 재가동비, 열 회수 수입과 계약의 거리 할증은 입력한 단가에 포함된 경우에만 반영됩니다.',
    '시설과 차량에 같은 물질의 직접 배출계수를 적용합니다. 지방 경계별 합계에는 관외 처리 위치와 관내 운행거리가 필요합니다. 농도·건강영향은 별도 분석이 필요합니다.',
]
LABELS = {
    'plan':('기간 계획 반출량','톤'),
    'dispatched_t':('발송지 반출량','톤'),
    'received_t':('외부 처리장 반입량','톤'),
    'treated_t':('외부 최종 처리량','톤'),
    'route_gap':('반입량 − 발송량','톤'),
    'receipt_gap':('반입량 − 최종 처리량','톤'),
    'minimum_trips':('기간 합산 하한','회'),
    'daily_trips':('일별 필요 배차','회/일'),
    'trips':('기간 왕복 운행 횟수','회'),
    'distance':('기간 차량 주행거리','차량·km'),
    'previous_distance':('기존 거리의 기간 주행량','차량·km'),
    'haul_cost':('운송비','원'),
    'haul_cost_change':('거리 변경에 따른 운송비 차이','원'),
    'treatment_cost':('외부 위탁비','원'),
    'avoided_cost':('관내 운전비 회피액','원'),
    'alternative_cost':('대안 변동비 합계','원'),
    'net_cost':('기준 대비 순 추가비용','원'),
    'avoided_emissions':('관내 소각 회피 배출','kg'),
    'destination_emissions':('외부 처리 추가 배출','kg'),
    'road_emissions':('도로 왕복 추가 배출','kg'),
    'road_emissions_change':('거리 변경에 따른 도로 배출 차이','kg'),
    'local_net':('관내 순배출 변화','kg'),
    'outside_net':('관외 순배출 변화','kg'),
    'system_emissions':('전체 순배출 변화','kg'),
}
GROUPS = {
    'cost':('net_cost','avoided_cost','haul_cost','treatment_cost','alternative_cost','distance','trips'),
    'distance':('haul_cost_change','road_emissions_change','distance','previous_distance','haul_cost','trips'),
    'evidence':('route_gap','receipt_gap','dispatched_t','received_t','treated_t','plan'),
    'emissions':('system_emissions','local_net','outside_net','avoided_emissions','destination_emissions','road_emissions'),
}
CALCULATIONS = {
    'cost':('net_cost','avoided_cost','haul_cost','treatment_cost'),
    'distance':('haul_cost_change','road_emissions_change','distance'),
    'evidence':('route_gap','receipt_gap'),
    'emissions':('avoided_emissions','destination_emissions','road_emissions'),
}
TITLES = {
    'cost':'폐기물 외부 반출 · 운송과 처리 비용',
    'distance':'폐기물 외부 반출 · 왕복 거리 변경',
    'evidence':'폐기물 외부 반출 · 물량 기록 대조',
    'emissions':'폐기물 외부 반출 · 관내외 배출 변화',
}


def number(value):
    return f'{value:,.4f}'.rstrip('0').rstrip('.')


def _summary(fields,work):
    focus = fields['focus']
    if focus=='evidence':
        return ('실제 운반량은 발송지의 차량별 반출 계근표에서 확인하고 수용 처리장의 반입 계근표로 대조하세요. '
                '계약량은 예정값입니다. 최종 처리량은 같은 건의 처리 기록에서 따로 확인하세요.')
    if focus=='distance':
        summary = '같은 왕복 횟수에서 거리 변경은 차량 주행량, km당 운송비, km당 도로 배출에 반영됩니다. 톤·회당 계약단가는 거리 변경만으로 조정하지 않습니다.'
        if 'previous_distance' in work:
            summary = f"기간 총 주행 {number(work['previous_distance'])} → {number(work['distance'])} 차량·km. " + summary
        if 'haul_cost_change' in work:
            summary = f"운송비 차이 {number(work['haul_cost_change'])}원. " + summary
        return summary
    if focus=='emissions':
        species = fields.get('species','같은 물질')
        parts = []
        for key,role,prefix in (('avoided_emissions','관내 소각','−'),('destination_emissions','외부 처리','+'),('road_emissions','도로','+')):
            if key in work:
                parts.append(f'{role} {prefix}{number(work[key])}kg')
        summary = f'{species} · '+ ' · '.join(parts)+'.' if parts else '관내 소각에서 줄어드는 배출과 외부 처리·도로에서 늘어나는 배출을 분리합니다.'
        if 'system_emissions' in work:
            summary += f" 전체 순변화 {number(work['system_emissions'])}kg."
        if 'road_emissions' in work and 'local_net' not in work:
            summary += ' 도로의 관내·관외 배분은 경계별 이동 정보가 필요합니다.'
        return summary
    if 'net_cost' in work:
        summary = (f"기준 대비 순 추가비용 {number(work['net_cost'])}원. "
                   f"외부 위탁 {number(work['treatment_cost'])}원, 관내 운전비 회피 {number(work['avoided_cost'])}원.")
        summary += f" 운송비 {number(work['haul_cost'])}원." if 'haul_cost' in work else ' 운송비는 외부 위탁단가에 포함됩니다.'
    else:
        summary = '같은 폐기물량을 기준으로 관내 회피 가능 운전비, 외부 처리비, 운송비를 대조합니다.'
    if fields.get('include_return'):
        summary += (' 왕복 거리에 공차 복귀가 포함됩니다.' if 'round' in work else
                    ' 공차 복귀도 포함합니다. 회당 왕복 거리 또는 적재 편도와 공차 복귀 거리를 알려주세요.')
    return summary


def ordered_keys(fields,work):
    return tuple(key for key in GROUPS[fields['focus']] if key in work)


def build(fields,question):
    fields = deepcopy(fields)
    work = assess(fields)
    focus = fields['focus']
    actual = any(key in fields for key in MASS_FIELDS[1:])
    basis = '사용자 입력 계근·처리 기록 · 원본 미대조' if actual else '사용자가 확인한 계획 전량 처리 시나리오'
    inputs = [_input(label,fields[key],unit,'사용자 입력 · 현장 원본 미대조')
              for key,(label,unit,_,_) in INPUTS.items() if key in fields]
    if 'origin' in fields:
        inputs.insert(0,_input('반출지',fields['origin']['name'],'','사용자 지정 지역'))
    if 'species' in fields:
        inputs.append(_input('같은 배출물질',fields['species']))
    if 'cost_scope' in fields:
        inputs.append(_input('위탁비 경계',next(label for label,value in COST_SCOPE.items() if value==fields['cost_scope'])))
    if 'billing_basis' in fields:
        inputs.append(_input('위탁비 정산 기준',next(label for label,value in BILLING.items() if value==fields['billing_basis'])))
    for key,label in (('plan_all','계획량 전량 인수·처리'),('matched','같은 반출 건·기간'),('same_service','관내 기준안 동일 처리량'),
                      ('destination_outside','관외 수용시설')):
        if key in fields:
            inputs.append(_input(label,'확인' if fields[key] else '불일치','','사용자 확인'))
    metrics = [_metric(label,work[key],unit,basis if key in MASS_FIELDS or key in ('route_gap','receipt_gap')
                      else '사용자가 제공한 조건의 계산') for key,(label,unit) in LABELS.items() if key in work]
    mass = [{'항목':INPUTS[key][0],'값 (톤)':fields[key],'자료 상태':'사용자 입력 · 원본 미대조'}
            for key in MASS_FIELDS if key in fields]
    if not actual and 'treated_t' in work:
        mass.extend({'항목':LABELS[key][0],'값 (톤)':work[key],'자료 상태':'계획 전량 처리 가정'} for key in MASS_FIELDS[1:])
    tables = {}
    for group,title in (('cost','비용과 배차'),('emissions','관내외 배출'),('distance','거리 변경의 영향')):
        rows = [{'항목':LABELS[key][0],'값':work[key],'단위':LABELS[key][1]} for key in GROUPS[group] if key in work]
        if rows and (group!='distance' or 'previous_distance' in work):
            tables[title] = rows
    if mass:
        tables['반출·반입·처리 물량 원장'] = mass
    if actual and fields.get('matched'):
        tables['계근·처리 범위 대조'] = [{'항목':LABELS[key][0],'값 (톤)':work[key]}
                                      for key in ('route_gap','receipt_gap') if key in work]
        if not tables['계근·처리 범위 대조']:
            tables.pop('계근·처리 범위 대조')
    pending = not any(key in work for key in CALCULATIONS[focus])
    return _envelope(KIND,TITLES[focus],_summary(fields,work),metrics,[],inputs,
                     dict(work=work,method=METHOD,source_snapshot={'sources':SOURCES},focus=focus,scope_pending=pending),
                     LIMITATIONS,adapter_request={'fields':fields,'question':question},tables=tables)


def validate_result(result):
    data = result['adapter_request']
    if build(data['fields'],data['question'])!=result:
        raise ValueError('외부 반출 계산 기록이 재계산과 일치하지 않습니다.')


def columns(result):
    fields = result['adapter_request']['fields']
    work = result['document']['work']
    rows = {}

    def f(key):
        return number(fields[key])

    def w(key):
        return number(work[key])

    def add(key,given,formula):
        if key in work:
            label,unit = LABELS[key]
            output = f'{w(key)} {unit}'
            rows[key] = (EquationValue(label,given),EquationValue(label,formula+' = '+output),EquationValue(label,output))

    if 'plan' in work:
        if {'daily_plan','days'}<=fields.keys():
            add('plan',f"{f('daily_plan')} 톤/일 · {f('days')} 일",f"{f('daily_plan')} × {f('days')}")
        else:
            add('plan',f"{f('total_plan')} 톤 · 기간 합계",f"{f('total_plan')} (입력값)")
    for key in MASS_FIELDS[1:]:
        if key in work:
            add(key,'사용자 입력 계근·처리값' if key in fields else '계획 전량 처리 가정',w(key))
    for key,left,right in (('route_gap','received_t','dispatched_t'),('receipt_gap','received_t','treated_t')):
        if key in work:
            add(key,'같은 반출 건의 기록',f'{w(left)} − {w(right)}')
    if 'minimum_trips' in work:
        add('minimum_trips',f"{w('plan')} 톤 · {f('payload')} 톤/회",f"⌈{w('plan')} ÷ {f('payload')}⌉")
    if 'trips' in work:
        if 'daily_trips' in work:
            add('daily_trips',f"{f('daily_plan')} 톤/일 · {f('payload')} 톤/회",f"⌈{f('daily_plan')} ÷ {f('payload')}⌉")
            add('trips',f"{w('daily_trips')} 회/일 · {f('days')} 일",f"⌈{f('daily_plan')} ÷ {f('payload')}⌉ × {f('days')}")
        else:
            add('trips','사용자 입력 기간 왕복 횟수',w('trips'))
    if 'distance' in work:
        leg = f"({f('loaded')} + {f('empty')})" if {'loaded','empty'}<=fields.keys() else w('round')
        add('distance',f"{w('trips')} 회 · {w('round')} km/회 (공차 포함)",f"{w('trips')} × {leg}")
    if 'previous_distance' in work:
        add('previous_distance',f"{w('trips')} 회 · 기존 {f('previous_round')} km/회",f"{w('trips')} × {f('previous_round')}")
    if 'treatment_cost' in work:
        amount = w('billable_amount')
        basis = INPUTS[fields['billing_basis']][0] if 'billing_basis' in fields else '계획 전량 처리 가정'
        add('treatment_cost',f"{basis} · {amount} 톤 · {f('treatment')} 원/톤",f"{amount} × {f('treatment')}")
    for key,amount,rate in (('avoided_cost','treated_t','local_avoid'),
                            ('avoided_emissions','treated_t','local_ef'),('destination_emissions','treated_t','foreign_ef'),
                            *(('haul_cost',activity,rate) for activity,rate in zip(('distance','trips','dispatched_t'),RATES,strict=True))):
        if key in work and rate in fields:
            add(key,f"{w(amount)} {LABELS[amount][1]} · {f(rate)} {INPUTS[rate][1]}",f'{w(amount)} × {f(rate)}')
    if 'haul_cost_change' in work:
        add('haul_cost_change','같은 횟수·계약 단가',
            f"({w('distance')} − {w('previous_distance')}) × {f('km_rate')}" if 'km_rate' in fields else '거리와 무관한 톤·회당 단가 → 0')
    if 'alternative_cost' in work:
        separate = 'haul_cost' in work
        add('alternative_cost','외부 처리와 운송' if separate else '운송 포함 위탁비',
            f"{w('treatment_cost')} + {w('haul_cost')}" if separate else w('treatment_cost'))
    if 'net_cost' in work:
        add('net_cost',f"외부 대안 {w('alternative_cost')} 원 · 관내 회피 {w('avoided_cost')} 원",
            f"{w('alternative_cost')} − {w('avoided_cost')}")
    if 'road_emissions' in work:
        if 'combined_ef' in fields:
            add('road_emissions',f"{w('distance')} 차량·km · {f('combined_ef')} g/km",f"{w('distance')} × {f('combined_ef')} ÷ 1,000")
        else:
            add('road_emissions','적재·공차 거리와 각 차량 배출계수',
                f"({w('loaded_distance')} × {f('loaded_ef')} + {w('empty_distance')} × {f('empty_ef')}) ÷ 1,000")
    if 'road_emissions_change' in work:
        add('road_emissions_change','같은 횟수·왕복 차량계수',
            f"({w('distance')} − {w('previous_distance')}) × {f('combined_ef')} ÷ 1,000")
    if 'system_emissions' in work:
        add('system_emissions',f"외부 {w('destination_emissions')} kg · 도로 {w('road_emissions')} kg · 관내 회피 {w('avoided_emissions')} kg",
            f"{w('destination_emissions')} + {w('road_emissions')} − {w('avoided_emissions')}")
    if 'local_net' in work:
        geo = f('inside') if 'inside' in fields else f"({f('inside_loaded')} + {f('inside_empty')})"
        terms = (f"{geo} × {f('combined_ef')}" if 'combined_ef' in fields else
                 f"({f('inside_loaded')} × {f('loaded_ef')} + {f('inside_empty')} × {f('empty_ef')})")
        add('local_net',f"{geo} km/회 관내 · 관내 소각 회피",
            f"{w('trips')} × {terms} ÷ 1,000 − {w('avoided_emissions')}")
        add('outside_net','전체 도로 − 관내 도로 + 외부 처리',
            f"{w('road_emissions')} − {w('inside_road')} + {w('destination_emissions')}")
    order = dict.fromkeys((*ordered_keys(fields,work),*rows))
    record = [rows[key] for key in order if key in rows]
    if (prompt:=missing(fields,work)[1]) or not record:
        record.append((EquationValue('확인한 범위',' · '.join(f"{x['label']} {x['value']}{x['unit']}" for x in result['inputs']) or '입력 확인 중'),
                       EquationValue('계산 범위',METHOD),EquationValue('추가 입력' if prompt else '확인할 기록',prompt or result['summary'])))
    return tuple(list(col) for col in zip(*record,strict=True))


def summary_columns(result,record):
    return tuple(column[:4] for column in record)
