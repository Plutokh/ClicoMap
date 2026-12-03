"""Assemble evidence, calculation records and comparable bus-priority results."""

from functools import lru_cache
from hashlib import sha256
import json
from pathlib import Path
import re

from clicomap.planning.bus_priority import FIELDS, PHASES, calculate, number

from .worked_model import EquationValue


KIND = 'bus_priority'
OBSERVATION = Path(__file__).resolve().parents[2]/'data/bus_priority/2026-11-22/changwon-woni-sbrt.json'
OBSERVATION_SHA = 'e7eaf8078105b626e2452fc0c3050fa76604217816b9564e2c70ee5c71263734'
PERMIT_SHA = 'd1228e28d8f944f29c7544a72bcd85231ed6fefce18da490244cf986eccf6706'
CHANGWON = dict(title='창원 원이대로 S-BRT 실측 비교 · 표 5·6',url='https://www.kriti.re.kr/bbs_sun/files/bus/bus_202412260949402.pdf')
CAPSS = dict(title='국가미세먼지정보센터 · 배출량 산정방법 편람 VII',
             url='https://www.air.go.kr/article/view.do?articleId=491&boardId=8&currentPageNo=1&menuId=49')
TEMS = dict(title='국가미세먼지정보센터 · 주행패턴을 반영하는 TEMS 구축 방향',url='https://www.air.go.kr/data/air/article/2024/7/1719895376453.pdf')
GITS = dict(title='경기도 GITS · 일반 도로 상시속도 자료의 범위',url='https://gits.gg.go.kr/gtdb/pdfDownload/trafficSpeed_alwaysSpeed.pdf')
SUWON = dict(title='수원시 · 시내버스 노선 인가 현황',url='https://www.data.go.kr/data/15040660/fileData.do')
METHOD = '전후 경유 버스의 구간 주행거리에 동일 제작연월의 속도별 NOx 계수와 차령 보정을 적용합니다. 요청한 경우 승용차의 추가 공회전 NOx를 차감합니다.'
LIMITS = [
    '전기 버스는 주행 중 직접 배기관 NOx를 0으로 둡니다. 발전 배출, 비배기관 입자, 농도와 건강 영향에는 별도 모형이 필요합니다.',
    '평균속도 한 값의 계산은 급가감속·정류장 정차 및 공회전 개선을 분리하지 않습니다. 속도대별 VKT를 사용해도 시간 순서와 가속도까지 관측한 결과로 해석할 수 없습니다.',
    '승용차는 비교 범위의 추가 엔진 가동 공회전만 계산합니다. 저속으로 움직인 시간이나 엔진이 꺼진 대기에는 공회전 계수를 쓰지 않습니다.',
    'CAPSS 대형 경유 NOx의 연결 범위는 제작월 2020년 12월까지입니다. 차량군이 다르거나 이후 제작이라면 적용 가능한 현장 계수를 확인합니다.',
]


@lru_cache(maxsize=1)
def observations():
    raw=OBSERVATION.read_bytes()
    if sha256(raw).hexdigest()!=OBSERVATION_SHA:
        raise ValueError('창원 S-BRT 공개 대조표의 지문을 다시 확인해 주세요.')
    return json.loads(raw)


@lru_cache(maxsize=1)
def route_permits():
    raw=OBSERVATION.with_name('suwon-route-permits.json').read_bytes()
    if sha256(raw).hexdigest()!=PERMIT_SHA:
        raise ValueError('수원시의 노선 인가 참고자료 지문을 다시 확인해 주세요.')
    data=json.loads(raw)
    return [dict(zip(data['columns'],row,strict=True)) for row in data['rows']]


