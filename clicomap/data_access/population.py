"""Sourced municipality snapshot; explicit boundary mapping lives in the builder."""
import csv
import hashlib
from functools import lru_cache
from pathlib import Path

PATH = Path(__file__).resolve().parents[2] / 'data/municipal_population/population.csv'


@lru_cache(maxsize=1)
def population_table():
    with PATH.open(encoding='utf-8', newline='') as stream:
        return {r['sgg_code']: r for r in csv.DictReader(stream)}


def population_context(region):
    row = population_table().get(region)
    if row is None:
        return None
    return dict(mode='regional', region=region, reference_date=row['reference_date'],
        total=int(row['population']), age65=int(row['population_65_plus']),
        area_km2=float(row['area_km2']), density_per_km2=float(row['density_per_km2']),
        source='행정안전부 주민등록 인구통계 · 외국인 제외',
        source_url='https://jumin.mois.go.kr/ageStatMonth.do',
        source_hash=hashlib.sha256(PATH.read_bytes()).hexdigest())


def with_regional_population(profile, region):
    from copy import deepcopy
    result = deepcopy(profile)
    context = population_context(region)
    if context:
        result.update(population=float(context['age65']), population_context=context)
    return result
