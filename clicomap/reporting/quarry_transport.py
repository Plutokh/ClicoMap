"""Expose source-labelled quarry inputs and their number-for-number calculation record."""

from decimal import Decimal

from clicomap.data_access.road_dust import assess_with_paved_reference
from clicomap.planning.quarry_transport import (
    CITY, DISTANCE, KG_PER_SHORT_TON, KICT, LB_PER_VMT_TO_G_PER_VKT, OBSERVATION,
    PASS_COUNT, PAVED, SILT_CHOICES, SPECS, UNPAVED, assess,
)

from .shore_cost_boundary import format_value as n
from .worked_model import EquationValue


KIND = 'quarry_transport'
TITLE = '채석장 운반로 전동화·포장 비교'
GUIDE = {
    'compare':'전기안의 배기관과 노면 재비산 변화, 포장안의 재비산 저감을 같은 사유지 운반 범위에서 비교합니다.',
    'weight':'같은 흙길에서 중량이 변하면 재비산 계수가 중량의 0.45제곱에 따라 바뀝니다. 주행량 변화는 별도로 적용합니다.',
    'traffic':'공공도로 센서는 주변 도로 참고입니다. 사유지 내부 주행량은 차량별 GPS, 계근·게이트 기록과 내부 운반 구간을 대조해 계산합니다.',
    'layers':'같은 사유지 구간의 경유 배기관, 노면 재비산과 충전 전력량을 별도로 계산합니다. 발전 배출은 소비단 계수가 있을 때 표시합니다.',
}


def _exact(value):
    return format(Decimal(str(value)).normalize(),',f')


