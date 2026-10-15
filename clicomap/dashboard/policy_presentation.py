"""Presentation helpers: never promote screening to validated concentrations."""
from dataclasses import asdict
import json
import numpy as np

POLICY_LABELS = {'ev_transition': '전기차 전환', 'industrial_control': '사업장 배출저감', 'vehicle_restriction': '차량 2부제'}
SPECIES_LABELS = {'NOx': 'NOx · 질소산화물', 'SOx': 'SOx · 황산화물', 'PM2.5': 'PM2.5 · 직접 배출 먼지',
                  'VOC': 'VOC · 휘발성유기화합물', 'NH3': 'NH3 · 암모니아'}
PLAN_LABELS = {'regional_policies': 'A안', 'regional_policies_b': 'B안', 'regional_reference_policies': '기준 계획'}

def policy_identity(spec):
    from clicomap.scenarios.regional import PolicyScenario
    record = asdict(PolicyScenario(**spec))
    record.pop('assumption_note', None)
    record.pop('input_basis', None)
    record['targets'] = sorted(record['targets'])
    if record['pollutants'] is not None:
        record['pollutants'] = sorted(record['pollutants'])
    if record['active_dates'] is not None:
        record['active_dates'] = sorted(record['active_dates'])
    for key in ['reduction_pct', 'eligible_fraction', 'efficiency', 'ramp_months', 'implementation_lag_months']:
        record[key] = float(record[key])
    return json.dumps(record, sort_keys=True)

def change_label(value, unit='t/년'):
    if not np.isfinite(value):
        return '자료 부족'
    if abs(value) < 1e-9:
        return '변화 없음'
    if unit in ('µg/m³', 'μg/m³'):
        amount = f'{abs(value):.3f}' if abs(value) >= .001 else f'{abs(value):.3g}'
    else:
        amount = f'{abs(value):,.1f}' if abs(value) >= .1 else f'{abs(value):.3g}'
    return f'{amount} {unit} {"감소" if value < 0 else "증가"}'

def amount_label(value):
    return f'{value:,.1f} t/년' if np.isfinite(value) else '자료 부족'

def policy_description(spec, names):
    places = [names.get(code, code) for code in spec['targets']]
    place = places[0] + (f' 외 {len(places)-1}곳' if len(places) > 1 else '')
    from clicomap.planning.policy_actions import no_industrial_target
    if no_industrial_target(spec):
        from clicomap.planning.policy_actions import AUTO_NO_TARGET
        if not spec.get('assumption_note', '').startswith(AUTO_NO_TARGET):
            return f'사업장 배출저감 · 이전 계획의 대상 비중 0% · {place}'
        return f'사업장 배출저감 · 대상 사업장 없음 · 효과 0 · {place}'
    from clicomap.scenarios.industrial_shutdown import is_shutdown
    if is_shutdown(spec):
        return f'연소설비 전면중단 · 대상 배출 {spec["shutdown_baseline_tpy"]:g} t/년 · {place}'
    title = '사업장 일시 가동제한' if spec['policy_type'] == 'industrial_control' and spec.get('effect_mode') == 'temporary' else POLICY_LABELS[spec['policy_type']]
    goal = '배출 목표 ' if spec.get('input_basis') == 'emission_goal' else ''
    return f'{title} {goal}{spec["reduction_pct"]:g}% · {place}'

def user_error(exc):
    if str(exc).startswith(('공식 대상 없음', '선택 대상의 모든 해당 부문')):
        return str(exc)
    translations = {
        'five years': '확인 날짜를 기준연도 다음 해부터 5년 이내로 선택해 주세요.',
        'double-counting historical': '이미 기준 배출자료에 포함된 정책일 수 있습니다. 더 이른 기준연도를 고르거나 정책 시작일을 확인해 주세요.',
        'Duplicate identical': '같은 정책이 이미 있습니다. 기존 정책을 수정하거나 중복을 삭제해 주세요.',
        'lacks this pollutant baseline': '선택 지역·부문의 배출자료가 부족해 계산을 멈췄습니다. 물질이나 대상 지역을 확인해 주세요.',
        'at most 366': '종료일은 시작일 이후여야 하며, 한 번에 최대 366일까지 비교할 수 있습니다.',
        'Sensitivity must': '농도 변환계수는 낮음 ≤ 기준 ≤ 높음 순서로 입력해 주세요.',
        'commissioning after': '가동 지연을 적용한 시작일이 종료일보다 늦습니다. 기간을 늘려 주세요.',
        'End date precedes': '종료일은 시작일과 같거나 그 이후여야 합니다.',
        'Select unique known target': '정책을 적용할 시군구를 한 곳 이상 선택해 주세요.',
        'Select unique known pollutants': '정책이 줄이는 배출물질을 하나 이상 선택해 주세요.',
        'Name the shared external': '외부 조건의 이름을 입력해 주세요. 국외 유입을 0으로 두는 설정은 아닙니다.',
        'No observed CAPSS': '선택한 연도의 배출자료가 없습니다. 다른 기준연도를 선택해 주세요.',
    }
    return next((text for token, text in translations.items() if token in str(exc)),
                '입력 또는 자료를 확인할 수 없어 계산을 멈췄습니다. 상세 원인을 확인해 주세요.')
