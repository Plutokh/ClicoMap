"""Monthly measurement audit and conditional, itemized new-build cost comparison.

No observations are generated from cost savings or inferred from other sites.
The LCC is a prospective calculation under historical research assumptions,
not a measured investment return or a validated policy effect.
"""
from copy import deepcopy
from decimal import Decimal
import math


def _number(value, name, *, minimum=0, maximum=None):
    if isinstance(value, bool) or not isinstance(value, (int,float)) or not math.isfinite(value):
        raise ValueError(name + '은 유한한 수여야 합니다.')
    if value < minimum or (maximum is not None and value > maximum):
        raise ValueError(name + ' 범위를 확인하세요.')
    return float(value)


def _difference(a, b):
    return float(Decimal(str(a))-Decimal(str(b)))


def measurements(case):
    rows = []
    for r in case['measurements']:
        heat = _number(r['produced_thermal_kwh'], '생산열량')
        electric = _number(r['system_electric_kwh'], '시스템 전력', minimum=.000001)
        hp = _number(r['heat_pump_electric_kwh'], '히트펌프 전력', minimum=.000001)
        if hp > electric:
            raise ValueError('히트펌프 전력이 시스템 경계를 넘습니다.')
        rows.append(dict(deepcopy(r), system_cop=heat/electric, heat_pump_cop=heat/hp,
                         auxiliary_electric_kwh=electric-hp))
    totals = {key:sum(r[key] for r in rows) for key in
              ('produced_thermal_kwh','system_electric_kwh','heat_pump_electric_kwh','auxiliary_electric_kwh')}
    reported = case['reported_measurement_totals']
    reconciliation = {key:totals[key]-reported[key] for key in reported}
    weighted_cop = totals['produced_thermal_kwh']/totals['system_electric_kwh']
    return dict(scope=case['measurement_scope'], rows=rows, totals=totals,
                reported_total_differences=reconciliation,
                annual_system_cop=weighted_cop,
                annual_heat_pump_cop=totals['produced_thermal_kwh']/totals['heat_pump_electric_kwh'],
                arithmetic_mean_monthly_system_cop=sum(r['system_cop'] for r in rows)/len(rows),
                heat_pump_only_electricity_undercount_fraction=totals['auxiliary_electric_kwh']/totals['system_electric_kwh'],
                calendar_complete=False, excluded_intervals=case['reset_intervals'])


