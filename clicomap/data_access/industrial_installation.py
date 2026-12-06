"""Published small-business air-pollution-control installation evidence."""
import json
from functools import lru_cache
from pathlib import Path


CATALOG = Path(__file__).resolve().parents[1] / 'data/static/policy_process_cases.json'


@lru_cache(maxsize=1)
def load_reference():
    cases = json.loads(CATALOG.read_text(encoding='utf-8'))['cases']
    return next(case for case in cases if case['id'] == 'kei_small_facility_replacements')
