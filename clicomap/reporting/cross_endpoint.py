"""Seal separately labelled outcome comparisons and their budget arithmetic."""

from copy import deepcopy

from clicomap.planning.cross_endpoint import BASE_LABELS, FOCUSES, POLICIES, PLAN_LABELS, SCOPES, evaluate, field_spec
from clicomap.planning.documents import fingerprint


KIND='cross_endpoint'
TITLE='노면 청소와 저공해차 지원 비교'
METHOD='공통 기간의 지출을 현재가치로 맞추고 직접 배출량·주민 노출·화폐 편익을 각각 표시합니다.'
SOURCES=(
    dict(title='KDI 공공투자관리센터 · 공통 기준의 비용과 할인',url='https://pimac.kdi.re.kr/study/study_view.jsp?pub_no=2355'),
    dict(title='WHO · 대기오염 인구 노출 평가 방법',url='https://www.who.int/publications/i/item/9789240073494'),
    dict(title='미국 EPA · 농도, 인구 기반 건강편익 산정 경계',url='https://www.epa.gov/benmap/how-benmap-ce-estimates-health-and-economic-effects-air-pollution'),
)
LIMITS=[
    '지자체 부담, 전체 공공 부담, 사업 전체 지출 중 선택한 범위를 적용합니다. 연간 지출은 매년 말 같은 실질 금액으로 둡니다.',
    '직접 배출의 연간 입력을 기간 내 동일하다고 가정합니다. 노출은 해당 물질의 연평균 농도 변화가 입력 인구와 기간에 동일하게 적용되는 시나리오 값입니다.',
    '직접 배출 질량, 인구·기간을 곱한 노출 및 화폐 편익은 서로 다른 지표입니다. 순위는 같은 물질 및 평가 경계가 확인된 단가에 한정합니다.',
    '시 전체로 표시해도 계산에 쓰인 것은 사용자가 입력한 시나리오입니다. 구별 측정값, 대기화학이나 다른 도시의 효과계수를 합산·이전하지 않습니다.',
    '입력한 화폐 편익은 입력의 출처를 별도로 확인해야 합니다. 자료 미확보와 명시적으로 입력한 0원을 구분합니다.',
]


def shown(value,digits=0):
    if value is None:
        return '자료 미확보'
    return f'{value:,.{digits}f}'.rstrip('0').rstrip('.') if digits else f'{value:,.0f}'


def unit_for(row,focus):
    if focus=='mass':
        return f"kg {row['values'].get('mass_species','')}".strip()
    return f"명·µg/m³·년 {row['values'].get('exposure_species','')}".strip()


def build(fields,question,pending=None,*,work=None):
    work=evaluate(fields) if work is None else work
    area=fields.get('region_name','')
    scope=SCOPES.get(fields.get('scope'),'비용 부담 범위 확인 중')
    inputs,metrics,budget,outcomes,benefits,timeline=[],[],[],[],[],[]
    if area:
        inputs.append(dict(label='평가 지역',value=area,unit='',basis='사용자 시나리오 지역',source='대화'))
    if 'scope' in fields:
        inputs.append(dict(label='비용 부담 범위',value=scope,unit='',basis='사용자가 선택한 비용 관점',source='대화'))
    for key,value in fields.items():
        policy,_,item=key.partition('_')
        if key in BASE_LABELS or policy in POLICIES and item in PLAN_LABELS:
            title,unit=field_spec(key)
            inputs.append(dict(label=title,value=value,unit=unit,basis='사용자 비교 조건',source='대화'))
    for row in work['rows'].values():
        name,vals,cost=(row[key] for key in ('title','values','cost'))
        value=cost['value'] if cost else None
        basis='직접 입력 현재가치' if cost and cost['method']=='direct' else '초기·연간 지출 할인' if cost else '비용 자료 미확보'
        budget.append({'정책':name,'초기(원)':vals.get('initial'),'연간(원)':vals.get('annual'),'비용 현재가치(원)':value,'산정 방식':basis})
        if cost:
            metrics.append(dict(label=name+' 비용 현재가치',value=value,unit='원',basis=scope))
            timeline.extend({'정책':name,'연도':item['year'],'지출(원)':item['cost_krw'],
                             '할인 요인':(1+fields['discount']/100)**-item['year'],'현재가치(원)':-item['present_net_krw']}
                            for item in cost.get('rows',()))
        for kind in ('mass','exposure'):
            amount,ratio=row['metrics'][kind],row['ratios'][kind]
            unit=unit_for(row,kind)
            outcomes.append({'정책':name,'지표':FOCUSES[kind],'성과':amount,'성과 단위':unit,'비용 ÷ 성과':ratio,
                             '단가 단위':'원 / '+unit if ratio is not None else None})
            if amount is not None:
                metrics.append(dict(label=name+' '+FOCUSES[kind],value=amount,unit=unit,basis='입력 가정과 비교 기간'))
            if ratio is not None:
                metrics.append(dict(label=name+' '+FOCUSES[kind]+' 단가',value=ratio,unit='원 / '+unit,basis='각 정책 비용 현재가치 ÷ 자체 성과'))
        benefits.append({'정책':name,'편익 현재가치(원)':row['benefit'],
                         '근거':'사용자 입력 · 평가 근거 별도 확인' if row['benefit'] is not None else '자료 미확보'})
        if row['benefit'] is not None:
            metrics.append(dict(label=name+' 입력 편익 현재가치',value=row['benefit'],unit='원',basis='사용자 입력'))
    text=[]
    for row in budget:
        if row['비용 현재가치(원)'] is not None:
            text.append(f"{row['정책']} **{shown(row['비용 현재가치(원)'])}원**")
    summary=('비용 현재가치 · '+' · '.join(text)) if text else '같은 기간의 비용과 성과 자료를 확인합니다.'
    if work['focus']!='cost':
        summary+='\n\n'+work['condition']
        if work['order'] in POLICIES:
            summary+=f" {POLICIES[work['order']]}의 입력 기준 단가가 더 낮습니다."
        elif work['order']=='equal':
            summary+=' 두 정책의 입력 기준 단가가 같습니다.'
    tables={'공통 기준의 비용':budget,'지표별 성과와 단가':outcomes,'화폐 편익의 확인 상태':benefits}
    if timeline:
        tables['연도별 할인 원장']=timeline
    doc=dict(version='cross-endpoint-v1',method=METHOD,comparison=work,source_snapshot={'sources':list(SOURCES)})
    result=dict(kind=KIND,title=TITLE,summary=summary,metrics=metrics,inputs=inputs,tables=tables,rows=[],limitations=LIMITS,
                document=doc,adapter_request=dict(fields=deepcopy(fields),question=question,pending=pending))
    result['seal']=fingerprint(result)
    return result


def validate_result(result):
    request=result['adapter_request']
    if build(request['fields'],request['question'],request['pending'])!=result:
        raise ValueError('공통 비용·성과 비교와 저장된 기록이 일치하지 않습니다.')
