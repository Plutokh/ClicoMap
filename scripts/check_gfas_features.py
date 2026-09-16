"""Independent arithmetic check on real staged GFAS data; no model fitting."""
import json
import math
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))

import geopandas as gpd
import numpy as np
import pandas as pd
from shapely.geometry import box
import xarray as xr

from clicomap.pipeline.common import DATA, PROCESSED, fingerprint, write_json
from clicomap.pipeline import gfas_features as gf
from clicomap.pipeline import gfas_collect as collector
from clicomap.pipeline.model_gfas import verified_control, require_ready


def main():
    records = []
    for path in sorted(gf.OUT.glob('20*.parquet')):
        meta = gf.read_json(path.with_suffix('.json'))
        assert meta['output']['sha256'] == fingerprint(path)['sha256']
        frame = pd.read_parquet(path)
        csv = pd.read_csv(ROOT / meta['lineage']['csv']['source_file'],dtype={'sgg_code':str},parse_dates=['emission_date_utc'])
        csv['date'] = csv.emission_date_utc + pd.Timedelta(days=2)
        joined = frame.merge(csv[['sgg_code','date','pm25_emission_kg_utc_day']],on=['sgg_code','date'],validate='one_to_one')
        assert len(joined) == len(frame) == meta['rows']
        np.testing.assert_allclose(joined.gfas_local_kg_lag2,joined.pm25_emission_kg_utc_day,rtol=0,atol=0,equal_nan=True)
        records.append({'month':path.stem,'rows':len(frame),'local_lag2_exact':True,'output':fingerprint(path)})
    if not records:
        raise ValueError('No real staged data to audit')
    # Independently reproduce one high-signal receptor-day within the first
    # staged month. No PM outcome is read or used to choose the arithmetic test.
    path = gf.OUT / f"{records[0]['month']}.parquet"
    frame = pd.read_parquet(path)
    row = frame.loc[frame.gfas_regional_weighted_kg_lag2.idxmax()]
    source_day = row.date - pd.Timedelta(days=2)
    regions = gf.geometry_table().set_index('sgg_code')
    lat,lon = regions.loc[row.sgg_code,['latitude','longitude']]
    panel = pd.read_parquet(PROCESSED / 'model_panel.parquet',columns=['sgg_code','date','u10_ms','v10_ms'])
    wind = panel.loc[panel.sgg_code.eq(row.sgg_code) & panel.date.eq(row.date-pd.Timedelta(days=1))].iloc[0]
    raw = collector.RAW / f"gfas_{records[0]['month']}.nc"
    with xr.open_dataset(raw) as ds:
        a = ds.pm2p5fire.sel(valid_time=source_day+pd.Timedelta(days=1)).values
        if not np.isfinite(a).all():
            raise ValueError('Independent positive-cell-only check requires a finite source day')
        iy,ix = np.where(a>0)
        y,x = ds.latitude.values[iy],ds.longitude.values[ix]
        # Independent polygon transformation, not production cell_areas().
        area = gpd.GeoSeries([box(px-.05,py-.05,px+.05,py+.05) for px,py in zip(x,y)],crs=4326).to_crs(6933).area.to_numpy()
        masses = a[iy,ix]*area*86400
    near,regional,upwind = 0.,0.,0.
    speed = math.hypot(wind.u10_ms,wind.v10_ms)
    for sy,sx,mass in zip(y,x,masses):
        north = (lat-sy)*111.2
        east = (lon-sx)*111.2*math.cos(math.radians((lat+sy)/2))
        distance = math.hypot(north,east)
        if distance <= 100:
            near += mass
        if distance <= 1000:
            weight = math.exp(-distance/300)
            regional += mass*weight
            direction = 1. if speed < .5 or distance < 1e-8 else max((wind.u10_ms*east+wind.v10_ms*north)/(speed*distance),0.)**2
            upwind += mass*weight*direction
    actual = row[gf.FEATURES[1:]].to_numpy(dtype=float)
    np.testing.assert_allclose(actual,[near,regional,upwind],rtol=1e-8,atol=1e-7)
    old_equal = []
    for old in (PROCESSED / 'gfas_v12/regional').glob('gfas_2018-*_sgg_utc.csv'):
        new = collector.OUT / old.name
        if new.exists():
            assert fingerprint(old)['sha256'] == fingerprint(new)['sha256']
            old_equal.append(old.name)
    try:
        require_ready()
        training_ready = True
    except ValueError:
        training_ready = False
    output = {'checked_at':pd.Timestamp.now(tz='UTC').isoformat(),
        'staged_months_checked':len(records),'rows_checked':sum(m['rows'] for m in records),'months':records,
        'old_new_csv_identical':old_equal,'v4_frozen_hashes_unchanged':len(verified_control()['files']),
        'independent_spatial_example':{'sgg_code':row.sgg_code,'target_date':str(row.date.date()),
            'emission_date_utc':str(source_day.date()),'wind_kst_date':str((row.date-pd.Timedelta(days=1)).date()),
            'near_kg':near,'regional_weighted_kg':regional,'upwind_weighted_kg':upwind,
            'tolerance_rtol':1e-8,'passed':True},
        'training_ready':training_ready,'model_updated':False,
        'scope':'Date/mass/provenance arithmetic only; NOT prediction or policy-effect accuracy'}
    write_json(gf.OUT / 'independent_audit.json',output)
    print(json.dumps({k:v for k,v in output.items() if k not in ('months','old_new_csv_identical')}))


if __name__ == '__main__':
    main()
