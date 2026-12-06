"""Compare operating costs for the same shore-power service."""

from decimal import Decimal
from math import isfinite

from .worked_model import EquationValue, _n


KIND = 'shore_cost_boundary'
SOURCE = {
    'title': '미국 EPA 항만 육상전력 기술 평가 · 운전 에너지비와 요금 구조',
    'url': 'https://www.epa.gov/ports-initiative/shore-power-technology-assessment-us-ports',
}
GWANGYANG_TENDERS = {
    2025: {
        'title': '나라장터 R25BK00738387 · 광양항 AMP 운영·관리 용역 안전보건 관리계획 1쪽',
        'url': ('https://www.g2b.go.kr/pn/pnp/pnpe/UntyAtchFile/downloadFile.do?bidPbancNo=R25BK00738387'
                '&bidPbancOrd=000&fileSeq=3&fileType='),
        'published': '2025-03-24', 'months': 12, 'budget_krw': 103_290_000,
    },
    2026: {
        'title': '여수광양항만공사 제2026-48호 · 광양항 AMP 운영·관리 용역 입찰공고 1쪽',
        'url': ('https://www.g2b.go.kr/pn/pnp/pnpe/UntyAtchFile/downloadFile.do?bidPbancNo=R26BK01408730'
                '&bidPbancOrd=000&fileSeq=2&fileType=&prcmBsneSeCd=05'),
        'published': '2026-03-19', 'months': 12, 'budget_krw': 107_580_000,
    },
}
LABELS = {
    'energy': ('청구 전력량', 'kWh'), 'fuel_cost': ('대체 연료비', '원'),
    'fuel_litres': ('대체 연료량', 'L'), 'fuel_rate': ('연료 단가', '원/L'),
    'tariff': ('육상전력 단가', '원/kWh'), 'ship_other': ('선내 추가 운영비', '원'),
    'shore_other': ('육상 추가 운영비', '원'), 'year': ('가격 기준', '년'),
}
TIME_TOTALS = ('energy','fuel_cost','fuel_litres','ship_other','shore_other')
METHOD = '같은 선박·기간·전력 서비스에서 양쪽의 운영비가 같아지는 육상전력 변동단가를 계산합니다.'


def format_value(value):
    return f'{value:,.4g}' if 0 < abs(value) < 1 else _n(value,6)


def assess(fields):
    """Use Decimal to compare costs before formatting the result."""
    for key,(label,_) in LABELS.items():
        if key not in fields:
            continue
        value = fields[key]
        if type(value) not in (float,int) or not isfinite(value) or not 0<=value<=1e15 or key=='energy' and value<=0:
            raise ValueError(f'{label}에 적용할 값과 단위를 확인해 주세요.')
    if 'year' in fields and (type(fields['year']) is not int or not 1900<=fields['year']<=2199):
        raise ValueError('가격 기준은 같은 연도 하나로 알려주세요.')
    if 'fuel_cost' in fields and {'fuel_litres','fuel_rate'}.intersection(fields):
        raise ValueError('대체 연료비 합계 또는 대체 연료량과 연료 단가 중 하나로 확인해 주세요.')
    periods = {fields[key+'_period'] for key in TIME_TOTALS if key in fields and key+'_period' in fields}
    if len(periods)>1:
        raise ValueError('일간·월간·연간 또는 접안 1회 비용을 섞지 않고 같은 기간의 합계로 맞춰 주세요.')
    values = {key:Decimal(str(fields[key])) for key in LABELS if key in fields}
    fuel = values.get('fuel_cost')
    if fuel is None and {'fuel_litres','fuel_rate'}<=values.keys():
        fuel = values['fuel_litres']*values['fuel_rate']
    if fuel is None or not {'year','energy'}<=values.keys() or fields.get('same_service') is not True:
        return {}
    expanded = fields.get('fee_scope')=='with_fees'
    if expanded and not {'ship_other','shore_other'}<=values.keys():
        return {}
    ship = fuel+values['ship_other'] if expanded else fuel
    shore_other = values['shore_other'] if expanded else Decimal(0)
    energy = values['energy']
    threshold = (ship-shore_other)/energy
    work = {'fuel':float(fuel),'ship':float(ship),'shore_other':float(shore_other),'threshold':float(threshold)}
    if 'tariff' in values:
        shore = energy*values['tariff']+shore_other
        work.update(shore=float(shore),difference=float(shore-ship))
    if not all(isfinite(value) for value in work.values()):
        raise ValueError('계산에 적용할 전력량과 비용의 단위를 확인해 주세요.')
    return work


