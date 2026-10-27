"""Conditional engineering identities, not calibrated policy effect predictions.

Every value is supplied explicitly with its evidence class. Method references do
not establish local parameter values. Emission and exposure endpoints never sum.
"""
from copy import deepcopy
import math

VERSION = 'policy-workspace-v1'
EVIDENCE = ('미확보', '사용자 제공 관측(미검증)', '대용값', '가정')
LIMIT = ('지역 대기농도·2차 생성·건강편익은 미산출입니다. 검증된 배출-농도 연결, '
         '인구·기저발생률·평가기간에 맞는 건강반응이 추가로 필요합니다.')
COST_ITEMS = ['설계·인허가·설치 수량×단가', '설비·배전·토목·연계 공사', '에너지·용수·약품',
              '운영 인력·측정·이행 점검', '정비·필터·촉매 교체와 폐기', '휴업·대체운송·생산 손실',
              '교체 연도·잔존가치·해체', '수입·절감액·보조금·요금의 부담 주체와 중복']

# id, Korean label, unit, minimum (inclusive), maximum (inclusive), strictly positive
SPECS = {
    'stack': [
        ('base_flow', '기준선 배출가스 유량', 'Nm³/h', 0, 1e12, False),
        ('base_conc', '기준선 방지시설 후단 농도', 'mg/Nm³', 0, 1e9, False),
        ('base_hours', '기준선 가동시간', 'h', 0, 1e7, False),
        ('policy_flow', '정책 후 배출가스 유량', 'Nm³/h', 0, 1e12, False),
        ('policy_conc', '정책 후 방지시설 후단 농도', 'mg/Nm³', 0, 1e9, False),
        ('policy_hours', '정책 후 가동시간', 'h', 0, 1e7, False)],
    'heat': [
        ('heat', '기준선 유효 열수요', 'GJ', 0, 1e12, False),
        ('retained_heat', '정책 후 열수요 / 기준선', '비율', 0, 10, False),
        ('efficiency', '기존 연소설비 효율 (같은 발열량 기준)', '비율', 0, 1, True),
        ('fuel_factor', '기존 연료 배출계수 (후처리 반영)', 'kg/GJ 연료', 0, 1e9, False),
        ('grid_factor', '발전단 전력 배출계수', 'kg/kWh 발전', 0, 1e6, False),
        ('delivery', '송배전·설비 전력 전달효율', '비율', 0, 1, True),
        ('cold_share', '저온 구간의 정책 열수요 비중', '비율', 0, 1, False),
        ('cold_cop', '저온 구간 시스템 COP (보조전력 포함)', '열/전기', 0, 30, True),
        ('warm_cop', '나머지 구간 시스템 COP (보조전력 포함)', '열/전기', 0, 30, True)],
    'shore': [
        ('power', '대상 보조엔진 총 정격 축출력', 'kW 기계', 0, 1e9, False),
        ('load', '정박 부하율', '비율', 0, 1, False),
        ('hours', '평가기간 정박시간 (대상 엔진군)', 'h', 0, 1e7, False),
        ('engine_factor', '보조엔진 배출계수 (동일 부하·연료)', 'g/kWh 기계', 0, 1e9, False),
        ('connected', '실제 대체 가능한 엔진 에너지 비중', '비율', 0, 1, False),
        ('generator_eff', '선박 발전기 기계→전기 효율', '비율', 0, 1, True),
        ('delivery', '육상 송배전·변압 전력 전달효율', '비율', 0, 1, True),
        ('grid_factor', '발전단 전력 배출계수', 'kg/kWh 발전', 0, 1e6, False)],
    'indoor': [
        ('volume', '대상 실 체적', 'm³', 0, 1e9, True),
        ('hours', '연속 평가·체류시간', 'h', 0, 1e6, True),
        ('initial', '두 시나리오 시작 실내농도', 'µg/m³', 0, 1e9, False),
        ('outside', '기간 중 일정한 외기농도', 'µg/m³', 0, 1e9, False),
        ('source', '실내 발생량', 'µg/h', 0, 1e15, False),
        ('penetration', '외기 입자 침투율', '비율', 0, 1, False),
        ('deposition', '침착 손실률', '1/h', 0, 1e5, False),
        ('base_air', '기준선 외기 교환율', '1/h', 0, 1e5, False),
        ('base_cadr', '기준선 실제 운전 CADR', 'm³/h', 0, 1e12, False),
        ('policy_air', '정책 후 외기 교환율', '1/h', 0, 1e5, False),
        ('policy_cadr', '정책 후 실제 운전 CADR', 'm³/h', 0, 1e12, False)],
}
MODELS = {
    'stack': dict(name='굴뚝 후단 질량수지', formula='M = Q × C × t / 10⁶ (kg)',
                  structure='농도·유량·시간 각각에는 선형인 질량수지. 반응속도·촉매 성능을 예측하지 않음.',
                  boundary='동일 배출구·오염물질·달력기간. 농도와 유량은 같은 건조/표준 상태의 실제 산소농도 기준이어야 함. 산소 보정된 규제농도는 역보정 전 직접 사용 금지. 미포집·비산·대체생산 배출 제외.',
                  source='epa_stack_mass.pdf'),
    'heat': dict(name='연소 난방→히트펌프 열수지 (2개 온도 구간)',
                 formula='연료 GJ = Q/η; 전력 kWh = Q정책 × (w/COP저온 + (1-w)/COP기타) / 0.0036 / 전달효율',
                 structure='COP의 역수와 구간별 열수요를 반영. 평균 COP 하나로 나누는 방식과 다름. 열부하·기상·제상은 직접 예측하지 않음.',
                 boundary='같은 서비스·기간. 정책은 연소 난방 전체를 전기 히트펌프로 대체하는 가지에 한정. 난방 절감·반등은 열수요 비율로 명시. 연료 채굴·설비 제조는 제외. 전력은 발전단 계수만 사용.',
                 source='doe_heat_pump.pdf'),
    'shore': dict(name='보조엔진→육상전원 에너지수지',
                  formula='엔진 kg = kW기계 × 부하율 × h × g/kWh기계 / 1000; 발전 kWh = 대체 기계 kWh × 발전기 효율 / 육상 전달효율',
                  structure='부하·접속률 조건부 에너지수지. 정박 이력·부하 곡선이나 계통 급전을 자동 예측하지 않음.',
                  boundary='동일 기간·엔진군·오염물질의 보조엔진만. 보일러·주기관·접속/해제 중 배출은 이 산식 밖이며 대체비중에 반영. 전력 발전단 계수와 기계출력 기준 엔진계수 사용.',
                  source='epa_shore_assessment.pdf'),
    'indoor': dict(name='단일 실 시간가변 농도 질량수지',
                   formula='dC/dt = a·p·C외기 + S/V − (a+k침착+CADR/V)·C; 상수 계수의 지수해와 기간 평균 적분',
                   structure='상미분방정식의 지수 응답. CADR 증가에 따른 효과는 일정 비율이 아님. 일정 외기·발생원·운전과 완전 혼합을 가정.',
                   boundary='한 실·한 입자 오염물질의 일정 체류시간. 다구역·간헐 조리·공간별 노출·CO₂·감염위험은 미산출. 여과 포집량을 지역 배출 감축량으로 환산하지 않음.',
                   source='epa_indoor_model.pdf'),
}
PATH_MODELS = {**dict.fromkeys(['stack_particle_control', 'low_nox_scr', 'desulfurization',
                                'industrial_operation', 'waste_control'], 'stack'),
               'clean_boiler': 'heat', 'building_efficiency': 'heat',
               'shore_power': 'shore', 'indoor_filtration': 'indoor'}


