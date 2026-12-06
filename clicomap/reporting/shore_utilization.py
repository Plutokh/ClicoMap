"""Financial break-even for annual shore-power energy utilization."""

from decimal import Decimal
from math import isclose, isfinite

from clicomap.planning.field_costs import capital_recovery_factor

from .shore_cost_boundary import SOURCE, format_value
from .worked_model import EquationValue


KIND = 'shore_utilization'
VIEW = {'operator':'설비 운영자', 'ship':'선사'}
BASIS = {'operations':'연간 운영만', 'investment':'투자비 포함'}
COMMON = {
    'energy': ('연간 최대 전환 전력량','kWh'),
    'fixed': ('연간 추가 고정운영비','원'),
    'year': ('가격 기준','년'),
    'capital': ('순 초기투자비','원'),
    'years': ('투자 평가기간','년'),
    'discount': ('할인율','%'),
    'usage': ('전력량 이용률','%'),
}
RATES = {
    'operator': {'income_rate': ('판매 단가','원/kWh'), 'cost_rate': ('변동비 단가','원/kWh')},
    'ship': {'income_rate': ('선내 발전 회피단가','원/kWh'), 'cost_rate': ('육상전력 이용단가','원/kWh')},
}
METHOD = '같은 설비 범위의 연간 전환 가능 전력량, 단위 기여액과 추가 고정비로 손익분기 이용률을 계산합니다.'


def missing(fields):
    for key, prompt in (
        ('perspective','누구의 비용과 수입을 비교할까요? 설비 운영자 또는 선사 기준을 선택해 주세요.'),
        ('basis','연간 운영비만 비교할까요, 초기 투자비까지 포함할까요?'),
        ('energy','100% 이용할 때 같은 대상 선박·선석에서 1년간 육상전력으로 전환할 수 있는 최대 전력량을 알려주세요. kWh, MWh 또는 GWh로 입력할 수 있습니다.'),
        ('income_rate',None),('cost_rate',None),
        ('fixed','해당 주체의 연간 추가 고정운영비는 얼마인가요? 없으면 0원으로 알려주세요.'),
        ('year','비용과 단가에 적용할 같은 가격 기준 연도를 알려주세요.'),
    ):
        if key not in fields:
            if prompt is None:
                label,unit = RATES[fields['perspective']][key]
                prompt = f'{label}를 {unit}로 알려주세요.'
            return key, prompt
    if fields['basis']=='investment':
        for key in ('capital','years','discount'):
            if key not in fields:
                label,unit = COMMON[key]
                return key, f'{label}를 {unit} 단위로 알려주세요.'
    return None,None


def assess(fields):
    """Apply constant annual quantities, unit rates and additional fixed costs."""
    limits = {'energy':1e15,'fixed':1e15,'capital':1e15,'income_rate':1e7,'cost_rate':1e7,
              'year':2199,'years':50,'discount':100,'usage':100}
    if fields.get('perspective') not in (None,*VIEW) or fields.get('basis') not in (None,*BASIS):
        raise ValueError('비교 주체와 투자비 포함 여부를 선택해 주세요.')
    for key,maximum in limits.items():
        if key not in fields:
            continue
        value = fields[key]
        minimum = {'year':1900,'years':1}.get(key,0)
        if (type(value) not in (int,float) or not isfinite(value) or not minimum<=value<=maximum
                or key=='energy' and value<=0 or key in ('year','years') and type(value) is not int):
            raise ValueError('전력량·비용·기간의 값과 단위를 확인해 주세요.')
    if missing(fields)[0]:
        return {}
    energy,fixed = (fields[key] for key in ('energy','fixed'))
    margin = float(Decimal(str(fields['income_rate']))-Decimal(str(fields['cost_rate'])))
    potential = energy*margin
    factor = capital_recovery_factor(fields['years'],fields['discount']/100) if fields['basis']=='investment' else None
    annualized = fields['capital']*factor if factor is not None else 0.
    recurring = fixed+annualized
    threshold = None
    if margin>0:
        if potential==0:
            raise ValueError('정규화한 전력량과 단위 기여액의 범위를 확인해 주세요.')
        threshold = 100*(recurring/potential)
        if not isfinite(threshold):
            raise ValueError('정규화한 전력량과 단위 기여액의 범위를 확인해 주세요.')
        if isclose(threshold,100,rel_tol=1e-12):
            threshold = 100.
        outcome = 'beyond_capacity' if threshold>100 else 'break_even'
    elif recurring==0:
        outcome = 'always_equal' if margin==0 else 'only_zero'
    else:
        outcome = 'no_break_even'
    work = dict(margin=margin,potential=potential,annualized=annualized,annual_total=recurring,
                threshold=threshold,outcome=outcome)
    if factor is not None:
        work['annuity_factor'] = factor
    if 'usage' in fields:
        actual = energy*(fields['usage']/100)
        contribution = actual*margin
        flow = contribution-fixed
        annual_net = 0. if isclose(contribution,recurring,rel_tol=1e-12) else contribution-recurring
        work.update(energy_at_usage=actual,annual_net=annual_net)
        if factor is not None:
            work['npv'] = flow/factor-fields['capital'] if annual_net else 0.
    return work


