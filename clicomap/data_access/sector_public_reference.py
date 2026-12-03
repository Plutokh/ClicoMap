"""Load the published inputs used by the industrial and road screening models."""

from functools import lru_cache
import json
from pathlib import Path

from .industrial_installation import load_reference
from .road_dust import load_road_dust
from .yeongwol_filter_payments import load, reconcile


STATIC = Path(__file__).resolve().parents[1] / 'data/static'


@lru_cache(maxsize=1)
def load_road_operations():
    return json.loads((STATIC/'road_cleaning_operations.json').read_text(encoding='utf-8'))


@lru_cache(maxsize=1)
def _road_reference():
    sources = load_road_operations()
    trips = load_road_dust()['records']['trips']
    observed = dict(trips=len(trips), dates=len({row['date'] for row in trips}),
                    distance_km=sum(row['cleaning_vehicle_km'] for row in trips))
    return sources, observed


def load_inputs(*, local_ulsan=False):
    case = load_reference()
    repair = [row for row in load()['records'] if row['scope'] == 'maintenance' and row['signed'].startswith('2022-')]
    ulsan = json.loads((STATIC/'ulsan_namgu_road_operations.json').read_text(encoding='utf-8')) if local_ulsan else None
    return dict(industrial_case=case, repair=repair, maintenance_krw=reconcile(repair)['totals']['maintenance'],
                road_reference=_road_reference(), ulsan=ulsan)
