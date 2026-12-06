"""Present comparable stockpile costs, dust records and their calculation trace."""

from clicomap.planning.earthwork_support import AP42 as HANDLING
from clicomap.planning.port_budget import PM10_FRACTION
from clicomap.planning.recycled_aggregate import KEYS, PLANS, PROVENANCE, SOURCES, SPECS, STAGES, allowed, assess, missing
from .shore_cost_boundary import format_value as n
from .worked_model import EquationValue


KIND = 'recycled_aggregate'
TITLE = '순환골재 야적 비용·비산먼지 검토'
LAW = dict(title='대기환경보전법 시행규칙 별표 14 · 적용 대상 야적과 상하차',
           url='https://www.law.go.kr/LSW/flDownload.do?flSeq=171403033')
WASTE = dict(title='기후에너지환경부 · 건설폐기물의 처리 등에 관한 업무처리지침',
             url='https://www.law.go.kr/admRulLsInfoP.do?admRulSeq=2100000276616')
EPA = dict(title='미국 EPA · AP-42 §13.2.5 식 2~3, 건조 노출면의 풍식',
           url='https://gaftp.epa.gov/ap42/ch13/s025/final/c13s02-5.pdf')
MONITOR = dict(title='미국 EPA · 현장 상풍·하풍 PM 동시 관측과 기록',
               url='https://www.epa.gov/system/files/documents/2024-11/pcb-fugitive-dust-manual-final-11-25-24_508adc.pdf')
METHODS = {
    'cost':'같은 운영기간과 처리 범위에서 설치비에 기간 운영비를 더합니다. 분무안은 물·전력·인력·유출수 처리비의 포함 범위를 확인합니다.',
    'combined':'같은 기간의 상하차 낙하와 노출 표면 풍식이 중복 없는 경우에 배출원별 기준과 동시 시행 후의 차이를 더합니다.',
    'sequence':'같은 배출에 대책을 이어 적용한 경우, 앞 단계가 남긴 양을 분모로 측정한 저감률을 차례로 곱합니다. 각 대책의 단독 저감률은 겹칠 수 있습니다.',
    'coverage':'상하차 추정에는 같은 작업의 풍속·골재 수분 등 유효 기록이 필요합니다. 각 기록의 유효일수만 있으면 겹칠 수 있는 범위를 계산합니다. 누락일 배출은 보류합니다.',
    'wind':'건조 노출면의 풍식은 교란 구간의 최대풍에 대응하는 표면 마찰속도와 해당 표면의 임계값을 사용합니다. 높이만으로 마찰속도를 정하지 않습니다.',
    'monitor':'상풍과 하풍을 같은 시각·입경·평균시간으로 비교합니다. 농도 차이에는 이 사업장, 다른 현장과 이동 경로의 영향이 함께 들어갈 수 있습니다.',
}
LABELS = {
    'cost_gap':'분무 − 밀폐막 총비용', 'combined':'동시 시행 직접 PM10 감축',
    'remaining':'순차 적용 후 직접 PM10', 'sequence_cut':'순차 적용 직접 PM10 감축',
    'applicable':'풍속·수분 동시 유효일', 'missing':'풍속 또는 수분 결측일', 'pct':'동시 유효일 비율',
    'low':'동시 유효일 하한', 'high':'동시 유효일 상한',
    'base':'기존 더미 표면 풍식 PM10', 'height':'높이 제한안 표면 풍식 PM10', 'wind_cut':'표면 풍식 PM10 감소 추정',
    'excess':'하풍 − 상풍 농도차',
}


