"""Reuse the same monetary and emission calculations in analysis and the record."""

from clicomap.planning.delivery_moto import (
    CAPSS, CAPSS_CHOICES, CAPS, COUNTS, DAEGU_PLAN, DIRECT_SPECS, MODEL_LIST, NOTICE, SPECS, STATION, assess, daegu,
)
from .shore_cost_boundary import format_value as n
from .worked_model import EquationValue


KIND = 'delivery_moto'
TITLE = '배달 이륜차 전환·배터리 구독'
METHOD = '같은 전환 대수에서 구매 보조금과 기간별 구독료 분담을 계산합니다. 직접 배출은 실제 대체된 내연기관 주행거리를 기준으로 봅니다.'
DIRECT_METHOD = '물질별 직접 감축량은 연간 대체 주행거리에 기존과 전기 이륜차의 배기관 배출계수 차이를 곱해 구합니다.'
TAILPIPE_LIMIT = '전기이륜차 배기관 배출은 0을 적용합니다. 노면·타이어 마모, 이동량의 반등, 발전 배출, 대기 농도와 건강 효과는 이 계산의 범위 밖입니다.'
ACTIVITY = '업체 등록은 신고필증과 차량 원장에서, 실제 배달 투입은 같은 업체의 집계일 배차·운행 원장에서 차량 식별자를 중복 제거해 확인합니다.'
TERMS = {
    'fuel':('기존 내연기관 연료비','fuel_payer'), 'electricity':('전환 후 충전비','electricity_payer'),
    'replacement':('별도 배터리 교체비','replacement_payer'), 'included':('구독 외 추가 배터리 교체비','replacement_payer'),
}


def _proof(fields,work):
    proofs = {}

    def add(key,label,amount,unit,formula,basis):
        shown = n(amount)
        sign = '=' if float(shown.replace(',',''))==amount else '≈'
        proofs[key] = dict(label=label,value=amount,unit=unit,expression=f'{formula} {sign} {shown} {unit}',basis=basis)

    if fields['view']!='direct' and daegu(fields.get('place')):
        add('plan','대구시 2026년 전체 보급 계획',DAEGU_PLAN['annual'],'대',
            f"{DAEGU_PLAN['first']} + {DAEGU_PLAN['second']}",'2월 공고의 1·2차 대구시 예정 합계 · 달서구 배정·실적과 별도')
    if work['usage'] is not None:
        add('usage','등록차량 중 하루 배달 투입률',work['usage'],'%',f"{fields['dispatched']} ÷ {fields['registered']} × 100",
            '같은 업체·차량군의 등록 스냅샷과 지정 집계일')
    N = fields.get('count')
    for suffix, label in (('a','구매안'),('b','구독안')):
        if work['purchase_'+suffix] is not None:
            add('purchase_'+suffix,label+' 구매 보조금',work['purchase_'+suffix],'원',f"{n(N)} × {n(work['grant_'+suffix])}",
                '전환 대수 × '+('대구 공고의 선택 차급 상한' if fields.get('cap') and 'grant_'+suffix not in fields and not (suffix=='b' and fields.get('equal_grant')) else '대당 공공 구매 보조금'))
    if work['total_rent'] is not None:
        rent_term = n(fields['rent']) if 'rent_pct' not in fields else f"({n(fields['rent'])} × {n(fields['rent_pct'])}%)"
        add('total_rent','구독 계약료 합계',work['total_rent'],'원',f"{n(N)} × {fields['years']} × {rent_term}",
            '전환 대수 × 공통 평가연수 × 연간 대당 계약료')
    if work['operator_rent'] is not None:
        add('operator_rent','구독료 중 업체 부담',work['operator_rent'],'원',f"{n(work['total_rent'])} × {n(fields['private_pct'])}%",'업체 부담률 적용')
        add('other_rent','구독료 중 지자체 부담' if work['public_rent'] is not None else '구독료 중 나머지 부담',work['unassigned_rent'],'원',
            f"{n(work['total_rent'])} − {n(work['operator_rent'])}",'입력한 지자체 분담 조건' if work['public_rent'] is not None else '나머지 부담 주체 확인 필요')
    if work['public_gap'] is not None:
        add('public_total_b','구독안 공공 부담 합계',work['public_total_b'],'원',
            f"{n(work['purchase_b'])} + {n(work['public_rent'])}",'구독안의 공공 구매 보조금과 지자체 구독료 합계')
        add('public_gap','공공 부담 차이 · 구독안에서 구매안 차감',work['public_gap'],'원',
            f"{n(work['public_total_b'])} − {n(work['purchase_a'])}",'비교안 사이의 공공 부담 차액')
    if (pct:=fields.get('distance_pct')) is not None:
        add('distance_ratio','예상 대비 연간 대체 주행거리 변화',pct-100,'%',f'{n(pct)} − 100','예상 대비 대체 거리 변화율')
    if work['actual_km'] is not None:
        add('actual_km','변경한 연간 대체 주행거리',work['actual_km'],'km/년',f"{n(fields['fleet_km'])} × {n(pct)}%",'같은 차량군의 연간 합계')
    for key,label,distance in (('base_effect','예상 거리에서',fields.get('fleet_km')),('actual_effect','변경 거리에서',work['actual_km'])):
        if work[key] is not None:
            add(key,f"{label} 직접 {fields['species']} 감축",work[key],'kg/년',f"{n(distance)} × ({n(work['factor'])} − 0) ÷ 1,000",
                '대체된 배기관 배출 · '+('CAPSS 대용계수' if work['factor_reference'] else '사용자 계수'))
    if work['actual_effect'] is not None:
        add('effect_delta','직접 감축량 변화',work['actual_effect']-work['base_effect'],'kg/년',
            f"{n(work['actual_effect'])} − {n(work['base_effect'])}",'변경안의 직접 감축량에서 예상 감축량을 뺀 값')
    for row in work['obligations']:
        key = row['key']
        if row['amount'] is None:
            continue
        label = TERMS[key][0]
        formula = (f"{n(fields[key])} × {fields['years']}" if key in ('fuel','electricity') else '별도 청구 0' if key=='included' else n(fields[key]))
        add(key,label,row['amount'],'원',formula,f"부담 주체 · {row['payer'] or '확인 필요'}")
    for row in work.get('direct_emissions',[]):
        if row['amount'] is not None:
            distance = (f"({n(fields['count'])} × {n(fields['per_vehicle_km'])})"
                        if work['direct_km_from_count'] else n(work['direct_km']))
            add(row['key'],f"직접 {row['species']} 연간 감축",row['amount'],'kg/년',
                f"{distance} × ({n(row['factor'])} − 0) ÷ 1,000",
                '대체된 배기관 배출 · '+('CAPSS 대용계수' if row['reference'] else '사용자 계수'))
    prefer = {
        'compare':('purchase_a','public_total_b','operator_rent','public_gap','purchase_b','total_rent','other_rent','plan'),
        'effect':('base_effect','actual_effect','effect_delta','actual_km','distance_ratio'),
        'activity':('usage','plan'),
        'payers':('fuel','electricity','replacement','included','operator_rent','plan'),
        'direct':tuple(row['key'] for row in work.get('direct_emissions',[])),
    }
    if 'rent_pct' in fields:
        prefer['compare'] = ('purchase_a','public_total_b','total_rent','public_gap','operator_rent','purchase_b','other_rent','plan')
    shown = [proofs[key] for key in prefer[fields['view']] if key in proofs]
    return proofs,shown if fields['view']=='direct' else shown[:4]