def _observation(fields,question):
    from clicomap.assistant.conversation_models import _envelope, _input, _metric

    data=observations()
    direction=fields.get('obs_direction','상행')
    peak=fields.get('obs_peak','오전 첨두')
    rows=[dict(zip(data['columns'],row,strict=True)) for row in data['rows']]
    selected=next(row for row in rows if (row['방향'],row['시간창'])==(direction,peak))
    work=[]
    inputs=[_input('공개 관측 대상',data['corridor'],basis='공개 사례',source=CHANGWON['url']),
            _input('도로 길이',data['project_km'],'km',basis='공개 사업 범위',source=CHANGWON['url']),
            _input('공개 조사 시기',data['reference']+' → '+data['comparison_samples'],basis='공개 비교',source=CHANGWON['url']),
            _input('표의 비교 조건',direction+' '+peak,basis='사용자 선택 또는 첫 행')]
    for fleet in ('버스','일반차'):
        for key,label,unit in (('km/h','속도','km/h'),('초','통행시간','초')):
            before, after=(selected[f'{fleet} {phase} {key}'] for phase in ('전','후'))
            diff=round(after-before,3)
            record=dict(label=f'{fleet} {label} 변화',value=diff,unit=unit,
                        expression=f'{number(after)} − {number(before)} = {number(diff)} {unit}')
            work.append(record)
            inputs.append(_input(f'{fleet} {label} 전후',f'{number(before)} → {number(after)}',unit,
                                 basis='공개 조사값',source=CHANGWON['url']))
    summary=f"창원 원이대로 {direction} {peak}의 버스 속도는 {number(selected['버스 전 km/h'])}→{number(selected['버스 후 km/h'])}km/h, 일반차는 {number(selected['일반차 전 km/h'])}→{number(selected['일반차 후 km/h'])}km/h입니다."
    notes=['창원 BIS 및 일반차 현장 조사의 비교입니다. 전용차로, 정류장과 우선신호를 포함한 S-BRT 전체 변화입니다.',
           '공표한 속도는 각 조사 자료의 평균입니다. 수원 시범의 입력, 공회전 시간, 배출 감축량과 인과효과는 별도로 확인합니다.']
    doc=dict(method='공개 조사표에서 방향·시간대·차량 유형을 맞추고 시행 후에서 시행 전을 뺍니다.',mode='observations',
             source_snapshot=dict(sources=[CHANGWON],sha256=data['source_pdf_sha256'],pages=data['source_pages_printed']),
             work={'metrics':work,'missing':[]},observation=selected)
    return _envelope(KIND,'창원 원이대로 S-BRT 공개 전후 관측',summary,
                     [_metric(row['label'],row['value'],row['unit'],'공개 조사값의 차이') for row in work],rows,inputs,doc,notes,
                     adapter_request=dict(fields=fields,question=question),tables={'창원 방향·시간대별 전후 관측':rows})


