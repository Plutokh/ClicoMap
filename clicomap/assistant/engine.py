"""Deterministic one-region road restriction adapter; never infer policy efficacy."""
from copy import deepcopy
from dataclasses import asdict
from datetime import date, timedelta
import math

from clicomap.planning.acute_health import default_profile
from clicomap.planning.drafts import new_draft
from clicomap.planning.service import evaluate_plan
from clicomap.scenarios.regional import PolicyScenario

PERCENTAGES = ('target_share', 'restriction', 'compliance', 'excluded', 'time_share')
REQUIRED = {'region', 'region_name', 'start', 'days', 'base_year', 'target_group',
            *PERCENTAGES, 'daily_start_hour', 'daily_end_hour', 'source_note',
            'cost_fixed', 'cost_daily', 'cost_source', 'price_year', 'health_mode',
            'population', 'population_source', 'pm25_per_1000_tpy', 'assumptions_confirmed'}
LABELS = dict(region='시군구', region_name='지역 이름', target_group='대상 차량군',
              source_note='정책 비율의 근거 또는 가정', target_share='대상 배출 비중',
              restriction='주행 감소율', compliance='규제 준수율', excluded='면제·제외 비율',
              time_share='시간대 활동 비중', cost_fixed='추가 준비비', cost_daily='일당 운영비',
              cost_source='비용 근거', population_source='인구 출처', question='질문',
              days='시행 일수', base_year='배출 기준연도', price_year='가격 기준연도',
              daily_start_hour='시작 시각', daily_end_hour='종료 시각')


def _number(value, label, low=0., high=1e12):
    label = LABELS.get(label, label)
    if type(value) not in (float, int) or not math.isfinite(value) or not low <= value <= high:
        raise ValueError(f'{label}: {low:g}~{high:g} 범위의 유한한 숫자가 필요합니다.')


def validate_spec(spec):
    if not isinstance(spec, dict) or not REQUIRED <= spec.keys() or spec.keys() - REQUIRED - {'question'}:
        raise ValueError('정책 질문의 필수 조건을 확인해 주세요.')
    for key, limit in [('region', 5), ('region_name', 120), ('target_group', 200), ('source_note', 3000)]:
        value = spec[key]
        if not isinstance(value, str) or not value.strip() or len(value) > limit:
            raise ValueError(f'{LABELS[key]}: 비어 있지 않은 조건과 근거가 필요합니다.')
    for key, limit in [('cost_source', 2000), ('population_source', 2000), ('question', 4000)]:
        if not isinstance(spec.get(key, ''), str) or len(spec.get(key, '')) > limit:
            raise ValueError(f'{LABELS[key]}: 설명의 길이와 형식을 확인해 주세요.')
    if not spec['region'].isdigit() or len(spec['region']) != 5:
        raise ValueError('시군구 코드를 확인해 주세요.')
    for key, low, high in [('days', 1, 30), ('base_year', 2000, 2100), ('price_year', 2000, 2100),
                           ('daily_start_hour', 0, 23), ('daily_end_hour', 1, 24)]:
        if type(spec[key]) is not int or not low <= spec[key] <= high:
            raise ValueError(f'{LABELS[key]}: {low}~{high} 범위의 정수가 필요합니다.')
    try:
        start = date.fromisoformat(spec['start'])
        if start.isoformat() != spec['start']:
            raise ValueError
    except (TypeError, ValueError):
        raise ValueError('시행 시작일을 YYYY-MM-DD로 입력해 주세요.') from None
    for key in PERCENTAGES:
        _number(spec[key], key, high=100.)
    for key in ('cost_fixed', 'cost_daily'):
        if spec[key] is not None:
            _number(spec[key], key)
    if spec['cost_fixed'] is not None and spec['cost_daily'] is not None and not spec['cost_source'].strip():
        raise ValueError('비용 근거·포함 범위를 입력해 주세요. 0이면 제외·무비용 사유가 필요합니다.')
    _number(spec['pm25_per_1000_tpy'], '농도 환산 가정', high=100.)
    if spec['population'] is not None:
        _number(spec['population'], '평가 인구', high=1e8)
        if not spec['population_source'].strip():
            raise ValueError('평가 인구의 기준일과 출처가 필요합니다.')
    if spec['health_mode'] not in ('none', 'illustrative'):
        raise ValueError('건강평가 방식을 확인해 주세요.')
    if spec['assumptions_confirmed'] is not True:
        raise ValueError('입력 조건과 가정의 적용 범위를 먼저 확인해 주세요.')
    return deepcopy(spec)


