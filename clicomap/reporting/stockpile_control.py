"""Make the applied rates and equivalent stockpile comparisons reproducible."""

from clicomap.planning.stockpile_control import MONTHLY_RAIN, SPECS, assess, in_pohang, missing

from .shore_cost_boundary import format_value as n
from .worked_model import EquationValue


KIND = 'stockpile_control'
TITLE = '고철 야적장 덮개·살수 비교'
METHOD = '같은 야적장의 건조기·다우기 직접 PM10과 다년 총사업비를 비교합니다.'
LAW = dict(title='대기환경보전법 시행규칙 별표 14 · 야적의 적용 범위',
           url='https://www.law.go.kr/LSW/flDownload.do?bylClsCd=110201&flSeq=161728003&gubun=')
PORT = dict(title='포항지방해양수산청 · 신항 보관시설과 화물',
            url='https://pohang.mof.go.kr/ko/page.do?menuIdx=2762')
KMA = dict(title='기상청 한국기후표 1991–2020 · 포항 138 · II-844 강수일수',
           url='https://data.kma.go.kr/resources/normals/pdf_data/korea_pdf_0106_v2.pdf')
TARIFF = dict(title='포항시 맑은물사업소 · 상하수도 요금요율표',
              url='https://www1.pohang.go.kr/water/contents.do?mid=0303010000')
OBSERVATION = dict(title='EPA 대기 센서 안내서 · 측정 위치와 병행 비교',
                   url='https://nepis.epa.gov/Exe/ZyPURL.cgi?Dockey=P1017AWL.TXT')
TARIFF_BASIS = {
    'water_price':'공개 참고 · 전용공업용 상수도 1~100㎥ 단계 · 2026년 10월 고지분',
    'runoff_price':'공개 참고 · 전용공업용 공공하수도 단일종량 · 2026년 1월분',
}
MODES = {
    'scope':'야적장마다 노출면적·하역량·배수 계약이 다릅니다. 먼저 같은 비용과 배출을 묶을 수 있는 한 곳을 확인해 주세요.',
    'compare':METHOD,
    'evidence':'감축량을 계산하려면 실제 노출면적과 같은 작업의 배출 자료가 우선입니다. 농도 관측은 같은 시각의 상풍·하풍과 풍향·강수·하역량을 맞춰 현장 효과를 확인하는 데 씁니다.',
    'steps':'건조기·다우기의 기준 직접 배출량을 따로 구하고 대안별 저감률을 곱합니다. 살수비는 연간 횟수에 회당 차량·인력·용수·해당 배수 비용을 곱한 뒤 초기비와 연간 고정비를 더합니다.',
}
ALTERNATIVES = {'cover':'덮개', 'spray':'기준 살수', 'reduced':'다우기 감회 살수'}


