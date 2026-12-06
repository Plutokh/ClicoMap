"""Expose road matching, substituted formulas and modeled mass in the same record."""

from clicomap.data_access.road_dust import assess_with_paved_reference
from clicomap.planning.road_link_review import ALIGNMENT, COMMON_AXIS, CORRIDORS, DATE_FIELDS, MODE_KEYS, SPECS, assess, missing
from .shore_cost_boundary import format_value as n
from .worked_model import EquationValue


KIND = 'road_link_review'
TITLES = dict(compare='통근로·화물로 청소량 비교',alignment='청소와 교통센서 구간 대조',lane='화물차 집중 차로의 재비산',decompose='청소·교통 변화별 재비산 기여')
METHODS = {
    'compare':'길이와 실제 청소 차로 수를 곱해 1회 작업량을 차로·km로 비교합니다. 감축량은 두 도로의 공통 날짜와 같은 작업 범위에 맞춥니다.',
    'alignment':'같은 방향과 거리표에서 청소구간과 센서 대표구간의 교집합을 구합니다. 겹치는 거리가 0m이면 두 자료를 같은 구간으로 결합하지 않습니다.',
    'lane':'대상 차로의 경량차·화물차 대수로 전체 차군 평균중량과 주행량을 구합니다. 건조 포장도로 참고식은 이 차로의 조건부 시나리오에 적용합니다.',
    'decompose':'실트부하와 교통 주행량·차군 중량을 조합한 네 경우를 계산합니다. 두 요인의 적용 순서를 평균해 합계가 전체 감축량과 일치하도록 나눕니다.',
}
ARTR = dict(title='안산시 스마트도시과 · ARTR 15분 운영구간 표본',url='https://www.data.go.kr/data/15149361/fileData.do')
NODES = dict(title='국가교통정보센터 · 표준노드링크',url='https://its.go.kr/nodelink/intro')
EPA = dict(title='미국 EPA · AP-42 13.2.1 식 1과 표 13.2.1-1',url='https://www.epa.gov/sites/default/files/2020-10/documents/13.2.1_paved_roads.pdf')


def _rows(fields,work):
    rows = []

    def add(label,value,unit,expression,basis='사용자 제시 조건',relation='='):
        rows.append(dict(label=label,value=value,unit=unit,equation=f'{expression} {relation} {n(value)} {unit}',basis=basis))

    mode = fields['mode']
    if mode=='alignment':
        if not work:
            return rows
        a,b = (fields[key] for key in ALIGNMENT)
        shared = work['shared']
        add('결합 가능한 길이',shared,'m',f'max(0, min({n(a[1])}, {n(b[1])}) − max({n(a[0])}, {n(b[0])}))')
        add('센서 범위 밖 청소 길이',work['clean_only'],'m',f'{n(a[1])} − {n(a[0])} − {n(shared)}')
        add('청소 범위 밖 센서 길이',work['sensor_only'],'m',f'{n(b[1])} − {n(b[0])} − {n(shared)}')
        add('청소 길이 중 겹침 비율',work['clean_share'],'%',f'{n(shared)} ÷ ({n(a[1])} − {n(a[0])}) × 100',relation='≈')
    elif mode=='compare':
        for side,rd in work['roads'].items():
            label,length,lanes = CORRIDORS[side],fields[side+'_length'],rd['lanes']
            if 'intensity' in rd:
                add(label+' 작업량당 PM10 감축',rd['intensity'],'kg/차로·km',f"{n(fields[side+'_mass'])} ÷ {n(rd['activity'])}",'공통 날짜의 사용자 제시 질량',relation='≈')
            if 'activity' in rd:
                add(label+' 누적 청소 작업량',rd['activity'],'차로·km',f"{n(length)} × {n(lanes)} × {n(fields['passes'])}")
            else:
                add(label+' 1회 청소 작업량',rd['one_pass'],'차로·km',f'{n(length)} × {n(lanes)}')
            add(label+' 1회 청소 차로 비중',rd['share'],'%',f"{n(lanes)} ÷ {n(fields[side+'_lanes'])} × 100",relation='≈')
        if 'dates' in work:
            add('공통 관측일',len(work['dates']),'일','두 도로 관측일의 교집합 일수')
        rows.sort(key=lambda row: ('작업량당' not in row['label'],'비중' in row['label']))
    else:
        traffic = work['traffic']
        if 'emissions' in work:
            e = work['emissions']
            species = work['species']
            fact = 'AP-42 건조 포장도로 참고식 · 사용자 제시 시나리오'
            if mode=='decompose':
                add('노면 실트부하 변화 기여',work['clean'],'kg',f"[({n(e['00'])} − {n(e['10'])}) + ({n(e['01'])} − {n(e['11'])})] ÷ 2",fact,relation='≈')
                add('교통량·차군 변화 기여',work['traffic_effect'],'kg',f"[({n(e['00'])} − {n(e['01'])}) + ({n(e['10'])} − {n(e['11'])})] ÷ 2",fact,relation='≈')
                add(species+' 전체 감축',-work['change'],'kg',f"{n(e['00'])} − {n(e['11'])}",fact,relation='≈')
            else:
                add('대상 차로 '+species+' 배출 차이 · 변경 − 기준',work['change'],'kg',f"{n(e['11'])} − {n(e['00'])}",fact,relation='≈')
            for i,sl_label in enumerate(('기준 실트','변경 실트')):
                for j,tr_label in enumerate(('기준 교통','변경 교통')):
                    if mode=='lane' and i!=j:
                        continue
                    length = traffic['before' if j==0 else 'after']['vkt']
                    expr = f"{n(work['k'])} × {n(work['silt'][i])}^{n(work['sl_exp'])} × {n(work['weights'][j])}^{n(work['w_exp'])} × {n(length)} ÷ 1,000"
                    add(sl_label+' · '+tr_label,e[f'{i}{j}'],'kg',expr if length else '차량 주행량 0 대·km',fact,relation='≈' if length else '=')
        if mode=='lane':
            if len(traffic)==2:
                a,b = (traffic[side]['heavy'] for side in ('before','after'))
                add('대상 차로 화물차 통과 차이',b-a,'대',f'{n(b)} − {n(a)}')
            for side,label in (('before','기준'),('after','변경')):
                part = traffic.get(side,{})
                if 'weight' in part:
                    add(label+' 차로 차군 평균중량',part['weight'],'톤',f"({n(part['light'])} × {n(fields['light_weight'])} + {n(part['heavy'])} × {n(fields['heavy_weight'])}) ÷ {n(part['count'])}",relation='≈')
                if 'vkt' in part:
                    add(label+' 차로 교통 주행량',part['vkt'],'대·km',f"{n(fields['length'])} × {n(part['count'])}")
    return rows


