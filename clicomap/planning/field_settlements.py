"""Separate contract completion costs from assumed annual incremental spending."""
import calendar
from copy import deepcopy
from datetime import date
import math

VERSION = 'field-settlements-v1'


def _number(v, label, *, maximum=None, signed=False):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or (v < 0 and not signed) or (maximum is not None and v > maximum):
        raise ValueError(label + '의 유한한 값·단위를 확인하세요.')
    return v


def _date(v):
    try:
        d = date.fromisoformat(v) if type(v) is str else None
    except ValueError:
        d = None
    if d is None or d.isoformat() != v:
        raise ValueError('기간은 YYYY-MM-DD 형식으로 확인하세요.')
    return d


def period_cost(completion_krw, assumptions=None):
    """Inclusive-day scenario only; never label the allocation as observed spending."""
    _number(completion_krw, '계약 준공금액')
    result = dict(reported_completion_krw=completion_krw, actual_cash_paid_krw=None,
        actual_annual_om_krw=None, actual_incremental_annual_om_krw=None,
        assumed_service_days=None, reference_year_days=None, assumed_daily_cost_krw=None,
        assumed_gross_annual_cost_krw=None, assumed_attributed_annual_cost_krw=None,
        assumed_counterfactual_annual_cost_krw=None, assumed_incremental_annual_cost_krw=None,
        assumed_calendar_allocation=[], assumptions=deepcopy(assumptions), status='준공금액 확보; 연간·증분비용 미산출')
    if assumptions is None:
        return result
    keys = {'service_start', 'service_end', 'reference_year', 'attributed_share', 'counterfactual_annual_krw',
            'period_confirmed', 'uniform_confirmed', 'allocation_confirmed'}
    if not isinstance(assumptions, dict) or set(assumptions) != keys:
        raise ValueError('기간·균등배분·귀속비중·기준안 비용 가정의 구성을 확인하세요.')
    if any(assumptions[k] is not True for k in ['period_confirmed', 'uniform_confirmed', 'allocation_confirmed']):
        raise ValueError('준공금액이 해당 수행기간을 포함한다는 가정·일별 균등·기술별 귀속 가정을 모두 확인하세요.')
    start = _date(assumptions['service_start']); end = _date(assumptions['service_end'])
    if start > end:
        raise ValueError('수행기간 시작일은 종료일보다 늦을 수 없습니다.')
    year = assumptions['reference_year']
    if type(year) is not int or not 1 <= year <= 9999:
        raise ValueError('환산 기준연도를 정수로 확인하세요.')
    share = _number(assumptions['attributed_share'], '기술 귀속비중', maximum=1)
    base = assumptions['counterfactual_annual_krw']
    if base is not None:
        _number(base, '기준안 연간비용')
    days = (end - start).days + 1
    refdays = 366 if calendar.isleap(year) else 365
    daily = _number(completion_krw / days, '가정 일비용')
    annual = _number(daily * refdays, '가정 연간비용')
    attributable = _number(annual * share, '가정 귀속 연간비용')
    delta = None if base is None else _number(attributable - base, '가정 연간 증분', signed=True)
    split = []
    for y in range(start.year, end.year + 1):
        a = max(start, date(y, 1, 1)); b = min(end, date(y, 12, 31))
        count = (b - a).days + 1
        gross = _number(completion_krw * count / days, '가정 연도별 기간비용')
        split.append(dict(year=y, days=count, assumed_period_cost_krw=gross,
            assumed_attributed_period_cost_krw=gross * share, status='일별 균등배분 가정; 연도별 실제지출 아님'))
    result.update(assumed_service_days=days, reference_year_days=refdays, assumed_daily_cost_krw=daily,
        assumed_gross_annual_cost_krw=annual, assumed_attributed_annual_cost_krw=attributable,
        assumed_counterfactual_annual_cost_krw=base, assumed_incremental_annual_cost_krw=delta,
        assumed_calendar_allocation=split, status='명시한 수행기간·일별균등·귀속비중·기준안에 따른 사용자 시나리오')
    return result