def build(fields,question):
    from clicomap.assistant.conversation_models import _envelope, _input, _metric

    mode = 'scope' if fields.get('scope_pending') else fields['mode']
    scoped = fields if mode!='scope' else {}
    work = assess(scoped)
    notes = [
        '건조기·다우기는 서로 겹치지 않는 기간입니다. 각 기간의 연간 누적 배출에 적용하며, 같은 전후 하역량과 기존 방진 조건을 전제로 합니다.',
        '입력한 연간 조건과 단가가 평가기간 동안 일정하다고 가정한 총사업비입니다. 할인율과 장비 교체는 별도입니다.',
        '같은 야적장의 측정 또는 명시한 가정으로 저감률을 입력합니다. 살수 횟수의 감회율은 PM10 저감률과 별개입니다.',
        '별표 14의 분체상 야적 기준에서 고철 야적장의 살수시설 예외 적용 범위를 확인합니다. 개별 현장의 계약·인허가와 실제 운영 조건은 사업자가 확인해야 합니다.',
    ]
    if not scoped.get('runoff'):
        notes.append('살수 비용 범위는 차량·인력·용수와 입력한 초기·연간 고정비입니다. 배수처리비는 포함 선택 시 합산합니다.')
    sources = [LAW,OBSERVATION]
    inputs = [_input(name,scoped[key],unit,'사용자 입력 · 현장 자료 또는 시나리오')
              for key,(name,unit) in SPECS.items() if key in scoped]
    tables = {}
    if 'region' in fields:
        inputs.insert(0,_input('대상 지역',fields['region']))
    if in_pohang(fields):
        sources.extend((PORT,KMA,TARIFF))
        tables['포항 관측소 월별 강수일수 평년값'] = [
            {'월':f'{month}월','일수 (일)':days,'기간':'1991–2020년'} for month,days in enumerate(MONTHLY_RAIN,1)]
        notes.append('포항신항의 공개 야적장 47만m²는 항만 합계입니다. 대상 고철 노출면적은 별도입니다. 포항 관측소 평년값은 살수 일정의 참고자료입니다.')
    for key,value in work['prices'].items():
        if value is not None and key not in scoped:
            inputs.append(_input(SPECS[key][0],value,'원/m³',TARIFF_BASIS[key],TARIFF['url']))
    if any(value is not None and key not in scoped for key,value in work['prices'].items()):
        notes.append('공시 단가는 해당 급수·배수 조건에 따라 선택한 기준연도 종량 요금입니다. 기본료·운반비·자체 전처리 및 위탁비는 별도입니다.')
    if work['wet_after']==0 and 'wet_target' in scoped and 'reduced_effect' not in scoped:
        inputs.append(_input(SPECS['reduced_effect'][0],0,'%', '모델 적용 · 해당 기간 살수 0회', '감회 후 횟수'))
    metrics = []

    def add(label,value,unit,basis='입력 조건의 모델 계산'):
        if value is not None:
            metrics.append(_metric(label,value,unit,basis))

    comparison = []
    for key,label in ALTERNATIVES.items():
        if outcome:=work[key]:
            add(label+' 총사업비',outcome['cost'],'원')
            add(label+' 직접 PM10 누적 감축',outcome['cut'],'kg')
            if outcome['cost'] is not None or outcome['cut'] is not None:
                comparison.append({'대안':label,'총사업비 (원)':outcome['cost'],'직접 PM10 누적 감축 (kg)':outcome['cut'],
                                   '감축단가 (원/kg)':outcome['unit_cost']})
    if comparison:
        tables['같은 기간의 대안 비교'] = comparison
    if work['reduced']:
        for key,label,unit in (('cost','감회로 절약한 총사업비','원'),('cut','감회 시 줄어드는 직접 PM10 누적 감축','kg')):
            before,after = work['spray'][key],work['reduced'][key]
            add(label,before-after if before is not None and after is not None else None,unit)
    add('회당 배수처리량',work['volume'],'m³/회')
    add('회당 배수처리비',work['runoff_fee'],'원/회')
    add('회당 살수 변동비',work['pass_cost'],'원/회')
    if work['wet_after'] is not None:
        add('다우기 감회 후 살수 횟수',work['wet_after'],'회/년')
    summary = MODES[mode]
    if mode=='compare' and metrics:
        prefix = ('다우기 감회 후','감회로','감회 시','다우기 감회 살수') if work['reduced'] else tuple(ALTERNATIVES.values())
        shown = [row for row in metrics if row['label'].startswith(prefix)]
        summary = ' · '.join(f"{row['label']} {n(row['value'])} {row['unit']}" for row in (shown or metrics)[:4])+'.'
        if work['reduced'] and len(shown)>4:
            summary += ' 감회 전후 비용과 감축량은 대안 비교에서 확인하세요.'
    if mode=='evidence' and in_pohang(fields):
        summary += ' 포항 관측소에서 7월 13.7일, 8월 13.5일, 9월 11.3일의 강수일수 평년값을 제공합니다.'
    return _envelope(KIND,TITLE,summary,metrics,[],inputs,
                     dict(work=work,method=METHOD,scope_pending=not metrics,source_snapshot={'sources':sources}),
                     notes,adapter_request=dict(fields=fields,question=question),tables=tables)