def _decision(work):
    if work['outcome']=='break_even':
        return f"손익분기 이용률은 {format_value(work['threshold'])}%입니다."
    if work['outcome']=='beyond_capacity':
        return f"손익분기 이용률은 {format_value(work['threshold'])}%로, 입력한 최대 전력량을 모두 사용해도 비용을 회수하지 못합니다."
    if work['outcome']=='always_equal':
        return '단위 기여액과 고정비가 모두 0원이어서 모든 이용률에서 수입과 비용이 같습니다.'
    if work['outcome']=='only_zero':
        return '이용률 0%에서만 수입과 비용이 같고, 사용량이 늘면 손실이 발생합니다.'
    return '전력 1kWh당 기여액이 0원 이하라서 이용률을 높여도 고정비를 회수할 수 없습니다.'


def _shown(value,unit):
    return f"{value}년" if unit=='년' else f"{format_value(value)} {unit}"


def build(fields, question):
    from clicomap.assistant.conversation_models import _envelope, _input, _metric

    work = assess(fields)
    perspective = VIEW.get(fields.get('perspective'))
    basis = BASIS.get(fields.get('basis'))
    scope = ' · '.join(filter(None,(perspective,basis)))
    inputs = []
    if region := fields.get('region'):
        inputs.append(_input('검토 지역',region['name']))
    if scope:
        inputs.append(_input('비용 범위',scope,'','사용자 선택'))
    for key,(label,unit) in {**COMMON,**RATES.get(fields.get('perspective'),{})}.items():
        if key in fields:
            inputs.append(_input(label,fields[key],unit))
    summary = '연간 전환 가능 전력량 중 얼마를 사용해야 손익이 맞는지 계산합니다.'
    metrics = []
    if work:
        summary = f'{scope} 기준입니다. '+_decision(work)
        if work['threshold'] is not None:
            metrics.append(_metric('손익분기 이용률',work['threshold'],'%','연간 전환 가능 전력으로 나눈 이용률'))
        else:
            metrics.append(_metric('전력 1kWh당 기여액',work['margin'],'원/kWh'))
        if 'annual_net' in work:
            value = work['annual_net']
            label = '연간 등가 순액' if fields['basis']=='investment' else '연간 운영 순액'
            metrics.append(_metric(label,value,'원/년','양수는 흑자, 음수는 적자'))
            summary += f" 입력한 이용률 {format_value(fields['usage'])}%의 {label}은 {format_value(value)}원/년입니다."
            if 'npv' in work:
                metrics.append(_metric('순현재가치',work['npv'],'원','조건부 연말 현금흐름의 현재가치'))
    if work:
        summary += ' 이용률의 분모는 연간 전환 가능 전력량입니다.'
    return _envelope(KIND,'육상전력 손익분기 이용률',summary,metrics,[],inputs,
        dict(method=METHOD,work=work,source_snapshot={'sources':[SOURCE]}),
        ['이용률은 연간 전환 가능 전력량 대비 사용량입니다. 접안 횟수·시간의 비율을 그대로 적용하지 않습니다.',
         '연간 최대 전환 전력량, 단가와 운영비는 사용자 입력입니다. 이용률이 변해도 단가는 일정하다고 둡니다.',
         '투자비를 포함하면 같은 연간 이용률과 연말 현금흐름이 평가기간 동안 이어진다고 둡니다. 잔존가치와 별도 보조금·세금은 입력에 포함된 범위만 반영합니다.',
         '기본료나 수요요금이 사용량에 따라 달라지면 별도 요금 구조가 필요합니다. 배출 감축과 사회적 편익은 이 계산 범위에서 제외합니다.'],
        adapter_request={'fields':fields,'question':question},tables={})


