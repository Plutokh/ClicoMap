"""Expose separate calculations for monthly readings and design estimates."""

from math import fsum

from clicomap.planning.facility_evidence import IDENTITY, assess

from .worked_model import EquationValue, _n


KIND = 'facility_evidence'
VERSION = 'facility_evidence_v1'
INTENTS = {'separate','missing','estimate','match','impact'}
IDENTITY_TABLE = '시설·운전 조건 대조'
MONTH_TABLE = '월별 실측과 설계 추정'
SOURCES = [
    dict(title='한국환경공단 CleanSYS · 굴뚝 원격감시',url='https://www.keco.or.kr/web/lay1/S1T166C1021/contents.do'),
    dict(title='미국 EPA · 배출계수·현장 측정·업체 자료의 적용',url='https://www.epa.gov/system/files/documents/2022-02/emissions-factors-best-practices_0.pdf'),
]
FIELD_LABELS = {'before_kg':'전 배출량(kg)','after_kg':'후 배출량(kg)','before_tonnes':'전 처리량(톤)','after_tonnes':'후 처리량(톤)'}


def empty():
    return dict(intent='separate',region=None,pollutant=None,window=None,identity={},same_basis=None,
                factor=None,design_load=None,measured={},activity={},estimate=False)


def bounds(values):
    return '~'.join(_n(value,4) for value in values)


def next_input(fields,work):
    if not fields['pollutant']:
        return ('비교할 배출물질을 알려주세요. 예: NOx.' if fields['identity'] else
                '시설·배출구 이름과 비교할 배출물질을 알려주세요. 예: NOx.')
    if not fields['window']:
        return '비교 기간은 언제인가요? 시작월과 종료월을 알려주세요.'
    if not work['rows'] or not any(row['before_kg'] is not None or row['after_kg'] is not None for row in work['rows']):
        if not fields['estimate']:
            return '실측이 있는 월의 전·후 배출량(kg)을 알려주세요. 처리량(톤)도 있으면 함께 비교합니다.'
    if not fields['estimate']:
        if row:=next((row for row in work['rows'] if (row['before_kg'] is None)!=(row['after_kg'] is None)),None):
            side = '전' if row['before_kg'] is None else '후'
            return f"{row['month']}의 {side} 배출량(kg)을 알려주세요. 기록이 없으면 그 달은 계산하지 않습니다."
    if fields['estimate'] and work['unresolved']:
        if any(value is False for value in work['checks'].values()):
            return '두 자료의 시설·배출구 또는 공정·측정 기준이 다릅니다. 같은 조건의 설계 자료가 필요합니다.'
        if not work['compatible']:
            return '두 자료의 시설명·배출구를 각각 알려주세요. 공정과 측정 기준이 같은지도 확인이 필요합니다.'
        if fields['factor'] is None or fields['design_load'] is None:
            return '업체의 설계 감축계수(kg/톤)와 그 계수를 적용할 수 있는 월 처리량 범위(톤/월)를 알려주세요.'
        if any(row['estimate_load_ok'] is False and row['observed'] is None for row in work['rows']):
            return '일부 월의 처리량이 설계 범위를 벗어납니다. 해당 처리량에 맞는 설계 계수나 실측이 필요합니다.'
        if any((row['before_kg'] is None)!=(row['after_kg'] is None) for row in work['rows']):
            return '전후 중 한쪽만 실측된 월은 비어 있는 배출량을 알려주세요.'
        return '실측이 비어 있는 월에 추정을 적용할 처리량(톤)을 월별로 알려주세요.'
    return None


def _scope_rows(fields, work):
    states = {True:'입력한 조건 일치',False:'입력한 조건 불일치',None:'확인할 입력 필요'}
    rows = [{ '항목':item,
              '업체 설계':fields['identity'].get('design',{}).get(item,'입력 필요'),
              '현장 실측':fields['identity'].get('observed',{}).get(item,'입력 필요'),
              '대조':states[work['checks'][item]]} for item in IDENTITY]
    rows.append({'항목':'공정·측정 기준','업체 설계':'설계 조건·단위','현장 실측':'실측 공정·단위',
                 '대조':states[work['checks']['공정·측정 기준']]})
    rows.append({'항목':'처리량','업체 설계':bounds(fields['design_load'])+'톤/월' if fields['design_load'] is not None else '설계 적용 범위 필요',
                 '현장 실측':'각 월의 전·후 처리량(톤)','대조':'같은 처리량인지와 설계 적용 범위 충족을 월별 표에 표시'})
    return rows


