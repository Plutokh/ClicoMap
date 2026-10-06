"""Translate implementation percentages into explicit, replayable assumptions."""
from dataclasses import asdict
from clicomap.scenarios.regional import PolicyScenario, POLICY_SECTORS, POLLUTANTS

BASIS = 'policy_action_v1'
ACTION_LABELS = {
    ('ev_transition', 'persistent'): ('전기차로 전환할 내연기관 차량 비율 (%)', '대상 차량 100대 중 몇 대를 전기차로 바꿀까요?'),
    ('industrial_control', 'persistent'): ('저감시설을 도입할 사업장 비율 (%)', '대상 사업장 100곳 중 몇 곳에 저감시설을 설치할까요?'),
    ('vehicle_restriction', 'temporary'): ('차량 2부제에 참여할 차량 비율 (%)', '대상 차량 중 2부제에 참여하는 비율입니다. 운행 제한은 하루 절반으로 계산합니다.'),
    ('industrial_control', 'temporary'): ('사업장 가동을 줄일 비율 (%)', '평소 가동량을 기준으로 줄일 비율을 입력하세요.'),
}


def action_defaults(policy_type, effect_mode):
    # Screening assumptions, not measured adoption-to-emission causal effects.
    return dict(coverage=100., efficiency=70. if policy_type == 'industrial_control' and effect_mode == 'persistent' else 100.,
                compliance=100., activity=50. if policy_type == 'vehicle_restriction' else 100.)


def make_action(policy_type, effect_mode, targets, start, end, pollutant, amount, assumptions=None):
    p = action_defaults(policy_type, effect_mode) | (assumptions or {})
    note = ('실행량 환산 v1: 차량·사업장별 배출이 같고 시행 대상이 부문 배출을 대표한다고 가정. '
            '저감시설 효율 초기값 70%는 예비비교용 가정. 전기차는 배기배출만 대체하며 전력생산·비배기 배출은 제외. '
            '차량 2부제는 참여 차량 중 하루 50% 제한. 실제 정책 효과는 추가 검증 필요.')
    return asdict(PolicyScenario(policy_type, tuple(targets), start, end, amount,
        eligible_fraction=p['coverage']/100, efficiency=p['efficiency']/100,
        compliance_fraction=p['compliance']/100, activity_reduction_fraction=p['activity']/100,
        effect_mode=effect_mode, pollutants=(pollutant,), input_basis=BASIS,
        target_group='선택 지역의 도로 차량' if policy_type == 'vehicle_restriction' else '', assumption_note=note))


def missing_baseline(capss, targets, year, policy_type, pollutant):
    """Require all requested sector rows and finite values before accepting a policy."""
    if capss is None:
        return True
    col = POLLUTANTS[pollutant]
    for code in targets:
        rows = capss[capss.year.eq(year) & capss.sgg_code.eq(code)]
        rows = rows[rows.sector.isin(POLICY_SECTORS[policy_type])]
        if set(rows.sector) != set(POLICY_SECTORS[policy_type]) or col not in rows or rows[col].isna().any():
            return True
    return False
