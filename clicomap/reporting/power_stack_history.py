"""Compare published stack mass or use one exact period as a scenario baseline."""

from math import isfinite

from clicomap.data_access.power_stack_history import (
    FACILITIES, LAST_YEAR, POLLUTANTS, PRODUCTION_GWH, PRODUCTION_SOURCES, SOURCE, observed_period,
)
from clicomap.data_access.western_stack_history import FACILITIES as WESTERN_FACILITIES

from .worked_model import EquationValue
from .shore_cost_boundary import format_value as n


INTENT = 'stack_history'
TITLE = '발전소 굴뚝 배출 실적'
PUBLIC_FACILITIES = {**FACILITIES,**WESTERN_FACILITIES}
LIMITATIONS = [
    '월별·호기별 공표 질량을 합산합니다. 총먼지는 PM10·PM2.5나 하역장 비산먼지와 따로 봅니다.',
    '배출 실적의 차이에는 가동·발전량·연료 등의 변화가 함께 반영됩니다. 가동 조정만의 효과를 판단하려면 같은 경계의 가동 자료와 비교 기준이 필요합니다.',
    '원표의 0을 유지합니다. 제공기관은 미가동 등을 0으로 표시하며, 일부 물질만 0인 행에는 그 사유가 따로 표기되지 않습니다.',
]


def period_label(period):
    return f'{period[:4]}년 {int(period[-2:])}월' if len(period)==7 else f'{period}년'


def _pending(fields):
    site = fields.get('facility')
    if site not in PUBLIC_FACILITIES:
        message = ('현재 연결한 월별 자료는 삼척빛드림본부·하동빛드림본부·남제주빛드림본부 기력입니다. '
                   '선택한 사업장의 월별 배출 원장은 별도 자료가 필요합니다.' if site else
                   '어느 발전소의 자료를 쓸까요? 삼척빛드림본부, 하동빛드림본부, 남제주빛드림본부 기력을 조회할 수 있습니다.')
        return ('facility',),message
    if not fields.get('history_base'):
        return ('history_base',),'어느 연도 또는 월의 공개 배출 실적을 쓸까요? “2025년”이나 “2025년 12월”처럼 알려주세요.'
    if (pollutant:=fields.get('history_pollutant')) not in (*POLLUTANTS,'all',None):
        return ('history_pollutant',),f'공표 원장은 총먼지·NOx·SOx를 제공합니다. {pollutant}는 해당 물질의 별도 자료가 필요합니다.'
    if fields.get('history_compare'):
        if len(fields['history_base'])!=len(fields['history_compare']):
            return ('history_compare',),'월 실적은 월끼리, 연간 실적은 연간끼리 비교합니다. 비교 기간을 같은 단위로 알려주세요.'
        if fields.get('history_rate') is not None:
            return ('history_base',),'두 실적을 그대로 비교할지, 한 기간의 실적을 기준으로 감축률을 적용할지 골라 주세요.'
    if fields.get('history_compare_requested') and not fields.get('history_compare'):
        return ('history_compare',),'어느 기간과 비교할까요? “비교 기간 2024년 12월”처럼 알려주세요.'
    return (),''


def _normalize(site,periods,selected):
    production = PRODUCTION_GWH[site]
    if any(p['period'] not in production for p in periods):
        return {},[]
    amounts = {p['period']:production[p['period']] for p in periods}
    rows = []
    for p in periods:
        year = p['period']
        for code,name in selected.items():
            mass = p['totals'][code]
            if p['partial_zero'][code] or not mass:
                continue
            energy = amounts[year]
            rows.append([f'{year}년 {name} 배출 원단위',f'{n(mass)} ÷ {n(energy)}',mass/energy,'kg/GWh',year,code])
    return amounts,rows


