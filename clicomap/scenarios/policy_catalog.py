"""Policy templates shared by input screens and document validation."""

CATALOG_VERSION = 'long_short_v3_sourced_shutdown'
PROJECT_LABELS = {'long_term': '장기 저감 계획', 'short_term': '단기 저감 실행'}
POLICY_CATALOG = {
    '전기차 전환': ('ev_transition', 'persistent', 'long_term'),
    '사업장 저감시설 도입': ('industrial_control', 'persistent', 'long_term'),
    '차량 2부제': ('vehicle_restriction', 'temporary', 'short_term'),
    '사업장 일시 가동제한': ('industrial_control', 'temporary', 'short_term'),
}


def kinds_for(project_kind):
    return {label: (kind, effect) for label, (kind, effect, project) in POLICY_CATALOG.items()
            if project_kind == 'legacy' or project == project_kind}


def validate_project_policy(project_kind, policy):
    if project_kind in PROJECT_LABELS and (policy.policy_type, policy.effect_mode) not in kinds_for(project_kind).values():
        raise ValueError('이 화면에서는 해당 유형의 대책을 추가할 수 없습니다. 장기·단기 혼합 계획은 후속 기능입니다.')
