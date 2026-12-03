"""Apply paired commercial generation and emission totals only to complete scopes."""

from math import isfinite

from clicomap.data_access.western_stack_history import END, FACILITIES, POLLUTANTS, SOURCE, START, observed_period
from .shore_cost_boundary import format_value as n
from .worked_model import EquationValue


TITLE = '한국서부발전 호기별 배출·발전 실적'
LIMITS = [
    '공개 원표의 배출 톤을 kg으로 변환합니다. 총먼지에는 PM10·PM2.5 입경 정보가 없습니다.',
    '공란은 그대로 유지합니다. 전체 호기·월이 채워진 물질만 기간 차이·가정 감축량을 계산합니다.',
    '원단위는 같은 호기·월의 배출량과 발전량으로 계산합니다. 공표 과거 실적에는 가동·연료·정비가 함께 반영됩니다.',
]


def _terms(values):
    if len(values)>3:
        values = [*values[:2],sum(values[2:])]
        return ' + '.join(n(v) for v in values)+'(마지막 항은 나머지 합)'
    return ' + '.join(n(v) for v in values)


def build(fields,question):
    from clicomap.assistant.conversation_models import _envelope, _input, _metric
    from .power_stack_history import _pending, period_label

    site = fields['facility']
    name,_,_,units = FACILITIES[site]
    unit = fields.get('history_unit','all')
    pending,prompt = _pending(fields)
    if unit not in (*units,'all') or (unit=='all' and site=='pyeongtaek_power'):
        pending,prompt = ('history_unit',),'자료의 호기를 지정해 주세요. '+', '.join(units)+' 중 하나를 조회할 수 있습니다.'
    periods,metrics,proof = [],[],[]
    scope = unit if unit!='all' else '전체 공표 호기 범위'
    selected = fields.get('history_pollutant')
    pollutants = {selected:POLLUTANTS[selected]} if selected in POLLUTANTS else POLLUTANTS
    generation_only = fields.get('history_generation_only',False)
    if generation_only:
        pollutants = {}
    rate = fields.get('history_rate')
    if rate is not None and (type(rate) not in (int,float) or not isfinite(rate) or not 0<=rate<=100):
        raise ValueError('감축률은 0~100% 사이의 값을 알려주세요.')
    inputs = [_input('자료의 사업장·호기',f'{name} · {scope}')]
    for key in ('history_base','history_compare'):
        if prompt or key not in fields:
            continue
        p = observed_period(site,fields[key],None if unit=='all' else unit)
        if not any(r['source_row'] is not None for r in p['rows']):
            pending,prompt = (key,),f"{period_label(fields[key])}의 해당 호기 자료가 없습니다. 보관본의 조회 범위는 {START}~{END}입니다."
            periods = []
            break
        periods.append(p)

    def record(label,expression,value,measure,basis,code,period=''):
        metrics.append(_metric(label,value,measure,basis))
        proof.append(dict(label=label,expression=expression,value=value,unit=measure,basis=basis,code=code,period=period))

    normalize = fields.get('history_normalize')
    for p in periods:
        label = period_label(p['period'])
        expected,totals,coverage = p['expected'],p['totals'],p['coverage']
        info = '호기·월 '+str(expected)+'행 기준'
        inputs.append(_input(label+' 대상 자료',info,'','한국서부발전 공표',SOURCE['url']))
        for key,metric in {'mwh':'발전량',**pollutants}.items():
            count,value = coverage[key],totals[key]
            if count==0:
                continue
            read_terms = _terms([row[key] for row in p['rows'] if row[key] is not None])
            if key!='mwh':
                read_terms = '('+_terms([row[key]/1000 for row in p['rows'] if row[key] is not None])+') × 1,000'
            tag = ' 공표분' if count<expected else ''
            record(f'{label} {metric}{tag}',read_terms,value,'MWh' if key=='mwh' else 'kg',f'공표 범위 {count}/{expected}행',key,p['period'])
        if normalize and coverage['mwh']==expected and totals['mwh']>0:
            for code,metric in pollutants.items():
                if coverage[code]==expected:
                    mass,mwh = totals[code],totals['mwh']
                    record(f'{label} {metric} 배출 원단위',f'{n(mass)} × 1,000 ÷ {n(mwh)}',mass*1000/mwh,'kg/GWh',
                           '같은 호기·월, 발전 MWh의 GWh 환산',code,p['period'])
    if len(periods)==2:
        first,second = periods
        for code,metric in pollutants.items():
            if all(p['coverage'][code]==p['expected'] for p in periods):
                a,b = first['totals'][code],second['totals'][code]
                record(f'{metric} 실적 차이',f'{n(b)} − {n(a)}',b-a,'kg','비교 기간 − 기준 기간',code)
        if generation_only and all(p['coverage']['mwh']==p['expected'] for p in periods):
            a,b = first['totals']['mwh'],second['totals']['mwh']
            record('발전량 실적 차이',f'{n(b)} − {n(a)}',b-a,'MWh','비교 기간 − 기준 기간','mwh')
    elif periods and rate is not None:
        p = periods[0]
        inputs.append(_input('사용자 가정 감축률',rate,'%'))
        for code,metric in pollutants.items():
            if p['coverage'][code]==p['expected']:
                mass = p['totals'][code]
                record(f'{metric} 시나리오 감축',f'{n(mass)} × {n(rate)} ÷ 100',mass*rate/100,'kg','공개 실적 × 사용자 가정',code)

    focus = [row for row in proof if row['unit']=='kg/GWh'] if normalize else [row for row in proof if not row['period']]
    if not focus:
        focus = [row for row in proof if row['code'] in pollutants] or proof
    summary = f'{name} {scope}의 공표값을 확인합니다.'
    if focus:
        summary = ' · '.join(f"{row['label']} {n(row['value'])}{row['unit']}" for row in focus[:6])
    incomplete = [f"{period_label(p['period'])} {label} {p['coverage'][code]}/{p['expected']}행"
                  for p in periods for code,label in pollutants.items() if p['coverage'][code]<p['expected']]
    if incomplete:
        summary += ' · 공란 포함 '+', '.join(incomplete)+'. 전체 합계·차이·원단위 검토에는 호기 범위를 채워야 합니다.'
    elif generation_only and any(p['coverage']['mwh']<p['expected'] for p in periods):
        summary += ' · 공개 발전량이 있는 행을 합산했습니다. 전체 기간 합계에는 추가 자료가 필요합니다.'
    elif normalize and not any(row['unit']=='kg/GWh' for row in proof) and periods:
        summary += ' · 원단위에는 같은 기간의 양수 발전량과 배출량이 모두 필요합니다.'
    tables = {'자료의 대입과 검산':[dict(항목=r['label'],대입식=r['expression'],값=r['value'],단위=r['unit'],범위=r['basis']) for r in proof],
              '공표 호기·월 원장':[dict(연월=r['month'],호기=r['unit'],발전량_MWh=r['mwh'],총먼지_kg=r['dust'],
                                    NOx_kg=r['nox'],SOx_kg=r['sox'],원본_행=r['source_row']) for p in periods for r in p['rows']]}
    doc = dict(method=TITLE, western_scope=scope, western_periods=periods, western_proof=proof,
               history_pending=[list(pending),prompt],source_snapshot={'sources':[SOURCE]})
    if not proof:
        doc['scope_pending'] = prompt or '이 범위의 공표 원장에 수치가 없습니다.'
    return _envelope('coal_emissions',TITLE,summary,metrics,[],inputs,doc,LIMITS,
                     adapter_request={'fields':fields,'question':question},tables={key:rows for key,rows in tables.items() if rows})


