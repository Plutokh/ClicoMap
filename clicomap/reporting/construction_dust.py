"""Display construction emission proxies and schedule comparisons."""

from clicomap.planning.construction_dust import BUILDINGS, CAPSS, SENSORS, SPECIES, assess, missing
from .calculation_record import EquationValue


KIND = 'construction_dust'
TITLE = '건축공사 비산먼지와 학교 주변 노출'
ENDPOINTS = {
    '교실 밖 농도': '교실 외벽 가까이에서 같은 시각에 측정한 배경과 공사 중 PM 농도',
    '운동장 노출': '운동장 같은 위치의 시간별 농도와 학생의 실제 운동장 이용 시간',
    '현장 총배출': '건축물 유형, 착공면적, 토공 기간으로 CAPSS 질량을 추정',
}
FIELD_STUDY = dict(title='대한토목학회 · 서울 소규모 굴착공사 3곳의 비산먼지 측정',
                   url='https://kscejournal.or.kr/jksce/XmlViewer/f411709',
                   scope='서울 3개 소규모 토공 현장의 분 단위 측정. 작업과 지점이 다른 현장에 저감률을 이전할 근거는 없음.')
CONTROLS = ('등하교 시간대에 살수와 방진막을 비교하려면 학교 쪽 같은 위치의 대책별 PM 농도를 확인해야 합니다. '
            '살수는 먼지 발생을 억제하고 방진막은 확산 경로에 영향을 줍니다. 같은 공정·풍향에서 배경과 동시에 측정한 값을 알려주세요.')
BOUNDARY = ('교실 밖 농도는 외벽 인근 PM 농도, 운동장 노출은 운동장 농도와 학생 이용 시간, 현장 총배출은 질량으로 확인합니다. '
            '공개 배출계수로 산정한 kg을 학교의 농도나 학생 노출로 환산하려면 별도 확산 또는 현장 관측 자료가 필요합니다.')
SENSOR_METHOD = ('두 센서는 같은 위치와 높이에서 일정 기간 나란히 측정해 기기 편차부터 확인하세요. '
                 '현장에서는 같은 날짜·시각·입경과 함께 높이·풍향·건물과의 거리도 비교해야 합니다. 높이 차이만으로 농도를 보정할 수 없습니다.')


def clock(minute):
    return f'{minute//60:02d}:{minute%60:02d}'


def interval(minutes):
    return '–'.join(map(clock,minutes))


def n(value):
    return f'{value:,.8g}'


