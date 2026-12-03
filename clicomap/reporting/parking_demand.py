"""Show parking observations and policy calculations with their own provenance."""

from datetime import date
from math import fsum

from clicomap.planning.parking_demand import FIELDS, MODES, SCOPE, calculate, missing_inputs, number, observed_months, snapshot

from .worked_model import EquationValue


KIND = 'parking_demand'
TITLES = {'inventory':'공영주차장 운영 근거', 'displacement':'골목 주차 이동에 따른 추가 배출',
          'verification':'주차 회전율과 도로 교통량 대조', 'economics':'공영주차 정책의 재정과 대기편익'}
MONTHLY = dict(title='수성구 공영주차장 면별 월별 사용현황',url='https://www.data.go.kr/data/15166616/fileData.do')
REGISTER = dict(title='수성구청 공영주차장 현황',url='https://www.suseong.kr/index.do?menu_id=00031392')
ORDINANCE = dict(title='수성구 주차장 설치 및 관리 조례',url='https://www.law.go.kr/LSW/ordinInfoP.do?ordinSeq=2047061')
TARIFF = dict(title='전국주차장정보표준데이터 · 범어공영주차장',url='https://www.data.go.kr/data/15012896/standard.do?colCondition=PRKPLCE_NM&searchKeyword1=%EB%B2%94%EC%96%B4%EA%B3%B5%EC%98%81%EC%A3%BC%EC%B0%A8%EC%9E%A5')
METHODS = {
    'inventory':'선택한 시설·월의 실주차 시간 합계를 가능 시간 합계로 나눕니다. 시설 현황·등록 요금은 별도 출처에서 확인합니다.',
    'displacement':'같은 기간의 기준 입차 건수에 이동률을 곱합니다. 이동한 차량의 추가 주행 및 공회전 활동량에 물질별 배출계수를 적용합니다.',
    'verification':'일치하는 전후의 입차 건수를 운영 면수와 일수로 나눕니다. 같은 도로·시간창의 일평균 교통량을 나란히 비교합니다.',
    'economics':'지자체 귀속 징수액 증감에서 추가 운영비를 뺍니다. 별도 대기편익 원장을 함께 표시합니다.',
}
GUIDES = {
    'inventory':'무료 환승주차 확대안은 환승 확인 건수와 이용자가 줄인 승용차 거리를, 일반요금 인상안은 같은 기간의 실제 입차·징수액과 주변 골목 이동을 비교합니다.',
    'displacement':'비율의 분모는 같은 대상·기간의 입차 건수입니다. 이 결과는 골목으로 이동한 차량의 추가 배출만 포함합니다.',
    'verification':'같은 시설과 도로·요일·시간대를 대조합니다. 공사·행사·계절과 대조구간을 함께 확인하면 시행 영향과 평소 변화를 구분할 수 있습니다.',
    'economics':'징수액은 지자체 귀속분으로 계산합니다. 대기편익은 별도 평가값으로 보고 재정 증감이나 순사회편익에 자동으로 더하지 않습니다.',
}
NEED_LABEL = {'period':'공통 비교 기간','species':'배출 물질(PM2.5, PM10, NOx 등)','matched':'같은 시설·도로·요일·시간대 여부',
              **{key:f'{label}({unit})' for key,(label,unit) in FIELDS.items()}}


def _months_between(start,end):
    dates = [date.fromisoformat(item+'-01') for item in (start,end)]
    if dates[0]>dates[1]:
        raise ValueError('조회 시작 월과 종료 월의 순서를 확인해 주세요.')
    return (dates[1].year-dates[0].year)*12+dates[1].month-dates[0].month+1