def build(fields,question,*,paved_reference=None,include_paved_reference=True):
    from clicomap.assistant.conversation_models import _envelope, _input, _metric

    mode = fields['mode']
    work,paved_reference = assess_with_paved_reference(assess,fields,paved_reference)
    rows = _rows(fields,work)
    tables = {}
    sources = [ARTR,NODES]
    inputs = [_input('대상 지역',fields['place']['name'])] if 'place' in fields else []
    for key in MODE_KEYS[mode]:
        if key in fields:
            label,unit = SPECS[key]
            inputs.append(_input(label,fields[key],unit,'사용자 제시 입력'))
    if mode=='alignment':
        if fields.get('axis'):
            inputs.append(_input('공간 매칭 확인',COMMON_AXIS,basis='사용자 확인'))
        for key,label in ALIGNMENT.items():
            if key in fields:
                inputs.append(_input(label,'–'.join(n(x) for x in fields[key]),'m','사용자 제시 거리표'))
    if mode=='compare':
        for key,label in DATE_FIELDS.items():
            if days:=fields.get(key):
                inputs.append(_input(label,', '.join(days),basis='사용자 제시 관측일'))
        if 'dates' in work:
            tables['날짜 대조'] = [{'도로':CORRIDORS[side],'공통 날짜':', '.join(work['dates']) or '없음',
                                  '해당 도로에만 있는 날짜':', '.join(extra) or '없음'} for side,extra in work['unmatched'].items()]
        for side,label in CORRIDORS.items():
            if fields.get(side+'_all_lanes'):
                inputs.append(_input(label+' 청소 범위','해당 방향 전체 차로',basis='사용자 확인'))
    if 'emissions' in work:
        sources.append(EPA)
        inputs.append(_input(work['species']+' 입경 계수 k',work['k'],'g/VKT','미국 EPA AP-42 공개 참고식',EPA['url']))
        for side,label,weight in zip(('before','after'),('기준','변경'),work['weights'],strict=True):
            if work['traffic'][side]['vkt']:
                inputs.append(_input(label+' 전체 차군 평균중량 환산',weight,'short ton','전체 차군 톤 × 1,000 ÷ 907.18474'))
        if fields.get('same_silt'):
            inputs.append(_input('변경 실트부하',work['silt'][1],'g/m²','사용자 선택 · 기준과 같은 값'))
    elif fields.get('ap42'):
        sources.append(EPA)
    tables['공개 근거'] = [{'자료':ref['title'],'주소':ref['url']} for ref in sources]
    if rows:
        tables['계산 과정'] = [{'결과':row['label'],'숫자 대입':row['equation'],'근거':row['basis']} for row in rows]
    limits = ['안산 공개 ARTR은 운영구간 단위 표본입니다. 차로별 차종, 청소 경로 및 표준노드링크와의 대응은 확인한 현장 자료가 필요합니다.']
    if mode=='compare':
        limits.append('작업량은 같은 길이를 청소하는 차로들에 적용합니다. 작업량당 감축에는 공통 날짜에 해당하는 질량과 청소 횟수만 입력합니다. 농도와 수거량에는 이 단위를 적용하지 않습니다.')
    if mode=='alignment':
        limits.append('위치가 일부 겹쳐도 센서의 차종·교통량이 다른 구간을 대표한다고 가정하지 않습니다. 합류·진출입 및 방향의 동일성을 확인해야 합니다.')
    if mode in ('lane','decompose'):
        limits.append('참고식은 건조 포장도로의 재비산 질량을 추정합니다. 속도는 적용 범위를 확인하는 데 쓰며 식의 독립 변수로 곱하지 않습니다. 차량 자체 배출·농도·건강편익은 별도입니다.')
        limits.append('대상 차로 결과는 차로 단위로 전용한 시나리오입니다. 차로 간 이동거리·표면 상태·교통 변화와 산단 도로 전체 영향은 해당 자료가 추가로 필요합니다.' if mode=='lane'
                      else '기여분은 모형의 두 변수군과 상호작용을 반씩 배분한 값입니다. 청소 이외 이유로 실트부하가 달라진 경우 청소의 인과 효과로 해석하지 않습니다.')
    note = METHODS[mode]
    lead = ' · '.join(f"{row['label']} {n(row['value'])} {row['unit']}" for row in rows[:3])
    summary = f'{lead}. {note}' if lead else note
    source_snapshot={'sources':sources}
    if paved_reference is not None and include_paved_reference:
        source_snapshot['paved_reference']=paved_reference
    return _envelope(KIND,TITLES[mode],summary,[_metric(row['label'],row['value'],row['unit'],row['basis']) for row in rows],[],inputs,
                     dict(work=work,steps=rows,method=note,scope_pending=not rows,source_snapshot=source_snapshot),
                     [note,*limits],adapter_request=dict(fields=fields,question=question),tables=tables)


