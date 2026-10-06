import csv
import io

import pytest

from scripts.research.replay_namjeju_2014 import (
    PLANT, POLLUTANTS, compare, extract_generation, join_annual, normalize_emissions,
)


def source_bytes(change=None):
    rows = [dict(zip(['사업장명', '호기', '년월', *POLLUTANTS],
                     [PLANT, unit, f'{y}-{m:02}', '10', '20', '1']))
            for y in range(2012, 2016) for m in range(1, 13) for unit in ['1', '2']]
    if change:
        change(rows)
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=list(rows[0]))
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue().encode('cp949')


def generation():
    return [dict(year=y, plant_id='namjeju_thermal', generation_mwh=1000) for y in range(2012, 2016)]


def test_complete_panel_and_unit_conversion_boundary():
    rows = normalize_emissions(source_bytes())
    panel = join_annual(rows, generation())
    assert len(rows) == 288
    assert len(panel) == 12
    nox = next(r for r in panel if r['year'] == 2013 and r['pollutant'] == 'NOx')
    assert nox['reported_emissions_kg'] == 480
    assert nox['intensity_kg_per_mwh'] == .48
    assert nox['approved_for_model'] is False
    assert nox['actual_unit_operation_date'] == ''


@pytest.mark.parametrize('mutate', [lambda rows: rows.pop(), lambda rows: rows.append(rows[0]),
    lambda rows: rows[0].update({'황산화물 배출량':''}),
    lambda rows: rows[0].update({'질소산화물 배출량':'-1'})])
def test_incomplete_duplicate_or_invalid_source_fails(mutate):
    with pytest.raises(ValueError):
        normalize_emissions(source_bytes(mutate))


def test_unresolved_zero_not_silently_accepted():
    rows = normalize_emissions(source_bytes(lambda rows: rows[0].update({'황산화물 배출량':'0'})))
    with pytest.raises(ValueError, match='Unresolved zero'):
        join_annual(rows, generation())


@pytest.mark.parametrize('mutate', [lambda rows: rows.pop(), lambda rows: rows.append(rows[0]),
    lambda rows: rows[0].update(generation_mwh=0),
    lambda rows: rows[0].update(plant_id='company_total')])
def test_generation_join_rejects_wrong_grain(mutate):
    g = generation()
    mutate(g)
    with pytest.raises(ValueError):
        join_annual(normalize_emissions(source_bytes()), g)


def test_capacity_and_partial_year_cannot_be_used_as_generation():
    t = ('생산능력 남제주화력 9999 9999 9999 9999 '
         '나. 생산실적 및 가동률 (1) 생산실적 GWh 2016년 (1.1~9.30) 2015년 2014년 2013년 '
         '남제주화력 1,064.4 1,332 1,321 1,312 남제주내연 - - - 12.4 (2) 가동률')
    old = ('4. 한국남부발전(주) 가. 생산실적 GWh 2014년 3분기 2013년 2012년 '
           '남제주화력 1,010 1,312 1,310 남제주내연 - 12.4 50 나. 당해사업년')
    result = extract_generation(t, old)
    assert {r['year']:r['generation_mwh'] for r in result} == {2012:1310000,2013:1312000,2014:1321000,2015:1332000}
    with pytest.raises(ValueError):
        extract_generation(t.replace('2015년 2014년', '2014년 2015년'), old)


def test_activity_increase_can_mask_intensity_improvement():
    panel = [dict(year=y, pollutant=p, reported_emissions_kg=e, generation_mwh=g)
             for p in POLLUTANTS.values() for y,e,g in [(2013,100,100), (2015,120,200)]]
    for r in compare(panel):
        assert r['observed_change_kg'] == 20
        assert r['activity_component_kg'] == 100
        assert r['intensity_component_kg'] == -80
        assert r['intensity_change_pct'] == -40
        assert r['attribution'] == 'descriptive_accounting_not_causal'
