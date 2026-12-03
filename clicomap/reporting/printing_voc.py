"""Present the comparative printing ledger without mixing inputs and air observations."""

from clicomap.planning.documents import fingerprint
from clicomap.planning.printing_voc import KIND, MATERIALS, SIDES, assess, label
from .shore_cost_boundary import format_value
from .voc import display as n
from .worked_model import EquationValue


METHOD='잉크와 장비 세정제의 투입량·VOC 함유율을 각각 곱합니다. 재료별 공기방출은 입력 분율로 계산하고, 측정값은 같은 기간·공정의 별도 원장으로 대조합니다.'
EVIDENCE='제품 성분표의 함유율과 사용 장부로 투입 VOC를 계산합니다. 농도·배출가스 유량·가동시간을 맞춘 공기 방출 실측은 같은 기간과 배출 경계의 대조에 씁니다.'
SOURCES=[
    dict(title='미국 EPA EIIP · 인쇄공정의 잉크·세정제 배출 산정 및 실측 자료',url='https://www.epa.gov/sites/default/files/2015-08/documents/ii15_may2002.pdf'),
    dict(title='서울연구원 · 공공인쇄 친환경 잉크 도입 사례',url='https://si.re.kr/bbs/view.do?key=2024100039&pstSn=2602040006'),
]


def _row(name,value,operands,formula,basis):
    return dict(label=name,value=value,unit='kg',inputs=operands,expression=f'{formula} = {format_value(value)} kg',basis=basis)


def _content_formula(d):
    amount=n(d['quantity'])
    if d['derived_delta'] is not None:
        sign='+' if d['derived_delta']>=0 else '−'
        amount=f"({n(d['baseline_quantity'])} {sign} {n(abs(d['derived_delta']))})"
    if d['unit']!=d['aligned_unit']:
        op='×' if d['unit']=='L' else '÷'
        amount=f"({amount} {op} {n(d['density'])})"
    return f"{amount} × {n(d['content'])} ÷ {1000 if d['content_unit']=='g/L' else 100}"


def _basis_text(side,d):
    quantity=f"{n(d['quantity'])}{d['unit']}"
    if d['unit']!=d['aligned_unit']:
        quantity+=f" · 밀도 {n(d['density'])}kg/L"
    if d['derived_delta'] is not None:
        quantity+=f" (기준 {d['derived_delta']:+g}{d['unit']})"
    return f"{SIDES[side]} {quantity} × {n(d['content'])}{d['content_unit']}"


def _calculations(work):
    groups={k:[] for k in ('contained_voc_change_kg','air_voc_change_kg','observed_change')}
    names=('함유 VOC 순감축','조건부 방출 순감축','실측 방출 차이')
    for k,d in work['materials'].items():
        b=d['balance']
        if (v:=b['contained_voc_change_kg']) is not None:
            sides=[d['raw'][s] for s in SIDES]
            groups['contained_voc_change_kg'].append(_row(
                f'{MATERIALS[k]} {names[0]}',v,' · '.join(_basis_text(s,x) for s,x in d['raw'].items()),
                ' − '.join('('+_content_formula(x)+')' for x in sides),'사용량과 함유량의 기준−대안'))
        if (v:=b['air_voc_change_kg']) is not None:
            amounts=[b[s]['contained_voc_kg'] for s in SIDES]
            fraction=[b[s]['input_snapshot']['airborne_pct'] for s in SIDES]
            groups['air_voc_change_kg'].append(_row(
                f'{MATERIALS[k]} {names[1]}',v,' · '.join(f'{SIDES[s]} {n(m)}kg × {n(f)}%' for s,m,f in zip(SIDES,amounts,fraction)),
                ' − '.join(f'({n(m)} × {n(f)} ÷ 100)' for m,f in zip(amounts,fraction)),'입력한 공기방출분율의 조건부 변화'))
        if (v:=d['observed_change']) is not None and not d['conflict']:
            base,policy=(d['observed'][s] for s in SIDES)
            groups['observed_change'].append(_row(f'{MATERIALS[k]} {names[2]}',v,
                f'기준 {n(base)}kg · 대안 {n(policy)}kg',f'{n(base)} − {n(policy)}','사용자 제공 · 같은 기간·공정 관측의 전후 차이'))
    for (key,rows),name in zip(groups.items(),names):
        if len(rows)==len(MATERIALS) and (v:=work['total'][key]) is not None:
            groups[key].append(_row('합계 '+name,v,'잉크 + 세정제의 같은 경계',
                                    ' + '.join(f"({n(r['value'])})" if r['value']<0 else n(r['value']) for r in rows),
                                    '사용 범위가 겹치지 않는 두 재료의 합'))
    return groups


