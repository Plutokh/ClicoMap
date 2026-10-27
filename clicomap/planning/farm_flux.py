"""Declared-basis barn flux accounting; no intervention or chemistry predictor."""
from copy import deepcopy
import math

VERSION = 'farm-flux-v1'
POLLUTANTS = ('NH3', 'PM2.5', 'PM10', 'TSP')
EVIDENCE = ('가정', '대용값', '사용자 제공 관측(미검증)')
ROW_KEYS = {'label', 'hours', 'base_flow', 'policy_flow', 'base_inlet', 'base_outlet',
            'policy_inlet', 'policy_outlet', 'base_temperature', 'policy_temperature',
            'base_pressure', 'policy_pressure', 'evidence', 'note'}
LIMITATIONS = [
    '순배출은 같은 체적·수분 기준의 유량과 유입/배기 농도를 결합한 수지입니다. 유입 공기는 외기 대표값과 다를 수 있습니다. 바이패스·누설·다른 배출구가 빠지면 농장 전체 배출이 아닙니다.',
    'NH3는 ppm(부피분율), 직접 PM은 µg/m³입니다. NH3의 온도·압력은 체적유량과 같은 기준이어야 합니다. 건식/습식·표준/실제 상태의 불일치는 자동 보정하지 않습니다.',
    '장성 공개 자료는39회 측정의 회차 평균입니다. 시간별 원시 관측·회차별 정확한 측정시간은 확보되지 않았습니다. 회차 안의 평균유량×평균농도와 동시 곱의 평균은 다를 수 있습니다.',
    '원문 NH3 환산식의 T는 측정 공기온도로만 설명되어 위치가 불명확합니다. 선택한 실내/외기 온도 기준과 고도 기반100.4436kPa 적용은 재계산 가정입니다. 공표 EF를 덮어쓰지 않습니다.',
    '발표된 kg/두/년 계수는 표본 배출속도의 연환산입니다. 실제 연간 총배출 관측·대한민국 평균·현재 농장 계수가 아닙니다. 겨울 측정은 자돈/육성비육 각1회입니다.',
    '계절·사육군·돈사·기상·분뇨 조건이 다릅니다. 두 조건의 순배출 차이는 사료·환기·설비 정책의 인과효과가 아닙니다. 저단백 실험의 ppm 감소율을 질량 감축률로 적용하지 않습니다.',
    'TSP·PM10·PM2.5는 중첩 입경입니다. 서로 더하지 않습니다. 일부 원문 분획의 크기 역전과 n/a를 보존하며 임의로 정렬·보정·0 대체하지 않습니다.',
    'NH3와 직접 PM의 결과는2차 PM2.5 농도·지역 배출 감축·건강편익·전체 순편익으로 자동 전환되지 않습니다. 같은 사업의 실제 설치·운영 지급액은 미확보입니다.',
]


def _number(x, label, low=0, high=1e12, optional=False):
    if x is None and optional:
        return None
    if type(x) not in (int, float) or not math.isfinite(x) or not low <= x <= high:
        raise ValueError(label + '의 유한한 값과 단위를 확인하세요.')
    return x


def _text(x, label, required=True):
    if not isinstance(x, str) or len(x) > 4000 or (required and not x.strip()):
        raise ValueError(label + '의 설명·근거를4,000자 이내로 입력하세요.')


def flux(pollutant, flow, inlet, outlet, temperature=None, pressure=None):
    """kg/h for one declared equivalent-volume basis; missing is never zero."""
    if pollutant not in POLLUTANTS:
        raise ValueError('물질을 확인하세요.')
    args = dict(flow=flow, inlet=inlet, outlet=outlet)
    for k, x in args.items():
        _number(x, k, optional=True)
    _number(temperature, '공기온도 °C', -50, 80, optional=True)
    _number(pressure, '공기압력 kPa', 1, 200, optional=True)
    if pollutant == 'NH3':
        args.update(temperature=temperature, pressure=pressure)
    missing = [k for k, x in args.items() if x is None]
    if missing:
        return dict(kg_h=None, net_concentration=None, missing=missing)
    factor = (17.031 / 22.414 * 273.15 / (273.15 + temperature) * pressure / 101.325 * 1e-6
              if pollutant == 'NH3' else 1e-9)
    return dict(kg_h=flow * (outlet - inlet) * factor,
                net_concentration=outlet - inlet, missing=[])