def build(fields, question):
    from clicomap.assistant.conversation_models import _envelope, _input, _metric

    work = assess(fields)
    mode = fields['mode']
    inputs, metrics = [], []
    if 'region' in fields:
        inputs.append(_input('대상 지역',fields['region']))
    if mode == 'schedule':
        for key,label in (('school','등하교 비교 시간'),('work','기준 먼지 작업 시간')):
            if key in fields:
                inputs.append(_input(label,interval(fields[key]),'한국시간'))
        if 'delay' in fields:
            inputs.append(_input('작업 시작·종료 이동',fields['delay'],'분'))
        for key,label in (('before','기준 작업 겹침'),('after','시간 변경 후 겹침')):
            if work[key] is not None:
                metrics.append(_metric(label,work[key],'분','해당 등하교 시간과 먼지 작업의 겹침'))
        summary = ('작업량과 단위 배출이 같다는 조건에서 시간 이동은 작업의 시점만 바꿉니다. '
                   '다른 시간 학생 노출과 현장 총배출의 변화는 별도로 확인합니다.')
        if work['after'] is not None and work['before'] is not None:
            summary = f"등하교와 먼지 작업이 겹치는 시간이 {work['before']}분에서 {work['after']}분으로 바뀝니다. " + summary
    elif mode == 'mass':
        if 'building' in fields:
            inputs.append(_input('건축물 유형',BUILDINGS[fields['building']][0]))
        if 'area' in fields:
            inputs.append(_input('건축 착공면적',fields['area'],'m²'))
        if work['months'] is not None:
            inputs.append(_input('토공 기간',work['months'],'개월',
                                 '공개 참고값 · 표준 토공 기간 가정' if work['standard'] else '사용자 입력',
                                 CAPSS['url'] if work['standard'] else '질문·후속 응답'))
        for species,factor in work['factors'].items():
            inputs.append(_input(f'{species} 배출계수',factor,'kg/(m²·개월)','공개 참고값 · CAPSS Ⅶ 표 12-6',CAPSS['url']))
        for species,value in work['mass'].items():
            metrics.append(_metric(f'{species} 현장 비산 배출 추정',value,'kg','CAPSS 면적 계수를 적용한 예비 추정'))
        summary = '건축물 유형별 CAPSS 공개 배출계수에 착공면적과 토공 기간을 곱해 현장 비산먼지 질량을 추정합니다.'
        if work['mass']:
            summary = ' · '.join(f'{p} {n(work["mass"][p])}kg' for p in SPECIES)+'. CAPSS 편람 Ⅶ을 적용한 현장 배출 추정입니다.'
    elif mode == 'sensors':
        for key,label in (('school_height','학교 측정기 높이'),('site_height','현장 측정기 높이')):
            if key in fields:
                inputs.append(_input(label,fields[key],'m'))
        if work['height'] is not None:
            metrics.append(_metric('측정기 설치 높이 차이',work['height'],'m','입력한 설치 높이의 절대 차이'))
        summary = SENSOR_METHOD
    else:
        summary = CONTROLS if mode == 'control' else BOUNDARY
        if mode == 'control' and 'school' in fields:
            inputs.append(_input('학생 집중 시간',interval(fields['school']),'한국시간'))
            summary = f"{interval(fields['school'])}을 학생이 가장 많은 시간으로 기록했습니다. " + summary
    return _envelope(KIND,TITLE,summary,metrics,[],inputs,
                     dict(work=work,method=BOUNDARY,scope_pending=not metrics,
                          source_snapshot={'sources':[CAPSS] if mode=='mass' else [FIELD_STUDY,SENSORS]}),
                     [BOUNDARY,'CAPSS 공개 계수는 건축공사 비산먼지의 예비 추정에 씁니다. 해체·도로공사, 타 현장과의 인과 비교, 건설기계 배기관과 정책별 감축률은 별도입니다.',
                      'PM2.5는 PM10의 10%를 적용한 환산계수입니다. 학교 일과 또는 기상 관측에 따라 값이 달라질 수 있습니다.'],
                     adapter_request=dict(fields=fields,question=question),
                     tables={'지표별 필요한 근거':[{'지표':name,'필요한 근거':value} for name,value in ENDPOINTS.items()]})


def validate_result(result):
    if result != build(**result['adapter_request']):
        raise ValueError('건축공사 비산먼지 계산 기록과 결과가 일치하지 않습니다.')
    return result


def columns(result):
    fields, work = result['adapter_request']['fields'], result['document']['work']
    row = EquationValue
    inputs = [row(item['label'],f"{n(item['value']) if isinstance(item['value'],(int,float)) else item['value']} {item['unit']}".strip()
                  + (' · 공개 참고' if '공개 참고값' in item['basis'] else '')) for item in result['inputs']]
    steps = []
    mode = fields['mode']
    if mode == 'mass':
        steps = [row(f'{p} 배출량',f"{n(fields['area'])} × {n(work['months'])} × {n(work['factors'][p])} = {n(v)} kg")
                 for p,v in work['mass'].items()]
    elif mode == 'schedule':
        for label,window,key in (('기준',fields.get('work'),'before'),('변경 후',work['shifted'],'after')):
            if work[key] is not None:
                steps.append(row(label+' 겹침',f"교집합({interval(window)}, {interval(fields['school'])}) = {work[key]} 분"))
    elif mode == 'sensors' and work['height'] is not None:
        steps.append(row('설치 높이 차이',f"|{n(fields['school_height'])} − {n(fields['site_height'])}| = {n(work['height'])} m"))
    outputs = [row(item['label'],f"{n(item['value'])} {item['unit']}") for item in result['metrics']]
    return (inputs or [row('평가 범위','학교 주변 및 해당 공사장')],
            steps or [row('판정에 필요한 근거',result['summary'])],
            outputs or [row('다음 확인',missing(fields,work)[1] or '지표별 필요한 근거를 확인해 주세요.')])


def summary_columns(result, record):
    inputs, steps, outputs = record
    if result['adapter_request']['fields']['mode'] != 'mass':
        return record
    applied = {row.label:row.expression for row in inputs}
    groups = (('건축공사 범위',('대상 지역','건축물 유형')),('활동량',('건축 착공면적','토공 기간')))
    compact = [EquationValue(label,' · '.join(applied[key] for key in keys if key in applied))
               for label,keys in groups if any(key in applied for key in keys)]
    grouped = {key for _,keys in groups for key in keys}
    return [*compact,*(row for row in inputs if row.label not in grouped)], steps, outputs