def build(fields,question):
    from clicomap.assistant.conversation_models import _envelope, _input, _metric

    work = assess(fields)
    view = fields['view']
    rows,shown = _proof(fields,work)
    inputs = [_input('대상 지역',fields['place'])] if fields.get('place') else []
    specs = SPECS | DIRECT_SPECS if view=='direct' else SPECS
    inputs += [_input(label,fields[key],unit) for key,(label,unit,_) in specs.items() if key in fields]
    if fields.get('species'):
        inputs.append(_input('평가 물질',fields['species']))
    if view=='direct':
        if fields.get('pollutants'):
            inputs.append(_input('평가 물질',' · '.join(fields['pollutants'])))
        if fields.get('electric') is True:
            inputs.append(_input('전환 차량','전기 이륜차',basis='사용자 확인'))
            inputs.append(_input('전환 차량 배기관 배출계수',0,'g/km',basis='전기 이륜차 배기관 범위'))
    if view in ('compare','payers') and fields.get('city_balance'):
        inputs.append(_input('업체 외 구독료 부담','지자체 전액',basis='사용자 지정'))
    if view=='activity' and fields.get('aligned'):
        inputs.append(_input('대수 대조 기준','같은 업체·차량군',basis='사용자 확인'))
    for row in work['obligations']:
        if row['payer']:
            inputs.append(_input(TERMS[row['key']][0]+' 부담',row['payer'],basis='사용자 지정'))
    sources = [MODEL_LIST,STATION,COUNTS]
    if fields.get('capss'):
        sources.append(CAPSS)
        inputs.append(_input('기존 이륜차 CAPSS 범위',CAPSS_CHOICES[fields['capss']].removesuffix(' 적용'),
                             basis='사용자 선택',source=CAPSS['url']))
    if work['factor_reference']:
        inputs.append(_input(SPECS['factor'][0],work['factor'],'g/km',basis='휘발유 이륜차 CAPSS 대용값',source=CAPSS['url']))
    for row in work.get('direct_emissions',[]):
        if row['reference']:
            inputs.append(_input(DIRECT_SPECS[row['key']][0],row['factor'],'g/km',basis='휘발유 이륜차 CAPSS 대용값',source=CAPSS['url']))
    if view!='direct' and daegu(fields.get('place')):
        sources.insert(0,NOTICE)
        inputs += [_input('대구시 1차 보급 예정',DAEGU_PLAN['first'],'대',basis='2월 공고의 시 전체 계획',source=NOTICE['url']),
                   _input('대구시 2차 보급 예정',DAEGU_PLAN['second'],'대',basis='2월 공고의 시 전체 계획',source=NOTICE['url'])]
    for key in ('grant_a','grant_b'):
        if key not in fields and work[key] is not None:
            same = key=='grant_b' and fields.get('equal_grant')
            basis = '사용자가 지정한 구매안과 같은 단가' if same else f"{CAPS[fields['cap']][0]} 1차 공고 상한 시나리오"
            inputs.append(_input(SPECS[key][0],work[key],'원',basis=basis,source='후속 응답' if same else NOTICE['url']))

    method = DIRECT_METHOD if view=='direct' else METHOD
    summary = ' · '.join(f"{row['label']} {n(row['value'])} {row['unit']}" for row in shown)+'.' if shown else method
    if view=='activity':
        summary = ACTIVITY+' '+summary
    elif view=='effect' and fields.get('distance_pct') is not None and work['actual_effect'] is None:
        summary += ' 전환 대수·배출계수가 같고 대체 주행거리만 달라진다면 직접 감축량에도 같은 비율을 적용합니다.'
    elif view=='compare' and 'private_pct' in fields and work['total_rent'] is None:
        summary += f" 구독료의 업체 부담률 {n(fields['private_pct'])}%를 반영했습니다."
    elif view=='payers':
        confirmed = ' · '.join(f"{TERMS[row['key']][0]} {row['payer']}" for row in work['obligations'] if row['payer'])
        summary = '구매 보조금은 공공 재정 지출입니다. '+(confirmed+'. ' if confirmed else '연료·충전·배터리 교체비는 계약서에서 부담 주체를 확인합니다. ')+summary
    if view=='compare' and fields.get('cap'):
        summary += ' 대구시 2월 공고 상한을 선택한 시나리오입니다. 모델별 승인액과 계약 구독료는 별도입니다.'

    notes = [
        '구매안과 구독안의 전환 대수와 평가 기간을 동일하게 둡니다. 공공 보조금, 민간 구독료, 차량 판매가와 사회적 비용은 각각 다른 항목입니다.',
        '구독료는 명목 단가가 평가 기간 동안 유지된다고 가정합니다. 배터리 교환시설 설치 보조는 사업자 인프라 보조이며 월 구독료와 구분합니다.',
        TAILPIPE_LIMIT,
        '하루 투입률은 지정한 날짜의 배달 실적과 등록을 대조한 값입니다. 연간 대체 주행거리로 바꾸려면 더 긴 운행 자료가 필요합니다.',
    ]
    if view=='direct':
        notes = [TAILPIPE_LIMIT]
    elif daegu(fields.get('place')):
        notes.append('2월 대구 공고는 1차 415대와 2차 279대의 예정 물량입니다. 지원 상한은 국비와 시비의 합계이며, 가산·실제 선정·업체별 배정은 확인이 필요합니다.')
        notes.append('2월 공고에서 배터리 제외형을 구매하면 1년 이상 구독 가입 증빙이 필요합니다. 구독 요금·기간과 비용 분담은 계약에 따릅니다.')
    if work['factor_reference'] or any(row['reference'] for row in work.get('direct_emissions',[])):
        notes.append('CAPSS의 차종·실적용연식을 확인해 적용한 대용계수입니다. 업체 차량의 실측 배출과 혼합 차량군의 거리 가중 계수는 별도입니다.')
    tables = {}
    if rows:
        tables['수치 대입'] = [{'지표':r['label'],'대입식':r['expression'],'적용 근거':r['basis']} for r in rows.values()]
    if view=='direct' and work['direct_emissions']:
        tables['물질별 직접 배기관 배출'] = [
            {'물질':row['species'],'기존 계수(g/km)':row['factor'],'연간 감축(kg)':row['amount'],
             '계수 근거':'CAPSS 대용값' if row['reference'] else '사용자 입력' if row['factor'] is not None else '미확인'}
            for row in work['direct_emissions']]
    if view in ('compare','payers') and (work['purchase_a'] is not None or work['purchase_b'] is not None or work['total_rent'] is not None):
        tables['안별 공공 지출과 업체 부담'] = [
            {'대안':'구매안','공공 구매 보조금(원)':work['purchase_a'],'지자체 구독료(원)':0,'업체 구독료(원)':0,'공공 부담 합계(원)':work['purchase_a']},
            {'대안':'구독안','공공 구매 보조금(원)':work['purchase_b'],'지자체 구독료(원)':work['public_rent'],'업체 구독료(원)':work['operator_rent'],'공공 부담 합계(원)':work['public_total_b']},
        ]
    if view=='payers':
        obligations = {row['key']:row for row in work['obligations']}
        battery = 'included' if 'included' in obligations else 'replacement'
        tables['비용 부담 주체'] = [{'항목':'구독안 구매 보조금','부담 주체':'국비·지방비 공공 재정','평가 기간 금액(원)':work['purchase_b']}]
        for key in ('fuel','electricity',battery):
            row = obligations.get(key,{})
            tables['비용 부담 주체'].append({'항목':TERMS[key][0],'부담 주체':row.get('payer') or '계약 확인 필요','평가 기간 금액(원)':row.get('amount')})
    if view=='activity':
        tables['업체 자료 대조'] = [
            {'확인 항목':'등록 대수','원장':'이륜자동차 사용신고필증·차량 원장','경계':'같은 업체, 같은 기준일과 등록 상태'},
            {'확인 항목':'하루 실제 배달 투입','원장':'배달 플랫폼 배차·수행 또는 검증된 차량 운행 기록','경계':'배달 완료 차량의 중복 제거, 타 업체 차량 구분'},
        ]
    title = '배달 이륜차 전환의 직접 배기관 감축' if view=='direct' else TITLE
    return _envelope(KIND,title,summary,[_metric(r['label'],r['value'],r['unit'],r['basis']) for r in shown],[],inputs,
        dict(work=work,proof=shown,method=method,scope_pending=not shown,source_snapshot={'sources':sources}),notes,
        adapter_request=dict(fields=fields,question=question),tables=tables)