def _document(data, request, result, rows, reference=None):
    return dict(schema=VERSION, request=deepcopy(request), result=result, rows=rows,
                reference_snapshot=deepcopy(reference), data_versions=deepcopy(data['versions']),
                source_snapshot=deepcopy(data['manifest']), limitations=list(LIMITATIONS),
                research_snapshot={k: deepcopy(data['records'][k]) for k in
                                   ('seasonal_reference', 'intervention_references', 'missing_fields')},
                method='동일 기준의 유량×(배기−유입 농도) 수지. 구간별 곱을 시간 적분하며 음수 순흡수를 보존합니다. '
                    '농도에는 선형, 유량·농도를 함께 바꾸면 곱 관계입니다. 축분 질소 생성·휘산·기상 반응을 예측하는 학습·CFD 모형은 아닙니다.')


def _unknowns():
    return dict(actual_installation_paid_krw=None, actual_incremental_om_paid_krw=None,
                causal_policy_reduction_kg=None, secondary_pm25_reduction_kg=None,
                health_benefit_krw=None, full_net_benefit_krw=None)


def assess(data, request):
    if not isinstance(request, dict):
        raise ValueError('농축산 입력 형식을 확인하세요.')
    r = deepcopy(request)
    mode = r.get('mode')
    keys = ({'mode', 'question', 'observation_id', 'pollutant', 'temperature_basis', 'hours', 'period_note', 'confirmed'}
            if mode == 'public' else
            {'mode', 'question', 'site_note', 'pollutant', 'rows', 'confirmed', 'base_cost_krw', 'policy_cost_krw', 'cost_note'})
    if set(r) != keys or mode not in ('public', 'comparison'):
        raise ValueError('농축산 입력 항목을 확인하세요.')
    if r['confirmed'] is not True:
        raise ValueError('유량·농도의 같은 기준과 관측/가정·인과효과 경계를 확인하세요.')
    _text(r['question'], '질문')
    if r['pollutant'] not in POLLUTANTS:
        raise ValueError('물질을 확인하세요.')
    if mode == 'public':
        matches = [x for x in data['records']['observations'] if x['id'] == r['observation_id']]
        if len(matches) != 1:
            raise ValueError('공개 측정회차를 선택하세요.')
        o = matches[0]
        if r['temperature_basis'] not in ('indoor', 'outdoor', None):
            raise ValueError('온도 기준을 확인하세요.')
        if r['pollutant'] == 'NH3' and r['temperature_basis'] is None:
            raise ValueError('NH3 재계산에 사용할 온도 기준을 명시적으로 선택하세요.')
        _number(r['hours'], '회차 평균을 적용할 시나리오 시간 h', 0.000001, 8760, optional=True)
        _text(r['period_note'], '기간 전용 가정', required=r['hours'] is not None)
        t = None if r['temperature_basis'] is None else o[r['temperature_basis'] + '_temperature_c']
        c = o['concentrations'][r['pollutant']]
        z = flux(r['pollutant'], o['ventilation_m3_h'], c['background'], c['outlet'], t, 100.4436)
        result = dict(kg_h=z['kg_h'], g_head_h=None if z['kg_h'] is None else z['kg_h'] * 1000 / o['animals'],
                      period_mass_kg=None if z['kg_h'] is None or r['hours'] is None else z['kg_h'] * r['hours'],
                      published_annualized_ef_kg_head_year=c['reported_annualized_ef_kg_head_year'],
                      diagnostic_annualized_ef_kg_head_year=None if z['kg_h'] is None else z['kg_h'] * 8760 / o['animals'],
                      missing=z['missing'], **_unknowns())
        return _document(data, r, result, [dict(observation_id=o['id'], **z)], o)
    _text(r['site_note'], '같은 대상·기간·공간 경계')
    _text(r['cost_note'], '비용 범위', required=False)
    if not isinstance(r['rows'], list) or not 1 <= len(r['rows']) <= 1000:
        raise ValueError('시간순1~1,000개 비교 구간을 입력하세요.')
    total = 0.; covered = dict(base=0., policy=0.); mass = dict(base=0., policy=0.); rows = []
    for i, s in enumerate(r['rows'], 1):
        if not isinstance(s, dict) or set(s) != ROW_KEYS:
            raise ValueError(f'{i}구간 항목을 확인하세요.')
        for k in ('label', 'note'):
            _text(s[k], f'{i}구간 ' + k)
        if s['evidence'] not in EVIDENCE:
            raise ValueError(f'{i}구간 근거 구분을 확인하세요.')
        h = _number(s['hours'], f'{i}구간 시간 h', 0.000001, 8760)
        total += h
        row = dict(index=i, label=s['label'], hours=h, evidence=s['evidence'])
        for side in ('base', 'policy'):
            z = flux(r['pollutant'], *(s[side + '_' + k] for k in ('flow', 'inlet', 'outlet', 'temperature', 'pressure')))
            row[side + '_kg_h'] = z['kg_h']; row[side + '_missing'] = z['missing']
            row[side + '_mass_kg'] = None if z['kg_h'] is None else z['kg_h'] * h
            if z['kg_h'] is not None:
                covered[side] += h; mass[side] += z['kg_h'] * h
        row['difference_kg'] = (None if row['base_mass_kg'] is None or row['policy_mass_kg'] is None
                                else row['base_mass_kg'] - row['policy_mass_kg'])
        rows.append(row)
    if total > 8760:
        raise ValueError('총 시간은8,760h 이내입니다. 실제 연간 관측으로 간주하지 않습니다.')
    result = dict(hours=total, **_unknowns())
    for side in ('base', 'policy'):
        result[side + '_covered_hours'] = covered[side]
        result[side + '_known_subtotal_kg'] = mass[side] if covered[side] else None
        result[side + '_mass_kg'] = mass[side] if all(x[side + '_kg_h'] is not None for x in rows) else None
        _number(r[side + '_cost_krw'], side + ' 입력 비용 원', optional=True)
    result['difference_kg'] = (None if result['base_mass_kg'] is None or result['policy_mass_kg'] is None
                               else result['base_mass_kg'] - result['policy_mass_kg'])
    costs = all(r[s + '_cost_krw'] is not None for s in ('base', 'policy'))
    if costs:
        _text(r['cost_note'], '같은기간 비용의 포함 범위·근거·가격시점')
    result['scenario_cost_saving_krw'] = r['base_cost_krw'] - r['policy_cost_krw'] if costs else None
    return _document(data, r, result, rows)


def example_request(question='돈사 환기나 저단백 사료 변경의 암모니아 배출량과 비용을 비교해줘'):
    rows = []
    for i, h in enumerate((1., 1.)):
        rows.append(dict(label=f'구간{i+1}', hours=h, base_flow=1000. if i == 0 else 3000.,
                         policy_flow=2000., base_inlet=0., base_outlet=10. if i == 0 else 2.,
                         policy_inlet=0., policy_outlet=5., base_temperature=25., policy_temperature=25.,
                         base_pressure=101.325, policy_pressure=101.325, evidence='가정',
                         note='설명용 동시 유량·농도 가정. 사료 변경이나 실제 돈사 관측을 예측한 값이 아님.'))
    return dict(mode='comparison', question=question, pollutant='NH3', rows=rows, confirmed=True,
                site_note='같은 가상 돈방의 두1시간 구간. 유입·배기 ppm과 체적유량은 같은 실제상태·수분 기준이라고 가정.',
                base_cost_krw=None, policy_cost_krw=None, cost_note='')