def _proof(fields,work):
    rows = {}

    def add(key,label,value,unit,formula,basis,approx=False):
        if value is None:
            return
        display = n(value)
        sign = '≈' if approx or float(display.replace(',',''))!=value else '='
        rows[key] = dict(label=label,value=value,unit=unit,expression=f'{formula} {sign} {display} {unit}',basis=basis)

    view,species = fields['view'],fields.get('species','배출물질')
    vkt,ev_vkt = work['private'],work['ev_distance']
    if vkt is not None:
        if parts:=work['distance_parts']:
            length = _exact(parts['length'])
            count = _exact(parts['count'])
            if parts['copies']==2:
                length = f'({length} × 2)'
            if parts['divisor']==2:
                length = f'({length} ÷ 2)'
            add('vkt','사유지 평가기간 주행량',vkt,'대·km',f"{length} × {count} × {parts['days']}",'확인한 구간 길이와 통과 유형·운행일만 사용')
        else:
            add('vkt','사유지 평가기간 주행량',vkt,'대·km',_exact(vkt),'사용자 입력 사유지 GPS 합계')
    if view=='traffic':
        return rows,list(rows.values())

    dust = work['dust']
    for arm,distance,weight,label in (('base',vkt,'weight','기존 흙길'),('electric',ev_vkt,'after_weight','변경 중량 흙길')):
        if not (part:=dust[arm]):
            continue
        formula = (f"{LB_PER_VMT_TO_G_PER_VKT} × {dust['k']} × ({_exact(dust['silts'][1])}/12)^{dust['s_exp']} "
                   f"× ({_exact(fields[weight])} × 1,000/{KG_PER_SHORT_TON}/3)^0.45 × {_exact(distance)} ÷ 1,000")
        add(arm,f'{label} {species} 재비산',part['mass'],'kg',formula,'건조 산업 비포장 AP-42 식 1a · 평가기간',approx=True)
    if dust['base'] and dust['electric']:
        old,new = dust['base']['mass'],dust['electric']['mass']
        delta = new-old if view=='weight' else old-new
        a,b = (new,old) if view=='weight' else (old,new)
        add('dust_change',f'{"중량 변경 후 재비산 변화" if view=="weight" else "전기안 재비산 순감축"} · {species}',delta,'kg',
            f'{n(a)} − {n(b)}','변경−기존 · 양수는 증가' if view=='weight' else '기존−전기안 · 음수는 배출 증가',approx=True)
    if work['ratio'] is not None:
        add('ratio','같은 거리·표면의 재비산 변화율',(work['ratio']-1)*100,'%',
            f"[({_exact(fields['after_weight'])}/{_exact(fields['weight'])})^0.45 − 1] × 100",'같은 흙길과 주행량에서 중량만 변경',approx=True)

    if part:=dust['paved']:
        if part['basis']=='ap42':
            expression = (f"{part['k']} × {_exact(fields['paved_silt'])}^{part['s_exp']} × "
                          f"({_exact(fields['weight'])} × 1,000/{KG_PER_SHORT_TON})^{part['w_exp']} × {_exact(vkt)} ÷ 1,000")
            basis = '건조 포장 AP-42 식 1 · 측정 실트부하 사용'
        elif part['basis']=='field':
            expression = f"{_exact(part['rate'])} × {_exact(vkt)} ÷ 1,000"
            basis = '같은 포장 노면의 현장 재비산 거리계수'
        else:
            expression = f"{n(dust['base']['mass'])} × (1 − {_exact(fields['pave_pct'])}%)"
            basis = '같은 범위의 사용자 포장 저감률'
        add('paved',f'포장 후 {species} 재비산',part['mass'],'kg',expression,basis,approx=part['basis']!='field')
        if dust['base']:
            old,new = dust['base']['mass'],part['mass']
            add('pave_avoided',f'포장안 재비산 순감축 · {species}',old-new,'kg',f'{n(old)} − {n(new)}','기존−포장 · 차량과 주행량은 기존 기준',approx=True)

    if work['direct'] is not None:
        if work['direct_basis']=='fuel':
            expression = f"{_exact(fields['diesel_l'])} × {_exact(fields['diesel_g_l'])} ÷ 1,000"
            basis = '기존 경유 사용량 × 같은 장비·물질의 계수'
        else:
            expression = f"{_exact(vkt)} × {_exact(work['tailpipe_factor'])} ÷ 1,000"
            basis = 'KICT 25톤급 건설장비의 배기관 참고값' if work['tailpipe_reference'] else '같은 장비의 사용자 거리계수'
        add('direct',f'기존 경유 배기관 {species}',work['direct'],'kg',expression,basis)
        if work['electric_direct'] is not None and fields.get('same_travel'):
            add('direct_avoided',f'전기안 배기관 회피 · {species}',work['direct'],'kg',expression+' − 0','완전 배터리 전기차 전량 교체 · 같은 운송량과 주행거리')
    if work['electric_direct'] is not None:
        add('electric_direct',f'전기안 배기관 {species}',0,'kg','0','완전 배터리 전기차의 현장 배기관')
    if work['power'] is not None:
        expression = _exact(fields['meter']) if 'meter' in fields else f"{_exact(ev_vkt)} × {_exact(fields['charge_rate'])}"
        basis = '사용자 입력 충전기 계량값' if 'meter' in fields else '사유지 전기안 주행량 × 충전기 측 전력 원단위'
        add('power','전기안 충전 전력량',work['power'],'kWh',expression,basis)
    if work['upstream'] is not None:
        add('upstream',f'충전 전력 사용의 간접 {species}',work['upstream'],'kg',f"{_exact(work['power'])} × {_exact(fields['grid'])} ÷ 1,000",'소비단 전력 · 현장 배기관·재비산과 별도')
    order = {
        'compare':('direct_avoided','dust_change','pave_avoided','power','base','direct','vkt'),
        'weight':('ratio','dust_change','base','electric','vkt'),
        'layers':('direct','base','power','upstream','electric_direct','vkt'),
    }[view]
    return rows,[rows[key] for key in order if key in rows][:4]


