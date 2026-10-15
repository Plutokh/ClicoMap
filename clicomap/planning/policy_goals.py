"""Explicit net-emission goals for early policy screening, never inferred efficacy."""
from dataclasses import asdict
from itertools import combinations
from datetime import date
from clicomap.scenarios.industrial_shutdown import is_shutdown

from clicomap.scenarios.regional import PolicyScenario, POLICY_SECTORS, POLLUTANTS
from .policy_actions import no_industrial_target

GOAL_CONDITION = ('목표 달성 가정: 입력한 비율만큼 해당 지역·부문의 배출이 줄어드는 경우를 비교합니다. '
                  '필요한 차량·시설 수나 실제 달성 가능성·정책 효과를 예측한 결과가 아닙니다.')
BASIS_LABELS = {'detailed': '세부 가정 기반', 'emission_goal': '목표 달성 가정', 'policy_action_v1': '정책 실행량 기반'}


def is_goal(record):
    return record.get('input_basis', 'detailed') == 'emission_goal'


def make_goal(policy_type, effect_mode, targets, start, end, pollutant, reduction, note=''):
    return asdict(PolicyScenario(policy_type, tuple(targets), start, end, reduction,
        effect_mode=effect_mode, pollutants=(pollutant,), input_basis='emission_goal',
        target_group='도로 부문 전체의 배출 감축 목표 · 시행 규모 미산정' if policy_type == 'vehicle_restriction' else '',
        assumption_note=note))


def comparison_basis(draft, plan=None):
    plans = ['reference'] if draft.get('reference_mode') == 'planned' else []
    plans += [plan] if plan else (['A', 'B'] if draft.get('b_enabled') else ['A'])
    goals = any(is_goal(spec) for key in plans for spec in draft['plans'][key])
    shutdown = any(is_shutdown(spec) for key in plans for spec in draft['plans'][key])
    return '목표 달성 가정 포함' if goals else '전면중단 자료 산정 포함' if shutdown else '세부 가정 기반'


def validate_goal_overlap(records):
    """A whole-sector goal cannot be added to another measure on the same inventory.

    Existing detailed-policy overlap semantics are unchanged. Persistent measures
    remain active after deployment ends, so end_date is not their overlap bound.
    """
    for a, b in combinations(records, 2):
        if no_industrial_target(a) or no_industrial_target(b):
            continue
        action = a.get('input_basis') == 'policy_action_v1' or b.get('input_basis') == 'policy_action_v1'
        if not (is_goal(a) or is_goal(b) or is_shutdown(a) or is_shutdown(b) or action):
            continue
        if not set(a['targets']) & set(b['targets']):
            continue
        if not set(POLICY_SECTORS[a['policy_type']]) & set(POLICY_SECTORS[b['policy_type']]):
            continue
        if not set(a.get('pollutants') or POLLUTANTS) & set(b.get('pollutants') or POLLUTANTS):
            continue
        end_a = a['end_date'] if a.get('effect_mode', 'persistent') == 'temporary' else '9999-12-31'
        end_b = b['end_date'] if b.get('effect_mode', 'persistent') == 'temporary' else '9999-12-31'
        if max(date.fromisoformat(a['start_date']), date.fromisoformat(b['start_date'])) <= min(date.fromisoformat(end_a), date.fromisoformat(end_b)):
            if is_shutdown(a) or is_shutdown(b):
                raise ValueError('전면중단 대상과 같은 지역·물질·기간의 사업장 대책이 겹칩니다. 중복 대상을 구별할 자료가 없어 합산할 수 없습니다. A/B로 나누어 비교해 주세요.')
            if action:
                raise ValueError('같은 지역·기간의 정책 대상이 겹칩니다. 기존 정책의 실행 비율을 수정하거나 A/B로 나누어 비교해 주세요.')
            raise ValueError('같은 지역·물질·기간의 같은 부문 목표가 겹칩니다. 하나의 합산 목표로 수정하거나 A/B로 나누어 비교해 주세요.')
