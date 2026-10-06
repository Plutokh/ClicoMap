"""Source-specific full cessation; no transferable policy efficacy coefficient."""
import math
from datetime import date
from itertools import combinations

BASIS = 'shutdown_annual_v1'
SECTORS = ('에너지산업 연소', '제조업 연소')
SOURCE_URL = 'https://www.jekosae.or.kr/xml/23155/23155.pdf'
CONDITION = ('전면중단 산정: 출처를 입력한 대상 연소설비의 연간 배출량을 평가연도 365/366일로 균등 배분하고 '
             '중단일 동안 해당 배출이 발생하지 않는다고 가정합니다. 연간 활동량·배출계수 경로도 동일하게 적용합니다. '
             '부분 가동, 잔류·재가동 배출, 생산 이월·대체 발전과 국외 영향은 미반영이며 실제 감축 실적이나 농도 예측이 아닙니다.')
EVIDENCE = '입력 배출자료 기반 · 조건부 산정 (자료 진위·실효성 미검증)'
FOLLOW_UP = '대상·물질·기준연도 일치, 평상시 가동 여부와 일별 배출, 잔류·재가동·대체 생산 배출을 확인하세요.'


def is_shutdown(record):
    return record.get('input_basis') == BASIS


def validate_shutdown(policy):
    """Reject hidden multipliers and stale evidence fields, including on import."""
    if policy.input_basis != BASIS:
        if (policy.shutdown_baseline_tpy is not None or policy.shutdown_baseline_year is not None
                or policy.shutdown_source):
            raise ValueError('전면중단 근거는 전면중단 산정에서만 사용할 수 있습니다.')
        return
    amount, year = policy.shutdown_baseline_tpy, policy.shutdown_baseline_year
    if (type(amount) not in (int, float) or not math.isfinite(amount) or amount <= 0
            or type(year) is not int or not 2000 <= year < int(policy.start_date[:4])):
        raise ValueError('전면중단 대상의 양수 연간 배출량과 시행 전 기준연도가 필요합니다.')
    if not isinstance(policy.shutdown_source, str) or not 1 <= len(policy.shutdown_source.strip()) <= 1000:
        raise ValueError('배출자료 출처와 대상 설비를 1~1,000자로 입력해 주세요.')
    if (policy.policy_type != 'industrial_control' or policy.effect_mode != 'temporary'
            or len(policy.targets) != 1 or policy.pollutants is None or len(policy.pollutants) != 1
            or policy.pollutants[0] not in ('NOx', 'SOx')):
        raise ValueError('전면중단 산정은 한 지역의 연소설비 NOx 또는 SOx 일시 중단만 지원합니다.')
    if (policy.reduction_pct != 100 or policy.eligible_fraction != 1 or policy.efficiency != 1
            or policy.ramp_months or policy.implementation_lag_months or policy.excluded_fraction
            or policy.compliance_fraction != 1 or policy.activity_reduction_fraction != 1
            or policy.daily_start_hour != 0 or policy.daily_end_hour != 24
            or policy.time_activity_fraction != 1 or policy.active_dates is not None):
        raise ValueError('전면중단 산정은 지정 기간의 하루 전체 중단입니다. 부분 가동·추가 계수는 지원하지 않습니다.')


def inventory_fraction(policy, values, base_year):
    """Allocate a sourced cohort within its containing inventory, never above it."""
    if policy.shutdown_baseline_year != base_year:
        raise ValueError('전면중단 대상 배출량의 기준연도가 지역 배출자료와 다릅니다. 같은 연도 자료를 사용하세요.')
    if not len(values) or not all(math.isfinite(float(v)) and v >= 0 for v in values):
        raise ValueError('전면중단 산정에 필요한 지역 연소부문 배출자료가 부족합니다.')
    total = math.fsum(float(v) for v in values)
    amount = policy.shutdown_baseline_tpy
    if total <= 0 or (amount > total and not math.isclose(amount, total, rel_tol=1e-12, abs_tol=0.)):
        raise ValueError('대상 배출량이 같은 지역·물질·연도의 연소부문 배출량보다 큽니다. 단위·대상 범위를 확인하세요.')
    return min(1., amount / total)


def validate_overlap(policies):
    """A sourced cohort cannot be combined with an unidentified industrial cohort."""
    for a, b in combinations(policies, 2):
        if not (a.input_basis == BASIS or b.input_basis == BASIS):
            continue
        if a.policy_type != 'industrial_control' or b.policy_type != 'industrial_control':
            continue
        if not set(a.targets) & set(b.targets):
            continue
        if a.pollutants and b.pollutants and not set(a.pollutants) & set(b.pollutants):
            continue
        end_a = date.fromisoformat(a.end_date) if a.effect_mode == 'temporary' else date.max
        end_b = date.fromisoformat(b.end_date) if b.effect_mode == 'temporary' else date.max
        if max(date.fromisoformat(a.start_date), date.fromisoformat(b.start_date)) <= min(end_a, end_b):
            raise ValueError('전면중단 대상과 다른 사업장 대책이 겹칩니다. A/B로 나누어 비교해 주세요.')
