"""Show the declared policy lineage and the parts of the assessment to rerun."""

from clicomap.planning.policy_lineage import CHANGES, IDENTITY, SIDES, STAGES, assess

from .worked_model import EquationValue, _n


KIND = 'policy_lineage'
VERSION = 'policy_lineage_v1'
IDENTITY_TABLE = '연료·농도 자료 대조'
REFRESH_TABLE = '다시 계산할 단계'
TRANSFER_TABLE = '외부 연구 적용 조건'
NUMERIC_TABLE = '입력값과 비교 결과'
PHASES = {None:'자료의 성격 확인 전','projected':'시행 전 전망 · 사용자 확인','observed':'시행 후 관측으로 사용자 표기'}
TABS = {'match':IDENTITY_TABLE,'download':IDENTITY_TABLE,'refresh':REFRESH_TABLE,'transfer':TRANSFER_TABLE}
SOURCES = [
    dict(title='Jeong 등 · 국내 배출 변화와 지역 간 PM2.5 영향',
         url='https://seta.lbl.gov/publications/assessing-pm25-improvements-and'),
    dict(title='미국 EPA BenMAP · 대기농도·노출·건강 자료의 연결',
         url='https://www.epa.gov/benmap/how-benmap-ce-estimates-health-and-economic-effects-air-pollution'),
]
TRANSFER = (
    ('사업과 비교 기준','같은 기술·연료·대상군과 시행률인지, 미시행 기준과 동시 정책이 어떻게 다른지'),
    ('배출과 물질','연료 단위·배출원·입경·전구물질과 원단위의 기준 연도가 맞는지'),
    ('기상과 지역 경계','같은 계절과 기상인지, 배출 지역과 수용 지역 및 외부 유입을 계산했는지'),
    ('농도와 시간 단위','PM2.5의 기간 평균·공간 격자·관측 대응 및 현지 검증 오차가 있는지'),
    ('건강과 불확실성','건강편익을 쓰려면 인구·기저 발생률·건강반응이 대상에 맞는지, 효과 범위가 무엇을 뜻하는지'),
)
NUMBERS = {
    'fuel_before':('미시행 연료 사용량','Nm³'), 'fuel_after':('시행 연료 사용량','Nm³'),
    'factor':('공통 직접 배출계수','g/Nm³'), 'air_before':('미시행 PM2.5 농도','µg/m³'),
    'air_after':('시행 PM2.5 농도','µg/m³'),
}
RESULTS = {
    'fuel_delta':('미시행−시행 연료 차이','Nm³'), 'direct_kg':('조건부 직접 배출 차이','kg'),
    'air_delta':('입력한 PM2.5 농도 차이','µg/m³'),
}


def empty():
    return dict(intent='match',region=None,phase=dict.fromkeys(SIDES),identity={key:{} for key in SIDES},numbers={},
                species=None,change=[],fixed_plan=None)


def _format(value):
    if value is None:
        return '확인할 입력 필요'
    if isinstance(value,list):
        return ' ~ '.join(value)
    return str(value)


def _phase_text(fields):
    fuel,air = (PHASES[fields['phase'][side]] for side in SIDES)
    return fuel if fuel==air else f'연료 {fuel} / 대기 {air}'


def _air_label(fields):
    return {None:RESULTS['air_delta'][0], 'observed':'입력한 관측 PM2.5 농도 차이',
            'projected':'입력한 모의 PM2.5 농도 차이'}[fields['phase']['air']]


