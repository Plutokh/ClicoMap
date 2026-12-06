"""A common service boundary for seasonal shore-power operation, bills and equipment."""

from decimal import Decimal
from math import isfinite

from .shore_cost_boundary import format_value
from .worked_model import EquationValue


MODES = {
    'seasonal': '겨울 지원과 연중 육상전력 지원',
    'threshold': '전기요금과 접속시간 손익분기',
    'reconcile': '접속 원장과 전력 청구 대조',
    'equipment': '반복 접속과 일회 장비 투자',
}
SEASONS = {'winter':'겨울', 'rest':'겨울 외 기간'}
SPECS = {
    **{f'{season}_{key}': (f'{label} {name}',unit,limit) for season,label in SEASONS.items()
       for key,name,unit,limit in (
           ('kwh','사용 전력량','kWh',1e12),('calls','육상전력 이용 횟수','회',1e6),
           ('hours','회당 실제 접속시간','시간',8760),('total_hours','합산 접속시간','시간',1e7),
           ('load','접속 중 평균 전기부하','kW',1e6))},
    'ship_factor': ('선내 전기 생산 NOx 계수','g/kWh',1000),
    'grid_factor': ('소비단 전력 NOx 계수','g/kWh',1000),
    'evaluation_year': ('평가 기준연도','년',2199),
    'seasonal_rate': ('계절 공통 전력량 단가','원/kWh',1e6),
    'winter_rate': ('겨울 전력량 단가','원/kWh',1e6),
    'rest_rate': ('겨울 외 기간 전력량 단가','원/kWh',1e6),
    'price_before': ('기준 전기 단가','원/kWh',1e6),
    'price_after': ('변경 전기 단가','원/kWh',1e6),
    'avoid_price': ('선내 발전 회피단가','원/kWh',1e6),
    'fixed': ('연간 추가 고정비','원',1e14),
    'load': ('접속 중 평균 전기부하','kW',1e6),
    'available': ('연간 접속 가능시간','시간',8760),
    'meter_kwh': ('접속 원장 전력량 합계','kWh',1e12),
    'billed_kwh': ('전력량 청구서 합계','kWh',1e12),
    'quantity': ('중복을 뺀 신규 장비 수','대',1e6),
    'asset_price': ('장비당 초기 투자비','원',1e12),
    'annual_calls': ('연간 육상전력 이용 횟수','회',1e6),
}
INTEGER = {'winter_calls','rest_calls','annual_calls','quantity','evaluation_year'}
USAGE_KEYS = tuple(f'{season}_{key}' for season in SEASONS for key in ('kwh','calls','hours','total_hours','load'))
FACTORS = ('ship_factor','grid_factor')
SEASONAL_PRICES = ('seasonal_rate','winter_rate','rest_rate')
MODE_KEYS = {
    'seasonal': ('evaluation_year',*USAGE_KEYS,*FACTORS,*SEASONAL_PRICES),
    'threshold': ('price_before','price_after','avoid_price','fixed','load','available'),
    'reconcile': ('meter_kwh','billed_kwh'),
    'equipment': ('quantity','asset_price','annual_calls'),
}
EPA = {'title':'미국 EPA 항만 활동자료 지침 · 연간 접안과 육상전력 공급량',
       'url':'https://www.epa.gov/system/files/documents/2026-06/ports-program-guide-activity-data-collection-2026-06.pdf'}
NABO = {'title':'국회예산정책처 · 2021회계연도 결산 분석 277쪽 · 항만 AMP 이용',
        'url':'https://www.nabo.go.kr/board/file/down.do?fid=33317111'}
IPA_TERMINAL = {'title':'인천항만공사 · 국제여객터미널 위치 및 운영 현황',
                'url':'https://www.icpa.or.kr/icferry/content/view.do?contentKey=35&menuKey=20'}
IPA_PORT = {'title':'인천항만공사 ESG 2024년 · 인천항 전체 육상전원 활용실적',
            'url':'https://www.icpa.or.kr/content/view.do?contentKey=1105&menuKey=3963'}