def build_request(spec):
    spec = validate_spec(spec)
    start = date.fromisoformat(spec['start'])
    end = start + timedelta(days=spec['days'] - 1)
    draft = new_draft('emissions', spec['region'], spec['base_year'], 'short_term')
    draft.update(name=spec['region_name'] + ' 차량 운행제한', start=start.isoformat(),
                 end=end.isoformat(), year=start.year, end_year=end.year,
                 input_note=spec['source_note'])
    policy = PolicyScenario('vehicle_restriction', (spec['region'],), start.isoformat(), end.isoformat(),
        spec['target_share'], effect_mode='temporary', target_group=spec['target_group'],
        excluded_fraction=spec['excluded'] / 100, compliance_fraction=spec['compliance'] / 100,
        activity_reduction_fraction=spec['restriction'] / 100,
        active_dates=tuple((start + timedelta(days=i)).isoformat() for i in range(spec['days'])),
        daily_start_hour=spec['daily_start_hour'], daily_end_hour=spec['daily_end_hour'],
        time_activity_fraction=spec['time_share'] / 100, pollutants=('NOx',), input_basis='detailed',
        assumption_note=spec['source_note'])
    draft['plans']['A'] = [asdict(policy)]
    if spec['health_mode'] == 'illustrative' and spec['population'] is not None:
        profile = default_profile(spec['population'])
        profile['pm25_per_1000_tpy'] = spec['pm25_per_1000_tpy']
        draft['acute_health'] = profile
    return draft