def validate_result(result):
    req = result['adapter_request']
    if build(req['fields'],req['question']) != result:
        raise ValueError('육상전력 이용률 손익분기의 입력과 계산 기록이 일치하지 않습니다.')


def columns(result):
    fields = result['adapter_request']['fields']
    work = result['document']['work']
    number = format_value
    scope = ' · '.join(filter(None,(VIEW.get(fields.get('perspective')),BASIS.get(fields.get('basis')))))
    location = fields.get('region',{}).get('name','비교 범위')
    if 'year' in fields:
        scope = ' · '.join(filter(None,(scope,f"{fields['year']}년 가격")))
    inputs = [EquationValue(location,scope or '비용 주체·범위 확인 중')]
    for key in ('energy','fixed','usage'):
        label,unit = COMMON[key]
        if key in fields:
            inputs.append(EquationValue(label,_shown(fields[key],unit)))
    rates = RATES.get(fields.get('perspective'),{})
    if values := [f'{rates[key][0]} {_shown(fields[key],rates[key][1])}' for key in rates if key in fields]:
        inputs.append(EquationValue('단가 입력',' · '.join(values)))
    if values := [_shown(fields[key],COMMON[key][1]) for key in ('capital','years','discount') if key in fields]:
        inputs.append(EquationValue('투자비·기간·할인율',' · '.join(values)))
    if not work:
        return inputs,[EquationValue('손익분기 이용률','연간 고정비 ÷ (연간 최대 전환 전력량 × 단위 기여액) × 100')],[
            EquationValue('추가 입력',missing(fields)[1])]
    g = lambda key: number(work[key])
    v = lambda key: number(fields[key])
    equations = [EquationValue('전력 1kWh당 기여액',f"{v('income_rate')} − {v('cost_rate')} = {g('margin')} 원/kWh")]
    if 'annuity_factor' in work:
        factor = format(work['annuity_factor'],'.12g')
        recovered = f"{v('capital')} × {factor} ≈" if fields['discount'] else f"{v('capital')} ÷ {fields['years']} ="
        equations.append(EquationValue('연간 고정비',f"{v('fixed')} + {recovered} {g('annual_total')} 원/년"))
    if work['threshold'] is not None:
        equations.append(EquationValue('손익분기 이용률',f"{g('annual_total')} ÷ ({v('energy')} × {g('margin')}) × 100 = {g('threshold')}%"))
    else:
        equations.append(EquationValue('이용률 판정',f"단위 기여액 {g('margin')} 원/kWh · 연간 고정비 {g('annual_total')} 원/년"))
    if 'annual_net' in work:
        equations.append(EquationValue('입력 이용률의 연간 순액',f"{v('energy')} × {v('usage')}/100 × {g('margin')} − {g('annual_total')} = {g('annual_net')} 원/년"))
        if 'npv' in work:
            pv = f'÷ {factor}' if fields['discount'] else f"× {fields['years']}"
            sign = '≈' if fields['discount'] else '='
            equations.append(EquationValue('순현재가치',f"({g('energy_at_usage')} × {g('margin')} − {v('fixed')}) {pv} − {v('capital')} {sign} {g('npv')} 원"))
    outputs = [EquationValue(row['label'],_shown(row['value'],row['unit'])) for row in result['metrics']]
    if work['threshold'] is None:
        outputs.insert(0,EquationValue('이용률 판정',_decision(work)))
    return inputs,equations,outputs
