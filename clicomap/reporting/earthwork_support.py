"""Authoritative calculations, evidence, and first-screen values for earthwork."""

from clicomap.planning.earthwork_support import AP42, COST, EVENTS, K, RAIN, SPECS, assess, missing
from .shore_cost_boundary import format_value as n
from .worked_model import EquationValue


KIND = 'earthwork_support'
TITLE = '토공사 지원 비용·작업일정 검토'
FINANCE = '같은 적격 작업을 대상으로 면적당 지급액과 실제 장비 작업시간당 지급액을 비교합니다. 계약의 고정비와 기존 법정 환경관리비는 별도입니다.'
RAIN_SCOPE = ('같은 공정과 시간당 배출계수를 유지한 조건의 평가 마감일까지 비교입니다. '
              '비가 온 날 중 실제로 멈춘 시간과 마감 전 보충한 시간을 작업일보에서 확인합니다. 나중에 같은 작업을 하면 배출 시점이 이동합니다.')
SCALE = '계근표는 차량 공차를 뺀 순토사 중량을 보여줍니다. 작업일보는 공정별 실제 장비시간·중단·재개·살수 기록을 보여줍니다.'
TRANSFER = '계근표를 동일 공정과 날짜·차량으로 연결하고, 같은 토사를 두 번 셀 경우에는 실제 상차·하차 배출이 각각 평가 경계에 있는지 확인합니다.'
EFFECT = '저감 확인일은 배경과 작업 조건을 대조한 기록에서 가져옵니다. 집행일이나 장비 가동일만으로 저감 시작일을 채우지 않습니다.'


def _period(window):
    if not window or not window['end']:
        return window['start'] if window else ''
    end = ' 직전까지' if window['exact'] else ' 포함'
    return f"{window['start']} ~ {window['end']}{end}"


def build(fields, question):
    from clicomap.assistant.conversation_models import _envelope, _input, _metric

    work, mode = assess(fields), fields['mode']
    window = work['window']
    active = {'support':('months','area','area_rate','hours','hour_rate'), 'rain':('months','hours','stopped','recovered','pm_rate','hour_rate'),
              'evidence':(), 'transfer':('tonnes','wind','moisture','silt'), 'timeline':()}[mode]
    inputs = [_input(label,fields[key],unit,'사용자 입력 · 현장 기록 또는 시나리오')
              for key in active if key in fields for label,unit in (SPECS[key],)]
    if 'region' in fields:
        inputs.insert(0,_input('대상 지역',fields['region']))
    if window and mode in ('support','rain'):
        inputs.insert(1,_input('평가 일정',_period(window),basis='입력한 달력 기간 · 작업일수와 구분'))
    metrics, tables = [], {}

    def metric(label,value,unit,basis='입력 조건의 계산'):
        if value is not None:
            metrics.append(_metric(label,value,unit,basis))

    if mode == 'support':
        for key,label in (('area_award','면적 기준 지원금'),('hour_award','시간 기준 지원금'),('difference','시간안 − 면적안')):
            metric(label,work[key],'원')
        summary = FINANCE
        if work['difference'] is not None:
            summary = f"면적안 {n(work['area_award'])}원 · 시간안 {n(work['hour_award'])}원 · 시간안 − 면적안 {n(work['difference'])}원."
        if window:
            summary += ' 검토 일정은 '+_period(window)+'입니다.'
    elif mode == 'rain':
        metric('마감까지 미룬 작업',work['deferred'],'시간')
        metric('마감까지 수행한 작업',work['actual'],'시간')
        metric('마감까지 이연된 PM10',work['pm_deferred'],'kg','같은 공정의 시간당 배출계수 적용')
        metric('기준 PM10',work['pm_original'],'kg')
        metric('중단·보충안 PM10',work['pm_after'],'kg')
        metric('마감까지 시간 기준 지원금',work['actual_award'],'원')
        summary = RAIN_SCOPE
        if work['actual'] is not None:
            summary = f"마감까지 작업 {n(work['actual'])}시간 · 이연 {n(work['deferred'])}시간. "+summary
        if work['pm_deferred'] is not None:
            summary = f"마감까지 미룬 PM10 {n(work['pm_deferred'])}kg. "+summary
    elif mode == 'transfer':
        for species,k in K.items():
            if fields.get('ap42'):
                inputs.append(_input(species+' 입경 계수 k',k,basis='공개 참고값 · AP-42 식 1',source=AP42['url']))
            if species in work['transfer']:
                metric(species+' 상하차 비산 배출',work['transfer'][species]['mass'],'kg','AP-42 입상물질 낙하의 대용 추정')
        summary = '골재 등과 성상이 맞는 야외 토사 상하차의 낙하 배출을 계산합니다. 굴착, 도로 주행, 야적 표면 침식은 별도입니다.'
        if metrics:
            summary = ' · '.join(f"{row['label']} {n(row['value'])}kg" for row in metrics)+'. '+summary
    elif mode == 'timeline':
        rows = []
        for name,event in work['events'].items():
            values = {label:event.get(key,'기록 필요') for key,label in EVENTS.items()}
            rows.append({'업체':name,**values,'저감 확인일 − 집행일 (일)':event['lag']})
            recorded = ' · '.join(f"{label} {event[key]}" for key,label in EVENTS.items() if key in event)
            inputs.append(_input(name,recorded,basis='사용자 제공 업체별 기록'))
            metric(name+' 확인일 − 집행일',event['lag'],'일','날짜 차이 · 지급의 인과 효과 별도')
        tables['업체별 집행·가동·저감 확인일'] = rows
        summary = EFFECT
        if metrics:
            summary = f'{len(metrics)}개 업체의 집행일과 저감 확인일을 대조했습니다. '+summary
    else:
        summary = SCALE+' 토사 상하차 추정에는 계근표와 당일 현장 풍속·토사 수분·실트가 필요합니다.'
        tables['토공사 기록별 적용 범위'] = [
            {'원장':'반출 계근표','적용':'공차를 뺀 순토사 중량(톤) · 해당 상하차량'},
            {'원장':'현장 작업일보','적용':'굴착·터파기별 장비시간, 우천 중단·보충 및 방지시설 가동'},
            {'원장':'방지시설 운전·관측 기록','적용':'가동 시작일과 배경 대조 후 처음 저감이 확인된 날'},
        ]
    sources = {'support':[COST], 'rain':[RAIN], 'evidence':[AP42,RAIN], 'transfer':[AP42], 'timeline':[COST]}[mode]
    return _envelope(KIND,TITLE,summary,metrics,[],inputs,
                     dict(work=work,method={'support':FINANCE,'rain':RAIN_SCOPE,'evidence':SCALE,'transfer':TRANSFER,
                                           'timeline':EFFECT}[mode],scope_pending=not metrics,source_snapshot={'sources':sources}),
                     [{'support':FINANCE,'rain':RAIN_SCOPE,'evidence':TRANSFER,'transfer':TRANSFER,'timeline':EFFECT}[mode]],
                     adapter_request=dict(fields=fields,question=question),tables=tables)


