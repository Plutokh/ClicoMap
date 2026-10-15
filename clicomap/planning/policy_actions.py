"""Translate implementation percentages into explicit, replayable assumptions."""
from dataclasses import asdict
from clicomap.scenarios.emission_inventory import complete_inventory
from clicomap.scenarios.industrial_shutdown import is_shutdown
from clicomap.scenarios.regional import PolicyScenario, POLICY_SECTORS, POLLUTANTS

BASIS = 'policy_action_v1'
NO_TARGET = '정책 대상 사업장 없음 · 사용자 확인.'
AUTO_NO_TARGET = '공식 자료의 정책 대상 없음 · 자동 판별.'
NOTICE_PREFIX = '산업 정책 안내 · '


def no_industrial_target(record):
    """Explicit declaration, stored using the existing zero coverage contract."""
    if record.get('policy_type') != 'industrial_control' or is_shutdown(record):
        return False
    note = record.get('assumption_note', '')
    zero = record.get('reduction_pct') == 0 if record.get('input_basis') == 'emission_goal' else record.get('eligible_fraction') == 0
    return zero and (note.startswith(AUTO_NO_TARGET) or record.get('input_basis') == BASIS and note.startswith(NO_TARGET))


def automatic_absence(record, reports):
    from copy import deepcopy
    from .policy_readiness import all_absent, absence_signature
    result = deepcopy(record)
    if result['policy_type'] == 'industrial_control' and not is_shutdown(result) and all_absent(reports):
        if result.get('input_basis') == 'emission_goal':
            result['reduction_pct'] = 0.
        else:
            result['eligible_fraction'] = 0.
        evidence = reports[0]['evidence']
        note = result.get('assumption_note', '').removeprefix(NO_TARGET).lstrip()
        if note.startswith(AUTO_NO_TARGET):
            note = note.partition('\n')[2]
        result['assumption_note'] = (f'{AUTO_NO_TARGET} {evidence["year"]}년 대상 범위 · '
            f'{evidence["source_url"]} · 근거 묶음 SHA256 {absence_signature(reports)}\n' + note)
    return result


def zero_industrial_baseline(capss, targets, year, pollutant):
    if capss is None or 'year' not in capss:
        return False
    rows = capss.loc[capss.year.eq(year)]
    sectors, col = POLICY_SECTORS['industrial_control'], POLLUTANTS[pollutant]
    return (complete_inventory(rows, targets, sectors, col)
            and rows.loc[rows.sgg_code.isin(targets) & rows.sector.isin(sectors), col].eq(0).all())


def industrial_target_notices(draft, capss):
    if draft['workflow'] != 'emissions':
        return []
    from .drafts import active_reference
    packages = {'reference': active_reference(draft), 'A': draft['plans']['A']}
    if draft['b_enabled']:
        packages['B'] = draft['plans']['B']
    notices = []
    for plan, records in packages.items():
        label = '기준 계획' if plan == 'reference' else plan + '안'
        for record in records:
            if record['policy_type'] != 'industrial_control':
                continue
            declared = no_industrial_target(record)
            if not declared and record.get('pollutants') is not None and draft['pollutant'] not in record['pollutants']:
                continue
            for code in record['targets']:
                if declared:
                    reason = ('공식 자료에서 정책 대상 없음이 확인되어 배출 저감효과가 없습니다 (0 t, 자동 판별).'
                        if record.get('assumption_note', '').startswith(AUTO_NO_TARGET) else
                        '이전 계획의 사용자 확인으로 대상 비중 0%를 적용했습니다. 현재 자료의 대상 없음 판정은 아닙니다.')
                elif not is_shutdown(record) and zero_industrial_baseline(capss, [code], draft['base_year'], draft['pollutant']):
                    reason = f'{draft["base_year"]}년 {draft["pollutant"]} 대상 산업 부문 배출량이 0이므로 배출 저감효과가 없습니다 (0 t).'
                else:
                    continue
                notices.append(f'{NOTICE_PREFIX}{label} · {code}: {reason}')
    return list(dict.fromkeys(notices))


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


def make_action(policy_type, effect_mode, targets, start, end, pollutant, amount, assumptions=None, *, no_target=False):
    p = action_defaults(policy_type, effect_mode) | (assumptions or {})
    note = ('실행량 환산 v1: 차량·사업장별 배출이 같고 시행 대상이 부문 배출을 대표한다고 가정. '
            '저감시설 효율 초기값 70%는 예비비교용 가정. 전기차는 배기배출만 대체하며 전력생산·비배기 배출은 제외. '
            '차량 2부제는 참여 차량 중 하루 50% 제한. 실제 정책 효과는 추가 검증 필요.')
    if no_target:
        if policy_type != 'industrial_control':
            raise ValueError('대상 사업장 없음은 산업 정책에서만 선택하세요.')
        p['coverage'] = 0.
        note = NO_TARGET + ' ' + note
    return asdict(PolicyScenario(policy_type, tuple(targets), start, end, amount,
        eligible_fraction=p['coverage']/100, efficiency=p['efficiency']/100,
        compliance_fraction=p['compliance']/100, activity_reduction_fraction=p['activity']/100,
        effect_mode=effect_mode, pollutants=(pollutant,), input_basis=BASIS,
        target_group='선택 지역의 도로 차량' if policy_type == 'vehicle_restriction' else '', assumption_note=note))


def missing_baseline(capss, targets, year, policy_type, pollutant):
    """Require all requested sector rows and finite values before accepting a policy."""
    if capss is None or 'year' not in capss:
        return True
    return not complete_inventory(capss.loc[capss.year.eq(year)], targets,
                                  POLICY_SECTORS[policy_type], POLLUTANTS[pollutant])