def validate_result(result):
    if result!=build(**result['adapter_request']):
        raise ValueError('야적장 비용·감축과 계산 기록이 일치하지 않습니다.')
    return result


def columns(result):
    fields = result['adapter_request']['fields']
    work = result['document']['work']
    inputs,steps = [],[]
    outputs = [EquationValue(row['label'],n(row['value'])+' '+row['unit']) for row in result['metrics']]

    def add(rows,label,expression):
        rows.append(EquationValue(label,expression))

    def f(key):
        return n(fields[key])

    if fields.get('scope_pending'):
        return ([EquationValue('대상 범위','야적장별 노출면과 요금 계정')], [EquationValue('비교 전 확인',MODES['scope'])],
                [EquationValue('다음 확인','비교할 한 야적장')])
    if 'years' in fields:
        add(inputs,'평가기간',f('years')+'년')
    for season,label in (('dry','건조기'),('wet','다우기')):
        if work[season] is None:
            continue
        if season+'_mass' in fields:
            add(inputs,label+' 기준 직접 PM10',n(work[season])+' kg/년')
        else:
            add(inputs,label+' 면적당 직접 PM10',f(season+'_factor')+' g/m²/년')
            add(steps,label+' 기준 직접 PM10',f"{f('area')} m² × {f(season+'_factor')} ÷ 1,000 = {n(work[season])} kg/년")
    for key,value in work['prices'].items():
        if value is not None:
            add(inputs,SPECS[key][0],n(value)+' 원/m³'+(' · 포항 공개 단가' if key not in fields else ' · 사용자 입력'))
    if work['wet_after'] is not None:
        schedule = (f"{f('wet_passes')} → {f('wet_target')} 회/년 · {f('wet_passes')} − {f('wet_target')} = "
                    f"{n(fields['wet_passes']-fields['wet_target'])} 회/년 감소" if 'wet_target' in fields else
                    f"{f('wet_passes')} × (1 − {f('wet_cut')}%) = {n(work['wet_after'])} 회/년")
        add(steps,'다우기 살수 일정',schedule)
    if work['runoff_fee'] is not None:
        show = f"{f('water_amount')} × {f('runoff_share')}% = {n(work['volume'])} m³/회"
        add(steps,'회당 배수처리량',show)
        if work['volume']:
            add(steps,'회당 배수처리비',f"{n(work['volume'])} × {n(work['prices']['runoff_price'])} = {n(work['runoff_fee'])} 원/회")
    if work['pass_cost'] is not None:
        water = f"{f('water_amount')} × {n(work['prices']['water_price'])}" if fields['water_amount'] else '0'
        runoff = ' + '+n(work['runoff_fee']) if fields.get('runoff') else ''
        add(steps,'회당 살수 변동비',f"{f('operation')} + {water}{runoff} = {n(work['pass_cost'])} 원/회")
    for key,label in ALTERNATIVES.items():
        if not (outcome:=work[key]):
            continue
        if outcome['cut'] is not None:
            dry,wet = n(work['dry']),n(work['wet'])
            if key=='cover':
                product = f"({dry} + {wet}) × {f('cover_share')}% × {f('cover_effect')}%"
            else:
                rate = f('wet_effect') if key=='spray' else n(fields.get('reduced_effect',0))
                product = f"({dry} × {f('dry_effect')}% + {wet} × {rate}%)"
            add(steps,label+' 직접 PM10 감축',f"{f('years')} × {product} = {n(outcome['cut'])} kg")
        if outcome['cost'] is not None:
            if key=='cover':
                costs = f('cover_annual')
                initial = f('cover_start')
            else:
                wet_count = fields['wet_passes'] if key=='spray' else work['wet_after']
                counts = f"({f('dry_passes')} + {n(wet_count)})"
                costs = f('spray_annual')+f" + {counts} × {n(work['pass_cost'])}" if fields['dry_passes']+wet_count else f('spray_annual')
                initial = f('spray_start')
            add(steps,label+' 총사업비',f"{initial} + {f('years')} × ({costs}) = {n(outcome['cost'])} 원")
    if work['reduced']:
        for key,label,unit in (('cost','감회로 절약한 총사업비','원'),('cut','감회 시 줄어드는 직접 PM10 누적 감축','kg')):
            before,after = work['spray'][key],work['reduced'][key]
            if before is not None and after is not None:
                difference = f'{n(before)} − {n(after)}'
                if key=='cost' and work['pass_cost'] is not None:
                    difference = f"{f('years')} × ({f('wet_passes')} − {n(work['wet_after'])}) × {n(work['pass_cost'])}"
                elif key=='cut':
                    rate = n(fields.get('reduced_effect',0))
                    difference = f"{f('years')} × {n(work['wet'])} × ({f('wet_effect')}% − {rate}%)"
                add(steps,label,f'{difference} = {n(before-after)} {unit}')
    used = {row.label for row in inputs}
    for item in result['inputs']:
        if item['label'] not in used and item['label']!='대상 지역':
            add(inputs,item['label'],n(item['value'])+' '+item['unit'])
    if not outputs:
        add(outputs,'다음 확인',missing(fields,work)[1] if fields['mode']=='compare' else MODES[fields['mode']])
    return (inputs or [EquationValue('대상',fields.get('region',TITLE))],
            steps or [EquationValue('계산 순서',MODES['steps'])],outputs)


