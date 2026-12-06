"""Project same-heat LNG replacement effects for a separately established quantity."""

from datetime import date
from math import fsum, isfinite

import pandas as pd

from .calendar_activity import activity, validate_profile
from .portfolio_units import boiler_balance


REFERENCE_CHOICE = '일반 LNG에서 저NOx 콘덴싱 LNG로 교체하는 공개 계수 적용'
USER_ASSUMPTION = '사용자가 가정한 설치 규모'
USER_RECORD = '사용자가 제공한 설치 완료 규모 · 현장 검증 전'

FIELDS = {
    'effect_units': ('가정 설치 대수', '대'),
    'effect_start': ('효과 평가 시작일', ''),
    'effect_end': ('효과 평가 종료일', ''),
    'effect_months': ('효과 평가 기간', '개월'),
    'effect_annual_gas': ('교체 전 대당 연간 가스 사용량', 'm³/대/년'),
    'effect_efficiency': ('교체 전 보일러 효율', '%'),
    'effect_price': ('가스 변동단가', '원/m³'),
}


def window(fields):
    start = date.fromisoformat(fields['effect_start']) if 'effect_start' in fields else None
    end = date.fromisoformat(fields['effect_end']) if 'effect_end' in fields else None
    months = fields.get('effect_months')
    if months is not None and (type(months) is not int or not 1<=months<=36):
        raise ValueError('효과를 평가할 기간을 1–36개월 안에서 알려주세요.')
    if start is not None:
        if months is not None:
            implied = (pd.Timestamp(start)+pd.DateOffset(months=months)-pd.Timedelta(days=1)).date()
            if end is not None and end!=implied:
                raise ValueError('효과 평가 개월 수와 종료일이 다릅니다. 어느 기간을 적용할까요?')
            end = implied
        if end is not None and not start<=end<(pd.Timestamp(start)+pd.DateOffset(years=3)).date():
            raise ValueError('효과 평가 기간의 시작·종료일을 최대 36개월 안에서 알려주세요.')
    return start,end


def count(fields,work):
    basis = fields.get('effect_count_basis')
    if basis=='assumed':
        return fields.get('effect_units'),USER_ASSUMPTION
    if basis=='reported':
        return work['counts'].get('installed'),USER_RECORD
    return None,None


def assess(fields,work):
    if not fields.get('effect_requested'):
        return None
    units,basis = count(fields,work)
    if units is not None and (type(units) is not int or not 0<=units<=10**7 or
                                    work['target'] is not None and units>work['target']):
        raise ValueError('설치 대수는 지원 대상 이하의 정수로 알려주세요. 대상이 바뀌었다면 새 대상 가구 수도 알려주세요.')
    for key,lo,hi in (('effect_annual_gas',0,1e7),('effect_efficiency',1,100),('effect_price',0,1e6)):
        if key in fields:
            value = fields[key]
            if type(value) not in (int,float) or not isfinite(value) or not lo<=value<=hi:
                raise ValueError(FIELDS[key][0]+'의 값과 단위를 확인해 주세요.')
    start,end = window(fields)
    if fields.get('effect_count_basis')=='reported' and start is not None and fields.get('as_of') and start.isoformat()<fields['as_of']:
        raise ValueError('집계된 설치 완료 대수로 계산하려면 효과 평가 시작일을 그 집계일 이후로 알려주세요.')
    reference = fields.get('effect_reference')
    if units is None or start is None or end is None or not reference:
        return None

    boiler = reference['boiler']
    annual = fields.get('effect_annual_gas',boiler['annual_reference_m3_assumption'])
    eta = fields.get('effect_efficiency',boiler['reference_efficiency_assumption']*100)/100
    after_eta = boiler['policy_efficiency_reference']
    shares = validate_profile(reference['profile'])
    clock = activity(start.isoformat(),end.isoformat(),annual_gas_m3=annual,monthly_shares=shares)
    before = units*clock['seasonal_gas_m3']
    after,mass = boiler_balance(boiler,before,eta,after_eta)
    gas_delta = before-after
    price = fields.get('effect_price')
    return dict(units=units,count_basis=basis,start=start.isoformat(),end=end.isoformat(),annual_gas=annual,
                efficiency=eta,after_efficiency=after_eta,baseline_gas=before,policy_gas=after,
                gas_reduction=gas_delta,price=price,fuel_savings=None if price is None else gas_delta*price,
                gas_weight=fsum(shares[row['month']-1]*row['active_days']/row['calendar_days'] for row in clock['rows']),
                monthly=clock['rows'],mass={row['pollutant']:row for row in mass})


def next_question(fields,work):
    if not fields.get('effect_requested'):
        return None,[]
    units,_ = count(fields,work)
    if units is None:
        if fields.get('effect_count_basis')=='reported':
            if 'installed' in fields:
                return '말씀하신 설치 완료 가구 수의 집계 기준일을 알려주세요.',[]
            return '실제 설치 완료 가구 수와 집계 기준일을 알려주세요.',[]
        return '효과를 계산할 설치 대수를 알려주세요. 예를 들어 설치 300대를 가정하거나, 기준일이 있는 설치 완료 실적을 선택할 수 있습니다.',[]
    start,end = window(fields)
    if start is None or end is None:
        return '교체가 끝난 뒤 효과를 평가할 시작·종료일을 알려주세요. 예를 들어 2027년 1월부터 12개월입니다.',[]
    if not fields.get('effect_reference'):
        gas = f"대당 연 {fields['effect_annual_gas']:,g}m³ 입력" if 'effect_annual_gas' in fields else '대당 연 1,000m³ 가정'
        efficiency = f"기존 효율 {fields['effect_efficiency']:g}% 입력" if 'effect_efficiency' in fields else '기존 효율 80% 가정'
        return ('일반 LNG 보일러를 저NOx 콘덴싱 LNG로 교체하는 경우인가요? 국내 시험 배출계수와 전국 월별 가스 비중을 적용할 수 있습니다. '
                f'{gas}·{efficiency}·대안 효율은 연구의 92.3%를 사용합니다.',[REFERENCE_CHOICE])
    if '연료비' in fields.get('effect_interest','') and fields.get('effect_price') is None:
        return '연료 변동비도 보려면 적용할 가스 변동단가를 원/m³로 알려주세요.',[]
    return None,[]