def evidence(fields,data):
    """Aggregate only published months for the facilities the user selected."""
    selected = fields.get('sites',[])
    available = data['months']
    start,end = fields.get('window',available)
    expected = _months_between(start,end)
    assets, months, calculations, tariffs = [], [], [], []
    for name in selected:
        record = data['directory'].get(name,{})
        matching = observed_months(name,start,end,data)
        spaces = [row[0] for row in matching.values()]
        coverage = (f'{len(matching)}/{expected}개월' if matching else '해당 기간 표본 없음' if name in data['observations'] else '월별 표본 없음')
        assets.append({'주차장':name,'공개 현황 주차면':record.get('spaces'),'공개 운영':record.get('fee','현황 미확인'),
                       '월별 자료의 면수':(str(min(spaces)) if min(spaces)==max(spaces) else f'{min(spaces)}~{max(spaces)}') if spaces else '표본 없음',
                       '조회 기간의 자료':coverage})
        if tariff:=record.get('tariff'):
            tariffs.append({'주차장':name,'등록 기준일':tariff['date'],'관리번호':tariff['id'],'요금정보':tariff['type'],
                            '기본 요금':f"{tariff['initial_min']}분 {number(tariff['initial_krw'])}원",
                            '추가 요금':f"{tariff['extra_min']}분당 {number(tariff['extra_krw'])}원",
                            '1일 주차권':f"{number(tariff['daily_krw'])}원",'월 정기권':f"{number(tariff['monthly_krw'])}원"})
        if not matching:
            continue
        for month,(count,total,used) in matching.items():
            months.append({'주차장':name,'월':month,'표본 주차면':count,'가능 시간':total,'실주차 시간':used,
                           '가동률(%)':round(100*used/total,5) if total else None})
        total,used = (fsum(row[i] for row in matching.values()) for i in (1,2))
        if total:
            value = 100*used/total
            calculations.append(dict(label=name+' 가동률',value=value,unit='%',
                                     expression=f'{number(used)} ÷ {number(total)} × 100 = {number(value)} %',
                                     observed=[min(matching),max(matching)],covered=len(matching),expected=expected,
                                     used=used,available=total))
    return dict(window=[start,end],assets=assets,months=months,calculations=calculations,tariffs=tariffs)


def build(fields,question):
    from clicomap.assistant.conversation_models import _envelope, _input, _metric

    mode = fields['mode']
    data = snapshot()
    observation = evidence(fields,data)
    names = fields.get('sites',[])
    notes = [GUIDES[mode], '시설 현황의 주차면과 월별 표본의 주차면을 따로 표시합니다. 월별 가동률은 실주차 시간 합계 ÷ 가능 시간 합계입니다.',
             '월별 표본에는 시간대별 만차나 정책 전후 회전율, 통행의 이전 수단 또는 지자체 징수액이 없습니다.']
    summary, outputs, tables = GUIDES[mode], [], {}
    if observation['assets']:
        tables['시설·자료 적용 범위'] = observation['assets']
    if observation['months']:
        tables['공개 월별 가동시간'] = observation['months']
    if observation['tariffs']:
        tables['등록 요금 참고'] = observation['tariffs']
    if mode=='inventory':
        tables['대안별 비교 기준'] = [
            {'대안':'무료 환승주차 확대','이용·대기':'환승 확인 건수, 회피한 승용차 거리','재정':'시설 확보·운영비, 감면액'},
            {'대안':'일반 주차요금 인상','이용·대기':'입차 및 주변 이동, 추가 주행·공회전','재정':'감면·위탁 배분 후 지자체 징수액'},
        ]
        outputs = observation['calculations']
        if observation['assets']:
            snippets=[]
            for asset in observation['assets']:
                name = asset['주차장']
                metric = next((row for row in outputs if row['label']==name+' 가동률'),None)
                if metric:
                    detail = f"{number(metric['value'])}% · {metric['covered']}/{metric['expected']}개월"
                elif asset['공개 현황 주차면'] is not None:
                    detail = f"현황 {asset['공개 현황 주차면']}면 · {asset['공개 운영']} · {asset['조회 기간의 자료']}"
                else:
                    detail = asset['조회 기간의 자료']
                snippets.append(f'{name} {detail}')
            summary = ' / '.join(snippets)+'.'
        else:
            summary = f"{SCOPE}의 자료에서 20곳의 월별 가동현황을 확인할 수 있습니다. "+summary
    else:
        outputs = calculate(fields)
        if outputs:
            tables['조건부 계산'] = [{key:row[source] for key,source in (('항목','label'),('값','value'),('단위','unit'),('계산','expression'))}
                                 for row in outputs]
            summary = ' · '.join(f"{row['label']} {number(row['value'])}{row['unit']}" for row in outputs[-3:])+'. '+summary
    inputs = [_input('대상 지역',SCOPE,basis='질문이나 특정 시설로 지정')]
    if names:
        inputs.append(_input('대상 주차장',', '.join(names),basis='사용자 지정'))
    elif 'site_count' in fields:
        inputs.append(_input('대상 주차장 수',fields['site_count'],'곳'))
    if mode=='inventory':
        inputs.append(_input('조회 기간','~'.join(observation['window']),basis='사용자 지정' if 'window' in fields else '공개 파일 수록 기간',source=MONTHLY['url']))
    for asset in observation['assets']:
        if asset['공개 현황 주차면'] is not None:
            inputs.append(_input(asset['주차장']+' 현황',f"{asset['공개 현황 주차면']}면 · {asset['공개 운영']}",basis='공개 시설 현황',source=REGISTER['url']))
    for row in observation['tariffs']:
        inputs.append(_input(row['주차장']+' 등록 요금',f"{row['기본 요금']} · 추가 {row['추가 요금']} · {row['등록 기준일']}",
                             basis='해당 시설의 등록 요금 · 적용 기간 및 할인 별도 확인',source=TARIFF['url']))
    for row in observation['calculations']:
        inputs.append(_input(row['label']+' 근거',f"{number(row['used'])} / {number(row['available'])} 시간 · {row['covered']}개월",
                             basis='일치하는 시설·월의 공개 집계',source=MONTHLY['url']))
    for key,label in (('period','공통 비교 기간'),('species','배출 물질'),('matched','같은 시설·도로·요일·시간대')):
        if key in fields:
            inputs.append(_input(label,'일치' if key=='matched' else fields[key]))
    inactive = {key for activity,key in (('distance','moving_factor'),('idle','idle_factor')) if fields.get(activity)==0}
    inputs.extend(_input(FIELDS[key][0],fields[key],FIELDS[key][1]) for key in MODES[mode] if key in fields and key not in inactive)
    metrics = [_metric(row['label'],row['value'],row['unit'],'공개 월별 관측' if mode=='inventory' else '사용자가 정한 조건') for row in outputs]
    sources = [MONTHLY,REGISTER,ORDINANCE]
    if observation['tariffs']:
        sources.append(TARIFF)
    document = dict(source_snapshot=dict(sources=sources,attachment=data['attachment'],sha256=data['sha256']),method=METHODS[mode],
                    mode=mode,observation=observation,outputs=outputs,missing=missing_inputs(fields))
    return _envelope(KIND,TITLES[mode]+' · '+SCOPE,summary,metrics,outputs,inputs,document,notes,
                     adapter_request=dict(fields=fields,question=question),tables=tables)