def build(fields,question):
    from clicomap.assistant.conversation_models import _envelope, _input, _metric

    if set(fields)!=set(empty()) or fields['intent'] not in INTENTS:
        raise ValueError('시설의 설계·실측 비교 조건을 확인해 주세요.')
    work = assess(fields)
    month_rows = []
    for row in work['rows']:
        measured = row['observed']
        conditional = row['conditional']
        basis = ('전후 실측 입력' if measured is not None else '설계계수 적용 · 추정' if conditional is not None
                 else '설계 처리량 범위 밖' if row['estimate_load_ok'] is False
                 else '전후 관측 중 일부만 확보' if row['before_kg'] is not None or row['after_kg'] is not None
                 else '실측 없음')
        month_rows.append({'비교 월':row['month'],**{label:row[key] for key,label in FIELD_LABELS.items()},
            '실측 변화(kg, 전−후)':measured,'전 배출원단위(kg/톤)':row['before_intensity'],
            '후 배출원단위(kg/톤)':row['after_intensity'],
            '처리량 대조':{True:'전후 동일',False:'전후 다름',None:'입력 확인 필요'}[row['same_throughput']],
            '추정 처리량(톤)':row['estimate_activity'],'설계 추정(kg)':bounds(conditional) if conditional is not None else None,
            '검토 구분':basis})
    inputs = [_input('검토 지역',fields['region'] or '지역 지정 전','','사용자 지정'),
              _input('대상 물질',fields['pollutant'] or '물질 지정 전','','사용자 지정')]
    if fields['window']:
        inputs.append(_input('비교 기간','~'.join(fields['window']),'','사용자 지정'))
    if fields['factor'] is not None:
        inputs.append(_input('설계 감축계수',bounds(fields['factor']),'kg/톤','업체 자료의 값을 사용자 입력 · 원문 미검증'))
    if fields['design_load'] is not None:
        inputs.append(_input('설계 적용 처리량',bounds(fields['design_load']),'톤/월','업체 자료의 값을 사용자 입력 · 원문 미검증'))
    metrics = []
    if fields['window']:
        metrics.append(_metric('전후 실측값이 모두 있는 월',work['observed_months'],'개월','입력 기간 기준'))
    if work['actual'] is not None:
        metrics.append(_metric('실측 입력 월의 배출 차이',work['actual'],'kg','관측값 전−후 · 입력 원문 미검증'))
    if work['conditional'] is not None:
        metrics.append(_metric('설계 추정 월의 배출 차이 범위',bounds(work['conditional']),'kg','설계계수 범위와 처리량의 곱 합계'))
    if work['combined'] is not None:
        metrics.append(_metric('전체 기간의 실측·추정 합계',bounds(work['combined']),'kg','실측 입력과 설계 추정을 합한 시나리오'))
    summary = {
        'separate':'업체 설계 감축계수와 현장의 전후 배출량을 각각 확인합니다. 같은 시설·배출구·공정인지 먼저 대조합니다.',
        'missing':'월별 표에서 실측이 없는 달과 전후 중 일부만 있는 달을 따로 표시합니다.',
        'estimate':'미관측 월의 월 처리량이 설계 범위에 들면 처리량에 설계 감축계수의 하한·상한을 곱해 추정합니다.',
        'match':'두 자료의 시설명·배출구·공정·측정 기준을 대조합니다. 실제 전후 처리량의 차이와 설계 적용 범위도 월별로 확인합니다.',
        'impact':'현장에서 입력한 변화는 전후 배출량 차이입니다. 설계 기준으로 추정한 조건부 감축과 구분해 표시합니다.',
    }[fields['intent']]
    if work['actual'] is not None:
        summary+=f" 실측 입력 {work['observed_months']}개월의 전−후 차이는 **{_n(work['actual'],4)}kg**입니다."
    if work['conditional'] is not None:
        summary+=f" 설계 추정 {work['estimated_months']}개월은 **{bounds(work['conditional'])}kg**입니다."
    if work['combined'] is not None:
        summary+=f" 두 결과를 더한 기간 시나리오는 **{bounds(work['combined'])}kg**입니다."
    if fields['window'] and work['unresolved']:
        summary+=f" 실측·추정값이 모두 없는 월은 {work['unresolved']}개월입니다."
    if any(row['same_throughput'] is False and row['observed'] is not None for row in work['rows']):
        summary+=' 전후 처리량이 다른 달이 있습니다. 배출량 차이는 현장 운전 변화도 포함합니다.'
    prompt = next_input(fields,work)
    if prompt:
        summary+=' '+prompt
    tables = {MONTH_TABLE:month_rows, IDENTITY_TABLE:_scope_rows(fields,work)}
    doc = dict(model=VERSION,request=fields,region_name=fields['region'],work=work,source_snapshot={'sources':SOURCES})
    limits = ['설계값과 실측값은 사용자가 제공한 값이며 현장 원문 검증 여부는 별도입니다.',
              '이 설계 계산은 월별 처리량과 감축계수의 곱 범위입니다. 월별 운전 변화나 발생 확률을 뜻하지 않습니다.',
              '입경 미지정 먼지, PM10, PM2.5는 다른 입력입니다. 전후 차이에 처리량·부하·다른 개입이 함께 영향을 줄 수 있습니다.']
    return _envelope(KIND,'시설의 설계값·실측값 비교',summary,metrics,[],inputs,doc,limits,
                     adapter_request=dict(fields=fields,question=question),tables=tables)


