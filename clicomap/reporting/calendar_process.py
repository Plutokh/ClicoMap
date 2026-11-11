"""Reconcile monthly activity and direct emissions with a saved calendar assessment."""
from math import fsum, isclose

from clicomap.planning.portfolio_units import _factor
from clicomap.planning.vehicle_cohorts import deterioration
from clicomap.scenarios.emission_inventory import SPECIES


_GAS_FIELDS = {'national_monthly': 'seasonal_reference_gas_m3', 'uniform_daily': 'uniform_reference_gas_m3'}


def build(doc, plan, case, pollutant):
    """Show one explicit scenario and preserve missing contributions from active policies."""
    units = doc['unit_response']
    if case not in units['scenarios'] or pollutant not in SPECIES:
        raise ValueError('저장된 활동 경우와 물질을 선택해 주세요.')
    values = units['resolved']
    catalog = doc['source_snapshot']['catalog']
    bus, boiler = units['actions']
    bus_quantity, boiler_quantity = plan['quantities']
    vehicle, heat = catalog['vehicle'], catalog['boiler']
    scenario = case['id']
    bus_known = bus['effects_kg'][scenario][pollutant] is not None
    boiler_known = boiler['effects_kg'][scenario][pollutant] is not None
    road = _factor(vehicle['road_factors'], values['vehicle_month'], pollutant, case['speed_kmh']) if bus_quantity and bus_known else None
    control = vehicle['device_fraction']['PM2_5' if pollutant == 'PM2.5' else pollutant] if road else None
    heat_before = heat['reference_kg_per_1000m3'].get(pollutant)
    heat_after = heat['policy_kg_per_1000m3'].get(pollutant)
    proxy = next((row for row in doc.get('inventory_proxy_components', ())
                  if row['pollutant'] == pollutant and row['activity_shape'] == case['activity_shape']), None)
    if proxy:
        heat_before = heat_after = proxy['factor_kg_per_1000m3']
    rows = []
    for month in units['monthly_unit_activity']:
        vehicle_km = bus_quantity * month['reference_vkt_km']
        gas_before = boiler_quantity * month[_GAS_FIELDS[case['activity_shape']]]
        gas_after = gas_before * values['reference_efficiency'] / values['policy_efficiency']
        aging = None
        bus_before = bus_after = None if bus_quantity else 0.0
        if road:
            aging = deterioration(vehicle.get('cohort_type', 'bus_large'), 'diesel', values['vehicle_month'], month['year'], pollutant)
            bus_before = vehicle_km * road[0] * aging / 1000
            bus_after = bus_before * (1-control)
        boiler_before = boiler_after = None if boiler_quantity else 0.0
        if boiler_quantity and boiler_known:
            boiler_before = gas_before * heat_before / 1000
            boiler_after = gas_after * heat_after / 1000
        bus_delta = None if bus_before is None else bus_before-bus_after
        boiler_delta = None if boiler_before is None else boiler_before-boiler_after
        delta = None if bus_delta is None or boiler_delta is None else bus_delta+boiler_delta
        reference = None if delta is None else bus_before+boiler_before
        scenario_emissions = None if delta is None else bus_after+boiler_after
        rows.append(dict(month=f'{month["year"]}-{month["month"]:02}', active_days=month['active_days'],
                         vehicle_km=vehicle_km, gas_before_m3=gas_before, gas_after_m3=gas_after, vehicle_aging=aging,
                         bus_before_kg=bus_before, bus_after_kg=bus_after, bus_reduction_kg=bus_delta,
                         boiler_before_kg=boiler_before, boiler_after_kg=boiler_after, boiler_reduction_kg=boiler_delta,
                         reference_kg=reference, scenario_kg=scenario_emissions, reduction_kg=delta))
    total = None if any(row['reduction_kg'] is None for row in rows) else fsum(row['reduction_kg'] for row in rows)
    saved = plan['scenario_effects_kg'][scenario][pollutant]
    if (total is None) != (saved is None) or total is not None and not isclose(total, saved, rel_tol=1e-9, abs_tol=1e-7):
        raise ValueError('월별 계산과 저장된 감축량을 대조하지 못했습니다.')
    unit_costs = [action['public_cost_krw'] for action in units['actions']]
    if sum(q*rate for q, rate in zip(plan['quantities'], unit_costs, strict=True)) != plan['public_cost_krw']:
        raise ValueError('실행량과 대당 지원액을 저장된 합계와 대조하지 못했습니다.')
    return dict(rows=rows, reduction_kg=saved, quantities=plan['quantities'], unit_costs=unit_costs,
                action_names=[bus['name'], boiler['name']],
                lead_days=values['lead_days'], active_start=units['calendar']['active_start'],
                distance_per_day=values['daily_km'], distance_basis=values['daily_basis'], vehicle_month=values['vehicle_month'],
                warranty_km=vehicle['warranty_km'], vehicle_factor=road, vehicle_control=control,
                annual_reference_gas=values['annual_reference_gas_m3'], reference_efficiency=values['reference_efficiency'],
                policy_efficiency=values['policy_efficiency'], boiler_factors=(heat_before, heat_after), boiler_proxy=bool(proxy))


def compare(doc, plan, reference, case, pollutant):
    """Compare two saved execution plans under the same activity case."""
    current = build(doc, plan, case, pollutant)
    baseline = build(doc, reference, case, pollutant)
    actions = []
    for name, rate, before, after in zip(current['action_names'], current['unit_costs'],
                                         baseline['quantities'], current['quantities'], strict=True):
        actions.append(dict(name=name, before=before, after=after, cost_delta=rate * (after - before)))
    cost_delta = plan['public_cost_krw'] - reference['public_cost_krw']
    if cost_delta != sum(action['cost_delta'] for action in actions):
        raise ValueError('조치별 지원예약액 차이와 두 실행안의 합계 차이가 다릅니다.')

    def difference(before, after):
        return None if before is None or after is None else after - before

    fields = ('vehicle_km', 'gas_after_m3', 'bus_reduction_kg', 'boiler_reduction_kg', 'reduction_kg')
    rows = [dict(month=after['month'], **{field: difference(before[field], after[field]) for field in fields})
            for before, after in zip(baseline['rows'], current['rows'], strict=True)]
    return dict(actions=actions, rows=rows, cost_delta=cost_delta,
                reduction_kg=difference(baseline['reduction_kg'], current['reduction_kg']))