def missing(fields):
    if 'energy' not in fields:
        return ('energy', '같은 기간에 육상전력으로 대체할 청구 전력량을 kWh로 알려주세요.')
    if 'fuel_cost' not in fields and not {'fuel_litres','fuel_rate'}<=fields.keys():
        if 'fuel_litres' in fields:
            return ('fuel_rate', '대체 연료의 단가를 원/L로 알려주세요.')
        if 'fuel_rate' in fields:
            return ('fuel_litres', '같은 전력을 선내에서 생산할 때 필요한 대체 연료량을 L로 알려주세요.')
        return ('fuel_cost', '같은 전력을 선내에서 생산할 때 드는 대체 연료비를 알려주세요. 연료량(L)과 연료 단가(원/L)를 주셔도 됩니다.')
    if 'year' not in fields:
        return ('year', '두 비용의 기준 연도를 알려주세요. 예를 들어 가격 기준 2026년입니다.')
    if fields.get('same_service') is not True:
        return ('same_service', '전력량과 선내 연료비는 같은 선박·기간에서 같은 전력을 공급하는 조건인가요?')
    if fields.get('fee_scope')=='with_fees':
        for key in ('shore_other','ship_other'):
            if key not in fields:
                label,_ = LABELS[key]
                return (key, f'같은 기간의 {label} 합계를 원 단위로 알려주세요. 해당 비용이 없으면 0원으로 입력해 주세요.')
    return (None,None)


def build(fields, question):
    from clicomap.assistant.conversation_models import _envelope, _input, _metric

    if fields.get('review_tender'):
        year = fields['tender_year']
        if fields.get('port') != '광양항' or year not in GWANGYANG_TENDERS:
            raise ValueError('공고로 확인한 광양항 운영·관리비의 연도를 확인해 주세요.')
        row = GWANGYANG_TENDERS[year]
        amount, months = row['budget_krw'], row['months']
        monthly = amount / months
        basis = '광양항 운영·관리 용역 공고의 사업비 · 부가세 포함'
        return _envelope(KIND, f'{year}년 광양항 육상전력 운영·관리비 근거',
                         f"공고의 용역 사업비는 **{amount:,}원**입니다. {months}개월로 균등 환산하면 **{monthly:,.0f}원/월**입니다.",
                         [_metric('공고 용역 사업비', amount, '원', basis),
                          _metric('월평균 예산 참고', monthly, '원/월', '공고 용역 사업비 ÷ 과업 개월 수')],
                         [], [_input('운영·관리 용역 사업비', amount, '원', basis, row['url']),
                              _input('용역 기간', months, '개월', '용역 공고', row['url'])],
                         dict(method='공고 사업비의 기간 환산',work={'monthly':monthly},
                              tender=dict(row),source_snapshot={'sources':[{'title':row['title'],'url':row['url']}]}),
                         ['공고에 제시된 발주 규모이며, 확정 계약·변경 계약·지급 실적 및 월별 집행은 별도입니다.',
                          '항만공사 운영·관리 용역 범위만 집계합니다. 선사 청구 전기요금, 설치 투자비, 선박측 비용은 별도입니다.'],
                         adapter_request={'fields':fields,'question':question},tables={})
    work = assess(fields)
    expanded = fields.get('fee_scope')=='with_fees'
    scope = '입력된 추가 운영비 포함' if expanded else '에너지비만 비교'
    inputs = [_input('비용 범위',scope,'','사용자 요청 또는 기본 비교 범위')]
    if fields.get('port'):
        inputs.append(_input('검토 항만',fields['port']))
    inherited = fields.get('prior',{})
    manufacturer = inherited.get('engine_source') if 'fuel_cost' in inherited.get('keys',()) else None
    for key,(label,unit) in LABELS.items():
        if key in fields:
            basis = f"계산 기록 #{inherited['revision']} · 대용 시나리오" if key in inherited.get('keys',()) else '사용자 입력(미검증)'
            if field_period:=fields.get(key+'_period'):
                basis += ' · '+field_period
            if key=='fuel_cost' and manufacturer:
                inputs.append(_input(label,fields[key],unit,basis+' · 제조사 곡선',manufacturer['url']))
            else:
                inputs.append(_input(label,fields[key],unit,basis))
    if fields.get('same_service'):
        inputs.append(_input('비교 기준','같은 선박·기간·공급 전력','','이전 동일 서비스 비교' if inherited else '사용자 확인'))
    metrics = []
    summary = '운전비가 같아지는 육상전력 단가를 계산합니다.'
    if work:
        threshold = work['threshold']
        metrics.append(_metric('손익분기 단가',threshold,'원/kWh',scope))
        summary = (f"손익분기 단가는 {format_value(threshold)}원/kWh입니다. 이보다 높으면 육상전력 비용이 더 큽니다."
                   if threshold>=0 else f"계산상 손익분기 단가는 {format_value(threshold)}원/kWh입니다. 전력 단가가 0원이어도 육상전력 비용이 더 큽니다.")
        if 'difference' in work:
            amount = work['difference']
            summary += (' 입력한 전력 단가에서는 두 비용이 같습니다.' if amount==0 else
                        f" 입력한 전력 단가에서는 육상전력이 {format_value(abs(amount))}원 {'더 비쌉니다' if amount>0 else '더 저렴합니다'}.")
            metrics.append(_metric('육상전력비 − 선내 발전비',amount,'원','양수면 육상전력이 더 비쌈'))
    scope_note = '입력한 추가 운영비를 포함합니다.' if expanded else '연료비와 전력량 요금 기준입니다.'
    sources = [SOURCE,manufacturer] if manufacturer else [SOURCE]
    return _envelope(KIND,'육상전력 손익분기 단가',summary+' '+scope_note,metrics,[],inputs,
                     dict(method=METHOD,work=work,source_snapshot={'sources':sources}),
                     ['선사가 부담하는 같은 기간 비용의 비교입니다. 설치비·투자 회수·항만 전체 비용은 별도 평가입니다.',
                      '요금이 기준을 넘는 날짜는 시간별·기간별 요금표가 필요합니다. 방법 출처는 평택항 요금이나 연료비의 근거로 쓰지 않습니다.'],
                     adapter_request={'fields':fields,'question':question},tables={})