RECONCILIATION = ('선박의 IMO 번호·선석·접속 ID로 실제 공급 시작·종료를 맞추고, 전력량은 같은 계량기와 검침 시작·종료 기준으로 집계하세요. '
                  '접속이 월말을 넘으면 시간 간격별 kWh나 중간 검침으로 나눕니다. 선석 공용부하와 접속 중복도 확인하세요.')
CONFIRM_METER = '같은 계량기와 검침기간입니다'


def _usage(fields,season):
    kwh,calls,hours,total,load = (fields.get(f'{season}_{key}') for key in ('kwh','calls','hours','total_hours','load'))
    if kwh is not None:
        return kwh, f'{format_value(kwh)} (전력량 직접 입력)'
    if total==0:
        return 0, '합산 접속 0시간'
    if total is not None and load is not None:
        return total*load, f'{format_value(total)} × {format_value(load)}'
    if calls==0:
        return 0, '이용 0회'
    if None not in (calls,hours,load):
        return calls*hours*load, ' × '.join(format_value(value) for value in (calls,hours,load))
    return None, None


def _seasonal_rate(fields,season):
    return fields.get(season+'_rate',fields.get('seasonal_rate'))


def missing(fields):
    mode = fields['intent']
    if mode=='seasonal':
        for season,label in SEASONS.items():
            if _usage(fields,season)[0] is not None:
                continue
            if not any(f'{season}_{key}' in fields for key in ('calls','hours','total_hours','load')):
                return (season+'_kwh',), (f'{label}에 사용할 육상전력량을 kWh로 알려주세요. '
                                         '접속 중 평균 전기부하와 합산 접속시간, 또는 이용 횟수와 회당 실제 접속시간으로도 계산할 수 있습니다.')
            if f'{season}_total_hours' in fields:
                return (season+'_load',), f'{label}의 접속시간 가중 평균 전기부하를 kW로 알려주세요.'
            gaps = tuple(f'{season}_{key}' for key in ('calls','hours','load') if f'{season}_{key}' not in fields)
            return gaps, ' · '.join(SPECS[key][0] for key in gaps)+'을 알려주세요.'
        if fields.get('want_bill'):
            if not any(key in fields for key in SEASONAL_PRICES):
                return ('seasonal_rate',), '계절에 공통인 전력량 단가를 원/kWh로 알려주세요. 요금이 다르면 겨울과 겨울 외 단가를 각각 입력할 수 있습니다.'
            gaps = tuple(season+'_rate' for season in SEASONS if _seasonal_rate(fields,season) is None)
            if gaps:
                return gaps, ' · '.join(SPECS[key][0] for key in gaps)+'를 원/kWh로 알려주세요.'
        if fields.get('want_nox') or any(key in fields for key in FACTORS):
            gaps = tuple(key for key in FACTORS if key not in fields)
            if gaps:
                return gaps, ' · '.join(SPECS[key][0] for key in gaps)+'를 g/kWh로 알려주세요.'
        return (), ''
    if mode=='reconcile' and not fields.get('same_meter'):
        if fields.get('same_meter') is False:
            return ('same_meter',), '같은 계량기에서 같은 검침 시작·종료에 해당하는 자료끼리 다시 맞춰 주세요.'
        return ('same_meter',), '두 자료의 계량기와 검침 시작·종료가 모두 같은가요? 확인되면 kWh 차이를 계산할 수 있습니다.'
    required = MODE_KEYS[mode]
    if mode=='threshold':
        required = required[:-1]
    if mode=='equipment':
        required = required[:-1]
    gaps = tuple(key for key in required if key not in fields)
    if gaps:
        prompt = ' · '.join(f'{SPECS[key][0]}({SPECS[key][1]})' for key in gaps)+'을 알려주세요.'
        if mode=='threshold' and 'fixed' in gaps:
            prompt += ' 추가 고정비가 없으면 연간 0원으로 입력할 수 있습니다.'
        return gaps,prompt
    return (), ''


