"""Compare explicitly paired monthly station stack masses."""

from decimal import Decimal
from itertools import product
from math import isfinite


INTENT = 'power_dispatch'
WINTER = (12, 1, 2)
SPECIES = ('NOx', 'SOx')
SIDES = ('before', 'after')
CONFIRM = '같은 호기·월의 굴뚝 배출량입니다'


def field_key(month, species, side):
    return f'dispatch_{month}_{species}_{side}'


def field_label(month, species, side):
    return f'{month}월 {species} {"기준" if side=="before" else "감발 적용"}'


def months(fields):
    return fields.get('dispatch_months',WINTER if fields.get('dispatch_season')=='winter' else ())


def month_label(values):
    return '·'.join(f'{month}월' for month in values)


def input_specs(fields):
    for month,species,side in product(months(fields),fields.get('dispatch_species',SPECIES),SIDES):
        yield field_key(month,species,side),field_label(month,species,side)


def compare(fields):
    selected, species = months(fields), fields.get('dispatch_species',SPECIES)
    if (any(type(month) is not int or not 1<=month<=12 for month in selected) or len(set(selected))!=len(selected) or
            not species or not set(species)<=set(SPECIES) or len(set(species))!=len(species)):
        raise ValueError('비교할 월과 배출 물질을 확인해 주세요.')
    for key,label in input_specs(fields):
        if key in fields and (type(fields[key]) not in (int,float) or not isfinite(fields[key]) or not 0<=fields[key]<=1e10):
            raise ValueError(f'{label}의 월 배출량을 0 이상의 kg으로 알려주세요.')
    if not (fields.get('dispatch_site') and fields.get('dispatch_unit') and fields.get('dispatch_basis') is True):
        return [],{}
    rows = []
    for month,pollutant in product(selected,species):
        before,after = (fields.get(field_key(month,pollutant,side)) for side in SIDES)
        if before is not None and after is not None:
            delta = float(Decimal(str(before)) - Decimal(str(after)))
            rows.append(dict(month=month,species=pollutant,before_kg=before,after_kg=after,avoided_kg=delta))
    rankings = {}
    for pollutant in species:
        available = [row for row in rows if row['species']==pollutant]
        if available and len(available)==len(selected):
            largest = max(row['avoided_kg'] for row in available)
            rankings[pollutant] = dict(avoided_kg=largest,months=[row['month'] for row in available if row['avoided_kg']==largest])
    return rows,rankings