def build(fields,question):
    from clicomap.assistant.conversation_models import _envelope, _input, _metric

    mode,work = fields['mode'],assess(fields)
    observed = set(fields.get('observed',()))
    inputs,metrics,tables = [],[],{}
    if 'region' in fields:
        inputs.append(_input('대상 지역',fields['region']))
    if fields.get('records_only'):
        inputs.append(_input('자료 범위','현장 실측·결산값만',basis='사용자 선택'))
    for key in KEYS[mode]:
        label,unit = SPECS[key]
        val = allowed(fields,key)
        if val is not None:
            basis = ('사용자 제시 현장 결산' if mode=='cost' else '사용자 제시 현장 실측') if key in observed else (
                '사용자 제시 자료 · 실측·결산 확인 전' if key in PROVENANCE else '사용자 제시 검토 조건')
            inputs.append(_input(label,val,unit,basis))
    note = METHODS[mode]
    sources = [LAW,WASTE]
    limits = ['김해의 실제 비용·가동일·입경별 풍식 조건과 사업장 단독 기여는 해당 현장 자료로 확인합니다.']
    if mode in ('combined','sequence','wind'):
        limits.append('대안 값은 같은 평가기간·처리량과 비교 가능한 바람 조건의 시나리오 차이입니다.')
        limits.append('별표 14의 적용 대상인 분체상물질 상하차에는 평균 초속 8m 이상에서 작업중지 기준이 있습니다. '
                      '표면 풍식의 마찰속도와는 별개입니다.')

    def metric(key,value,unit,basis,label=None):
        if value is not None:
            metrics.append(_metric(label or LABELS[key],value,unit,basis))

    if mode=='cost':
        rows = []
        for key,label in PLANS.items():
            install,operation = (allowed(fields,f'{key}_{stage}') for stage in ('install','operate'))
            total = work['costs'][key]
            basis = '사용자 제시 결산' if {f'{key}_install',f'{key}_operate'} <= observed else '실적 확인 전 조건부 비교'
            metric(key,total,'원',basis,label+' 총비용')
            rows.append({'대안':label,'설치비 (원)':install,'기간 운영비 (원)':operation,'기간 합계 (원)':total,'근거':basis})
        metric('cost_gap',work['cost_gap'],'원','같은 입력 운영기간')
        tables['두 대안의 비용'] = rows
    elif mode=='combined':
        if fields.get('disjoint'):
            inputs.append(_input('합산 조건','같은 기간·중복 없는 공정',basis='사용자 확인'))
        metric('combined',work['combined'],'kg','같은 기간의 동시 시행 대안')
        rows = []
        for source,label in SOURCES.items():
            part = work['sources'][source]
            metric(source,part['cut'],'kg','기준 − 동시 시행 후',label+' 직접 PM10 감소')
            rows.append({'구분':label,'기준 PM10 (kg)':part['before'],'시행 후 PM10 (kg)':part['after'],'감축 (kg)':part['cut']})
        tables['배출원별 동시 시행 비교'] = rows
        sources.extend((HANDLING,EPA))
    elif mode=='sequence':
        if fields.get('sequential'):
            inputs.append(_input('순차 적용 확인','밀폐막 → 분무 → 높이',basis='사용자 확인 · 남은 양 기준'))
        metric('sequence_cut',work['sequence_cut'],'kg','같은 배출원의 잔여율 적용')
        metric('remaining',work['remaining'],'kg','세 단계 적용 후')
    elif mode=='coverage':
        valid = work['coverage']
        if valid['applicable'] is None:
            for key in ('low','high'):
                metric(key,valid[key],'일','두 유효일수의 교집합 한계')
        else:
            for key,unit in (('applicable','일'),('missing','일'),('pct','%')):
                metric(key,valid[key],unit,'동시 유효일과 평가 작업일 기준')
        sources.extend((HANDLING,EPA))
    elif mode=='wind':
        if fields.get('wind_scope') and not fields.get('records_only'):
            inputs.append(_input('PM10 입경 계수 k',PM10_FRACTION,basis='공개 참고값 · AP-42 식 2',source=EPA['url']))
        for key,part in work['wind_estimates'].items():
            metric(key,part['kg'],'kg','건조 노출면 풍식 · AP-42 모형 추정')
        metric('wind_cut',work['wind_cut'],'kg','기존 − 높이 제한안')
        if fields.get('records_only'):
            note += ' 실측값만 사용하는 조건에서는 이 모형 추정을 보류합니다.'
        sources.append(EPA)
    else:
        if 'pollutant' in fields:
            inputs.append(_input('공통 입경',fields['pollutant']))
        if fields.get('paired'):
            inputs.append(_input('비교 조건','같은 입경·시각·평균시간의 상풍·하풍',basis='사용자 확인'))
        metric('excess',work['excess'],'µg/m³','여러 배출원의 영향을 포함할 수 있는 지점 차이')
        note += ' 대상 사업장 몫은 풍향별 측정, 각 현장 작업일지와 가동·비가동 비교, 필요한 경우 추가 측정 지점으로 확인합니다.'
        sources.append(MONITOR)
    summary = note
    if metrics:
        summary = ' · '.join(f"{row['label']} {n(row['value'])} {row['unit']}" for row in metrics)+'. '+note
    if fields.get('records_only') and mode in ('cost','combined','sequence','monitor'):
        summary += ' 실측·결산 근거가 표시된 입력만 사용합니다.'
    return _envelope(KIND,TITLE,summary,metrics,[],inputs,
                     dict(work=work,method=note,scope_pending=not metrics,source_snapshot={'sources':sources}),
                     [note,*limits],
                     adapter_request=dict(fields=fields,question=question),tables=tables)


def validate_result(result):
    if result != build(**result['adapter_request']):
        raise ValueError('순환골재 계산 기록과 적용값이 일치하지 않습니다.')
    return result


