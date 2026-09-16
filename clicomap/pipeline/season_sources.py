"""Acquire the prespecified 2026 forecast inputs without reading PM outcomes."""
import json
from pathlib import Path
import tempfile
import zipfile

import numpy as np
import pandas as pd
import xarray as xr

from . import cams_forecast as cf
from .common import DATA, PROCESSED, boundaries, fingerprint, validate_keys, write_frame, write_json
from .gfas_collect import make_client

RAW=DATA/'raw/season_validation_v1'
OUT=PROCESSED/'season_validation_v1'
HISTORY=OUT/'cams_forecast_2026_jan_may.parquet'


def request():
    value=cf.request_for('2025-12-30','2025-12-30')
    value['date']=['2025-12-31/2026-05-30']
    return value


def convert(source, output=HISTORY):
    if output.exists():
        raise FileExistsError('Keep converted new-season inputs')
    origins=pd.date_range('2025-12-31','2026-05-30')
    geo=boundaries()
    with zipfile.ZipFile(source) as z,tempfile.TemporaryDirectory() as folder:
        names=[n for n in z.namelist() if n.endswith('.nc')]
        if len(names)!=1:
            raise ValueError('Expected one forecast NetCDF')
        local=Path(folder)/'forecast.nc'; local.write_bytes(z.read(names[0]))
        with xr.open_dataset(local) as ds:
            arr=ds.pm2p5
            if set(ds.data_vars)!={'pm2p5'} or arr.attrs.get('GRIB_dataType')!='fc' or arr.attrs.get('GRIB_paramId')!=210073 or arr.attrs.get('units')!='kg m**-3':
                raise ValueError('Forecast kind, parameter or unit differs')
            if not pd.DatetimeIndex(ds.forecast_reference_time.values).equals(origins):
                raise ValueError('Wrong forecast origins')
            np.testing.assert_array_equal(ds.forecast_period.values/np.timedelta64(1,'h'),np.arange(16,40))
            np.testing.assert_array_equal(ds.valid_time.transpose('forecast_reference_time','forecast_period').values,
                origins.values[:,None]+np.arange(16,40)[None,:]*np.timedelta64(1,'h'))
            values=arr.transpose('forecast_reference_time','forecast_period','latitude','longitude').values.astype(float)
            if not np.isfinite(values).all() or (values<0).any():
                raise ValueError('Incomplete or invalid forecast inputs')
            weights,coverage=cf.district_weights(geo,ds.latitude.values,ds.longitude.values)
            # Average time first, then area; independently compare area-first below.
            daily=(weights@values.mean(axis=1).reshape(len(origins),-1).T).T*1e9
            hourly=(weights@values.reshape(len(origins)*24,-1).T).T*1e9
            np.testing.assert_allclose(daily,hourly.reshape(len(origins),24,len(geo)).mean(axis=1),rtol=0,atol=1e-9)
    frame=pd.DataFrame({'date':np.repeat(origins+pd.Timedelta(days=1),len(geo)),
        'sgg_code':np.tile(geo.sgg_code.astype(str),len(origins)), 'cams_pm25_forecast':daily.reshape(-1),
        'forecast_origin_utc':np.repeat(origins.tz_localize('UTC'),len(geo)), 'historical_arrival_verified':False})
    validate_keys(frame)
    assert len(frame)==37750
    write_frame(output,frame)
    write_json(output.with_suffix('.json'),{'source':fingerprint(source),'output':fingerprint(output),
        'code':fingerprint(__file__),'weights_code':fingerprint(cf.__file__),'boundary':fingerprint(DATA/'static/sgg.geojson'),
        'rows':len(frame),'minimum_polygon_coverage':min(coverage),'time_first_area_first_agree':True,
        'request':request(),'outcomes_read':False,'historical_arrival_verified':False})
    return len(frame)


def run():
    if HISTORY.exists():
        meta=json.loads(HISTORY.with_suffix('.json').read_text(encoding='utf-8'))
        for key in ['source','output','code','weights_code','boundary']:
            stamp=meta[key]
            from .common import ROOT
            assert fingerprint(ROOT/stamp['source_file'])['sha256']==stamp['sha256']
        print('Existing forecast inputs verified',flush=True)
        return
    source=RAW/'cams_2026_jan_may.zip'
    cf.fetch(request(),source,make_client())
    print(json.dumps({'rows':convert(source),'new_outcomes_read':False}),flush=True)


if __name__=='__main__':
    try:
        run()
    except Exception as exc:
        print(json.dumps({'error_type':type(exc).__name__,'http_status':getattr(getattr(exc,'response',None),'status_code',None)}),flush=True)
        raise SystemExit(1) from None