def review_investments(review):
    rows = []
    for r in review['esco']:
        saved = _difference(r['before_toe_year'], r['after_toe_year'])
        rows.append(dict(id=r['id'], label=r['label'], source_id=r['source_id'], locator=r['locator'],
                         status=r['status'], investment_krw=r['investment_krw'],
                         reported_saved_toe_year=r['reported_saved_toe_year'],
                         subtracted_saved_toe_year=saved,
                         saved_toe_discrepancy=_difference(r['reported_saved_toe_year'],saved),
                         reported_saved_energy_krw_year=r['reported_saved_energy_krw_year'],
                         energy_only_simple_ratio_years=r['investment_krw']/r['reported_saved_energy_krw_year'],
                         reported_payback_years=r['reported_payback_years'],
                         actual_om_krw_year=None, saved_kwh_year=None, net_nox_kg=None,net_pm25_kg=None))
    r = next(r for r in review['industry'] if r['id']=='sejin_ir_drying')
    gas_cost = r['lng_nm3_year']*r['lng_price_krw_nm3']
    before_e = r['electric_before_kwh_year']*r['electric_price_krw_kwh']
    after_e = r['electric_after_kwh_year']*r['electric_price_krw_kwh']
    saved = gas_cost+before_e-after_e
    rows.append(dict(id=r['id'],label=r['label'],source_id=r['source_id'],locator=r['locator'],status=r['status'],
        investment_krw=r['investment_krw'],reported_energy_saving_krw_year=r['reported_energy_saving_krw_year'],
        formula_energy_saving_krw_year=saved,
        energy_cost_discrepancy_krw=_difference(saved,r['reported_energy_saving_krw_year']),
        gas_avoided_nm3_year=r['lng_nm3_year'],additional_electric_kwh_year=r['electric_after_kwh_year']-r['electric_before_kwh_year'],
        reported_material_saving_krw_year=r['reported_material_saving_krw_year'],
        energy_only_simple_ratio_years=r['investment_krw']/saved,
        energy_and_reported_material_simple_ratio_years=r['investment_krw']/(saved+r['reported_material_saving_krw_year']),
        reported_payback_years=r['reported_payback_years'],
        subtracted_saved_toe_year=float(sum(Decimal(str(v)) for v in r['toe_terms'])),
        reported_saved_toe_year=r['reported_saved_toe_year'],
        actual_om_krw_year=None,net_nox_kg=None,net_pm25_kg=None))
    r = next(r for r in review['industry'] if r['id']=='cp_heat_recovery')
    saved_gas = r['lng_baseline_nm3_year']*r['saving_fraction']
    saved = saved_gas*r['lng_price_krw_nm3']
    rows.append(dict(id=r['id'],label=r['label'],source_id=r['source_id'],locator=r['locator'],status=r['status'],
        investment_krw=r['investment_krw'],formula_saved_nm3_year=saved_gas,
        reported_saved_nm3_year=r['reported_saved_nm3_year'],
        formula_energy_saving_krw_year=saved,reported_energy_saving_krw_year=r['reported_energy_saving_krw_year'],
        energy_only_simple_ratio_years=r['investment_krw']/saved,
        reported_payback_years=r['reported_payback_years'],raw_conflicting_price_unit=r['raw_conflicting_price_unit'],
        actual_om_krw_year=None,net_nox_kg=None,net_pm25_kg=None))
    for r in review['company_packages']:
        rows.append(dict(id=r['id'],label=r['label'],source_id=r['source_id'],locator=r['locator'],status=r['status'],
                         intervention_count=r['count'],investment_krw=r['reported_investment_krw'],
                         saved_electric_kwh_year=r['saved_electric_tj']*1000000/3.6,
                         actual_om_krw_year=None,net_nox_kg=None,net_pm25_kg=None))
    return rows


def _cashflow(items, energy_krw, om_krw, *, years, discount, escalation, indoor_ten_years=False):
    capex = sum(r['installation_krw'] for r in items)
    rows = [dict(year=0,installation_krw=capex,energy_krw=0.,om_krw=0.,replacement_krw=0.,
                 replacement_items=[],cost_krw=capex,cost_pv_krw=capex)]
    for year in range(1,years+1):
        replacements = []
        for item in items:
            life = 10 if indoor_ten_years and item['item']=='실내 기계실 장비' else item['lifetime_years']
            # No purchase at the exact analysis endpoint; no residual credit.
            if year < years and year % life == 0:
                replacements.append(dict(item=item['item'],base_cost_krw=item['installation_krw'],
                                         lifetime_years=life))
        multiplier = (1+escalation)**year
        energy, om = energy_krw*multiplier, om_krw*multiplier
        replacement = sum(r['base_cost_krw'] for r in replacements)*multiplier
        cost = energy+om+replacement
        rows.append(dict(year=year,installation_krw=0.,energy_krw=energy,om_krw=om,
                         replacement_krw=replacement,replacement_items=replacements,
                         cost_krw=cost,cost_pv_krw=cost/(1+discount)**year))
    return dict(rows=rows,total_cost_pv_krw=sum(r['cost_pv_krw'] for r in rows))