def validate_result(result):
    if result.get('document',{}).get('model')!=VERSION or build(**result['adapter_request'])!=result:
        raise ValueError('시설의 설계·실측 원장과 계산 결과가 일치하지 않습니다.')
    return result


def columns(result):
    doc = result['document']
    req,work = doc['request'],doc['work']
    given = [EquationValue('지역·대상 물질',' · '.join(value for value in (req['region'],req['pollutant']) if value) or '대상 확인 필요')]
    if req['window']:
        given.append(EquationValue('비교 기간','~'.join(req['window'])))
    equations,outputs = [],[]
    if row:=next((row for row in work['rows'] if row['observed'] is not None),None):
        given.append(EquationValue('실측 입력의 첫 월',f"{row['month']} · 전 {_n(row['before_kg'],4)} / 후 {_n(row['after_kg'],4)} kg"))
        equations.append(EquationValue('첫 실측 월의 전−후',f"{_n(row['before_kg'],4)} − {_n(row['after_kg'],4)} = {_n(row['observed'],4)} kg"))
        if work['observed_months']>1:
            measured = [item['observed'] for item in work['rows'] if item['observed'] is not None]
            terms = ' + '.join(_n(value,4) for value in measured) if len(measured)<=4 else f'{len(measured)}개월의 전후 차이 합계'
            equations.append(EquationValue('확인된 월의 전후 차이 합계',f"{terms} = {_n(work['actual'],4)} kg"))
        outputs.append(EquationValue('실측 입력 월의 배출 차이',f"{_n(work['actual'],4)}kg · {work['observed_months']}개월"))
    if work['conditional'] is not None:
        activities = [row['estimate_activity'] for row in work['rows'] if row['conditional'] is not None]
        total = fsum(activities)
        given.append(EquationValue('설계 추정 입력',f"{bounds(req['factor'])}kg/톤 · 적용 기준 {bounds(req['design_load'])}톤/월 · 합계 {_n(total,4)}톤"))
        equations.append(EquationValue('미관측 월의 설계 추정',f"{_n(total,4)} × ({bounds(req['factor'])}) = {bounds(work['conditional'])} kg"))
        outputs.append(EquationValue('설계 추정 월의 배출 차이 범위',f"{bounds(work['conditional'])}kg · {work['estimated_months']}개월"))
    if work['combined'] is not None:
        equations.append(EquationValue('실측·추정 합계 시나리오',f"{_n(work['actual'],4)} + ({bounds(work['conditional'])}) = {bounds(work['combined'])} kg"))
        outputs.append(EquationValue('전체 기간의 실측·추정 합계',bounds(work['combined'])+'kg · 시나리오'))
    if not equations:
        equations = [EquationValue('수치 계산 보류','실측은 전−후 배출량을, 설계 추정은 처리량×감축계수를 사용합니다.')]
        outputs = [EquationValue('다음 계산에 필요한 조건',next_input(req,work) or '같은 시설의 해당 월 실측 또는 설계 입력')]
    return given,equations,outputs