def columns(result):
    fields,work = result['adapter_request']['fields'],result['document']['work']
    mode = fields['mode']
    row = EquationValue
    inputs = []
    for item in result['inputs']:
        value = n(item['value']) if isinstance(item['value'],(int,float)) else item['value']
        basis = item['basis']
        suffix = (basis.split(' ')[-1] if basis.startswith('사용자 제시 현장 ') else
                  '공개 참고' if basis.startswith('공개 참고값') else
                  '근거 확인 전' if '실측·결산 확인 전' in basis else '')
        inputs.append(row(item['label'],f"{value} {item['unit']}".strip()+(' · '+suffix if suffix else '')))
    steps = []

    def f(key):
        return n(fields[key])

    def add(key,formula):
        steps.append(row(LABELS[key],formula))

    if mode=='cost':
        for key,label in PLANS.items():
            if work['costs'][key] is not None:
                steps.append(row(label+' 총비용',f"{f(key+'_install')} + {f(key+'_operate')} = {n(work['costs'][key])} 원"))
        if work['cost_gap'] is not None:
            add('cost_gap',f"{n(work['costs']['mist'])} − {n(work['costs']['screen'])} = {n(work['cost_gap'])} 원")
    elif mode=='combined':
        for key,label in SOURCES.items():
            part = work['sources'][key]
            if part['cut'] is not None:
                steps.append(row(label+' 직접 PM10 감소',f"{n(part['before'])} − {n(part['after'])} = {n(part['cut'])} kg"))
        if work['combined'] is not None:
            add('combined',' + '.join(n(part['cut']) for part in work['sources'].values())+f" = {n(work['combined'])} kg")
    elif mode=='sequence' and work['remaining'] is not None:
        formula = ' × '.join(f"(1 − {f(key)}/100)" for key in STAGES)
        add('remaining',f"{f('single_base')} × {formula} ≈ {n(work['remaining'])} kg")
        add('sequence_cut',f"{f('single_base')} − {n(work['remaining'])} ≈ {n(work['sequence_cut'])} kg")
    elif mode=='coverage':
        valid = work['coverage']
        if valid['low'] is not None and 'matched_days' not in fields:
            add('low',f"max(0, {f('wind_days')} + {f('moist_days')} − {f('days')}) = {n(valid['low'])} 일")
            add('high',f"min({f('wind_days')}, {f('moist_days')}) = {n(valid['high'])} 일")
        if valid['applicable'] is not None:
            add('applicable',f"동일 날짜의 두 기록 유효 합계 = {n(valid['applicable'])} 일" if 'matched_days' in fields
                else f"하한 = 상한 = {n(valid['applicable'])} 일")
        if valid['pct'] is not None:
            add('missing',f"{f('days')} − {n(valid['applicable'])} = {n(valid['missing'])} 일")
            add('pct',f"{n(valid['applicable'])} ÷ {f('days')} × 100 ≈ {n(valid['pct'])}%")
    elif mode=='wind':
        for side,value in work['wind_estimates'].items():
            steps.append(row(LABELS[side]+'의 풍식 잠재량',
                             f"d = max({f(side+'_u')} − {f(side+'_ut')}, 0), 58d² + 25d ≈ {n(value['potential'])} g/m²"))
            add(side,f"{f('episodes')} × {f(side+'_area')} × 0.5 × {n(value['potential'])} ÷ 1,000 ≈ {n(value['kg'])} kg")
        if work['wind_cut'] is not None:
            add('wind_cut',f"{n(work['wind_estimates']['base']['kg'])} − {n(work['wind_estimates']['height']['kg'])} ≈ {n(work['wind_cut'])} kg")
    elif mode=='monitor' and work['excess'] is not None:
        add('excess',f"{f('downwind')} − {f('upwind')} = {n(work['excess'])} µg/m³")
    outputs = [row(item['label'],f"{n(item['value'])} {item['unit']}") for item in result['metrics']]
    return (inputs or [row('검토 대상','같은 순환골재 야적 현장')],
            steps or [row('검토 기준',result['document']['method'])],
            outputs or [row('다음 확인',missing(fields)[1] or result['summary'])])


def summary_columns(result,record):
    inputs,steps,outputs = record
    mode = result['adapter_request']['fields']['mode']
    keys = {'cost':tuple((label,(f'{side}_install',f'{side}_operate')) for side,label in PLANS.items()),
            'combined':tuple((label,(f'{side}_base',f'{side}_joint')) for side,label in SOURCES.items()),
            'wind':(('기존 노출면·마찰속도·임계값',('base_area','base_u','base_ut')),
                    ('제한안 노출면·마찰속도·임계값',('height_area','height_u','height_ut')))}.get(mode,())
    values = {item.label:item.expression for item in inputs}
    groups = [(label,tuple(SPECS[key][0] for key in group)) for label,group in keys]
    used = {key for _,group in groups for key in group}
    combined = [row for row in inputs if row.label not in used]
    for label,group in groups:
        if parts:=[values[key] for key in group if key in values]:
            combined.append(EquationValue(label,' · '.join(parts)))
    return combined,steps,outputs