def _rows(fields):
    mode = fields['intent']
    if mode not in MODES:
        raise ValueError('검토 범위를 확인해 주세요.')
    for key,(_,_,limit) in SPECS.items():
        if key not in fields:
            continue
        value = fields[key]
        lower = 1900 if key=='evaluation_year' else 0
        if (type(value) not in (int,float) or not isfinite(value) or not lower<=value<=limit
                or key in INTEGER and type(value) is not int or key=='load' and value==0):
            raise ValueError(SPECS[key][0]+'의 값과 단위를 확인해 주세요.')

    def row(label,formula,value,unit,basis='사용자 입력 조건의 계산'):
        return dict(label=label,formula=formula,value=value,unit=unit,basis=basis)

    if mode=='seasonal':
        if any(fields.get(season+'_calls')==0 and any(fields.get(season+'_'+key,0)>0 for key in ('kwh','total_hours'))
               for season in SEASONS):
            raise ValueError('이용 횟수 0회와 양의 전력량·합산 접속시간이 같은 계절에 함께 입력됐습니다.')
        winter,winter_formula = _usage(fields,'winter')
        rest,rest_formula = _usage(fields,'rest')
        rows = [row(label+' 육상전력량',formula,value,'kWh') for label,formula,value in
                (('겨울',winter_formula,winter),('겨울 외 기간',rest_formula,rest)) if value is not None]
        if winter is None or rest is None:
            return rows
        total = winter+rest
        rows.append(row('연중 지원 육상전력량',f'{format_value(winter)} + {format_value(rest)}',total,'kWh'))
        if all(key in fields for key in FACTORS):
            ship,grid = (fields[key] for key in FACTORS)
            margin = float(Decimal(str(ship))-Decimal(str(grid)))
            for label,kwh in (('겨울 지원',winter),('연중 지원',total)):
                rows.append(row(label+' 순NOx 감축',
                    f'{format_value(kwh)} × ({format_value(ship)} − {format_value(grid)}) ÷ 1,000',
                    kwh*margin/1000,'kg','동일 선내·소비단 계수 적용 · 음수는 순증가'))
        winter_rate, rest_rate = (_seasonal_rate(fields,season) for season in SEASONS)
        if winter_rate is not None and rest_rate is not None:
            winter_cost = Decimal(str(winter))*Decimal(str(winter_rate))
            rest_cost = Decimal(str(rest))*Decimal(str(rest_rate))
            winter_formula = f'{format_value(winter)} × {format_value(winter_rate)}'
            rest_formula = f'{format_value(rest)} × {format_value(rest_rate)}'
            charge_basis = '사용자 입력 단가의 연간 전력량 요금'
            rows.extend((row('겨울 지원 전력량 요금',winter_formula,float(winter_cost),'원/년',charge_basis),
                         row('연중 지원 전력량 요금',f'({winter_formula}) + ({rest_formula})',float(winter_cost+rest_cost),'원/년',charge_basis),
                         row('연중 지원 추가 전력량 요금',rest_formula,float(rest_cost),'원/년',charge_basis)))
        return rows
    if missing(fields)[0]:
        return []
    if mode=='threshold':
        avoid,load,fixed = (fields[key] for key in ('avoid_price','load','fixed'))
        rows = []
        for label,price in (('기준 요금',fields['price_before']),('변경 요금',fields['price_after'])):
            contribution = load*float(Decimal(str(avoid))-Decimal(str(price)))
            substitution = f'{format_value(load)} × ({format_value(avoid)} − {format_value(price)})'
            if contribution<=0:
                state = ('모든 시간에서 동일' if contribution==0 else '0시간에서만 동일') if fixed==0 else '회수 불가'
                rows.append(row(label+' 손익분기',f'{substitution} = {format_value(contribution)} 원/시간',state,'',
                                '연간 고정비 '+format_value(fixed)+'원'))
                continue
            threshold = fixed/contribution
            if not isfinite(threshold):
                raise ValueError('단가 차이와 평균 부하의 단위를 확인해 주세요.')
            blocked = ' · 접속 가능시간 초과' if threshold>fields.get('available',float('inf')) else ''
            rows.append(row(label+' 손익분기',f'{format_value(fixed)} ÷ [{substitution}]',
                            threshold,'시간/년','고정비와 연간 변동비 절감 균형'+blocked))
        return rows
    if mode=='reconcile':
        meter,bill = (fields[key] for key in ('meter_kwh','billed_kwh'))
        return [row('원장 − 청구 전력량',f'{format_value(meter)} − {format_value(bill)}',
                    meter-bill,'kWh','같은 계량기·검침기간이라고 사용자 확인')]
    size,price = (fields[key] for key in ('quantity','asset_price'))
    return [row('일회 초기 투자비',f'{format_value(size)} × {format_value(price)}',size*price,'원',
                '고유 신규 장비 수 × 장비당 초기 단가')]


