import pandas as pd
import pytest
from clicomap.data_access.emission_inventory import SPECIES, inventory_long, detailed_inventory, complete_inventory


def test_nine_species_preserve_missing_zero_and_identity():
    frame = pd.DataFrame([dict(sgg_code='11110', year=2023, sector='도로이동오염원',
        nox_tpy=10., sox_tpy=0., fuel='diesel', source_id='fleet', source_sha256='a' * 64)])
    before = frame.copy(deep=True)
    long = inventory_long(frame)
    assert set(long.pollutant) == set(SPECIES)
    assert long.loc[long.pollutant.eq('SOx'), 'status'].item() == 'reported'
    assert long.loc[long.pollutant.eq('CO'), 'status'].item() == 'missing'
    assert long.fuel.unique().tolist() == ['diesel']
    assert long.source_id.unique().tolist() == ['fleet']
    pd.testing.assert_frame_equal(frame, before)


def test_official_detail_units_fuel_and_subsource_not_collapsed():
    raw = pd.DataFrame([dict(시도='서울', 시군구='종로구', 대분류='도로이동오염원', 중분류='승용차',
        소분류='소형', 연료=f, sgg_code='11110', NOx=v, CO=0.) for f, v in [('경유', 1000.), ('휘발유', 500.)]])
    out = detailed_inventory(raw, 2023, 'official.xlsx', 'b' * 64)
    assert out.nox_tpy.tolist() == [1., .5]
    assert out.fuel.tolist() == ['경유', '휘발유']
    assert out.subsector.tolist() == ['승용차'] * 2
    assert out.pm10_tpy.isna().all() and out.co_tpy.eq(0).all()
    with pytest.raises(ValueError, match='중복'):
        detailed_inventory(pd.concat([raw, raw.iloc[:1]]), 2023, 'official.xlsx', 'b' * 64)
    with pytest.raises(ValueError):
        detailed_inventory(raw.drop(columns='sgg_code'), 2023, 'official.xlsx', 'b' * 64)


@pytest.mark.parametrize('value', [-1., float('inf'), True])
def test_invalid_mass_rejected(value):
    with pytest.raises(ValueError):
        inventory_long(pd.DataFrame([dict(sgg_code='11110', year=2023, sector='road', nox_tpy=value)]))


def test_completeness_requires_each_region_sector_and_explicit_zero():
    frame = pd.DataFrame([dict(sgg_code=r, sector=s, nox_tpy=0.) for r in ['a', 'b'] for s in ['one', 'two']])
    assert complete_inventory(frame, ['a', 'b'], ['one', 'two'], 'nox_tpy')
    assert not complete_inventory(frame.iloc[:-1], ['a', 'b'], ['one', 'two'], 'nox_tpy')
    assert not complete_inventory(frame.assign(nox_tpy=float('nan')), ['a', 'b'], ['one', 'two'], 'nox_tpy')