def validate_result(result):
    request = result['adapter_request']
    if build(request['fields'],request['question']) != result:
        raise ValueError('육상전력 손익분기의 입력과 계산 기록이 일치하지 않습니다.')


def columns(result):
    fields = result['adapter_request']['fields']
    work = result['document']['work']
    if fields.get('review_tender'):
        row = result['document']['tender']
        amount, months = row['budget_krw'], row['months']
        monthly = f"{work['monthly']:,.0f} 원/월"
        return ([EquationValue('광양항 용역 공고',f"{fields['tender_year']}년 · {amount:,}원 · {months}개월")],
                [EquationValue('월평균 예산 참고',f'{amount:,} ÷ {months} = {monthly}',monthly)],
                [EquationValue('공고 용역 사업비',f'{amount:,} 원'),EquationValue('월평균 예산 참고',monthly)])
    inherited = fields.get('prior',{})
    def show(key):
        unit = LABELS[key][1]
        note = ' · 이전 대용 계산' if key in inherited.get('keys',()) else ''
        period = ' · '+fields[key+'_period'] if key+'_period' in fields else ''
        value = str(fields[key]) if key=='year' else _n(fields[key],7)
        return f'{value} {unit}'+period+note

    expanded = fields.get('fee_scope')=='with_fees'
    scope = '추가 운영비 포함' if expanded else '에너지비 기준'
    if 'year' in fields:
        scope += ' · 가격 기준 '+show('year')
    known = [EquationValue(fields.get('port','비교 범위'),scope)]
    if 'energy' in fields:
        known.append(EquationValue('청구 전력량',show('energy')))
    if 'fuel_cost' in fields:
        known.append(EquationValue('대체 연료비',show('fuel_cost')))
    elif fuel_parts := [show(key) for key in ('fuel_litres','fuel_rate') if key in fields]:
        known.append(EquationValue('대체 연료량·단가',' × '.join(fuel_parts)))
    if expanded and any(key in fields for key in ('ship_other','shore_other')):
        known.append(EquationValue('추가 운영비',' · '.join(label+' '+show(key) for key,label in (
            ('ship_other','선내'),('shore_other','육상')) if key in fields)))
    if 'tariff' in fields:
        known.append(EquationValue('입력한 육상전력 단가',show('tariff')))
    if not work:
        return known,[EquationValue('손익분기 단가','(선내 발전비 − 육상 추가 운영비) ÷ 청구 전력량' if expanded else '대체 연료비 ÷ 청구 전력량')],[
            EquationValue('추가 입력',missing(fields)[1])]
    energy = _n(fields['energy'],7)
    equations = []
    if 'fuel_litres' in fields:
        equations.append(EquationValue('대체 연료비',f"{_n(fields['fuel_litres'],7)} × {_n(fields['fuel_rate'],7)} = {_n(work['fuel'],7)} 원"))
    fuel = _n(work['fuel'],7)
    numerator = f"({fuel} + {_n(fields['ship_other'],7)} − {_n(fields['shore_other'],7)})" if expanded else fuel
    equations.append(EquationValue('손익분기 단가',f"{numerator} ÷ {energy} = {format_value(work['threshold'])} 원/kWh"))
    if 'difference' in work:
        extra = ' + '+_n(work['shore_other'],7) if expanded else ''
        equations.append(EquationValue('육상전력비 − 선내 발전비',
            f"{energy} × {_n(fields['tariff'],7)}{extra} − {_n(work['ship'],7)} = {format_value(work['difference'])} 원"))
    return known,equations,[EquationValue(row['label'],f"{format_value(row['value'])} {row['unit']}") for row in result['metrics']]