def build(fields,question):
    from clicomap.assistant.conversation_models import _envelope, _input, _metric

    if fields.get('mode')=='observations':
        return _observation(fields,question)
    work=calculate(fields)
    proof=work['metrics']
    native=[]
    for key,(label,unit) in FIELDS.items():
        if key not in fields:
            continue
        value=fields[key]
        if key.endswith('_bins'):
            value=', '.join(f"{number(row['speed_kmh'])}km/h {number(row['vkt_share']*100)}%" for row in value)
        native.append(_input(label,value,unit))
    inputs=[*native]
    compare=[]
    details=[]
    for phase,label in PHASES.items():
        part=work['phases'].get(phase,{})
        if 'kg' not in part:
            continue
        if refs:=part['factor_rows']:
            ids=', '.join(sorted({r['id'] for r in refs}))
            inputs.append(_input(label+' 편람 계수·보정',f"{ids} · 원계수 {part['curve']}g/km · 차령 ×{number(part['df'])}",
                                 basis='제작월·속도 조건과 일치한 CAPSS VII PDF376',source=CAPSS['url']))
        details.append({'조건':label,'경유 버스 VKT(km)':part['km'],'전기 버스 VKT(km)':part['electric'],
                        '전기 직접 NOx(kg)':0 if part['electric'] is not None else None,
                        '경유 유효계수(g/km)':part['ef'],'경유 버스 NOx(kg)':part['kg'],'계수 기준':part['basis']})
        if part['basis']=='속도대별 주행거리 가중':
            compare.append({'조건':label,'거리 가중 평균속도(km/h)':part['mean'],'평균에 계수 적용(kg)':part['mean_kg'],
                            '속도대별 합계(kg)':part['kg'],'구간별 합계 − 평균 적용(kg)':part['kg']-part['mean_kg']})
    tables = {}
    if details:
        tables['연료별 주행·배기관 배출']=details
    if compare:
        tables['평균속도와 속도대별 민감도']=compare
        from clicomap.planning.vehicle_cohorts import emission_factor

        weighted_rows=[]
        for phase,part in work['phases'].items():
            if part.get('basis')!='속도대별 주행거리 가중':
                continue
            for unit,source in zip((row for row in part['bins'] if row['vkt_share']),part['factor_rows'],strict=True):
                rate=emission_factor(source['formula'],unit['speed_kmh'])
                weighted_rows.append({'조건':PHASES[phase],'속도(km/h)':unit['speed_kmh'],'거리 비중(%)':100*unit['vkt_share'],
                                      '편람 NOx(g/km)':rate,'가중값(g/km)':unit['vkt_share']*rate,'계수 ID':source['id']})
        tables['속도대별 계수 대입']=weighted_rows
    if proof:
        tables['수치 대입과 결과']=[{'지표':row['label'],'숫자를 대입한 식':row['expression'],'결과':row['value'],'단위':row['unit']} for row in proof]
    if work['missing']:
        tables['추가 입력']=[{'조건':FIELDS[key][0],'단위':FIELDS[key][1]} for key in dict.fromkeys(work['missing'])]
    permit=[]
    if fields.get('place','').startswith('경기도 수원시') and (route:=re.match(r'^([A-Za-z]*\d+(?:-[A-Za-z0-9]+)?)\s*번',fields.get('segment',''))):
        permit=[row for row in route_permits() if row['노선']==route[1]]
        if permit:
            tables['공개 노선 인가 참고']=permit
        if len(permit)==1:
            row=permit[0]
            inputs.append(_input('공개 왕복 인가거리',f"{number(row['왕복 인가거리(km)'])}km · {row['기준일']}",
                                 basis='공개 참고 · 해당 상행·하행의 실제 거리에는 미적용',source=SUWON['url']))
    summary=METHOD
    if proof:
        summary=' · '.join(f"{row['label']} {number(row['value'])}{row['unit']}" for row in proof[-3:])+'. '+METHOD
    if fields.get('mixed'):
        summary += ' 전기 버스의 직접 배기관 NOx는 0으로 분리합니다. 연료별 주행거리를 적용합니다.'
    if fields.get('mean_review'):
        summary += ' 평균속도로는 가속·감속과 공회전을 따로 판정하기 어렵습니다. 거리 비중이 있는 속도 구간을 주면 집계 민감도를 비교합니다.'
    if unsupported:=[part['unsupported_month'] for part in work['phases'].values() if 'unsupported_month' in part]:
        summary += f' 제작 {unsupported[0]} 차량에 해당하는 검증된 현장 계수가 필요합니다.'
    sources=[CAPSS,TEMS,GITS,CHANGWON]+([SUWON] if permit else [])
    doc=dict(method=METHOD,mode='scenario',source_snapshot=dict(sources=sources),work=work)
    return _envelope(KIND,'버스 우선신호 · 도로 배기관 NOx',summary,
                     [_metric(row['label'],row['value'],row['unit'],'같은 범위 입력의 조건부 계산') for row in proof],proof,inputs,doc,LIMITS,
                     adapter_request=dict(fields=fields,question=question),tables=tables)


def validate_result(result):
    from clicomap.planning.documents import fingerprint

    request=result['adapter_request']
    actual=fingerprint({key:value for key,value in result.items() if key!='seal'})
    if actual!=result['seal'] or actual!=build(request['fields'],request['question'])['seal']:
        raise ValueError('버스 우선신호의 조건과 계산 기록이 일치하지 않습니다.')


def columns(result):
    groups={}
    for row in result['inputs']:
        label,value=row['label'],row['value']
        if result['document']['mode']=='observations':
            group='관측 범위' if label.startswith(('공개','도로','표의')) else label.split()[0]+' 전후'
        else:
            group=label[:4] if label.startswith(('시행 전','시행 후')) else '승용차 공회전' if label.startswith(('승용차','영향')) else '공개 참고' if label.startswith('공개') else '평가 범위'
        shown=number(value) if type(value) in (int,float) else value
        detail=label[5:] if group in PHASES.values() else label
        groups.setdefault(group,[]).append(f"{detail} {shown}{row['unit']}")
    inputs=[EquationValue(key,' · '.join(values)) for key,values in groups.items()] or [EquationValue('검토 대상',result['title'])]
    work=result['document']['work']
    if not work['metrics']:
        needed=' · '.join(FIELDS[key][0] for key in work['missing'][:3])
        return inputs,[EquationValue('수치 계산 보류',result['document']['method'])],[EquationValue('확인할 조건',needed or '평가 범위')]
    return (inputs,[EquationValue(row['label'],row['expression']) for row in work['metrics']],
            [EquationValue(row['label'],f"{number(row['value'])} {row['unit']}") for row in work['metrics']])