def validate_result(result):
    if result != build(**result['adapter_request']):
        raise ValueError('토공사 계산 기록과 입력이 일치하지 않습니다.')
    return result


def columns(result):
    fields, work = result['adapter_request']['fields'], result['document']['work']
    row, mode = EquationValue, fields['mode']
    inputs = [row(item['label'], f"{n(item['value']) if isinstance(item['value'],(int,float)) else item['value']} {item['unit']}".strip()
                  + (' · 공개 참고' if '공개 참고값' in item['basis'] else '')) for item in result['inputs']]
    steps = []
    def f(key):
        return n(fields[key])

    if mode == 'support':
        for a,b,key,label in (('area','area_rate','area_award','면적 기준 지원금'),('hours','hour_rate','hour_award','시간 기준 지원금')):
            if work[key] is not None:
                steps.append(row(label,f'{f(a)} × {f(b)} = {n(work[key])} 원'))
        if work['difference'] is not None:
            steps.append(row('시간안 − 면적안',f"{n(work['hour_award'])} − {n(work['area_award'])} = {n(work['difference'])} 원"))
    elif mode == 'rain':
        for key,label,formula in (
            ('deferred','마감까지 미룬 작업',lambda:f"{f('stopped')} − {f('recovered')} = {n(work['deferred'])} 시간"),
            ('actual','마감까지 수행한 작업',lambda:f"{f('hours')} − {n(work['deferred'])} = {n(work['actual'])} 시간"),
            ('pm_deferred','마감까지 이연된 PM10',lambda:f"{n(work['deferred'])} × {f('pm_rate')} ÷ 1,000 = {n(work['pm_deferred'])} kg"),
            ('pm_original','기준 PM10',lambda:f"{f('hours')} × {f('pm_rate')} ÷ 1,000 = {n(work['pm_original'])} kg"),
            ('pm_after','중단·보충안 PM10',lambda:f"{n(work['actual'])} × {f('pm_rate')} ÷ 1,000 = {n(work['pm_after'])} kg"),
            ('actual_award','마감까지 시간 기준 지원금',lambda:f"{n(work['actual'])} × {f('hour_rate')} = {n(work['actual_award'])} 원"),
        ):
            if work[key] is not None:
                steps.append(row(label,formula()))
    elif mode == 'transfer':
        for species,value in work['transfer'].items():
            steps.append(row(species+' 배출',f"{f('tonnes')} × {n(K[species])} × 0.0016 × ({f('wind')} ÷ 2.2)^1.3 ÷ "
                             f"({f('moisture')} ÷ 2)^1.4 ≈ {n(value['mass'])} kg"))
    elif mode == 'timeline':
        for name,event in work['events'].items():
            if event['lag'] is not None:
                steps.append(row(name,f"{event['observed']} − {event['payment']} = {event['lag']} 일"))
    outputs = [row(item['label'],f"{n(item['value'])} {item['unit']}") for item in result['metrics']]
    return (inputs or [row('평가 범위','같은 토공사와 날짜의 작업 원장')],
            steps or [row('확인할 자료',result['document']['method'])],
            outputs or [row('다음 확인',missing(fields)[1] or result['summary'])])


def summary_columns(result, record):
    inputs, steps, outputs = record
    values = {item.label:item.expression for item in inputs}
    groups = (('기간',('평가 일정','계획 토공 기간')),
              ('면적안',('지원 대상 토공 면적','면적당 지원금')),
              ('시간안',('계획 적격 작업시간','시간당 지원금')),
              ('우천 작업시간',('장마로 중단한 적격 작업시간','평가 마감 전 보충한 작업시간')),
              ('EPA 계수 k',('PM10 입경 계수 k','PM2.5 입경 계수 k')),
              ('토사 상태',('토사 수분함량','토사 실트함량')))
    compact = [EquationValue(label,' / '.join(values[key] for key in keys if key in values))
               for label,keys in groups if any(key in values for key in keys)]
    grouped = {key for _,keys in groups for key in keys}
    return [*(item for item in inputs if item.label not in grouped),*compact][:5], steps[:5], outputs[:5]
