"""Compose the commuter alternatives, provenance and first-screen calculation record."""

from clicomap.planning.commute_cycling import (ARMS, EMISSION_FIELDS, FIELDS, MONTH_FIELDS, SURVEY_FIELDS, comparison,
                                              emissions, n, prior_modes, references, weather_month)

from .worked_model import EquationValue


KIND = 'commute_cycling'
TITLES = {'compare':'버스 증차와 사업장 자전거 비교','weather':'강수를 반영한 월별 자전거 이용',
          'survey':'이전 교통수단 조사','emissions':'통행 변화와 도로 배기관 배출'}
SOURCES = (
    dict(title='대전세종연구원 · 대전교통공사 타슈 운영 실적과 대여당 운영경비',
         url='https://www.dji.re.kr/upload/board/0037/202507141608139922.pdf'),
    dict(title='기상청 날씨누리 · 대전 133 일강수량',url='https://www.weather.go.kr/w/weather/land/past-obs/obs-by-element.do?stn=133&yy=2025&obs=21'),
    dict(title='한국ITS학회 · 대전 2023년 기상 충격과 이동수단 이용 변화',url='https://doi.org/10.12815/kits.2025.24.6.63'),
    dict(title='국가교통DB 가구통행실태조사',url='https://www.ktdb.go.kr/www/contents.do?key=15'),
)
GUIDES = {
    'compare':'같은 기간과 재원의 예산을 두 대안에 각각 적용합니다. 한도 이내 대안의 대체 승용차 통행은 같은 단위와 대상 범위에서 비교합니다.',
    'weather':'비가 없는 날의 하루 이용량에 근무일을 적용하고, 비 오는 근무일의 이용량만 유지율로 낮춥니다.',
    'survey':'완료한 이동을 한 건으로 집계하고, 자전거를 지원하지 않았을 때 이용했을 주된 수단을 묻습니다. 도보·승용차·대중교통을 따로 기록합니다.',
    'emissions':'기존 승용차 이용에서 회피한 거리에 같은 물질의 차량군 계수를 곱합니다. 증차안은 추가 버스 배출을 차감합니다.',
}
NEED = {'period':'같은 범위의 평가 기간','active_month':'비교할 연도와 월', 'species':'평가할 배출 물질',
        'operating_scope':'공통 비용 범위(운영비 또는 설치비 포함 전체 사업비)',
        'bike_project_cost':'사업장 자전거의 설치·운영을 포함한 총지출(원)',
        **{key:f'{label}({unit})' for key,(label,unit) in FIELDS.items()}}


def _weather(fields,data):
    month = fields.get('active_month')
    if not month:
        return dict(outputs=[],missing=['active_month'],monthly=[])
    parts=fields.get('monthly',{})
    all_months={key:weather_month(key,value,data) for key,value in sorted(parts.items())}
    active=all_months[month]
    rows=[]
    for key,part in all_months.items():
        proof=part['outputs']
        rows.append({'월':key,'근무일 수':part['days'],'비 온 날 또는 범위':'–'.join(map(str,dict.fromkeys(part['wet']))) if part['wet'] else '미입력',
                     '적용 구분':'대전 133 평일 달력 대용' if part['proxy'] else '사용자 입력',
                     '기준 이용량':proof[0]['value'] if proof else None,'강수 반영 하한':proof[1]['value'] if proof else None,
                     '강수 반영 상한':(proof[2] if part['wet'][0]!=part['wet'][1] else proof[1])['value'] if proof else None})
    return dict(outputs=active['outputs'],missing=active['missing'],active=active,monthly=rows)


def _inputs(fields,work,data):
    from clicomap.assistant.conversation_models import _input

    mode = fields['mode']
    scope = [_input('공통 평가 지역',fields['region_name'])] if 'region_name' in fields else []
    scope.extend(_input(label,fields[key]) for key,label in (('cohort','이용 대상'),('period','평가 기간'),('species','검토 물질')) if key in fields)
    if mode=='weather':
        if not (active:=work.get('active')):
            return scope
        scope.append(_input('조회 월',active['month']))
        month=fields['monthly'][active['month']]
        scope.extend(_input(FIELDS[key][0],month[key],FIELDS[key][1]) for key in MONTH_FIELDS if key in month)
        if obs:=active['observed']:
            source=SOURCES[1]['url'].replace('yy=2025','yy='+active['month'][:4])
            scope.append(_input('대전 133 일강수량 · '+('월~금' if active['proxy'] else '달력일'),
                                f"1mm 이상 {obs['wet']}일 · 1mm 미만 {obs['dry']}일 · 값 없음 {obs['unknown']}일",
                                basis='공개 자료 · 근무일 대용 가정' if active['proxy'] else '공개 자료 · 맥락 참고',source=source))
        return scope
    keys=({'compare':('budget','bus_cost','bike_cost','bike_rentals','bus_replaced','bike_replaced'),
          'survey':SURVEY_FIELDS,'emissions':(*SURVEY_FIELDS,*EMISSION_FIELDS)})[mode]
    scope.extend(_input(FIELDS[key][0],fields[key],FIELDS[key][1]) for key in keys if key in fields)
    if mode=='compare' and fields.get('cost_reference') and 'bike_cost' not in fields:
        year=fields['cost_reference']
        scope.append(_input(f'{year}년 타슈 도시 평균',data['tashu'][year]['cost_per_rental'],'원/대여',
                            basis='사용자가 선택한 운영비 대용 · 공단 지원 실제 지출과 구분',source=SOURCES[0]['url']))
    if mode=='compare' and 'operating_scope' in fields:
        scope.append(_input('공통 비용 범위','운영비' if fields['operating_scope'] else '설치비를 포함한 전체 사업비'))
    return scope