def columns(result):
    from .power_stack_history import period_label

    fields,doc = result['adapter_request']['fields'],result['document']
    name = FACILITIES[fields['facility']][0]
    inputs = [EquationValue('사업장·호기',f"{name} · {doc['western_scope']}")]
    steps = doc['western_proof']
    if not steps:
        return (inputs,[EquationValue('자료 대조','같은 호기·연월의 배출 톤과 발전량 MWh를 확인')],
                [EquationValue('확인할 조건',doc['scope_pending'])])
    code = fields.get('history_pollutant')
    code = code if code in POLLUTANTS else next((row['code'] for row in steps if row['unit']=='kg/GWh'), 'nox')
    for p in doc['western_periods']:
        energy = p['totals']['mwh']
        coverage = '' if fields.get('history_generation_only') else f"{POLLUTANTS[code]} {p['coverage'][code]}/{p['expected']}행 · "
        if energy is not None:
            coverage += f"{n(energy)}MWh({p['coverage']['mwh']}/{p['expected']}행)"
        inputs.append(EquationValue(period_label(p['period']),coverage))
    if fields.get('history_rate') is not None:
        inputs.append(EquationValue('사용자 가정 감축률',n(fields['history_rate'])+'%'))
    exact = [row for row in steps if row['code']==code and row['unit']=='kg/GWh']
    exact = exact or [row for row in steps if row['code']==code] or [row for row in steps if row['code']=='mwh']
    ordered = [*exact,*(row for row in steps if row not in exact)]
    periods = {p['period']:p for p in doc['western_periods']}
    for row in ordered:
        label,key,period = row['label'],row['code'],row['period']
        if row['unit']=='kg/GWh':
            totals = periods[period]['totals']
            operands = f"굴뚝 배출 {n(totals[key])} kg · 공표 발전량 {n(totals['mwh'])} MWh"
        elif not period:
            measure = 'MWh' if key=='mwh' else 'kg'
            values = [f"{period_label(k)} {n(p['totals'][key])} {measure}" for k,p in periods.items()]
            if len(periods)==1 and fields.get('history_rate') is not None:
                values.append(f"사용자 감축률 {n(fields['history_rate'])}%")
            operands = ' · '.join(values)
        else:
            continue
        inputs.append(EquationValue(label,operands))
    return (inputs,[EquationValue(r['label'],f"{r['expression']} {'≈' if r['unit']=='kg/GWh' else '='} {n(r['value'])} {r['unit']}") for r in ordered],
            [EquationValue(r['label'],f"{n(r['value'])} {r['unit']} · {r['basis']}") for r in ordered])
