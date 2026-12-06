"""Reproduce the shared-equipment ledgers and keep public context separate."""

from copy import deepcopy

from clicomap.planning.documents import fingerprint
from clicomap.planning.shared_asset import AREAS, OPTIONS, assess, label


KIND='shared_asset'
TITLE='공동 장비 비용과 차고지 비교'
METHOD='도시별 비용을 공동비 분담과 직접비로 나눕니다. 청소로 회피한 재비산에서 장비의 작업·이동 배출을 뺍니다.'
COMPARE='차고지별 비교'
COST='도시별 비용'
SERVICE='작업 지역과 이동 배출'
SOURCE='공개 근거'
SOURCES=(
    {'title':'안양시 · 집중관리도로와 청소 확대 계획','value':'흥안대로 호계사거리~군포교 등 5개 구간 · 일 2~4회 계획',
     'limit':'작업계획과 구간을 확인할 수 있습니다. 차고지 공차 거리와 실제 작업일지는 별도입니다.',
     'url':'https://www.anyang.go.kr/main/selectPressRelease.do?bbsNo=1687&key=4107&nttNo=328540'},
    {'title':'경기도 · 도로 재비산먼지 집중관리도로','value':'181개 구간 · 611.2km 지정',
     'limit':'도의 지정 구간 집계입니다. 이 공동사업의 운행 거리로는 사용할 수 없습니다.',
     'url':'https://gnews.gg.go.kr/briefing/brief_gongbo_view.do?BS_CODE=S017&number=59701'},
    {'title':'안양시 · 계약정보 공개','value':'계약과 대금지급 조회 경로',
     'limit':'공동협약과 분담 내역, 개별 차량의 관할 밖 이동을 확인하려면 사업 식별자와 원장이 필요합니다.',
     'url':'https://contract.anyang.go.kr/main/main.do'},
)
CONTRACT_SEARCH={'title':'조달청 · 나라장터 계약정보',
                 'value':'기관명·체결일·공고번호로 계약 조회',
                 'limit':'계약 상세와 변경 이력을 제공합니다. 개별 장비의 운행 또는 도시별 정산은 별도입니다.',
                 'url':'https://www.data.go.kr/data/15129427/openapi.do'}
LIMITS=[
    '비용과 배출은 같은 운영 일수에 입력한 하루 작업량과 왕복 이동을 반복하는 조건부 계산입니다. 두 차고지에서 청소 장비와 작업량은 동일한 조건을 적용합니다.',
    '공동비는 한 번 합산하고, 공동비 부담 비율로 도시별 지출을 배분합니다. 별도 이동비를 더할 때 비용 부담 주체가 청소 지역과 달라도 각각 표시합니다.',
    '재비산 회피와 작업·공차 배출은 모두 PM10 질량입니다. 공개 청소 전후 농도, 포집 질량, 민원 횟수는 거리당 회피량으로 자동 변환하지 않습니다.',
    '관할 밖 이동은 도시별 청소 실적에서 제외하되 입력한 거리와 배출은 전체에 포함합니다. 자료가 없으면 빈 거리를 0으로 해석하지 않습니다.',
    '이전 공사비·장비 교체비와 청소 지역의 주민 농도·건강 수혜는 별도 근거가 필요합니다.',
]


def n(v):
    return '자료 미확보' if v is None else f'{v:,.4f}'.rstrip('0').rstrip('.')


def delta(v):
    return ('+' if v>0.00001 else '')+n(v if abs(v)>0.00001 else 0.)


def areas(fields):
    return {**{side:fields['area_'+side]['short'] for side in ('a','b') if 'area_'+side in fields},'outside':'관할 밖'}


def sources(fields):
    locations=[fields[key]['name'] for key in ('area_a','area_b') if key in fields]
    if any(name.startswith('경기도 안양시') for name in locations):
        return list(SOURCES)
    if any(name.startswith('경기도 ') for name in locations):
        return [SOURCES[1],CONTRACT_SEARCH]
    return [CONTRACT_SEARCH]


def source_reply(fields):
    available=sources(fields)[0]['value']
    return (f'공개자료에서 확인할 수 있는 항목은 **{available}**입니다. '
            '두 도시의 실제 공동 운행과 비용을 연결하려면 같은 기간의 비식별 운행일지, 차고지 출발·복귀 기록, 공동협약과 지급 자료가 필요합니다.')


def ready(work,fields):
    if fields.get('intent')=='source':
        return bool(work['cases'])
    return any(any(case[key] is not None for key in ('net','participating_net','travel_emissions','travel_km_total')) or
               any(case['cost'][key] is not None for key in ('total','local_base')) for case in work['cases'].values())