def summary_columns(result, record):
    """Give the first screen priority to equations for the actual question."""
    inputs,steps,outputs = ({row.label:row for row in column} for column in record)
    work = result['document']['work']
    fields = result['adapter_request']['fields']

    def pair(label, value, unit):
        return f'{label} {n(value)} {unit}'

    def values(*keys):
        return ' · '.join(inputs[SPECS[key][0]].expression for key in keys if SPECS[key][0] in inputs)

    rows = []

    def add(label, applied, equation=None):
        if label in outputs and (expression:=steps.get(equation or label)):
            rows.append((EquationValue(label,applied),EquationValue(label,expression.expression),outputs[label]))

    if work['reduced']:
        pass_cost = work['pass_cost']
        wet_after = work['wet_after']
        add('감회로 절약한 총사업비', values('years','wet_passes','wet_cut','wet_target')+
            (' · '+pair('회당 변동비',pass_cost,'원') if pass_cost is not None else ''))
        if work['wet'] is not None:
            add('감회 시 줄어드는 직접 PM10 누적 감축',
                values('years')+' · '+pair('다우기 기준',work['wet'],'kg/년')+
                (f" · 저감률 {n(fields['wet_effect'])}% → {n(fields.get('reduced_effect',0))}%"
                 if 'wet_effect' in fields and work['reduced']['cut'] is not None else ''))
        add('다우기 감회 후 살수 횟수',values('wet_passes','wet_cut','wet_target'),'다우기 살수 일정')
        if work['reduced']['cut'] is None and 'reduced_effect' not in fields and wet_after is not None and wet_after>0:
            label = '감회 후 다우기 PM10 저감률'
            rows.append((EquationValue(label,pair('변경한 횟수',wet_after,'회/년')),
                         EquationValue(label,'변경한 일정의 저감률 필요'),EquationValue(label,'효과 계산 대기')))
    else:
        add('덮개 총사업비',values('years','cover_start','cover_annual'))
        add('기준 살수 총사업비',values('years','spray_start','spray_annual','dry_passes','wet_passes')+
            (f" · {pair('회당 변동비',work['pass_cost'],'원')}" if work['pass_cost'] is not None else ''))
        if work['dry'] is not None and work['wet'] is not None:
            baseline = f"건조기 {n(work['dry'])} · 다우기 {n(work['wet'])} kg/년"
            add('덮개 직접 PM10 누적 감축',values('years','cover_share','cover_effect')+' · '+baseline,'덮개 직접 PM10 감축')
            add('기준 살수 직접 PM10 누적 감축',values('years','dry_effect','wet_effect')+' · '+baseline,'기준 살수 직접 PM10 감축')
    add('회당 배수처리비',values('water_amount','runoff_share','runoff_price'))
    return tuple(zip(*rows,strict=True)) if rows else tuple(column[:5] for column in record)