def assess(data, *, confirmed=False, years=30, discount_rate=.045, escalation_rate=.0157,
           project_energy_multiplier=1., baseline_energy_multiplier=1., indoor_ten_years=False):
    if not confirmed:
        raise ValueError('신축 가상대안·가구부하 배분·역사 요금·유지관리 가정을 먼저 확인하세요.')
    if isinstance(years,bool) or not isinstance(years,int) or not 1 <= years <= 30:
        raise ValueError('분석기간은 정수1~30년이어야 합니다.')
    if not isinstance(indoor_ten_years,bool):
        raise ValueError('설비 교체 가정을 확인하세요.')
    discount = _number(discount_rate,'할인율',maximum=1.)
    escalation = _number(escalation_rate,'연간 비용변화율',minimum=-.99,maximum=1.)
    pm = _number(project_energy_multiplier,'지열 에너지비 배수',maximum=10.)
    bm = _number(baseline_energy_multiplier,'전통대안 에너지비 배수',maximum=10.)
    case = data['case']
    totals = case['household_reported_totals']
    om = case['annual_om_assumption']
    project = _cashflow(case['project_capex_components'],totals['geo_energy_cost_krw']*pm,
                        om['project_krw'],years=years,discount=discount,escalation=escalation,
                        indoor_ten_years=indoor_ten_years)
    baseline = _cashflow(case['baseline_capex_components'],totals['baseline_energy_cost_krw']*bm,
                         om['baseline_krw'],years=years,discount=discount,escalation=escalation)
    comparison, cumulative = [], 0.
    for p,b in zip(project['rows'],baseline['rows']):
        benefit = b['cost_pv_krw']-p['cost_pv_krw']
        cumulative += benefit
        comparison.append(dict(year=p['year'],project_cost_pv_krw=p['cost_pv_krw'],
            baseline_cost_pv_krw=b['cost_pv_krw'],benefit_pv_krw=benefit,cumulative_benefit_pv_krw=cumulative))
    first = next((r['year'] for r in comparison if r['cumulative_benefit_pv_krw']>=0),None)
    sustained = next((r['year'] for i,r in enumerate(comparison)
                      if all(x['cumulative_benefit_pv_krw']>=0 for x in comparison[i:])),None)
    household = case['household_months']
    annual_difference = dict(
        load_mwh=float(sum(Decimal(str(r['estimated_load_mwh'])) for r in household))-totals['load_mwh'],
        geo_energy_cost_krw=sum(r['modeled_geo_energy_cost_krw'] for r in household)-totals['geo_energy_cost_krw'],
        geo_electric_kwh=sum(r['modeled_geo_electric_kwh'] for r in household)-totals['geo_electric_kwh'])
    annual_difference['load_mwh'] = round(annual_difference['load_mwh'],6)
    return dict(schema=1,model='domestic_site_energy_v1',case_id=case['id'],
        title='부산 감전동: 월별 실측 성능과 조건부 신축 비용 비교',
        inputs=dict(years=years,discount_rate=discount,escalation_rate=escalation,
                    project_energy_multiplier=pm,baseline_energy_multiplier=bm,
                    indoor_ten_years=indoor_ten_years,confirmed=True),
        source_versions=deepcopy(data['versions']),case_snapshot=deepcopy(case),
        investment_snapshot=deepcopy(data['review']),measurement=measurements(case),
        household_estimation=dict(rows=deepcopy(household),reported_totals=deepcopy(totals),
                                  monthly_minus_reported_total=annual_difference),
        projection=dict(status='과거 보고·대용·가정에 따른 신축 대안 LCC (실현 수익 아님)',
            allocation='가구 추정 에너지비에 전체 설비비를 배정하는 연구 경계 준용',
            annual_energy_price_basis=case['historical_price_basis'],
            annual_project_om_status=om['status'],project=project,baseline=baseline,comparison=comparison,
            cost_benefit_pv_krw=baseline['total_cost_pv_krw']-project['total_cost_pv_krw'],
            first_nonnegative_cumulative_year=first,sustained_nonnegative_within_horizon_year=sustained,
            omissions=['실제 지급·요금 정산','이자·대출·보조금·세금·VAT 조정','잔존가치·철거비',
                       '외부 비용·건강편익','소유자/입주자/공용/상가 비용 분리'],
            endpoint_convention='분석 종료연도에 설비를 신규 교체하지 않음. 잔존가치 공제 없음'),
        investment_review=review_investments(data['review']),
        verified_policy_causal_effect=False,actual_annual_om_krw=None,observed_npv_krw=None,
        net_nox_kg=None,net_pm25_kg=None,health_benefit_krw=None,cost_per_kg_krw=None,social_bcr=None,
        limitations=deepcopy(case['limitations']))