def _summary(fields,work):
    if fields['intent']=='transfer':
        return '외부 효과 범위를 적용하기 전에 기술·물질·계절·수용지역과 현지 검증을 대조하세요. 연구 제목이나 링크가 있으면 이 기준으로 검토할 수 있습니다.'
    if fields['intent']=='refresh':
        if not fields['change']:
            return '어떤 입력이 갱신됐나요? 연료 사용량, 배출계수, 기상 자료, 인구, 기저 발생률, 단가, 할인율에 따라 다시 계산할 단계가 다릅니다.'
        names = ' · '.join(CHANGES[key][0] for key in fields['change'])
        stages = ' · '.join(STAGES[key] for key in work['affected'])
        if work['affected']!=work['potential']:
            return f'**{names}**가 바뀌고 실행량이 고정이면 **{stages}**을 다시 봅니다. 단가에 맞춰 실행안도 재선택하나요? 그러면 활동량과 배출 경로부터 검토합니다.'
        return f'**{names}** 변경 시 다시 계산할 단계는 **{stages}**입니다. 단계별 연결이 있는 모형의 영향 범위입니다.'

    if fields['intent']=='download':
        return '보고서·데이터 저장에서 자료별 조건, 같은 정책인지 판단한 범위, 확인이 필요한 입력을 함께 내려받을 수 있습니다.'
    if work['mismatched']:
        labels = ' · '.join(row['label'] for row in work['checks'] if row['match'] is False)
        return f'**{labels}**이 서로 다릅니다. 두 자료를 같은 정책 결과로 묶기 전에 차이가 난 항목을 확인하세요.'
    if work['matched']==len(IDENTITY):
        return '입력한 사업·시나리오·기간과 연료 버전이 모두 일치합니다. 대기 모형이 받은 배출 인벤토리와 모의 설정을 원문에서 확인하면 연결을 검증할 수 있습니다.'
    missing = ' · '.join(row['label'] for row in work['checks'] if row['match'] is None and row['key'] in ('project','baseline','policy'))
    if missing:
        return f'두 자료의 **{missing}**부터 알려주세요. 같은 지역에 수록된 두 수치만으로는 자료가 연결됐는지 판단하기 어렵습니다.'
    return '두 자료의 대상 기간과 대기 모형에 실제 전달한 연료 활동량 버전을 확인해 주세요.'


def build(fields,question):
    from clicomap.assistant.conversation_models import _envelope, _input, _metric

    if set(fields)!=set(empty()) or set(fields['identity'])!=set(SIDES) or fields['intent'] not in TABS:
        raise ValueError('자료 대조의 입력 항목을 확인해 주세요.')
    if (any(set(fields['identity'][side])-IDENTITY.keys() for side in SIDES) or set(fields['numbers'])-NUMBERS.keys()
            or set(fields['phase'])!=set(SIDES) or any(value not in PHASES for value in fields['phase'].values())
            or fields['species'] not in (None,'NOx','PM2.5')
            or ('factor' in fields['numbers'] and fields['species'] is None)
            or fields['fixed_plan'] is not None and type(fields['fixed_plan']) is not bool
            or any(key not in CHANGES for key in fields['change'])):
        raise ValueError('자료의 버전·자료 성격·직접 배출 물질을 확인해 주세요.')
    work = assess(fields['identity'],fields['numbers'],fields['change'],fields['fixed_plan'])
    phase = _phase_text(fields)
    checks = [{'대조 항목':row['label'],'연료 자료':_format(row['fuel']),'대기 모형 입력':_format(row['air']),
               '상태':{True:'입력 일치',False:'입력 불일치',None:'확인 필요'}[row['match']]} for row in work['checks']]
    checks.append({'대조 항목':'자료의 성격','연료 자료':PHASES[fields['phase']['fuel']],
                   '대기 모형 입력':PHASES[fields['phase']['air']],'상태':'사용자 표기'})
    refresh = [dict(단계=label,판정='다시 계산할 단계' if key in work['affected'] else '실행안 변경 시 재계산' if key in work['potential']
                    else '선택한 변경과 독립' if fields['change'] else '갱신 항목 확인 필요') for key,label in STAGES.items()]
    transfer = [dict(검토_항목=label,확인할_내용=detail) for label,detail in TRANSFER]
    tables = {IDENTITY_TABLE:checks,REFRESH_TABLE:refresh,TRANSFER_TABLE:transfer}
    inputs = [_input('대상 지역',fields['region'] or '지역 미지정','','사용자 지정'),_input('자료의 성격',phase,'','사용자 설명')]
    for key,(label,unit) in NUMBERS.items():
        if key not in fields['numbers']:
            continue
        value = fields['numbers'][key]
        if key=='factor':
            label += ' · '+fields['species']
        inputs.append(_input(label,value,unit,'사용자가 제시한 보고값 · 원문 대조 전'))
    metrics = []
    for key,(label,unit) in RESULTS.items():
        if work[key] is not None:
            if key=='direct_kg':
                label += ' · '+fields['species']
            if key=='air_delta':
                label = _air_label(fields)
            metrics.append(_metric(label,work[key],unit,'입력값 기준 · 실제 정책효과 확인 전'))
    if metrics:
        tables[NUMERIC_TABLE] = [dict(항목=row['label'],값=row['value'],단위=row['unit'],구분=row['basis']) for row in metrics]
    summary = _summary(fields,work)
    if set(fields['phase'].values())=={'projected'}:
        summary += ' 자료는 **사업 시행 전 전망**으로 표시했습니다.'
    elif set(fields['phase'].values())=={'observed'}:
        summary += ' 시행 후 관측으로 표시했습니다. 정책 효과 판정에는 기상·외부 유입 등도 확인해야 합니다.'
    elif any(fields['phase'].values()):
        summary += ' '+phase+'.'
    if metrics and fields['intent']!='refresh':
        values = ' · '.join(f"{row['label']} **{_n(row['value'],5)}{row['unit']}**" for row in metrics)
        summary = values+'. '+summary
    limits = ['연료 절감량은 사용량 차이고 직접 배출 차이는 공통 배출계수를 적용한 조건부 산정입니다.',
              '농도 차이는 두 입력 농도의 차이입니다. 직접 배출에서 농도를 새로 예측하려면 같은 대기 모의의 기상·경계·격자·전구물질과 배출 입력판이 필요합니다.',
              '식별값 대조는 사용자가 제시한 자료의 범위를 확인하는 절차입니다. 배출원과 수용지는 서로 다를 수 있으며 인과효과는 모형·관측 원문으로 확인합니다.']
    doc = dict(model=VERSION,request=fields,work=work,region_name=fields['region'],source_snapshot={'sources':SOURCES})
    return _envelope(KIND,'연료 절감과 지역 대기농도 결과 대조',summary,metrics,[],inputs,doc,limits,
                     adapter_request=dict(fields=fields,question=question),tables=tables)