def _display(value,unit):
    return ' '.join(filter(None,(format_value(value) if isinstance(value,(int,float)) else value,unit)))


def build(fields,question):
    from clicomap.assistant.conversation_models import _envelope, _input, _metric

    mode = fields['intent']
    rows = _rows(fields)
    pending = missing(fields)[1]
    limit = {
        'seasonal':'같은 12개월 안의 12~2월을 겨울로 두고 그 외 기간을 합칩니다. 접속 중 평균 부하는 접속시간으로 가중하거나 일정하다고 가정합니다. '
                   '같은 전기를 선내 발전으로 공급했을 때의 NOx와 비교합니다. 지원으로 추가되는 접속량에는 지원이 없을 때의 이용량이 필요합니다.',
        'threshold':'같은 전력 서비스와 가격 기준에서 선사 관점의 비교입니다. 추가 고정비와 변동단가를 입력한 범위만 적용합니다. 설비 투자는 회수기간·할인율과 따로 평가합니다.',
        'reconcile':'대조한 차이는 원장과 청구의 kWh 차이입니다. 차이의 원인, 항차별 비용 배분 및 청구 금액은 별도 확인합니다.',
        'equipment':'같은 선박이나 장비의 반복 이용은 투자 횟수에 반영하지 않습니다. 설치비·보조금과 전력·정비 운영비는 별도입니다.',
    }[mode]
    sources = [EPA]
    context = ''
    if fields.get('region','').startswith('인천'):
        sources += [IPA_TERMINAL,NABO,IPA_PORT]
        context = ('연수구 송도의 신국제여객부두 3개 선석은 2022년 2월까지 누적 129항차가 이용했습니다. '
                   '2024년 6.25GWh는 인천항 전체 활용실적입니다. 두 수치는 요청한 지역과 기간의 계절별 입력을 대신하지 않습니다.')
    inputs = [_input('대상 지역',fields['region'])] if fields.get('region') else []
    inputs += [_input(label,fields[key],unit) for key,(label,unit,_) in SPECS.items() if key in fields and key in MODE_KEYS[mode]]
    if mode=='reconcile' and fields.get('same_meter'):
        inputs.append(_input('범위 대조','동일 계량기·검침기간','','사용자 확인'))
    if fields.get('uses_calls'):
        inputs.append(_input('활동량 단위','이용 접안 횟수','','사용자 확인 · 고유 선박 수와 별도'))
    show = [item for item in rows if item['label']!='겨울 외 기간 육상전력량']
    if mode=='seasonal':
        if fields.get('focus')=='nox':
            show = [item for item in show if not item['label'].endswith('전력량 요금')]
        show = show[-3:]
        if all(_seasonal_rate(fields,season) is not None for season in SEASONS):
            limit += ' 전력량 요금은 입력한 원/kWh만 적용합니다. 기본·수요 요금, 세금과 공공 지원금은 별도입니다.'
    summary = '. '.join(f"{item['label']} {_display(item['value'],item['unit'])}"
                        + (' · 접속 가능시간 초과' if item['basis'].endswith('접속 가능시간 초과') else '') for item in show)
    if mode=='seasonal' and rows and not show:
        summary = '겨울 외 기간 육상전력량 '+_display(rows[0]['value'],'kWh')
    if mode=='reconcile' and not rows and all(key in fields for key in MODE_KEYS[mode]):
        meter,bill = (format_value(fields[key]) for key in MODE_KEYS[mode])
        summary = f'접속 원장 {meter}kWh와 전력 청구서 {bill}kWh를 기록했습니다.'
    guidance = RECONCILIATION if mode=='reconcile' else (
        '장비 투자비는 고유한 신규 장비에 한 번만 적용합니다.' if mode=='equipment' else '')
    if mode=='equipment' and 'annual_calls' in fields:
        guidance = f"연간 이용 {fields['annual_calls']:,}회입니다. "+guidance
    parts = [part.rstrip('.') for part in (summary,guidance,context if not rows else '') if part]
    summary = '. '.join(parts)+'.' if parts else MODES[mode]+'에 필요한 조건을 확인합니다.'
    metrics = [_metric(item['label'],item['value'],item['unit'],item['basis']) for item in (show or rows)]
    proof = [{'항목':item['label'],'대입식':item['formula'],'계산값':item['value'],'단위':item['unit'],'범위':item['basis']} for item in rows]
    tables = {'대입과 검산':proof} if proof else {}
    document = dict(method=MODES[mode],results={row['label']:row['value'] for row in rows},source_snapshot={'sources':sources})
    if not rows and pending:
        document['scope_pending'] = pending
    return _envelope('shore_berth',MODES[mode],summary,metrics,[],inputs,document,
                     [limit,*([context] if context else [])],adapter_request={'fields':fields,'question':question},tables=tables)


