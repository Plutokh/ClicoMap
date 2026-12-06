"""Render the same replacement and emissions ledger in analysis and model proof."""

from clicomap.planning.carbon_replacement import INPUTS, KIND, REFERENCE_WON, assess
from clicomap.planning.documents import fingerprint
from .shore_cost_boundary import format_value as n
from .worked_model import EquationValue


TITLE='도장시설 활성탄 교체·VOC 감축 비교'
METHOD='설치 이후 실제 교체 시점에 비용을 반영합니다. 기간별 도료 함유량과 공기방출·포집·제거를 순서대로 적용합니다.'
WEIGHTING='대표 기간별 활성탄 입구 VOC 질량과 제거율로 가중평균합니다. 신품이나 연말 한 시점의 효율만으로 연간 효율을 정할 수 없습니다.'
BALANCE='도료 내 VOC × 공기방출분율 → 방지 전 공기 VOC. 그중 포집한 기체에 장치 제거율을 곱합니다. 방지 전 VOC에서 제거한 양을 한 번만 뺍니다.'
SOURCES=[
    dict(title='미국 EPA · 활성탄 흡착 장치 비용 및 성능 매뉴얼',url='https://www.epa.gov/sites/default/files/2018-10/documents/final_carbonadsorberschapter_7thedition.pdf'),
    dict(title='김포시의회 · 2024년 6월 7일 감사 회의록의 액체 도장업체 사례',url='https://www.gimpocouncil.go.kr/cnts/mnt/mntsViewer.php?schSn=3317'),
]


def _row(label,value,unit,applied,formula,basis):
    return dict(label=label,value=value,unit=unit,applied=applied,
                expression=f'{formula} = {n(value)} {unit}',basis=basis)


def _cost_rows(fields, work):
    proof=[]
    timeline=[]
    source='사용자 입력' if 'replacement' in fields else '김포시의회 비교 사례 · 약 150만원/회' if fields.get('cost_reference') else '교체비 미입력'
    for side,plan in work.get('plans',{}).items():
        name=side.upper()+'안'
        changes=plan['changes']
        dates=', '.join(f'{m}개월차' for m in changes) or '없음'
        cycle=plan['cycle']
        months,delay=work['months'],work['delay']
        first=f"{plan['first']}개월차" if plan['first'] else '평가 기간 이후'
        proof.append(_row(f'{name} 평가 기간 내 교체',len(changes),'회',
                         f'평가 {months}개월 · 설치 {first} · 주기 {cycle}개월',
                         f'⌊max(0, {months} − {delay} − 1) ÷ {cycle}⌋',f'교체 시점 {dates}'))
        if (cost:=plan['replacement_cost']) is not None and work['price'] is not None:
            proof.append(_row(f'{name} 교체비',cost,'원',f"교체 {len(changes)}회 · {n(work['price'])}원/회 · {source}",
                             f"{len(changes)} × {n(work['price'])}",source))
        if plan['first'] and all(plan[k] is not None for k in ('replacement_cost','initial_cost','fixed_cost')):
            a,b,c=(plan[k] for k in ('replacement_cost','initial_cost','fixed_cost'))
            proof.append(_row(f'{name} 입력 비용 합계',a+b+c,'원',f'교체 {n(a)}원 · 초기 충전 {n(b)}원 · 월 운영 합계 {n(c)}원',
                             f'{n(a)} + {n(b)} + {n(c)}','입력한 세 비용만 합산'))
        timeline.extend({'대안':name,'개월차':month['month'],'상태':month['event'],'교체비(원)':month['replacement'],
                         '초기 충전비(원)':month['initial'],'고정 운영비(원)':month['monthly']} for month in plan['schedule'])
    return proof,timeline


def _effect_rows(fields,work):
    if 'efficiency' in work:
        periods=work['periods']
        applied=' · '.join(f'{n(mass)}kg × {n(rate)}%' for mass,rate in periods)
        products=' + '.join(f'({n(mass)} × {n(rate)} ÷ 100)' for mass,rate in periods)
        return [_row('유입 질량 가중 제거율',work['efficiency'],'%',applied,
                     f"({products}) ÷ {n(work['intake'])} × 100",'사용자가 제공한 기간별 입구 질량과 제거율')]
    if not work:
        return []
    rel=n(fields['release'])
    gross=n(work['generated'])
    basis='도료 함유량과 사용자 방출분율'
    proof=[_row('방지 전 공기 VOC',work['generated'],'kg',f"도료 내 VOC {n(work['total'])}kg · 방출 {rel}%",
                f"{n(work['total'])} × {rel} ÷ 100",basis)]
    if 'ideal' in work:
        cap,eta=n(fields['capture']),n(fields['efficiency'])
        proof.append(_row('정상 조건 제거량',work['ideal'],'kg',f'방지 전 {gross}kg · 포집 {cap}% · 장치 제거 {eta}%',
                          f'{gross} × {cap} ÷ 100 × {eta} ÷ 100','평가 기간 정상 가동의 비교값'))
    if 'loss' in work and fields['mode']=='saturation':
        sat=n(work['saturated_mass']); es=n(fields.get('saturated_efficiency',0))
        mass_basis='사용자 지정 포화 기간 질량'
        if 'saturated_mass' not in fields and fields.get('even_activity'):
            sat=f"({n(work['total'])} × {fields['saturated_days']} ÷ {fields['days']})"
            mass_basis='사용자 동의 · 가동일마다 같은 VOC량 가정'
        proof.append(_row('포화로 잃은 감축량',work['loss'],'kg',f'포화 도료 VOC {sat}kg · 방출 {rel}% · 포집 {cap}% · 장치 {eta}→{es}%',
                          f'{sat} × {rel} ÷ 100 × {cap} ÷ 100 × ({eta} − {es}) ÷ 100',mass_basis))
        proof.append(_row('포화를 반영한 제거량',work['removed'],'kg',f"정상 {n(work['ideal'])}kg · 손실 {n(work['loss'])}kg",
                          f"{n(work['ideal'])} − {n(work['loss'])}",'평가 기간 정상 제거에서 포화 손실 제외'))
        outlet,removed=work['outlet'],work['removed']
    elif 'ideal' in work:
        outlet,removed=work['ideal_outlet'],work['ideal']
    else:
        return proof
    label='포화 없는 비교의 대기 방출량' if fields['mode']=='saturation' and 'loss' not in work else '대기 방출량'
    proof.append(_row(label,outlet,'kg',f'방지 전 {gross}kg · 제거 {n(removed)}kg',
                      f'{gross} − {n(removed)}','포집되지 않은 배출과 장치 통과분 포함'))
    return proof