def annual_comparison(annual, before_year, after_year):
    rows = {r['year']:r for r in annual}
    if type(before_year) is not int or type(after_year) is not int or before_year not in rows or after_year not in rows or before_year >= after_year:
        raise ValueError('확보한 이전·이후 연도를 순서대로 선택하세요.')
    before = rows[before_year]; after = rows[after_year]
    differences = []
    for key, label in [('nox_t','NOx'), ('sox_t','SOx'), ('dust_t','원문 먼지'), ('total_air_reported_t','원문 대기물질 합계')]:
        compatible = key != 'dust_t' or before['dust_basis'] == after['dust_basis']
        b = before[key]; a = after[key]
        delta = None if not compatible or b is None or a is None else b - a
        differences.append(dict(pollutant=label, before_t=b, after_t=a, reported_difference_t=delta,
            reported_reduction_fraction=None if delta is None or b == 0 else delta / b,
            before_basis=before['dust_label'] if key == 'dust_t' else label,
            after_basis=after['dust_label'] if key == 'dust_t' else label,
            status='입경·집계 경계 불일치' if not compatible else ('한쪽 이상 원문 합계 미확보' if a is None or b is None else '보고 차이; 인과효과 아님'),
            causal_reduction_kg=None))
    series = []
    for row in annual:
        r = deepcopy(row)
        r['nox_kg_per_total_energy_tj'] = None if r['energy_tj'] in (None, 0) else r['nox_t'] * 1000 / r['energy_tj']
        r['intensity_status'] = '지사 총에너지 기준 기술통계; 연료별 EF·부하곡선 아님'
        series.append(r)
    return dict(before_year=before_year, after_year=after_year, differences=differences, series=series, causal_effect_verified=False)


def assess(data, *, before_year=2022, after_year=2024, confirmed=False, cost_assumptions=None):
    if confirmed is not True:
        raise ValueError('준공금액·지급액·연간운영비와 원문 물질 경계를 확인하세요.')
    records = data['records']
    c = next(r for r in records['contracts'] if r['id'] == records['selected_contract_id'])
    comparison = annual_comparison(records['annual'], before_year, after_year)
    cost = period_cost(c['completion_amount_krw'], cost_assumptions)
    return dict(schema_version=1, model_version=VERSION, title='용인지사 준공금액과 2024년까지의 공개 실적',
        inputs=dict(before_year=before_year, after_year=after_year, confirmed=True, cost_assumptions=deepcopy(cost_assumptions)),
        selected_contract=deepcopy(c), contract_records=deepcopy(records['contracts']), comparison=comparison, cost=cost,
        actual_installation_paid_krw=None, actual_incremental_annual_om_krw=None,
        actual_cost_per_kg_krw=None, observed_npv_krw=None, pm25_reduction_kg=None, health_benefit_krw=None,
        causal_effect_verified=False, nonlinear_part_load_calibrated=False,
        formulas=[
            '기간 일수 = 종료일−시작일+1 (양 끝 포함). 계약일·준공일을 수행기간으로 사용하는 것은 사용자 가정.',
            '가정 연간비용 = 준공금액÷가정 수행기간 일수×기준연도 일수(365/366). 연중 일별 균등·동일 서비스 지속을 가정.',
            '가정 귀속 연간비용 = 가정 연간비용×기술 귀속비중. 가정 증분 = 귀속 연간비용−사용자 기준안 연간비용.',
            '기준안 비용 미입력은 미산출. 0은 명시적 가정. 음의 증분은 순절감 시나리오로 보존.',
            'NOx 보고 차이 = 이전 보고량−이후 보고량. 집계·입경 경계가 다르거나 합계가 없으면 해당 차이는 미산출.',
        ], limitations=deepcopy(records['limitations']),
        source_snapshot=deepcopy(data['manifest']), data_versions=deepcopy(data['versions']))