def parameter_rows(model, example=False):
    examples = {
        'stack': [10000, 20, 48, 10000, 10, 48],
        'heat': [100, 1, .8, .1, .0001, .95, .5, 2, 4],
        'shore': [1000, .5, 48, .5, .8, .95, .9, .0001],
        'indoor': [150, 8, 35, 35, 0, 1, .1, .5, 0, .5, 300],
    }
    return [dict(parameter=s[0], label=s[1], unit=s[2],
                 value=examples[model][i] if example else None,
                 evidence='가정' if example else '미확보',
                 source='설명용 가상 예제; 현장 자료 아님' if example else '')
            for i, s in enumerate(SPECS[model])]


def _number(value, name, minimum=0, maximum=1e18, positive=False):
    if (isinstance(value, bool) or not isinstance(value, (float, int)) or not math.isfinite(value)
            or value < minimum or value > maximum or (positive and value <= 0)):
        raise ValueError(name+'의 값·단위·범위를 확인하세요. 미입력은 0으로 처리하지 않습니다.')
    return float(value)


def _evidence(row):
    if row.get('evidence') not in EVIDENCE[1:] or not isinstance(row.get('source'), str) or not row['source'].strip():
        raise ValueError('각 값의 근거 구분과 출처 또는 가정 사유를 입력하세요.')


