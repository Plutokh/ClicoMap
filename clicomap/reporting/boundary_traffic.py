"""Build a replayable corridor result with separate observation and simulation tables."""

from copy import deepcopy
from math import fsum

from clicomap.data_access.boundary_traffic import observations
from clicomap.planning.boundary_traffic import DIRECTIONS, assess, day_label, label
from clicomap.planning.documents import fingerprint


KIND='boundary_traffic'
TITLE='공동 통행 제한과 우회 배출'
METHOD='같은 대상 통행을 유지·취소·우회로 나눕니다. 방향별 거리와 배출계수를 적용해 두 지역의 배출과 지출을 비교합니다.'
SUMMARY='시행안 비교'
DIRECTION='방향별 통행·배출'
COST='지역별 지출'
OBSERVATION='검지기 관측'
DETAIL='지역별 배출 원장'
SOURCES=[
    dict(title='서울시 TOPIS · 지점·방향별 시간 교통량',url='https://topis.seoul.go.kr/refRoom/openRefRoom_2.do'),
    dict(title='서울 열린데이터광장 · 교통량 이력과 방향 자료 설명',url='https://data.seoul.go.kr/dataList/OA-13316/A/1/datasetView.do'),
    dict(title='국토교통부 · 지능형교통체계 표준노드링크 구축기준',url='https://www.law.go.kr/LSW/admRulLsInfoP.do?admRulId=32722&efYd=0'),
]
LIMITS=[
    '관측은 검지선 통과 대수입니다. 관측소 이름이나 도로명이 같아도 고유 차량 또는 동일 검지선으로 합치지 않습니다. 분석의 대상 통행량은 사용자가 제공한 방향별 중복 제거 입력입니다.',
    '같은 방향과 대상군의 기존 통행을 유지·취소·우회로 배분합니다. 취소 통행은 두 지역의 도로 직접 배출이 0인 조건이며 대체 교통수단의 배출은 별도입니다.',
    '기존·우회 거리와 계수는 방향별 입력입니다. 평균 계수에 속도 변화, 차종·연료·연식 차이를 이미 반영했는지 확인해 주세요. 이 계산은 두 지역의 직접 배출과 단속 지출에 적용합니다.',
    '적용안의 일일 교통과 단가를 지정 일수에 반복합니다. 중단일에는 다른 지역이 단독으로 시행합니다. 공통 운영비는 두 곳이 모두 시행하는 날에 적용하고 전체에는 한 번만 합산합니다.',
    '지역별 우회 통행은 해당 지역 안의 우회 거리가 양수인 경로에서 셉니다. 한 통행이 두 지역을 지나면 지역별 수치에는 각각 포함됩니다. 두 지역 밖 우회와 대기 농도·건강 효과는 별도 자료가 필요합니다.',
]
DEDUP_TEXT=(
    '한 검지선에서 같은 방향·시각의 서로 다른 차로만 합칩니다. 동일한 검지 자료가 여러 행정 원장에 있으면 '
    '검지기·방향·시각·차로와 원문 출처를 대조해 한 번만 셉니다. 직렬 검지기를 지나간 같은 차량을 연결하려면 '
    '같은 기종·시간대의 경로 자료나 비식별 표본이 필요합니다. 검지점 통과량만으로 우회율을 확정할 수 없습니다.'
)


def n(value):
    return '자료 미확보' if value is None else f'{value:,.4f}'.rstrip('0').rstrip('.')


def signed(value):
    return ('+' if value>1e-9 else '')+n(value if abs(value)>1e-9 else 0)


def summary(fields, work, observed):
    plans=work['plans']
    if plans and fields.get('intent') not in ('observation','dedup'):
        species=fields['species']
        if work['focus']=='pause':
            paused=plans['pause']
            maintained=plans['both']
            extra=fsum(item['reroute_gain'] for item in paused['directions'].values())
            effect=paused['reduction']-maintained['reduction']
            keep='b' if fields['pause_area']=='a' else 'a'
            neighbor=paused['areas'][keep]['detour_gain']
            return f"공동 시행 유지 대비 우회 통행은 **{signed(extra)}대** · {fields[keep]['short']}를 지나는 우회는 **{signed(neighbor)}대**입니다. {species} 순감축 변화는 **{signed(effect)}kg**입니다."
        a,b=plans['a']['reduction'],plans['both']['reduction']
        return f"{day_label(fields,'a')} {species} 순감축 **{signed(a)}kg** · 공동 시행 **{signed(b)}kg**. 공동 시행에 따른 차이는 **{signed(b-a)}kg**입니다."
    if observed:
        rows=observed['rows']
        if rows:
            complete=sum(row['complete_day_count'] is not None for row in rows)
            return f"{observed['date']} 서울시 검지기 자료에서 {len(rows)}개 지점·방향 기록을 확인했습니다. 일합계가 확인된 기록은 **{complete}개**입니다."
        return observed['date']+'의 관측 범위 · '+observed['scope']+'.'
    if fields.get('intent')=='dedup':
        return '같은 검지선과 방향·시각에 놓인 기록부터 대조합니다. 검지기별 통과량은 확인할 수 있습니다.'
    return '두 지역과 방향별 통행, 경로, 규제별 우회 조건을 확인하고 있습니다.'


