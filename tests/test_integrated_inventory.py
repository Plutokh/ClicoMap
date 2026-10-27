"""Admission and completeness checks for the actual all-species public source."""
from dataclasses import replace
from pathlib import Path
import pandas as pd
import pytest

from clicomap.data_access.paths import DataPaths
from clicomap.data_access.integrated_inventory import load_integrated_inventory
from clicomap.scenarios.emission_inventory import SPECIES
from scripts.research.build_integrated_inventory import aggregate

ROOT = Path(__file__).resolve().parents[1]


def test_actual_nine_species_national_mass_and_unallocated_sea():
    result = load_integrated_inventory()
    frame, source = result['inventory'], result['source']
    assert len(frame) == 3064 and frame.sgg_code.isna().sum() == 1
    assert set(SPECIES.values()) <= set(frame)
    assert len(source['national_checks']) == 9
    for check in source['national_checks']:
        assert frame[SPECIES[check['pollutant']]].sum() == pytest.approx(check['reported_subtotal_t'])
        assert abs(check['reported_subtotal_t']-check['official_rounded_t']) <= .500001
    assert source['source']['rows'] == 46709
    assert result['version']['physical_inventory_complete'] is False
    road = frame.loc[frame.sgg_code.eq('11680') & frame.sector.eq('도로이동오염원')].iloc[0]
    assert road.co_tpy > 0 and road.bc_tpy > 0 and road.nox_tpy > 0
    assert not frame.duplicated(['source_region', 'sector']).any()


def test_reported_subtotal_keeps_unknowns_and_zero_counts():
    raw = pd.DataFrame(dict(source_region=['a', 'a', 'b'], sector=['s']*3))
    for species in SPECIES:
        raw[species] = [1000., None, None]
    raw.loc[0, 'CO'] = 0.
    out = aggregate(raw).set_index('source_region')
    assert out.loc['a', 'nox_tpy'] == 1
    assert out.loc['a', 'nox_tpy_blank_cells'] == 1
    assert out.loc['a', 'co_tpy'] == 0 and out.loc['a', 'co_tpy_zero_cells'] == 1
    assert pd.isna(out.loc['b', 'nox_tpy'])
    raw.loc[0, 'NOx'] = -1
    with pytest.raises(ValueError, match='Invalid'):
        aggregate(raw)


def test_explicit_root_never_borrows_host_data_and_changed_bundle_rejected(tmp_path):
    paths = DataPaths(tmp_path/'inputs', tmp_path/'outputs')
    assert load_integrated_inventory(paths) is None
    paths.processed.mkdir(parents=True)
    paths.integrated_inventory.write_bytes(b'changed')
    with pytest.raises(ValueError, match='검수 지문'):
        load_integrated_inventory(paths)


def test_boundary_vintage_is_checked(tmp_path):
    paths = DataPaths(tmp_path/'inputs', tmp_path/'outputs')
    paths.processed.mkdir(parents=True)
    paths.integrated_inventory.write_bytes(DataPaths.from_environment().integrated_inventory.read_bytes())
    paths.boundary.parent.mkdir()
    paths.boundary.write_bytes(b'other boundary')
    with pytest.raises(ValueError, match='행정경계'):
        load_integrated_inventory(paths)


def test_git_checkout_line_endings_keep_the_same_geography_identity(tmp_path):
    paths=DataPaths(tmp_path/'inputs',tmp_path/'outputs')
    original=DataPaths.from_environment()
    paths.processed.mkdir(parents=True)
    paths.integrated_inventory.write_bytes(original.integrated_inventory.read_bytes())
    paths.boundary.parent.mkdir()
    lf=original.boundary.read_bytes().replace(b'\r\n',b'\n')
    for body in (lf,lf.replace(b'\n',b'\r\n')):
        paths.boundary.write_bytes(body)
        assert len(load_integrated_inventory(paths)['inventory'])==3064