def _room(initial, forcing, loss, hours):
    # Series avoids cancellation in the integral as loss tends to zero.
    x = loss*hours
    if x < 1e-5:
        phi = 1-x/2+x*x/6-x**3/24
        psi = .5-x/6+x*x/24-x**3/120
    else:
        phi = -math.expm1(-x)/x
        psi = (1-phi)/x
    end = initial*math.exp(-x)+forcing*hours*phi
    mean = initial*phi+forcing*hours*psi
    return dict(end=end, mean=mean)


def calculate(model, rows, *, confirmed=False):
    if model not in SPECS:
        raise ValueError('검토한 물리모델을 선택하세요.')
    if confirmed is not True:
        raise ValueError('단위·평가 경계·가정을 확인해야 계산할 수 있습니다.')
    specs = SPECS[model]
    if len(rows) != len(specs) or [r.get('parameter') for r in rows] != [s[0] for s in specs]:
        raise ValueError('변수 누락·중복·순서를 확인하세요.')
    p = {}
    for row, spec in zip(rows, specs):
        if row.get('label') != spec[1] or row.get('unit') != spec[2]:
            raise ValueError('변수 이름·단위를 변경할 수 없습니다.')
        _evidence(row)
        p[spec[0]] = _number(row.get('value'), spec[1], spec[3], spec[4], spec[5])
    if model == 'stack':
        base = p['base_flow']*p['base_conc']*p['base_hours']/1e6
        policy = p['policy_flow']*p['policy_conc']*p['policy_hours']/1e6
        values = dict(baseline_kg=base, policy_kg=policy, reduction_kg=base-policy)
        endpoint = 'stack_emissions_kg'
    elif model == 'heat':
        fuel = p['heat']/p['efficiency']
        electricity = p['heat']*p['retained_heat']*(p['cold_share']/p['cold_cop']+
                       (1-p['cold_share'])/p['warm_cop'])/.0036/p['delivery']
        base = fuel*p['fuel_factor']
        grid = electricity*p['grid_factor']
        values = dict(baseline_fuel_gj=fuel, grid_generation_kwh=electricity,
                      baseline_onsite_kg=base, policy_onsite_kg=0., additional_grid_kg=grid,
                      onsite_reduction_kg=base, net_accounted_reduction_kg=base-grid)
        endpoint = 'onsite_and_grid_emissions_kg'
    elif model == 'shore':
        mechanical = p['power']*p['load']*p['hours']
        base = mechanical*p['engine_factor']/1000
        grid_kwh = mechanical*p['connected']*p['generator_eff']/p['delivery']
        policy = base*(1-p['connected'])
        grid = grid_kwh*p['grid_factor']
        values = dict(baseline_auxiliary_kg=base, policy_auxiliary_kg=policy,
                      grid_generation_kwh=grid_kwh, additional_grid_kg=grid,
                      onsite_reduction_kg=base-policy, net_accounted_reduction_kg=base-policy-grid)
        endpoint = 'auxiliary_and_grid_emissions_kg'
    else:
        def room(prefix):
            air = p[prefix+'_air']
            forcing = air*p['penetration']*p['outside']+p['source']/p['volume']
            loss = air+p['deposition']+p[prefix+'_cadr']/p['volume']
            return _room(p['initial'], forcing, loss, p['hours'])
        base, policy = room('base'), room('policy')
        values = dict(baseline_mean_ug_m3=base['mean'], policy_mean_ug_m3=policy['mean'],
                      baseline_end_ug_m3=base['end'], policy_end_ug_m3=policy['end'],
                      mean_reduction_ug_m3=base['mean']-policy['mean'],
                      exposure_reduction_ug_h_m3=(base['mean']-policy['mean'])*p['hours'])
        endpoint = 'single_room_exposure'
    if not all(math.isfinite(x) for x in values.values()):
        raise ValueError('계산 결과 범위를 확인하세요.')
    return dict(model=model, model_version=VERSION, status='conditional_user_inputs_not_observed_effect',
                endpoint=endpoint, values=values, inputs=deepcopy(rows), **deepcopy(MODELS[model]),
                ambient_health_effect_available=False, limitation=LIMIT)