def validate_result(result):
    if result.get('document',{}).get('model')!=VERSION or build(**result['adapter_request'])!=result:
        raise ValueError('저장된 정책 자료의 대조 결과가 입력과 일치하지 않습니다.')
    return result


def columns(result):
    doc = result['document']
    fields,work = doc['request'],doc['work']
    given = [EquationValue('대상 지역·자료 성격',f"{fields['region'] or '지역 미지정'} · {_phase_text(fields)}")]
    equations,outputs = [],[]
    numbers = fields['numbers']
    for key,first,last,labels in (
        ('fuel_delta','fuel_before','fuel_after',RESULTS['fuel_delta']),
        ('air_delta','air_before','air_after',RESULTS['air_delta']),
    ):
        if work[key] is None:
            continue
        label,unit = labels
        if key=='air_delta':
            label = _air_label(fields)
        before,after = _n(numbers[first],5),_n(numbers[last],5)
        given.append(EquationValue(label,f'{before} / {after} {unit} · 미시행 / 시행'))
        equations.append(EquationValue(label,f'{before} − {after} = {_n(work[key],5)} {unit}'))
        outputs.append(EquationValue(label,f'{_n(work[key],5)} {unit}'))
    if work['direct_kg'] is not None:
        factor,delta = _n(numbers['factor'],5),_n(work['fuel_delta'],5)
        label = RESULTS['direct_kg'][0]+' · '+fields['species']
        given.append(EquationValue('공통 배출계수 · '+fields['species'],factor+' g/Nm³'))
        equations.append(EquationValue(label,f'{delta} × {factor} ÷ 1,000 = {_n(work["direct_kg"],5)} kg'))
        outputs.append(EquationValue(label,f'{_n(work["direct_kg"],5)} kg'))
    if fields['intent']=='refresh' and fields['change']:
        affected,potential = work['affected'],work['potential']
        changed = ' · '.join(CHANGES[key][0] for key in fields['change'])
        names = ' · '.join(STAGES[key] for key in affected)
        scope = '' if affected==potential else f' · 실행안 재선택 시 {len(potential)}개'
        given.insert(0,EquationValue('갱신 입력',changed))
        equations.insert(0,EquationValue('입력에서 이어지는 단계',f'{len(STAGES)}개 중 {len(affected)}개 단계{scope}'))
        outputs.insert(0,EquationValue('다시 계산할 단계',names))
    if fields['intent']=='match':
        differences = [EquationValue(row['label'],f"연료 {_format(row['fuel'])} / 대기 {_format(row['air'])}")
                       for row in work['checks'] if row['match'] is False]
        given[:0] = differences
    if not equations:
        for row in work['checks']:
            if row['match'] is not False and (row['fuel'] is not None or row['air'] is not None):
                given.append(EquationValue(row['label'],f"연료 {_format(row['fuel'])} / 대기 {_format(row['air'])}"))
        matched,mismatched = work['matched'],work['mismatched']
        missing = len(IDENTITY) - matched - mismatched
        equations.append(EquationValue('수치 계산 보류','의미·단위를 맞춘 시행/미시행 값과 배출계수가 필요합니다.'))
        outputs.append(EquationValue('자료 대조',f'일치 {matched} · 불일치 {mismatched} · 확인 필요 {missing}항목'))
    return given[:4],equations[:4],outputs[:4]