def validate_result(result):
    if build(**result['adapter_request'])!=result:
        raise ValueError('배달 이륜차 계산 기록이 저장된 입력과 일치하지 않습니다.')
    return result


def columns(result):
    view = result['adapter_request']['fields']['view']
    groups = {
        'compare': (('같은 전환 범위',('대상 지역','전환 대수','공통 평가 기간')),('대당 구매 보조금',('구매안','구독안')),
                    ('구독 계약·분담',('연간 대당','예상 대비 구독료','구독료 업체','업체 외')),('공고 범위',('대구시',))),
        'effect': (('대상과 연간 주행',('대상 지역','예상 연간','예상 대비')),('배기관 계수',('평가 물질','기존 이륜차')),('공고 범위',('대구시',))),
        'direct': (('대상과 연간 주행',('대상 지역','전환 대수','전환 차량','연간 실제','대당 연간')),
                   ('물질별 배기관 계수',('평가 물질','기존 이륜차'))),
        'activity': (('대조할 두 원장',('대상 지역','업체 등록','하루 실제','대수 대조')),('공개 통계 범위',('대구시',))),
        'payers': (('기간·구독 분담',('대상 지역','공통 평가','구독료 업체','업체 외')),
                   ('비용과 계약',('기존 차량 연간','전환 차량 연간','평가 기간 별도',*[row[0] for row in TERMS.values()])),('공고 범위',('대구시',))),
    }[view]
    applied = []
    for label,keys in groups:
        values = []
        for row in result['inputs']:
            if not row['label'].startswith(keys):
                continue
            value = n(row['value']) if type(row['value']) in (int,float) else row['value']
            line = f"{row['label']} {value} {row['unit']}".strip()
            if view=='direct' and row['label'].startswith('기존 이륜차'):
                line += ' (CAPSS 대용계수)' if row.get('source')==CAPSS['url'] else ' (사용자 입력)'
            values.append(line)
        if values:
            applied.append(EquationValue(label,' · '.join(values)))
    shown = result['document']['proof']
    return (applied or [EquationValue('평가 대상',TITLE)],
            [EquationValue(r['label'],r['expression']) for r in shown] or [EquationValue('계산 규칙',ACTIVITY if view=='activity' else result['document']['method'])],
            [EquationValue(r['label'],f"{n(r['value'])} {r['unit']}") for r in shown] or [EquationValue('검토 상태','계산에 필요한 조건을 확인 중')])
