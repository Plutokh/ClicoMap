"""Versioned, bounded inputs for an optional policy impact assessment.

Optional scalar reference assumptions are stored with their declared sources.
Imported facts remain declarations, never automatic causal certification.
"""
from copy import deepcopy
import json
import math


def number(value, label, low=-1e15, high=1e15):
    if type(value) not in (int, float) or not math.isfinite(value) or not low <= value <= high:
        raise ValueError(f'{label}: 유한한 숫자({low:g}~{high:g})가 필요합니다.')
    return value


def text(value, label):
    if not isinstance(value, str) or not value.strip() or len(value) > 4000:
        raise ValueError(f'{label}: 출처와 적용 조건을 확인해 주세요.')
    return value


def fields(value, names, label):
    if not isinstance(value, dict) or set(value) != set(names.split()):
        raise ValueError(f'{label}: 필수 항목과 형식을 확인해 주세요.')


def rows(value, label):
    if not isinstance(value, list) or not 1 <= len(value) <= 20000:
        raise ValueError(f'{label}: 1~20000행이 필요합니다.')


def empty_assessment():
    return dict(schema_version=1, response=None, population=None, health=None, valuation=None)


def validate_assessment(value):
    representative = isinstance(value, dict) and 'representative' in value
    fields(value, 'schema_version response population health valuation' + (' representative' if representative else ''), '통합평가 자료')
    if representative:
        from .representative import validate_profile
        validate_profile(value['representative'])
        if any(value[key] is not None for key in ('response', 'population', 'health', 'valuation')):
            raise ValueError('대표 가정과 외부 평가자료를 동시에 적용할 수 없습니다.')
    if type(value['schema_version']) is not int or value['schema_version'] != 1:
        raise ValueError('지원하지 않는 통합평가 자료 버전입니다.')
    if len(json.dumps(value, ensure_ascii=False, allow_nan=False)) > 3_000_000:
        raise ValueError('통합평가 자료는 3MB 이내로 준비해 주세요.')
    response = value['response']
    if response is not None:
        fields(response, 'request_hash source model_id meteorology boundary validation_note concentration_unit period_kind scope_note cases', '농도 반응')
        for key in ('request_hash', 'source', 'model_id', 'meteorology', 'boundary', 'validation_note', 'scope_note'):
            text(response[key], key)
        if response['concentration_unit'] != 'ug_m3' or response['period_kind'] not in ('annual_mean', 'window_mean'):
            raise ValueError('농도 단위는 ug_m3, 기간은 annual_mean 또는 window_mean이어야 합니다.')
        if len(response['request_hash']) != 64:
            raise ValueError('농도모형 입력 기록의 해시를 확인해 주세요.')
        cases = response['cases']
        if not isinstance(cases, dict) or 'central' not in cases or not 1 <= len(cases) <= 10:
            raise ValueError('농도 반응은 central을 포함한 1~10개 가정 조합이 필요합니다.')
        for name, records in cases.items():
            text(name, '가정 조합 이름')
            rows(records, '농도 결과')
            for row in records:
                fields(row, 'plan period region reference_pm25 delta_pm25', '농도 결과 행')
                for key in ('plan', 'period', 'region'):
                    text(row[key], key)
                number(row['reference_pm25'], '기준 PM2.5', 0, 5000)
                number(row['delta_pm25'], 'PM2.5 변화', -5000, 5000)
                number(row['reference_pm25'] + row['delta_pm25'], '정책 PM2.5', 0, 5000)
    population = value['population']
    if population is not None:
        fields(population, 'source spatial_assumption rows', '인구 자료')
        text(population['source'], '인구 출처·기준연도')
        text(population['spatial_assumption'], '지역 내부 노출 가정')
        rows(population['rows'], '인구 자료')
        for row in population['rows']:
            fields(row, 'period region group age_min age_max population', '인구 행')
            for key in ('period', 'region', 'group'):
                text(row[key], key)
            for key in ('age_min', 'age_max'):
                if type(row[key]) is not int or not 0 <= row[key] <= 130:
                    raise ValueError('연령 경계는 0~130의 정수여야 합니다.')
            if row['age_min'] > row['age_max']:
                raise ValueError('연령 범위가 뒤바뀌었습니다.')
            number(row['population'], '인구', 0, 1e9)
    health = value['health']
    if health is not None:
        fields(health, 'source endpoint endpoint_type age_min age_max beta_per_ug_m3 baseline_source baseline_rates lag_assumption', '건강 자료')
        for key in ('source', 'endpoint', 'baseline_source'):
            text(health[key], key)
        if health['endpoint_type'] not in ('mortality', 'morbidity'):
            raise ValueError('건강 결과는 mortality 또는 morbidity 한 종류만 평가합니다.')
        if health['lag_assumption'] != 'steady_state_annual_no_lag':
            raise ValueError('현재 건강 계산은 연평균 정상상태·지연 미반영 가정을 명시해야 합니다.')
        for key in ('age_min', 'age_max'):
            if type(health[key]) is not int or not 0 <= health[key] <= 130:
                raise ValueError('역학연구의 적용 연령을 확인해 주세요.')
        if health['age_min'] > health['age_max']:
            raise ValueError('역학연구의 연령 범위가 뒤바뀌었습니다.')
        variants(health['beta_per_ug_m3'], '역학계수', 0, 1)
        rows(health['baseline_rates'], '기저 발생률')
        for row in health['baseline_rates']:
            fields(row, 'period region group per_100000_year', '기저 발생률 행')
            for key in ('period', 'region', 'group'):
                text(row[key], key)
            number(row['per_100000_year'], '기준계획의 연간 인구 10만 명당 발생률', 0, 100000)
    valuation = value['valuation']
    if valuation is not None:
        fields(valuation, 'source method million_krw_per_case price_year cost_price_year cost_scope_note savings_exclude_health', '가치평가 자료')
        for key in ('source', 'cost_scope_note'):
            text(valuation[key], key)
        if valuation['method'] not in ('VSL', 'COI', 'WTP'):
            raise ValueError('가치평가 방법은 VSL/COI/WTP 중 하나입니다.')
        variants(valuation['million_krw_per_case'], '건당 가치(백만원)', 0, 1e9)
        for key in ('price_year', 'cost_price_year'):
            if type(valuation[key]) is not int or not 2000 <= valuation[key] <= 2100:
                raise ValueError('가치와 비용의 가격 기준연도를 확인해 주세요.')
        if valuation['price_year'] != valuation['cost_price_year'] or valuation['savings_exclude_health'] is not True:
            raise ValueError('비용·편익의 가격 기준연도를 맞추고 건강편익과 절감액의 중복을 제외해 주세요.')
    return deepcopy(value)


def variants(value, label, low, high):
    if not isinstance(value, dict) or 'central' not in value or not 1 <= len(value) <= 10:
        raise ValueError(f'{label}: 가정 조합별 값과 central 값이 필요합니다.')
    for key, amount in value.items():
        text(key, '가정 조합')
        number(amount, label, low, high)


def parse_assessment(raw):
    if len(raw) > 3_000_000:
        raise ValueError('통합평가 자료는 3MB 이내로 준비해 주세요.')
    try:
        return validate_assessment(json.loads(raw))
    except (TypeError, KeyError, RecursionError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError('통합평가 JSON 형식을 확인해 주세요.') from exc
