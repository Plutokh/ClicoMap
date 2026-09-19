"""KST calendar-day schedules. Time shares describe activity, not hours / 24."""
from datetime import date
import math
import pandas as pd


def validate_schedule(policy):
    for key in ('excluded_fraction', 'compliance_fraction', 'activity_reduction_fraction', 'time_activity_fraction'):
        value = getattr(policy, key)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not 0 <= value <= 1:
            raise ValueError('대상 제외·준수율·주행 감소·시간대 활동 비중은 0~100%여야 합니다.')
    if (type(policy.daily_start_hour) is not int or type(policy.daily_end_hour) is not int
            or not 0 <= policy.daily_start_hour < policy.daily_end_hour <= 24):
        raise ValueError('운영 시간은 같은 날의 0~24시 안에서 시작 < 종료로 입력해 주세요.')
    if policy.daily_start_hour == 0 and policy.daily_end_hour == 24 and policy.time_activity_fraction != 1:
        raise ValueError('하루 전체 운영의 시간대 활동 비중은 100%여야 합니다.')
    if not isinstance(policy.assumption_note, str) or len(policy.assumption_note) > 4000:
        raise ValueError('정책 근거는 4,000자 이하의 문장이어야 합니다.')
    if not isinstance(policy.target_group, str) or len(policy.target_group) > 200:
        raise ValueError('대상 차량군은 200자 이하로 입력해 주세요.')
    if policy.active_dates is not None:
        dates = policy.active_dates
        if not isinstance(dates, (list, tuple)) or not 1 <= len(dates) <= 366:
            raise ValueError('실제 시행일을 1~366일 선택해 주세요.')
        for day in dates:
            if not isinstance(day, str) or date.fromisoformat(day).isoformat() != day:
                raise ValueError('시행일은 YYYY-MM-DD 형식이어야 합니다.')
            if not policy.start_date <= day <= policy.end_date:
                raise ValueError('실제 시행일은 운영 시작일과 종료일 사이여야 합니다.')
        if len(set(dates)) != len(dates):
            raise ValueError('실제 시행일이 중복되었습니다.')
    if policy.effect_mode == 'persistent' and (policy.active_dates is not None
            or policy.daily_start_hour != 0 or policy.daily_end_hour != 24 or policy.time_activity_fraction != 1):
        raise ValueError('지속형 대책에는 일시 운영 일정을 지정할 수 없습니다.')
    if policy.policy_type == 'vehicle_restriction':
        if policy.effect_mode != 'temporary' or policy.ramp_months or policy.implementation_lag_months or policy.efficiency != 1:
            raise ValueError('차량 2부제는 지연·확대 없는 일시 운영이며 별도의 준수율을 사용합니다.')
        if not policy.target_group.strip():
            raise ValueError('차량 2부제의 대상 차량군을 입력해 주세요.')
    elif (policy.excluded_fraction != 0 or policy.compliance_fraction != 1
          or policy.activity_reduction_fraction != 1 or policy.target_group):
        raise ValueError('차량 운행제한 전용 입력은 차량 2부제에서만 사용합니다.')


def deployment_fraction(policy, when):
    """Installed share of the target, retained after deployment completion."""
    when, start, end = pd.Timestamp(when), policy.effective_start(), pd.Timestamp(policy.end_date)
    if when < start or (when > end and policy.effect_mode == 'temporary'):
        return 0.0
    ramp_days = ((start + pd.DateOffset(months=int(policy.ramp_months))) - start).days
    return 1.0 if ramp_days == 0 else min(1.0, ((min(when, end) - start).days + 1) / ramp_days)


def schedule_fraction(policy, when):
    if policy.effect_mode == 'temporary' and policy.active_dates is not None:
        if str(pd.Timestamp(when).date()) not in policy.active_dates:
            return 0.0
    fraction = deployment_fraction(policy, when) * policy.time_activity_fraction
    if policy.policy_type == 'vehicle_restriction':
        fraction *= (1 - policy.excluded_fraction) * policy.compliance_fraction * policy.activity_reduction_fraction
    return fraction


def is_operating(policy, when):
    day = pd.Timestamp(when)
    if day < policy.effective_start():
        return False
    if policy.effect_mode == 'persistent':
        return True
    return day <= pd.Timestamp(policy.end_date) and (policy.active_dates is None or str(day.date()) in policy.active_dates)