def columns(result):
    fields = result['adapter_request']['fields']
    mode = fields['intent']
    _,prompt = missing(fields)
    if mode=='seasonal':
        groups = []
        for season in SEASONS:
            if season+'_kwh' in fields:
                operands = ('kwh',)
            elif season+'_total_hours' in fields:
                operands = ('total_hours','load')
            else:
                operands = ('calls','hours','load')
            groups.append(tuple(f'{season}_{key}' for key in operands))
        groups.append(FACTORS)
    elif mode=='threshold':
        groups = [('price_before','price_after','avoid_price'),('load','fixed','available')]
    else:
        groups = [MODE_KEYS[mode]]
    inputs = []
    for group in groups:
        parts = [f'{SPECS[key][0]} {_display(fields[key],SPECS[key][1])}' for key in group if key in fields]
        if parts:
            inputs.append(EquationValue('입력 조건',' · '.join(parts)))
    if fields.get('same_meter'):
        inputs.append(EquationValue('검침 범위','같은 계량기와 검침기간이라고 확인'))
    if year:=fields.get('evaluation_year'):
        inputs.insert(0,EquationValue('평가 기준연도',f'{year}년'))
    if fields.get('uses_calls') and not inputs:
        inputs.append(EquationValue('활동량 기준','이용 접안 횟수'))
    rows = result['tables'].get('대입과 검산',[])
    displayed = {item['label'] for item in result['metrics']}
    if mode=='seasonal' and '연중 지원 추가 전력량 요금' in displayed:
        values = result['document']['results']
        inputs = [EquationValue(label, f"{_usage(fields,season)[1]} → {_display(values[label+' 육상전력량'],'kWh')}"
                                f" · {_display(_seasonal_rate(fields,season),'원/kWh')}") for season,label in SEASONS.items()]
    equations = [EquationValue(row['항목'],row['대입식'] if isinstance(row['계산값'],str) else
                               row['대입식']+' = '+_display(row['계산값'],row['단위']))
                 for row in rows if row['항목'] in displayed]
    outputs = [EquationValue(item['label'],_display(item['value'],item['unit'])) for item in result['metrics']]
    if prompt and not outputs:
        outputs.append(EquationValue('추가 입력',prompt))
    return (inputs or [EquationValue('검토 범위',MODES[mode])],
            equations or [EquationValue('계산에 필요한 조건',RECONCILIATION if mode=='reconcile' else prompt)],
            outputs)