def _displayed(groups,fields):
    if groups['observed_change'] and fields.get('request_observed'):
        return groups['observed_change']+groups['air_voc_change_kg']
    return groups['contained_voc_change_kg']+groups['air_voc_change_kg'] or groups['observed_change']


def build(fields,question,pending,reference=None):
    from clicomap.assistant.conversation_models import _envelope, _input, _metric

    work=assess(fields)
    groups=_calculations(work)
    displayed=_displayed(groups,fields)
    selected=[]
    for group in groups.values():
        if group and group[0] in displayed:
            selected+=([group[-1]] if group[-1]['label'].startswith('합계') else group)
    if fields.get('mode')=='evidence':
        summary=EVIDENCE
    elif selected:
        summary=' · '.join(f"{r['label'].replace(' 순감축','량').replace('실측 방출 차이','실측 방출량')} {n(abs(r['value']))}kg "
                            f"{'감소' if r['value']>0 else '증가' if r['value']<0 else '변화 없음'}" for r in selected)
    else:
        summary='잉크와 세정제의 기준·대안 사용량과 VOC 함유량을 두 행으로 구분합니다.'
    if reference:
        summary+=f" 서울 {reference['year']}년 공개 사례의 추정 감축량은 {n(reference['reported_change_kg_per_year'])}kg/년입니다. 대상 지역 계산과 별도로 표시했습니다."
    elif fields.get('source_reference'):
        summary+=' 저장된 서울 공개 사례 원장을 불러오지 못했습니다.'
    if not groups['air_voc_change_kg'] and groups['contained_voc_change_kg'] and not groups['observed_change']:
        summary+=' 공기방출량 비교에는 각 재료의 공기방출분율이나 동일 경계의 측정값이 필요합니다.'
    if any(d['conflict'] for d in work['materials'].values()):
        summary+=' 측정 방출량이 계산한 투입 VOC보다 큰 항목이 있어 기간·단위·공정 경계를 확인해 주세요.'
    parameters=[]
    for key in ('place','printing_site_count','period'):
        if key in fields:
            parameters.append(_input({'place':'대상 지역','printing_site_count':'검토 사업장 수','period':'자료 기간'}[key],
                                     fields[key],'곳' if key=='printing_site_count' else '','사용자 지정'))
    for key,value in sorted(fields.items()):
        if not key.startswith(tuple(MATERIALS)) or key.endswith('_unit'):
            continue
        if key.endswith('_delta'):
            material=key.split('_')[0]
            parameters.append(_input(MATERIALS[material]+' 대안 사용량 증감',value,fields[key+'_unit'],'대안=기준+입력한 증감'))
            continue
        field=key.split('_',2)[2]
        unit=fields.get(key+'_unit',{'density':'kg/L','airborne':'%','observed':'kg'}.get(field,''))
        parameters.append(_input(label(key),value,unit,'사용자 제공 관측' if field=='observed' else '사용자 시나리오 입력'))
    summary_rows=[]
    material_rows=[]
    observed_rows=[]
    for key,item in work['materials'].items():
        b=item['balance']
        values={}
        for side,raw in item['raw'].items():
            quantity=n(raw['quantity'])+raw['unit'] if raw['quantity'] is not None else '사용량 필요'
            content=n(raw['content'])+raw['content_unit'] if raw['content'] is not None else '함유량 필요'
            values[SIDES[side]]=f'{quantity} · {content}'
        material_rows.append({'재료':MATERIALS[key],**values})
        summary_rows.append({'재료':MATERIALS[key],'기준 함유(kg)':b['base']['contained_voc_kg'],'대안 함유(kg)':b['policy']['contained_voc_kg'],
            '함유 순감축(kg)':b['contained_voc_change_kg'],'기준 방출 추정(kg)':b['base']['conditional_air_voc_kg'],
            '대안 방출 추정(kg)':b['policy']['conditional_air_voc_kg'],'방출 순감축(kg)':b['air_voc_change_kg']})
        observed_rows.append({'재료':MATERIALS[key],'기준 실측(kg)':item['observed']['base'],'대안 실측(kg)':item['observed']['policy'],
            '동일 조건 차이(kg)':item['observed_change'] if not item['conflict'] else None,
            '자료 확인':'측정 범위 확인' if item['conflict'] else '사용자 제공 원장'})
    tables={'재료별 기준과 대안':material_rows,'잉크·세정제 비교':summary_rows}
    if fields.get('mode')=='evidence' or any(any(v is not None for v in i['observed'].values()) for i in work['materials'].values()):
        tables['공기 방출 관측 대조']=observed_rows
    if reference:
        p=reference['parameters']
        tables['서울 공개 인쇄 산정']=[{'연도':reference['year'],'대용 사용량(kg/년)':p['quantity'],
            '적용 비중(%)':p['share_pct'],'기준 함유율(%)':p['base_content_mass_pct'],'대안 함유율(%)':p['policy_content_mass_pct'],
            '공개 감축 추정(kg/년)':reference['reported_change_kg_per_year'],'자료 범위':reference['activity_basis'],
            '출처 위치':reference['locator']}]
    if selected:
        tables['확인한 변화의 합계와 기여분']=[{'항목':r['label'],'변화(kg)':r['value'],'기준':r['basis']} for r in displayed]
    formulas=[r for group in groups.values() for r in group]
    metrics=[_metric(x['label'],x['value'],x['unit'],x['basis']) for x in selected[:4]]
    limits=[
        '감축량은 기준−대안입니다. 양수는 감소, 음수는 증가입니다. 사업장 수는 범위 표기이며 입력한 합계 사용량에 곱하지 않습니다.',
        '재료별 사용량은 같은 집계 기간과 제품 상태의 장부를 사용합니다. 인쇄물에 남은 VOC, 폐용제 반출, 포집·방지는 방출분율의 근거에서 확인합니다.',
        '실측은 같은 기간·배출 경계에서 대조합니다. 대기 농도·건강영향과 정책의 인과효과는 별도 평가가 필요합니다.',
        '서울 공개 사례에는 다른 업체의 대용 활동량이 쓰였습니다. 해당 사례의 사용량·함유율은 별도 조회 자료로 표시합니다.',
    ]
    document=dict(work=work,method=METHOD,scope_pending=not displayed,preferred=displayed,pending=pending,
                  source_snapshot=dict(sources=SOURCES))
    return _envelope(KIND,'인쇄 잉크·세정제 VOC 비교',summary,metrics,formulas,parameters,document,limits,
                     adapter_request=dict(fields=fields,question=question,pending=pending,reference=reference),tables=tables)


def validate_result(result):
    if fingerprint({k:v for k,v in result.items() if k!='seal'})!=result['seal'] or build(**result['adapter_request'])!=result:
        raise ValueError('인쇄 재료 입력과 저장한 결과가 일치하지 않습니다.')
    return result


def columns(result):
    doc=result['document']
    if rows:=doc['preferred']:
        return tuple([EquationValue(r['label'],value(r),f"{format_value(r['value'])} kg") for r in rows] for value in (
            lambda r:r['inputs'],lambda r:r['expression'],lambda r:f"{format_value(r['value'])} kg"))
    return [EquationValue('검토 범위',result['title'])],[EquationValue('계산 절차',doc['method'])],[
        EquationValue('다음 확인',doc['pending'] or result['summary'])]