def build(fields,question):
    from clicomap.assistant.conversation_models import _envelope, _input, _metric

    site = fields.get('facility')
    if site in WESTERN_FACILITIES:
        from .western_stack_history import build as build_western

        return build_western(fields,question)
    periods = []
    for key in ('history_base','history_compare'):
        if key not in fields or site not in FACILITIES:
            continue
        period = fields[key]
        item = observed_period(site,period)
        if not item:
            start = FACILITIES[site][3]
            break
        periods.append(item)
    else:
        key = None
    rate = fields.get('history_rate')
    if rate is not None and (type(rate) not in (int,float) or not isfinite(rate) or not 0<=rate<=100):
        raise ValueError('감축률은 0~100% 사이의 값을 알려주세요.')
    requested = fields.get('history_pollutant')
    selected = {requested:POLLUTANTS[requested]} if requested in POLLUTANTS else POLLUTANTS
    steps,inputs,metrics = [],[],[]
    if site in FACILITIES:
        inputs.append(_input('자료의 사업장',FACILITIES[site][0]))
    tables,production,intensity = {},{},[]
    sources = [SOURCE]
    keys,prompt = _pending(fields)
    if key and (not keys or keys==('history_compare',) and key=='history_base'):
        keys,prompt = (key,),f'{period_label(period)}의 전체 호기 자료가 없습니다. {start}~{LAST_YEAR}년에서 같은 기간을 알려주세요.'
    if not prompt:
        for p in periods:
            label = period_label(p['period'])
            inputs.append(_input(label+' 공표 자료',len(p['rows']),'호기·월','공개 실적',SOURCE['url']))
            for code,name in selected.items():
                label_mass = f'{label} {name}'
                kg = p['totals'][code]
                terms = [values[code] for values in p['by_unit'].values()]
                metric_basis = '공개 실적 · 호기별 합계'
                if p['partial_zero'][code]:
                    metric_basis += f" · 사유 미확인 0 {p['partial_zero'][code]}행 포함"
                metrics.append(_metric(label_mass,kg,'kg',metric_basis))
                steps.append([label_mass,' + '.join(n(v) for v in terms),kg,metric_basis])
        tables['공표 호기·월 원장'] = [dict(기간=r['month'],호기=r['unit'],총먼지_kg=r['dust'],NOx_kg=r['nox'],SOx_kg=r['sox'],원본_행=r['source_row'])
                                           for p in periods for r in p['rows']]
        for code,name in selected.items():
            first = periods[0]['totals'][code]
            if len(periods)==2:
                second = periods[1]['totals'][code]
                label,expression,value,basis = f'{name} 실적 차이',f'{n(second)} − {n(first)}',second-first,'비교 기간 − 기준 기간'
            elif rate is not None:
                if periods[0]['partial_zero'][code] or first==0:
                    continue
                label,expression,value,basis = f'{name} 시나리오 감축',f'{n(first)} × {n(rate)} ÷ 100',first*rate/100,'공개 실적 × 사용자 가정'
            else:
                continue
            metrics.append(_metric(label,value,'kg',basis))
            steps.append([label,expression,value,basis])
        if rate is not None:
            inputs.append(_input('사용자 가정 감축률',rate,'%'))
        tables = {'물질별 대입과 검산': [dict(항목=label,대입식=expression,값_kg=value,근거=basis)
                                     for label,expression,value,basis in steps],**tables}
        if fields.get('history_normalize'):
            production,intensity = _normalize(site,periods,selected)
            if production:
                for year,energy in production.items():
                    source = PRODUCTION_SOURCES[1 if year=='2022' else 0]
                    if source not in sources:
                        sources.append(source)
                    inputs.append(_input(f'{year}년 생산 발전량',energy,'GWh','공개 사업보고서',source['url']))
                metrics = [_metric(label,value,unit,'공표 굴뚝 배출량 ÷ 공시 발전량')
                           for label,_,value,unit,_,_ in intensity]+metrics
                tables['발전량과 배출 원단위'] = [dict(항목=label,대입식=expression,값=value,단위=unit)
                                                   for label,expression,value,unit,_,_ in intensity]
    summary = f'{FACILITIES[site][0]}의 월별 호기 공표값을 합산합니다.' if site in FACILITIES else '같은 사업장·기간의 굴뚝 배출 실적을 조회할 수 있습니다.'
    if metrics:
        focus = [m for m in metrics if '차이' in m['label'] or '시나리오 감축' in m['label']] or metrics
        summary = ' · '.join(f"{m['label']} {n(m['value'])}kg" for m in focus)
        if rate is not None and any(periods[0]['partial_zero'][code] or periods[0]['totals'][code]==0 for code in selected):
            summary += ' · 사유가 확인되지 않은 0이 섞였거나 전체가 0인 물질은 시나리오 기준량을 보류합니다.'
        if fields.get('history_normalize'):
            if intensity:
                summary = ' · '.join(f'{label} {n(value)}{unit}' for label,_,value,unit,_,_ in intensity)
                if len(intensity)!=len(periods)*len(selected):
                    summary += ' · 공표 0의 사유가 불명확한 물질·기간은 원단위를 보류합니다.'
            else:
                summary += ' · 원단위에는 같은 시설의 연간 발전량과 유효 배출량이 필요합니다. 발전량 공시는 2022~2025년 연간으로 연결했습니다.'
    doc = dict(method=TITLE,history_periods=periods,history_steps=steps,history_pending=[list(keys),prompt],
               source_snapshot={'sources':sources})
    if production:
        doc.update(history_production=production,history_intensity=intensity)
    if not metrics:
        doc['scope_pending'] = prompt
    limits = [*LIMITATIONS,'발전량 원단위의 분모는 사업보고서의 연간 생산실적 GWh입니다. 시간별 가동이나 다른 발전소의 공급 전력에 전용하지 않습니다.'] if production else LIMITATIONS
    return _envelope('coal_emissions',TITLE,summary,metrics,[],inputs,doc,limits,
                     adapter_request={'fields':fields,'question':question},tables=tables)