def validate_result(result):
    reference=result['document']['source_snapshot'].get('paved_reference')
    if result!=build(**result['adapter_request'],paved_reference=reference,include_paved_reference=reference is not None):
        raise ValueError('도로 구간의 적용 자료와 계산 기록이 일치하지 않습니다.')
    return result


def columns(result):
    fields = result['adapter_request']['fields']
    doc = result['document']
    row = EquationValue
    inputs = [row(i['label'],f"{n(i['value']) if type(i['value']) in (int,float) else i['value']} {i['unit']}".strip()) for i in result['inputs']]
    steps = [row(item['label'],item['equation']) for item in doc['steps']]
    outputs = [row(item['label'],f"{n(item['value'])} {item['unit']}") for item in result['metrics']]
    return (inputs or [row('검토 대상',result['title'])], steps or [row('검토 기준',doc['method'])],
            outputs or [row('다음 확인',missing(fields,doc['work'])[1] or doc['method'])])


def summary_columns(result,record):
    fields = result['adapter_request']['fields']
    work = result['document']['work']
    inputs,steps,outputs = record
    if fields['mode']=='compare':
        concise = [row for row in inputs if row.label in ('대상 지역',SPECS['passes'][0])]
        for side,label in CORRIDORS.items():
            if road:=work['roads'].get(side):
                value = f"길이 {n(fields[side+'_length'])} km · 전체 {n(fields[side+'_lanes'])}차로 · 청소 {n(road['lanes'])}차로"
                if 'intensity' in road:
                    value += f" · 직접 감축 {n(fields[side+'_mass'])} kg"
                concise.append(EquationValue(label,value))
        if 'dates' in work:
            days = work['dates']
            concise.append(EquationValue('공통 관측일',', '.join(days[:3])+(' 외' if len(days)>3 else '') if days else '일치하는 날짜 없음'))
        if work['roads']:
            inputs = concise
        steps = [row for row in steps if '비중' not in row.label] or steps
        outputs = [row for row in outputs if '비중' not in row.label] or outputs
    if 'emissions' in work:
        concise = [row for row in inputs if row.label in ('대상 지역',work['species']+' 입경 계수 k')]
        for j,(side,label) in enumerate((('before','기준'),('after','변경'))):
            t = work['traffic'][side]
            weight = f" · {n(work['weights'][j])} short ton" if t['vkt'] else ''
            value = f"실트 {n(work['silt'][j])} g/m²{weight} · {n(t['vkt'])} 대·km"
            if 'heavy' in t:
                value += f" · 화물 {n(t['heavy'])}대"
            concise.append(EquationValue(label+' 적용값',value))
        inputs = concise
        steps = steps[:4] if fields['mode']=='decompose' else steps[:3]
        outputs = outputs[:3]
    return inputs,steps,outputs