def build(fields, question, *, work=None, observed=None):
    if work is None:
        work=assess(fields)
        observed=observations(fields)
    plans=work['plans']
    comparisons, directions, costs, measured, ledgers, metrics, inputs=[],[],[],[],[],[],[]
    a,b=(fields.get(k,{}).get('short',k) for k in ('a','b'))
    species=fields.get('species')
    for key,value in sorted(fields.items()):
        if key.startswith(('forward:','reverse:')) or key in ('days','species','pause_days','cost_a','cost_b','cost_shared','shared_paid_a'):
            leaf=key.rsplit(':',1)[-1]
            unit=('대/일' if leaf=='flow' else 'g/km' if leaf.endswith('_factor') else
                  'km' if leaf.startswith(('base_','detour_')) else '%' if leaf in ('cancel','shift') else
                  '원/일' if leaf.startswith('cost_') or leaf=='shared_paid_a' else '일' if leaf in ('days','pause_days') else '')
            inputs.append(dict(label=label(key),value=value,unit=unit,basis='사용자 시나리오',source='대화 입력'))
    for case, plan in plans.items():
        name=day_label(fields,case)
        sides=plan['areas']
        comparisons.append({'시행안':name,a+' 순감축(kg)':sides['a']['reduction'],b+' 순감축(kg)':sides['b']['reduction'],
                            '광역 순감축(kg)':plan['reduction'],'우회 통행(대)':fsum(row['rerouted'] for row in plan['directions'].values())})
        cost=plan['cost']
        costs.append({'시행안':name,a+' 부담(원)':cost['total_by_area']['a'],b+' 부담(원)':cost['total_by_area']['b'],
                      '그중 공동비(원)':cost['shared'],'전체 지출(원)':cost['total']})
        metrics.append(dict(label=name+' 광역 '+species+' 순감축',value=plan['reduction'],unit='kg',basis='입력 시나리오 · 두 지역 배출'))
        for key,row in plan['directions'].items():
            directions.append({'시행안':name,'방향':DIRECTIONS[key],'유지(대)':row['retained'],'취소(대)':row['canceled'],
                               '우회(대)':row['rerouted'],'배출(kg)':row['kg'],'공동 유지 대비 우회 변화(대)':row['reroute_gain'] if case=='pause' else None})
        for area,name_area in (('a',a),('b',b)):
            ledgers.append({'시행안':name,'지역':name_area,'배출(kg)':sides[area]['kg'],'미시행 대비 순감축(kg)':sides[area]['reduction'],
                            '해당 지역 통과 우회(대)':sides[area]['detour_passages'],
                            '직접비(원)':cost['direct'][area],'공동비 몫(원)':cost['portions'][area]})
    if observed:
        for row in observed['rows']:
            measured.append({'관측일':row['date'],'검지기':row['station_id'],'주소 기준 구':row['district'],'지점':row['station_name'],
                             '방향':row['direction'],'구간':row['movement'],'24시간 합계(대)':row['complete_day_count'],
                             '기록 시간 수':row['valid_hours'],'원문 행':row['source_row']})
            if row['complete_day_count'] is not None:
                metrics.append(dict(label=row['station_id']+' '+row['direction']+' 관측 통과 대수',value=row['complete_day_count'],unit='대',
                                    basis='TOPIS 24시간 완비 · '+row['date']))
    document=dict(version='boundary-traffic-v1',method=METHOD,source_snapshot={'sources':SOURCES,'observed':observed},work=work)
    tables={SUMMARY:comparisons,DIRECTION:directions,COST:costs,OBSERVATION:measured,DETAIL:ledgers}
    result=dict(kind=KIND,title=TITLE,summary=summary(fields,work,observed),metrics=metrics,inputs=inputs,rows=[],tables=tables,
                limitations=LIMITS,document=document,adapter_request=dict(fields=deepcopy(fields),question=question))
    result['seal']=fingerprint(result)
    return result


def validate_result(result):
    expected=build(result['adapter_request']['fields'],result['adapter_request']['question'])
    if result!=expected:
        raise ValueError('방향별 통행·광역 배출 또는 관측 원문이 재현되지 않습니다.')