def cashflow(rows, discount, price_year, perspective):
    if perspective not in ('민간 사업', '공공 예산'):
        raise ValueError('비용 부담 관점을 선택하세요.')
    rate = _number(discount, '실질 할인율', 0, 1)
    _number(price_year, '가격·할인 기준연도', 1900, 2200)
    if int(price_year) != price_year or not 2 <= len(rows) <= 51:
        raise ValueError('기준연도는 정수, 현금흐름은 0년부터 1~50년까지 입력하세요.')
    costs, receipts = 0., 0.
    timeline = []
    for year, row in enumerate(rows):
        if type(row.get('year')) is not int or row['year'] != year:
            raise ValueError('현금흐름 연도는 중복·누락 없이 0년부터 연속이어야 합니다.')
        _evidence(row)
        cost = _number(row.get('cost_krw'), '지출 KRW')
        received = _number(row.get('receipts_krw'), '수입·절감 KRW')
        weight = (1+rate)**(-year)
        costs += cost*weight
        receipts += received*weight
        timeline.append(dict(**deepcopy(row), present_net_krw=(received-cost)*weight))
    return dict(perspective=perspective, real_discount_rate=rate, price_and_discount_year=int(price_year),
                currency='KRW', timing='t=0 즉시, t=1..N 각 연도말; 동일 기준연도 불변가격',
                pv_cost_krw=costs, pv_receipts_krw=receipts, net_present_cashflow_krw=receipts-costs,
                social_benefit_cost_ratio=None, rows=timeline,
                limitation='건강편익·사회적 비용편익비·투자 추천 미산출. 보조금 등 이전지출은 관점별 원장에만 기록; 사회편익으로 합산 금지.')


def readiness(entries):
    return [dict(pathway_id=e['id'], pathway=e['name'], requirement=req,
                 status='미확보', reference='') for e in entries for req in e['required_local_data']]


def assessment(plan, checklist, *, region, period, pollutant, boundary,
               effect=None, finance=None, issues=None, method_sources=None):
    paths = {e['id']: e for e in plan['pathways']}
    expected = readiness(plan['pathways'])
    if len(checklist) != len(expected):
        raise ValueError('자료 검토표의 행을 유지하세요.')
    for row, original in zip(checklist, expected):
        if any(row.get(k) != original[k] for k in ('pathway_id', 'pathway', 'requirement')):
            raise ValueError('자료 검토표의 정책·요건을 변경할 수 없습니다.')
        if row.get('status') not in EVIDENCE:
            raise ValueError('자료 상태를 선택하세요.')
        if row['status'] != '미확보' and not str(row.get('reference', '')).strip():
            raise ValueError('확보 주장·대용값·가정의 출처를 기록하세요.')
    if effect and (effect.get('pathway_id') not in paths or
                   PATH_MODELS.get(effect['pathway_id']) != effect.get('model')):
        raise ValueError('선택 정책과 물리모델이 일치하지 않습니다.')
    if effect:
        reproduced = dict(calculate(effect['model'], effect['inputs'], confirmed=True),
                          pathway_id=effect['pathway_id'], pathway_name=paths[effect['pathway_id']]['name'])
        if effect != reproduced:
            raise ValueError('조건부 결과가 입력값·물리식과 일치하지 않습니다.')
    if finance and finance != cashflow(
            [{k:v for k,v in r.items() if k != 'present_net_krw'} for r in finance['rows']],
            finance['real_discount_rate'], finance['price_and_discount_year'], finance['perspective']):
        raise ValueError('비용 결과가 현금흐름과 일치하지 않습니다.')
    for value in (region, period, pollutant, boundary):
        if not isinstance(value, str) or not value.strip() or len(value)>4000:
            raise ValueError('지역·기간·오염물질·평가대상 경계를 기록하세요.')
    if effect and pollutant not in paths[effect['pathway_id']]['pollutants']:
        raise ValueError('정책의 검토 대상 오염물질을 선택하세요.')
    return dict(schema=1, kind='policy_assessment', model_version=VERSION,
                research=deepcopy(plan), context=dict(region=region, period=period, pollutant=pollutant, boundary=boundary),
                local_data=deepcopy(checklist), conditional_effect=deepcopy(effect), finance=deepcopy(finance),
                issues=list(issues or []), method_sources=deepcopy(method_sources or []),
                actual_policy_effect_verified=False, costs_to_review=COST_ITEMS,
                package_rule=plan['package_rule'], limitation=LIMIT)
