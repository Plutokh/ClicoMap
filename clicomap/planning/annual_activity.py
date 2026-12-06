"""Activity mass from daily rates and confirmed operating days."""

from math import isfinite


def assess(fields):
    rate=fields.get('daily_throughput_kg')
    if type(rate) not in (int,float) or not isfinite(rate) or not 0<=rate<=1e9:
        raise ValueError('하루 실제 처리량을 0 이상의 kg 또는 톤으로 알려주세요.')
    days=fields.get('annual_operating_days')
    if type(days) is not int or not 0<=days<=366:
        raise ValueError('연간 실제 가동일수는 0~366일의 정수로 알려주세요.')
    span=fields.get('policy_duration_days')
    live=fields.get('policy_operating_days')
    if span is not None and (type(span) is not int or not 1<=span<=366):
        raise ValueError('정책 시행기간은 1~366일의 정수로 알려주세요.')
    if live is not None and (type(live) is not int or not 0<=live<=(span or 366)):
        raise ValueError('정책 기간 내 실제 가동일수는 시행기간 이내로 알려주세요.')
    return {'annual_kg':rate*days,'policy_kg':None if live is None else rate*live}