def build(fields,question,*,paved_reference=None,include_paved_reference=True):
    from clicomap.assistant.conversation_models import _envelope, _input, _metric

    work,paved_reference = assess_with_paved_reference(assess,fields,paved_reference)
    view = fields['view']
    rows,shown = _proof(fields,work)
    dust = work['dust']
    sources = [UNPAVED,PAVED,OBSERVATION]
    if '경주시' in fields.get('place',''):
        sources.append(CITY)
    if work['tailpipe_reference'] or dust['silt_source']==KICT:
        sources.append(KICT)
    inputs = [_input('대상 지역',fields['place'])] if fields.get('place') else []
    if 'species' in fields:
        inputs.append(_input('대상 물질',fields['species']))
    for key,(label,unit,_) in SPECS.items():
        if key in fields:
            basis = '외부 비교 기록 · 사유지 주행량 계산에서 제외' if key=='public_passes' else '사용자 입력 · 같은 평가기간 확인'
            inputs.append(_input(label,fields[key],unit,basis=basis))
    if 'length_basis' in fields:
        inputs.append(_input('거리의 의미',DISTANCE[fields['length_basis']]))
    if 'count_basis' in fields:
        inputs.append(_input('횟수의 의미',PASS_COUNT[fields['count_basis']]))
    for key,label in (('closed_loop','같은 노선 왕복'),('same_silt','변경안 비포장 노면 조건 고정'),('same_travel','같은 운송량·주행거리'),('full_ev','완전 배터리 전기차 전량 교체'),('dry','건조 운행일 비교')):
        if fields.get(key):
            inputs.append(_input(label,'확인',basis='사용자 조건 선택'))
    if dust['silt_source']:
        basis = SILT_CHOICES[fields['silt_ref']][0].removesuffix(' 적용')
        inputs.append(_input('비포장 노면 미사 함량',dust['silts'][1],'%',basis='공개 대용 · '+basis,source=dust['silt_source']['url']))
    if work['direct_basis']=='distance' and work['tailpipe_reference']:
        inputs.append(_input('기존 경유 배기관 거리계수',work['tailpipe_factor'],'g/km',basis='KICT 표 2-15 · 25톤급 참고',source=KICT['url']))

    summary = ' · '.join(f"{r['label']} {n(r['value'])} {r['unit']}" for r in shown)+'.' if shown else GUIDE[view]
    if view=='traffic' and shown:
        summary += ' '+GUIDE[view]
    if view=='traffic' and 'public_passes' in fields:
        summary += f" 공공도로 {n(fields['public_passes'])}대/일은 외부 교통 기록으로 표시합니다."
    if view=='compare' and not fields.get('same_travel') and work['ev_distance'] is not None:
        summary += ' 운송량·주행량이 다른 대안은 같은 서비스의 감축 순위로 사용하기 전에 배차와 운송량을 확인해 주세요.'
    if dust['silts'] and len(set(dust['silts']))>1 and view in ('compare','weight') and dust['base']:
        if view=='weight' and dust['electric']:
            sweep = sorted(new-old for old,new in zip(dust['base']['range'],dust['electric']['range'],strict=True))
            label = '중량 변경 후 재비산 변화'
        else:
            sweep = dust['base']['range']
            label = '기존 흙길 재비산'
        summary += f' 공개 미사 범위 {n(dust["silts"][0])}~{n(dust["silts"][-1])}%에서 {label}는 {n(sweep[0])}~{n(sweep[-1])}kg입니다.'
    notes = [
        '사유지 GPS 또는 배차·계근·통과 기록으로 같은 기간과 도로 구간을 맞춥니다. 공공도로 교통량은 외부 비교 자료로 표시합니다.',
        '산업 비포장식의 평균 운행중량에는 같은 구간의 공차·적재차와 다른 운행 차량을 함께 포함합니다. 공개 미사 범위는 미국 채석장의 표본 범위로 경주 실측이나 신뢰구간과 구분합니다.',
        '포장안은 같은 차량·주행량에서 노면만 변경한 비교입니다. 포장 공사 과정의 배출과 비·살수일의 효과는 독립 범위입니다.',
        '배기관, 재비산, 소비 전력과 발전 배출을 각각 기록합니다. 이 질량을 주변 대기 농도나 주민 노출로 환산하려면 관측과 확산 평가가 필요합니다.',
        '직접 배기관 참고는 국내 건설현장 보고서 표 2-15의 25톤급 분류입니다. 차량의 적재·공차 통과 가중 중량이나 경주시 현장 계측값과 구분합니다.',
    ]
    if dust['silt_source']==UNPAVED:
        notes.append('EPA는 현장 미사 실측 대신 표의 평균을 사용할 경우 해당 식의 자료 품질 등급을 두 단계 낮춥니다.')
    tables = {}
    if rows:
        tables['수치 대입'] = [{'지표':r['label'],'대입식':r['expression'],'적용 근거':r['basis']} for r in rows.values()]
    if view=='traffic':
        tables['주행량 자료의 범위'] = [{'자료':'사유지 GPS','사용':'대상 구간의 통과 거리 합계'},
            {'자료':'계근대·게이트와 배차','사용':'운반 경로와 편도·왕복 대조 후 사용'},
            {'자료':'공공도로 센서','사용':'외부 교통·시간대 참고 · 사유지 주행량에는 제외'}]
    if dust['silts'] and dust['base'] and len(set(dust['silts']))>1:
        tables['미사 값에 따른 차이'] = [{'비포장 미사(%)':silt,'기존 흙길(kg)':base,'변경 흙길(kg)':after,
                                        '변경−기존(kg)':after-base if after is not None else None}
                                       for silt,base,after in zip(dust['silts'],dust['base']['range'],
                                       dust['electric']['range'] if dust['electric'] else (None,None,None),strict=True)]
    if view=='compare' and dust['base'] and dust['paved'] and dust['electric']:
        tables['노면 재비산 대조'] = [{'대안':label,'재비산(kg)':dust[key]['mass']} for key,label in
                                     (('base','기존 흙길'),('electric','전기안 흙길'),('paved','포장안'))]
    source_snapshot={'sources':sources}
    if paved_reference is not None and include_paved_reference:
        source_snapshot['paved_reference']=paved_reference
    return _envelope(KIND,TITLE,summary,[_metric(r['label'],r['value'],r['unit'],r['basis']) for r in shown],[],inputs,
        dict(work=work,proof=shown,method=GUIDE[view],scope_pending=not shown,source_snapshot=source_snapshot),notes,
        adapter_request=dict(fields=fields,question=question),tables=tables)


