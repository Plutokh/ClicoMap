"""Reproduce declared heating scenarios from the checked-in domestic sources.

Loads, hours, capacity and tariffs below are examples, not acquired field data.
Outputs contain every source/input and are not a golden observational fixture.
"""
import argparse
from copy import deepcopy
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from clicomap.data_access.heating_dispatch import load_heating_dispatch
from clicomap.data_access.power_boundary import load_power_boundary
from clicomap.data_access.power_actuals import load_power_actuals
from clicomap.data_access.joint_stationary import load_joint_stationary
from clicomap.planning.heating_dispatch import example_request
from clicomap.planning.joint_heating import assess, size_units
from clicomap.reporting.joint_heating import exports


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('destination', type=Path, help='New output folder; never overwrite a previous run')
    args = parser.parse_args()
    args.destination.mkdir(parents=True, exist_ok=False)
    data = load_heating_dispatch(), load_power_boundary(), load_power_actuals(), load_joint_stationary()
    request = dict(heating=example_request(), grid_profile_ids=['kei21_coal_0', 'kei21_lng_cc_6'],
        fuel_factor_id='residential_lng_boiler', classification_confirmed=True,
        volume_basis_confirmed=True, grid_transfer_confirmed=True,
        fine_particle_boundary_confirmed=True, delivery_ratio=.94, control_efficiencies={},
        electric_boundary='thermal_units_only', confirmed=True,
        boundary_note='설명용 2시간·40/100kW 부하·기준120kW 가정. 인증 시험점과 보일러 효율·배출계수 전용. '
            '열원 본체만 비교하며 부대·대기·펌프 전력은 제외. 실제0 또는 현장 관측 아님.')
    records = {}
    for name, units, cold, backup in [
        ('warm_1_unserved', 1, False, False),
        ('warm_2', 2, False, False),
        ('cold_1_backup_unserved', 1, True, True),
        ('cold_2', 2, True, False),
    ]:
        r = deepcopy(request)
        r['heating']['units'] = units
        if cold:
            r['heating']['segments'][1]['condition_id'] = 'low_temperature'
            r['heating']['scope_note'] += ' 두 번째 구간은 외기-15℃ 인증 시험점의 용량·전력 전용 가정.'
        if backup:
            r['heating'].update(backup_kind='gas_boiler', backup_capacity_kw=30.)
        records[name] = assess(*data, r)
    sizing = deepcopy(request)
    sizing['heating'].update(backup_kind='gas_boiler', backup_capacity_kw=30.)
    search = dict(unit_counts=list(range(1, 6)), objective='minimum_energy_cost',
        minimum_reduction_kg={}, maximum_energy_cost_krw=None)
    records['sizing_without_prices'] = size_units(*data, sizing, search)
    sizing['heating'].update(gas_price_krw_nm3=1200., electric_price_krw_kwh=200.,
        cost_note='설명용 가상 단가: 가스1200원/Nm³·전력200원/kWh. 실제 계약·청구액 아님. 기본·수요요금 제외.')
    records['sizing_illustrative_prices'] = size_units(*data, sizing, search)
    summary = []
    for name, doc in records.items():
        output = exports(doc)
        (args.destination / (name + '.json')).write_text(output['json'], encoding='utf-8')
        (args.destination / (name + '.html')).write_text(output['html'], encoding='utf-8')
        (args.destination / (name + '.csv')).write_bytes(output['csv'])
        if doc['kind'] == 'joint_heating_sizing':
            summary.append(dict(case=name, optimal_unit_counts=doc['optimal_unit_counts'],
                ranking_complete=doc['ranking_complete'], engineering_pareto_unit_counts=doc['engineering_pareto_unit_counts'],
                transitions=doc['engineering_transitions']))
        else:
            summary.append(dict(case=name, flows=doc['flows'], coverage=doc['coverage'],
                unserved_kwh=doc['native_heating']['result']['policy_unserved_kwh'],
                energy_price_condition=doc['costs']['energy_price_condition']))
    (args.destination / 'summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