def evaluate_request(spec, inputs):
    spec = validate_spec(spec)
    if spec['region'] not in inputs.codes:
        raise ValueError('선택 지역은 현재 자료의 지원 범위에 없습니다.')
    draft = build_request(spec)
    calculation = evaluate_plan(draft, inputs)
    selected = next(r for r in calculation['records'] if r['region'] == spec['region'] and r['plan'] == 'A')
    inventory = inputs.capss.loc[(inputs.capss.sgg_code == spec['region']) &
        (inputs.capss.year == spec['base_year']) & (inputs.capss.sector == '도로이동오염원')]
    annual = float(inventory.nox_tpy.iloc[0]) if len(inventory) == 1 else None
    if annual is not None and not math.isfinite(annual):
        annual = None
    costs = (spec['cost_fixed'] + spec['cost_daily'] * spec['days']
             if spec['cost_fixed'] is not None and spec['cost_daily'] is not None else None)
    health = calculation.get('acute_health_result')
    central = health['plans'][0] if health and health['plans'][0]['status'] == 'complete' else None
    def metric(key, label, value, unit, basis, source, *, data=False):
        return dict(key=key, label=label, value=value, unit=unit,
                    status='missing' if value is None else 'data' if data else 'conditional',
                    basis=basis, source=source)
    from clicomap.planning.capss_inventory import source_label
    metrics = [
        metric('road_inventory', '도로 NOx 연간 배출 인벤토리', annual, 't/년',
               ('공식 상세자료 보고값 소계 · 빈칸 원인 미확인 · 정책 실측 효과 아님'
                if spec['base_year']==2020 and inputs.capss.attrs.get('capss_2020',{}).get('status')=='reported_subtotals'
                else '보유 공식 인벤토리 추정치 · 정책 실측 효과 아님'),
               source_label(inputs.versions,spec['base_year']) or f'CAPSS {spec["base_year"]} · capss_sector_yearly.parquet', data=True),
        metric('emission_reduction', '기간 NOx 배출 감축량', selected['reduction_tonnes'], 't',
               '일별 균등 배분 재고 × 대상·제외·준수·주행감소·활동 비중', spec['source_note']),
        metric('public_cost', '추가 공공 집행비', costs, '백만원',
               f'준비비 + 일당 운영비 × {spec["days"]}일 · {spec["price_year"]}년 가격 · 사용자 시나리오', spec['cost_source'] or '비용 근거 미입력'),
        metric('population', '건강평가 인구 입력', spec['population'], '명',
               '입력 인구자료 · 시행일과 기준일 차이 확인', spec['population_source'], data=True),
        metric('avoided_cases', '회피 사망 기대값', central['avoided_cases']['central'] if central else None, '기대건',
               '선형 농도환산 가정 + 국내 단기 연구의 지수형 위험함수 · 종료 다음 날 포함',
               'https://doi.org/10.4178/epih.e2022052' if central else '정책 농도반응 자료 미연결 또는 참고평가 미선택/자료 부족'),
        metric('health_benefit', '건강위험 감소의 금전 환산', central['benefit_million_krw']['central'] if central else None,
               '백만원', '2024년 가격 VSL 대표값 · 공공예산 절감액 아님',
               'https://doi.org/10.5620/eht.e2017020' if central else '건강평가 미산출'),
    ]
    assumptions = [spec['source_note'],
        f'대상 배출 {spec["target_share"]:g}% · 제외 {spec["excluded"]:g}% · 준수율 {spec["compliance"]:g}% · 주행감소 {spec["restriction"]:g}% · 시간대 활동 {spec["time_share"]:g}%.',
        f'CAPSS {spec["base_year"]}년 재고를 시행연도에 유지하고 일별 균등 배분. 주말 포함 연속 달력일.']
    if costs is not None:
        assumptions.append(f'비용은 실제 지출 인증이 아닌 입력 조건의 합계. {spec["cost_source"]}')
    if central:
        assumptions.extend([f'배출 1,000 t/년 상당 감축당 PM2.5 {spec["pm25_per_1000_tpy"]:g} µg/m³ 감소의 선형 참고 가정.',
                            health['baseline_note'], health['note']])
    limitations = ['정책 인과효과·미래 농도 예측은 검증하지 않았습니다.',
        '교통망·속도·우회·반동·대체 교통·대기화학과 다물질 상호작용은 계산하지 않습니다.',
        '민간 시간·생산 손실과 전체 사회적 비용은 미산출입니다. 순편익·B/C를 확정하지 않습니다.',
        '농도 변화의 실증 연결이 없으면 건강 결과는 미산출 또는 명시적으로 선택한 가정 기반 참고값입니다.']
    if costs is None:
        limitations.append('추가 준비비·일당 운영비 중 누락 항목이 있어 공공 집행비는 미산출입니다. 미입력은 0이 아닙니다.')
    if central and spec['price_year'] != 2024:
        limitations.append('집행비와 건강 금전환산의 가격연도가 달라 직접 차감·비교할 수 없습니다.')
    return dict(version=1, request=deepcopy(spec), calculation=calculation, metrics=metrics,
        assumptions=assumptions, limitations=limitations, model=[
            '배출 감축은 대상·제외·준수·주행 감소·활동 비중을 곱하는 조건부 비례 모형입니다.',
            '일별 시행일·운영시간을 적용합니다. 시간대 활동 비중을 시간/24로 추정하지 않습니다.',
            '건강 참고값의 배출→농도 경로는 선형이며 검증된 대기화학 모형이 아닙니다.',
            '건강 위험함수는 지수형이고 당일·전일 평균과 종료 다음 날 지연효과를 반영합니다.',
            '비선형 위험함수가 선형 농도 가정의 실증 타당성을 보완하지 않습니다.'])