def validate_result(result):
    from clicomap.planning.documents import fingerprint

    request = result['adapter_request']
    actual = fingerprint({k:v for k,v in result.items() if k!='seal'})
    if actual!=result['seal'] or actual!=build(request['fields'],request['question'])['seal']:
        raise ValueError('주차장 입력과 저장한 계산 기록이 일치하지 않습니다.')


def columns(result):
    mode = result['document']['mode']
    current = result['document']['observation']
    inputs = [EquationValue('평가 범위',' · '.join(str(row['value']) for row in result['inputs'][:2]))]
    if mode=='inventory':
        inputs.append(EquationValue('조회 월',' ~ '.join(current['window'])))
        applied = {row['label'].removesuffix(' 가동률'):row for row in current['calculations']}
        for row in current['assets']:
            name = row['주차장']
            parts = [row['조회 기간의 자료']]
            if row['공개 현황 주차면'] is not None:
                parts.insert(0,f"현황 {row['공개 현황 주차면']}면 · {row['공개 운영']}")
            if observation:=applied.get(name):
                parts.append(f"{number(observation['used'])} / {number(observation['available'])} 시간 ({'~'.join(observation['observed'])})")
            inputs.append(EquationValue(name,' · '.join(parts)))
        for row in current['tariffs']:
            inputs.append(EquationValue(row['주차장']+' 요금 참고',f"{row['등록 기준일']} · {row['기본 요금']} · 추가 {row['추가 요금']}"))
    else:
        groups={}
        for row in result['inputs']:
            value, label = row['value'],row['label']
            if row['source']!='질문·후속 응답' or label in ('대상 지역','대상 주차장','대상 주차장 수'):
                continue
            if mode=='displacement':
                group = '추가 공회전' if '공회전' in label else '추가 주행' if '주행' in label else '공통 조건'
            else:
                group = label[:4] if label.startswith(('시행 전','시행 후')) else '입력한 조건'
            shown = number(value) if type(value) in (int,float) else value
            groups.setdefault(group,[]).append(f"{label[5:] if group in ('시행 전','시행 후') else label} {shown}{row['unit']}")
        inputs.extend(EquationValue(group,' · '.join(values)) for group,values in groups.items())
    outputs = result['document']['outputs']
    if mode=='displacement' and len(outputs)==6:
        # Include both activities with their emissions in the same two rows.
        outputs = [outputs[0],*(dict(mass,expression=activity['expression']+' · '+mass['expression'])
                                for activity,mass in ((outputs[1],outputs[2]),(outputs[3],outputs[4]))),outputs[-1]]
    equations = [EquationValue(row['label'],row['expression']) for row in outputs]
    analysis = [EquationValue(row['label'],f"{number(row['value'])} {row['unit']}") for row in outputs]
    if not outputs:
        equations = [EquationValue('수치 계산 보류',GUIDES[mode])]
        analysis = [EquationValue('확인할 조건',', '.join(NEED_LABEL[key] for key in result['document']['missing'][:3]) or '대상 시설의 관측 범위 확인')]
    return inputs,equations,analysis