def _summary(work,fields):
    if fields.get('intent')=='source':
        return '공개된 계획·계약의 확인 범위와 실제 사업에 필요한 운행·정산 자료를 정리했습니다.'
    cases=work['cases']
    selected=cases[work['focus']]
    names=areas(fields)
    cost=selected['cost']
    if fields.get('intent','cost')=='cost' and cost['total'] is not None:
        chunks=[names[key]+' '+n(value)+'원' for key,value in cost['by_city'].items() if value is not None]
        merged=' · '.join(chunks)
        return OPTIONS[work['focus']]+' 기준 **'+n(cost['total'])+'원**이에요.'+((' 도시별 부담은 '+merged+'입니다.') if merged else ' 도시별 분담액은 확인이 필요합니다.')
    if len(cases)>1:
        before,after=(cases[key]['net'] for key in OPTIONS)
        if before is not None and after is not None:
            move_before, move_after=(cases[key]['travel_emissions'] for key in OPTIONS)
            return f'공차 PM10 배출은 **{n(move_before)} → {n(move_after)}kg**, 청소와 이동을 합친 PM10 순감축은 **{n(before)} → {n(after)}kg**입니다.'
    if selected['net'] is not None:
        return f'{OPTIONS[work["focus"]]}의 직접 PM10 순감축은 **{n(selected["net"])}kg**입니다.'
    if selected['participating_net'] is not None:
        return f'두 도시 구간의 직접 PM10 순감축은 **{n(selected["participating_net"])}kg**입니다. 사업 전체를 보려면 관할 밖 배출 범위도 확인해 주세요.'
    if selected['travel_emissions'] is not None:
        return f'{OPTIONS[work["focus"]]}의 공차 PM10 배출은 **{n(selected["travel_emissions"])}kg**입니다.'
    if cost['local_base'] is not None:
        return f'입력한 공동비와 두 도시 직접비 소계는 **{n(cost["local_base"])}원**입니다. 공차 이동비를 별도로 적용하는지 확인해 주세요.'
    return '두 도시의 비용 분담과 차고지별 작업·공차 이동 조건을 정리했습니다.'


def _unit(key):
    if key in ('days','share_a'):
        return {'days':'일','share_a':'%'}[key]
    if key in ('common','direct_a','direct_b'):
        return '원/일'
    if key=='travel_rate':
        return '원/km'
    if key.startswith('avoided_'):
        return 'kg/km'
    if key.endswith('_factor'):
        return 'g/km'
    if key.startswith('work_') or ':travel_' in key:
        return 'km/일'
    return ''


def build(fields,question,*,work=None):
    work=assess(fields) if work is None else work
    names=areas(fields)
    comparison,cost_rows,service,metrics,inputs=[],[],[],[],[]
    for key,value in sorted(fields.items()):
        if key in ('intent','travel_mode','travel_payer'):
            continue
        if key.startswith('area_'):
            value=value['name']
        elif key.endswith(':depot'):
            value=names[value]
        elif key=='asset':
            value='도로 청소 장비'
        inputs.append(dict(label=label(key),value=value,unit=_unit(key),basis='사용자가 입력한 사업 조건',source='대화 입력'))
    for key,current in work['cases'].items():
        cost=current['cost']
        name=OPTIONS[key]
        comparison.append({'대안':name,'소재 도시':names.get(current['depot']),'공차(km/일)':current['travel_km_total'],
                           '공차 배출(kg)':current['travel_emissions'],'PM10 순감축(kg)':current['net'],'운영 지출(원)':cost['total']})
        costs={names[k]+' 부담(원)':cost['by_city'][k] for k in ('a','b')}
        cost_rows.append({'대안':name,**costs,'사업 운영 지출(원)':cost['total'],
                          '그중 기본 공동비(원)':cost['shared'],'별도 공차비(원)':cost['travel'],'공동비·직접비 소계(원)':cost['local_base']})
        for area in AREAS:
            row=current['area'][area]
            service.append({'대안':name,'위치':names[area],'청소(km/일)':row['work_km'],'공차(km/일)':row['travel_km'],
                            '회피(kg)':row['avoided'],'작업 배출(kg)':row['work_emissions'],'공차 배출(kg)':row['travel_emissions'],'순감축(kg)':row['net']})
        for title,value,unit in (('공차 배출',current['travel_emissions'],'kg'),('PM10 순감축',current['net'],'kg'),
                                 ('두 도시 구간 PM10 순감축',current['participating_net'],'kg'),('사업 운영 지출',cost['total'],'원')):
            if value is not None:
                metrics.append(dict(label=name+' '+title,value=value,unit=unit,basis='입력 시나리오'))
    refs=sources(fields)
    tables={COMPARE:comparison,COST:cost_rows,SERVICE:service,
            SOURCE:[{'공개 자료':row['title'],'확인 범위':row['value'],'추가 확인':row['limit']} for row in refs]}
    doc=dict(version='shared-asset-v1',method=METHOD,source_snapshot={'sources':refs},work=work)
    result=dict(kind=KIND,title=TITLE,summary=_summary(work,fields),metrics=metrics,inputs=inputs,rows=[],tables=tables,
                limitations=LIMITS,document=doc,adapter_request=dict(fields=deepcopy(fields),question=question))
    result['seal']=fingerprint(result)
    return result


def validate_result(result):
    request=result['adapter_request']
    if result!=build(request['fields'],request['question']):
        raise ValueError('공동 장비의 비용 분담 또는 작업·공차 배출 원장이 재현되지 않습니다.')