def build(fields,question,pending):
    from clicomap.assistant.conversation_models import _envelope, _input, _metric

    work=assess(fields)
    mode=fields['mode']
    if mode=='cost':
        proof,timeline=_cost_rows(fields,work)
        metrics=[r for r in proof if r['label'].endswith(('교체비','입력 비용 합계'))]
        if not metrics:
            metrics=proof
        summary='평가 기간 안에 도래한 교체만 집계합니다. 초기 여재 충전비와 월 고정비는 따로 표시합니다.'
        if fields.get('cost_reference') and 'replacement' not in fields:
            summary+=' 교체비는 김포 도장업체의 회의록 참고값을 적용했습니다.'
        tables={'월별 교체·비용':timeline} if timeline else {}
    else:
        proof=_effect_rows(fields,work)
        metrics=[r for r in proof if len(proof)<5 or r['label'] in ('포화로 잃은 감축량','포화를 반영한 제거량','대기 방출량')]
        summary=WEIGHTING if mode=='efficiency' else BALANCE
        tables={}
    if metrics:
        summary=' · '.join(f"{r['label']} {n(r['value'])}{r['unit']}" for r in metrics)+'. '+summary
    inputs=[_input(INPUTS[k][0],fields[k],INPUTS[k][1],'사용자 입력') for k in INPUTS if k in fields]
    if 'place' in fields:
        inputs.insert(0,_input('검토 지역',fields['place'],'','사용자 입력'))
    if mode=='cost' and 'months' not in fields:
        inputs.append(_input('평가 기간',12,'개월','첫해 비교 기본값'))
    if mode=='cost' and fields.get('cost_reference') and 'replacement' not in fields:
        inputs.append(_input('1회 교체비',REFERENCE_WON,'원','김포 도장업체 사례 · 현장 단가 확인 필요',source=SOURCES[1]['url']))
    if fields.get('even_activity') and 'saturated_mass' not in fields:
        inputs.append(_input('포화 기간 질량 배분','가동일마다 같은 양','','사용자 시나리오'))
    for i,(mass,rate) in enumerate(fields.get('periods',()),1):
        inputs.extend((_input(f'구간 {i} 장치 유입량',mass,'kg','사용자 제공'),_input(f'구간 {i} 제거율',rate,'%','사용자 제공')))
    if proof:
        tables={'계산 결과':[{'항목':r['label'],'값':r['value'],'단위':r['unit'],'근거':r['basis']} for r in proof],**tables}
    rows=[_metric(r['label'],r['value'],r['unit'],r['basis']) for r in metrics[:4]]
    limits=['평가한 장치와 공정 경계의 VOC 질량입니다. 현장 규제 준수 여부와 대기농도는 별도 평가가 필요합니다.',
            '김포시의회에 소개된 약 150만원은 선택하는 참고값입니다. 울산 설치·교체 계약과 실제 운영비는 현장 자료가 필요합니다.',
            '교체 시점은 설치 후 경과 개월을 기준으로 합니다. 초기 충전과 정기 교체의 결제 범위를 확인합니다.']
    document=dict(work=work,method=METHOD,preferred=proof,pending=pending,scope_pending=not proof,source_snapshot=dict(sources=SOURCES))
    return _envelope(KIND,TITLE,summary,rows,proof,inputs,document,limits,
                     adapter_request=dict(fields=fields,question=question,pending=pending),tables=tables)


def validate_result(result):
    if fingerprint({k:v for k,v in result.items() if k!='seal'})!=result['seal'] or build(**result['adapter_request'])!=result:
        raise ValueError('활성탄 계산 기록과 입력을 다시 대조해 주세요.')
    return result


def columns(result):
    doc=result['document']
    if proof:=doc['preferred']:
        def shown(r):
            return f"{n(r['value'])} {r['unit']}"
        return tuple([EquationValue(r['label'],get(r),shown(r)) for r in proof] for get in (
            lambda r:r['applied'],lambda r:r['expression'],shown))
    return ([EquationValue('검토 범위',result['title'])],[EquationValue('계산 절차',doc['method'])],
            [EquationValue('다음 확인',doc['pending'] or result['summary'])])
