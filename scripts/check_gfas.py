"""Independent GFAS arithmetic checks; no fitting or PM target access."""
from pathlib import Path
import json
import sys

import geopandas as gpd
import numpy as np
import pandas as pd
from shapely.geometry import box
import xarray as xr

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from clicomap.pipeline.common import fingerprint, write_json


def main():
    out = ROOT / 'clicomap/data/processed/gfas_v12'
    raw = ROOT / 'clicomap/data/raw/model_improvement_2026-09-12/gfas/gfas_v12_2025-03_global.nc'
    q = json.loads((out/'gfas_2025-03-01_2025-03-31_quality.json').read_text())
    assert fingerprint(raw)['sha256'] == q['source']['sha256']
    f = pd.read_csv(out/'gfas_2025-03-01_2025-03-31_sgg_utc.csv', dtype={'sgg_code':str})
    assert len(f) == 7750 and f.sgg_code.nunique() == 250
    assert not f.duplicated(['sgg_code','emission_date_utc']).any()
    assert not f[['pm25_flux_kg_m2_s','pm25_emission_kg_utc_day']].isna().any().any()
    times = pd.to_datetime(f.emission_date_utc)
    assert ((pd.to_datetime(f.period_end_utc).dt.tz_localize(None) - times).dt.days == 1).all()
    assert ((pd.to_datetime(f.earliest_kst_midnight_target_date)-times).dt.days == 2).all()
    # Different implementation: overlay clipped cells then sum flux * area * seconds.
    geo = gpd.read_file(ROOT/'clicomap/data/static/sgg.geojson')
    andong = geo.loc[geo.sgg_code.astype(str).eq('47170')].to_crs(6933)
    with xr.open_dataset(raw) as ds:
        day = ds.sel(valid_time='2025-03-27',latitude=slice(39,32),longitude=slice(124,132))
        cells = gpd.GeoDataFrame({'flux': day.pm2p5fire.values.ravel().astype(float)},
             geometry=[box(x-.05,y-.05,x+.05,y+.05) for y in day.latitude.values
                       for x in day.longitude.values],crs=4326).to_crs(6933)
        clipped = gpd.overlay(cells, andong[['geometry']], how='intersection',keep_geom_type=False)
        independently_computed = float((clipped.flux * clipped.area).sum() * 86400)
    stored = float(f.loc[f.sgg_code.eq('47170') & f.emission_date_utc.eq('2025-03-26'),
                        'pm25_emission_kg_utc_day'].iloc[0])
    assert np.isclose(stored, independently_computed,rtol=1e-9)
    with xr.open_dataset(out/'gfas_2025-03-26_2025-03-26_east_asia.nc') as pilot, \
         xr.open_dataset(out/'gfas_2025-03-01_2025-03-31_east_asia.nc') as month:
        for variable in pilot.data_vars:
            np.testing.assert_array_equal(pilot[variable].values,month[variable].sel(valid_time=pilot.valid_time).values)
    result = {'checked_at':pd.Timestamp.now(tz='UTC').isoformat(),
              'raw_sha256_matches':True,'district_rows':len(f),
              'unique_district_dates':True,'period_end_and_nominal_availability_offsets_match':True,
              'independent_overlay_andong_2025_03_26_kg':independently_computed,
              'csv_andong_2025_03_26_kg':stored,'pilot_vs_month_all_four_variables_exact':True,
              'scope':'One district/day arithmetic cross-check and one-day/whole-east-Asia archive consistency; not validation of true emissions or concentration prediction.',
              'code':fingerprint(__file__)}
    write_json(out/'independent_check.json',result)
    print(json.dumps(result))


if __name__ == '__main__':
    main()
