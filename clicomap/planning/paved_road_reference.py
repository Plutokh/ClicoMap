"""Check the published coefficient inputs shared by two paved-road models."""

from math import isfinite


class PavedRoadFactorsRequired(ValueError):
    """A selected paved-road scenario is ready for the reference coefficients."""


def checked_paved_factors(factors):
    if factors is None:
        raise PavedRoadFactorsRequired('포장도로 AP-42 공개 계수가 필요합니다.')

    def positive(value):
        return type(value) in (int,float) and isfinite(value) and value>0

    if (not isinstance(factors,dict) or
            any(not positive(factors.get(key)) for key in ('kg_per_short_ton','silt_exponent','weight_exponent'))):
        raise ValueError('포장도로 AP-42 계수의 수치와 단위를 확인해 주세요.')
    for key in ('silt_g_m2_range','weight_short_ton_range','speed_kph_range'):
        bounds=factors.get(key)
        if not isinstance(bounds,(tuple,list)) or len(bounds)!=2 or not all(map(positive,bounds)) or bounds[0]>bounds[1]:
            raise ValueError('포장도로 AP-42 계수의 적용 범위를 확인해 주세요.')
    k=factors.get('k_g_vkt')
    if not isinstance(k,dict) or any(not positive(k.get(key)) for key in ('PM10','PM25')):
        raise ValueError('포장도로 AP-42의 입경별 계수를 확인해 주세요.')
    return factors