def validate_result(result):
    reference=result['document']['source_snapshot'].get('paved_reference')
    if build(**result['adapter_request'],paved_reference=reference,include_paved_reference=reference is not None)!=result:
        raise ValueError('채석장 운송 계산 기록과 적용값이 일치하지 않습니다.')
    return result


def columns(result):
    view = result['adapter_request']['fields']['view']
    activity = ('거리와 주행량',('대상','사유지 구간','거리의 의미','하루 사유지','횟수의 의미','같은 노선','공통 운행일','기존 사유지 GPS','전기안 사유지 GPS','같은 운송량'))
    dust = ('중량과 노면',('기존 전체','변경 전체','공통 평균','비포장','포장 후','같은 작업 범위','변경안 비포장','건조 운행일'))
    power = ('차량과 충전',('사유지 기존 경유','경유 배기관','기존 경유','완전 배터리','전기안 충전기','충전기 기준','충전 소비단'))
    groups = {
        'traffic':(activity,('외부 자료',('공공도로',))),
        'weight':(activity,dust),
        'compare':(activity,dust,power),
        'layers':(activity,dust,power),
    }[view]
    applied = []
    for title,prefixes in groups:
        cells = []
        for row in result['inputs']:
            if not row['label'].startswith(prefixes):
                continue
            value = _exact(row['value']) if type(row['value']) in (float,int) else row['value']
            basis = ' (공개 참고)' if row['source'] in (UNPAVED['url'],KICT['url']) else ''
            cells.append(f"{row['label']} {value} {row['unit']}".strip()+basis)
        if cells:
            applied.append(EquationValue(title,' · '.join(cells)))
    shown = result['document']['proof']
    return (applied or [EquationValue('평가 대상',TITLE)],
            [EquationValue(r['label'],r['expression']) for r in shown] or [EquationValue('계산 규칙',GUIDE[view])],
            [EquationValue(r['label'],f"{n(r['value'])} {r['unit']}") for r in shown] or [EquationValue('검토 상태','계산 조건 확인 중')])