def columns(result):
    fields,doc = result['adapter_request']['fields'],result['document']
    if 'western_proof' in doc:
        from .western_stack_history import columns as western_columns

        return western_columns(result)
    inputs = [EquationValue('사업장과 근거',FACILITIES.get(fields.get('facility'),('공개자료 사업장 확인',))[0]+' · 한국남부발전 공표')]
    formulas,outputs = [],[]
    if not doc['history_steps']:
        return inputs,[EquationValue('집계 식','동일 사업장·기간의 공표 호기별 kg 합계')],[EquationValue('확인할 조건',doc['scope_pending'])]
    for p in doc['history_periods']:
        coverage = f"{len(p['by_unit'])}개 공표 호기 · 호기·월 {len(p['rows'])}행"
        energy = doc.get('history_production',{}).get(p['period'])
        if energy:
            coverage += f' · 공시 발전량 {n(energy)}GWh'
        if p['zero_rows']:
            coverage += f" · 세 물질이 0인 행 {p['zero_rows']}개"
        inputs.append(EquationValue(period_label(p['period']),coverage))
    if fields.get('history_rate') is not None:
        inputs.append(EquationValue('사용자 가정 감축률',n(fields['history_rate'])+'%'))
    request = fields.get('history_pollutant')
    primary = request if request in POLLUTANTS else 'dust'
    intensity = doc.get('history_intensity',[])
    periods = {p['period']:p for p in doc['history_periods']}
    for label,expression,value,unit,year,key in sorted(intensity,key=lambda row:row[-1]!=primary):
        mass = periods[year]['totals'][key]
        energy = doc['history_production'][year]
        inputs.append(EquationValue(label,f'굴뚝 배출 {n(mass)} kg · 공시 발전량 {n(energy)} GWh'))
        formulas.append(EquationValue(label,f'{expression} ≈ {n(value)} {unit}'))
        outputs.append(EquationValue(label,f'{n(value)} {unit}'))
    targets = {f"{period_label(p['period'])} {POLLUTANTS[primary]}" for p in doc['history_periods']}
    prioritize = len(periods)>1 or fields.get('history_rate') is not None
    focus = sorted(doc['history_steps'],key=lambda row:prioritize and not (row[0] in targets or row[0].startswith(POLLUTANTS[primary]+' ')))
    for label,expression,value,basis in focus:
        formulas.append(EquationValue(label,f'{expression} = {n(value)} kg'))
        outputs.append(EquationValue(label,f'{n(value)} kg · {basis}'))
    for code,name in POLLUTANTS.items():
        label = f"{name} {'실적 차이' if len(periods)==2 else '시나리오 감축'}"
        if any(step.label==label for step in formulas):
            values = [f"{period_label(k)} {n(p['totals'][code])} kg" for k,p in periods.items()]
            if len(periods)==1:
                values.append(f"사용자 감축률 {n(fields['history_rate'])}%")
            inputs.append(EquationValue(label,' · '.join(values)))
    return inputs,formulas,outputs


def summary_columns(result,record):
    """Use the same output family selected in the analysis panel."""
    inputs,equations,outputs = record
    fields,doc = result['adapter_request']['fields'],result['document']
    western = 'western_proof' in doc
    periods = doc.get('western_periods' if western else 'history_periods',())
    if fields.get('history_normalize') and periods and not fields.get('history_generation_only'):
        selected = fields.get('history_pollutant')
        species = (selected,) if selected in POLLUTANTS else POLLUTANTS
        existing = [{row.label:row for row in column} for column in record]
        preview = ([],[],[])
        for p in species:
            label = f'{POLLUTANTS[p]} 배출 원단위'
            lines = ([],[],[])
            for period in periods:
                stamp = period_label(period['period'])
                key = f'{stamp} {label}'
                if key in existing[2]:
                    operands = existing[0][key].expression.replace('굴뚝 배출 ','').replace('공시 발전량 ','').replace('공표 발전량 ','')
                    rows = (operands,existing[1][key].expression,existing[2][key].expression.split(' · ',1)[0])
                else:
                    basis = _intensity_basis(doc,period,p,western)
                    rows = (basis,'유효 배출량 ÷ 같은 기간 발전량','산정 보류')
                for column,row in zip(lines,rows,strict=True):
                    column.append(f'{stamp} · {row}')
            for column,content in zip(preview,lines,strict=True):
                column.append(EquationValue(label,'\n'.join(content)))
        return preview
    labels = {row.label for row in outputs if any(tag in row.label for tag in ('실적 차이','시나리오 감축'))}
    if not labels:
        return record
    applied = [row for row in inputs if row.label in labels]
    return (applied if len(applied)==len(labels) else inputs[:3],
            [row for row in equations if row.label in labels],[row for row in outputs if row.label in labels])


def _intensity_basis(doc,period,pollutant,western):
    if western:
        expected,counts = period['expected'],period['coverage']
        if counts[pollutant]<expected or counts['mwh']<expected:
            return (f"배출 {counts[pollutant]}/{expected}행 · 발전 {counts['mwh']}/{expected}행. "
                    '같은 호기·월의 공표 범위 부족')
        return '같은 호기·월의 양수 발전량 필요'
    if zeros:=period['partial_zero'][pollutant]:
        return f'배출 질량에 사유 미확인 0 {zeros}행 포함'
    if not period['totals'][pollutant]:
        return '배출 질량의 공표 합계가 0인 범위'
    if period['period'] not in doc.get('history_production',{}):
        return '같은 기간의 발전량 공시를 확인하지 못함'
    return '같은 기간의 유효한 배출량과 발전량 확인 필요'
