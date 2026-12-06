"""Read reported facility-wide throughput and maintenance from national returns."""
from datetime import date
from hashlib import sha256
import json
from math import isfinite
from pathlib import Path


DATA = Path(__file__).resolve().parents[1] / 'data/static/cheongju_incinerator_annual.json'
HASH = '8d8a99bc13f7fe1b063a061c63e483c9133f9a25bb7f66a77ae84db6f2f93d82'
YEARS = (2021, 2022, 2023, 2024)
CONFIRMED_IDENTITY = ('청주권광역소각시설(1, 2호기)', '2009.03.15')


def load():
    extract = DATA.read_bytes().replace(b'\r\n', b'\n')
    if sha256(extract).hexdigest() != HASH:
        raise ValueError('청주 연간 폐기물 원표 추출본의 식별값이 일치하지 않습니다.')
    rows = json.loads(extract)
    if tuple(row['year'] for row in rows) != YEARS:
        raise ValueError('청주 공공소각 원표의 연도를 확인해 주세요.')
    for row in rows:
        date.fromisoformat(row['permit_date_as_reported'].replace('.', '-'))
        if not row['address'].endswith('흥덕구 가로수로 969-1') or not all(
            type(row[key]) in (int, float) and isfinite(row[key]) and row[key] > 0
            for key in ('treated_tonnes', 'maintenance_million_krw')
        ):
            raise ValueError('청주 연간 처리량과 유지관리비의 시설·단위를 확인해 주세요.')
    return rows


def series(years):
    if not years or years != sorted(set(years)) or any(type(year) is not int or not 1900 <= year <= 2099 for year in years):
        raise ValueError('청주 연간 자료의 조회 연도를 확인해 주세요.')
    rows = []
    for row in load():
        if row['year'] in years:
            comparable = (row['facility'], row['permit_date_as_reported']) == CONFIRMED_IDENTITY
            unit_cost = row['maintenance_million_krw'] * 1_000_000 / row['treated_tonnes']
            rows.append(dict(row, comparable=comparable, maintenance_krw_per_tonne=round(unit_cost)))
    return rows