def build(fields,question):
    from clicomap.assistant.conversation_models import _envelope, _metric

    data=references()
    mode=fields['mode']
    work = (comparison(fields,data) if mode=='compare' else _weather(fields,data) if mode=='weather' else
            prior_modes(fields) if mode=='survey' else emissions(fields))
    outputs=work['outputs']
    tables={}
    if mode=='compare':
        tables['대안별 지출·대체 통행']=work['comparison']
        if fields.get('region_name','').startswith('대전'):
            tables['타슈 도시 운영 참고값']=[{'연도':int(year),'대전 전역 대여(건)':row['rentals'],'평균 운영경비(원/대여)':row['cost_per_rental']}
                                            for year,row in data['tashu'].items()]
    if work.get('monthly'):
        tables['월별 이용 시나리오']=work['monthly']
    if work.get('survey'):
        tables['자전거 이용의 이전 수단']=work['survey']
    if outputs:
        tables['수치 대입과 결과']=[{'항목':row['label'],'숫자를 대입한 식':row['expression'],'값':row['value'],'단위':row['unit']} for row in outputs]
    else:
        tables['계산에 필요한 조건']=[{'확인할 값':NEED[key]} for key in work['missing'][:5]]
    inputs=_inputs(fields,work,data)
    notes=[
        '타슈 대전 전역의 대여 집계에는 공단 종사자 여부와 이전 교통수단이 없습니다. 운영경비 참고값은 사업장 지출로 자동 입력하지 않습니다.',
        '월별 강수표의 빈 칸은 강수량 값 없음으로 유지합니다. 달력상 월~금에는 공휴일과 교대근무 조정이 없습니다.',
        '승용차 전환이 확인된 인통행만 운전자 포함 탑승 인원으로 나눕니다. 계산 범위는 입력한 조사·평가 기간의 통행이며, 전체 사업으로 확대하려면 표본 가중치가 필요합니다.',
        '직접 배기관 배출만 계산합니다. 비배기관 먼지, 자전거 운영 차량, 발전 배출 및 지역 농도·건강은 별도 경계입니다.',
    ]
    summary = GUIDES[mode]
    if mode=='compare' and work['complete_budget']:
        eligible=', '.join(ARMS[key] for key in work['feasible'])
        best='·'.join(ARMS[key] for key in work['best'])
        summary = (f'한도 이내 대안은 {eligible}입니다. ' if eligible else '제시한 두 대안 모두 한도를 초과합니다. ')
        if best:
            summary += f'한도 안에서 확인된 대체 승용차 통행이 가장 많은 대안은 {best}입니다. '
        summary += GUIDES[mode]
    if mode=='weather' and (active:=work.get('active')) and active['observed']:
        obs=active['observed']
        summary = f"{active['month']} 대전 133 {'월~금' if active['proxy'] else '달력일'} 중 1mm 이상 {obs['wet']}일, 값 없음 {obs['unknown']}일입니다. " + summary
    if outputs:
        summary = ' · '.join(f"{row['label']} {n(row['value'])}{row['unit']}" for row in outputs[-3:])+'. '+summary
    metrics=[_metric(row['label'],row['value'],row['unit'],'확정 입력의 조건부 계산') for row in outputs]
    methods = [dict(source) for source in SOURCES]
    if active_month:=fields.get('active_month'):
        methods[1]['url']=methods[1]['url'].replace('yy=2025','yy='+active_month[:4])
    doc = dict(method=GUIDES[mode],mode=mode,work=work,source_snapshot=dict(sources=methods,sha256=data['rain_source_sha256']))
    return _envelope(KIND,TITLES[mode],summary,metrics,outputs,inputs,doc,notes,
                     adapter_request=dict(fields=fields,question=question),tables=tables)


def validate_result(result):
    from clicomap.planning.documents import fingerprint

    request=result['adapter_request']
    actual=fingerprint({key:value for key,value in result.items() if key!='seal'})
    if actual!=result['seal'] or actual!=build(request['fields'],request['question'])['seal']:
        raise ValueError('입력으로 다시 계산한 통근 정책 결과와 저장 기록이 일치하지 않습니다.')


def columns(result):
    common_labels={'공통 평가 지역','이용 대상','평가 기간','검토 물질','조회 월','공통 비용 범위'}
    common, remaining = [], []
    for row in result['inputs']:
        value = n(row['value']) if type(row['value']) in (int,float) else row['value']
        if row['label'] in common_labels:
            common.append(str(value))
        else:
            remaining.append(f"{row['label']} {value}{row['unit']}")
    inputs=[EquationValue('검토 범위',' · '.join(common) or result['title'])]
    inputs.extend(EquationValue('적용 입력', ' · '.join(remaining[i:i+3])) for i in range(0,len(remaining),3))
    outputs=result['document']['work']['outputs']
    if not outputs:
        return (inputs,[EquationValue('수치 계산 보류',result['document']['method'])],
                [EquationValue('확인할 값', ' · '.join(NEED[key] for key in result['document']['work']['missing'][:3]) or '관측·사업 범위 확인')])
    return (inputs,[EquationValue(row['label'],row['expression']) for row in outputs],
            [EquationValue(row['label'],f"{n(row['value'])} {row['unit']}") for row in outputs])
