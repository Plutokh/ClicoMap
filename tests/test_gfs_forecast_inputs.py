from copy import deepcopy
from datetime import timedelta
import json

import pytest

from clicomap.research_validation.gfs_forecast_inputs import FIELDS,admitted_value,daily_summary,inventory_ranges,target_window,validate_grib_message,validate_range

POINT=dict(latitude=37.5667,longitude=126.9667)
ORIGIN='2026-05-01T06:00:00+00:00'


def metadata(field='temperature_c'):
    spec=FIELDS[field]
    return dict(edition=2,centre=7,discipline=0,parameterCategory=spec['category'],parameterNumber=spec['numbers'][0],typeOfFirstFixedSurface=spec['surface'],level=spec['height'],units=spec['units'][0],
        dataDate=20260501,dataTime=600,indicatorOfUnitOfTimeRange=1,forecastTime=18,stepType='instant',validityDate=20260502,validityTime=0,
        gridType='regular_ll',Ni=360,Nj=181,uvRelativeToGrid=0,iDirectionIncrementInDegrees=1.,jDirectionIncrementInDegrees=1.,
        iScansNegatively=0,jScansPositively=0,jPointsAreConsecutive=0,alternativeRowScanning=0,latitudeOfFirstGridPointInDegrees=90,longitudeOfFirstGridPointInDegrees=0,
        latitude=38.,longitude=127.,index=18847,native_value=263.15 if field=='temperature_c' else 101500.)


def admit(field,m,modified='2026-05-01T09:34:57Z'):
    return admitted_value(field,m,origin=ORIGIN,hour=18,target='2026-05-02',spacing=1.,object_modified=modified,point=POINT)


def test_kelvin_pa_conversion_and_real_forecast_clock_are_explicit():
    result=admit('temperature_c',metadata());assert result['value']==-10 and result['valid_kst']=='2026-05-02T09:00:00+09:00'
    assert not result['observed'] and result['source_kind']=='archived_forecast'
    assert admit('pressure_hpa',metadata('pressure_hpa'))['value']==1015
    with pytest.raises(ValueError,match='after'):admit('temperature_c',metadata(),modified='2026-05-01T15:01:00Z')
    m=metadata();m['validityTime']=900
    with pytest.raises(ValueError,match='valid clock'):admit('temperature_c',m)


def test_wrong_units_level_or_grid_cell_cannot_be_admitted():
    for updates,match in [({'units':'degC'},'native units'),({'level':10},'native units'),({'latitude':37.},'nearest grid cell'),({'index':18848},'nearest grid cell'),({'parameterNumber':6},'physical variable')]:
        m=metadata();m.update(updates)
        with pytest.raises(ValueError,match=match):admit('temperature_c',m)


def test_ncep_local_pblh_unit_has_a_narrow_official_lookup_not_a_generic_unknown_default():
    m=metadata('pblh_m');m.update(parameterNumber=196,units='unknown',native_value=100.)
    result=admit('pblh_m',m)
    assert result['value']==100 and result['resolved_native_unit']=='m' and 'local196' in result['unit_basis']
    assert m['units']=='unknown'
    m['parameterNumber']=18
    with pytest.raises(ValueError,match='native units'):admit('pblh_m',m)


def test_byte_range_inventory_and_message_budgets_are_not_full_file_downloads():
    lines=[f'{i+1}:{i*100}:d=2026050106:{spec["variable"]}:{spec["level"]}:18 hour fcst:' for i,spec in enumerate(FIELDS.values())]
    out=inventory_ranges('\n'.join(lines),origin=ORIGIN,hour=18,total_bytes=600,max_message_bytes=200)
    assert sum(r['bytes'] for r in out.values())==600 and out['pressure_hpa']['end']==99
    with pytest.raises(ValueError,match='forecast lead'):inventory_ranges('\n'.join(lines),origin=ORIGIN,hour=15,total_bytes=600,max_message_bytes=200)
    with pytest.raises(ValueError,match='cap'):inventory_ranges('\n'.join(lines),origin=ORIGIN,hour=18,total_bytes=600,max_message_bytes=99)
    with pytest.raises(ValueError,match='exactly'):validate_range(200,None,543182564,start=0,end=99,total=543182564)
    validate_range(206,'bytes 0-99/543182564','100',start=0,end=99,total=543182564)
    data=b'GRIB'+b'\0\0\0\2'+(20).to_bytes(8,'big')+b'7777';validate_grib_message(data)
    with pytest.raises(ValueError):validate_grib_message(data+b'not a single message')


def daily_records():
    start,_=target_window('2026-05-02');rows=[]
    for field in FIELDS:
        for i,hour in enumerate(range(9,34,3)):
            value=(-2. if i%2==0 else 2.) if field=='u10_ms' else 0. if field=='v10_ms' else 10.
            rows.append(dict(field=field,hour=hour,origin_utc=ORIGIN,valid_utc=(start+timedelta(hours=3*i)).isoformat(),value=value,
                latitude=38.,longitude=127.,spacing_degrees=1.,source_kind='archived_forecast',observed=False))
    return rows


def test_kst_daily_approximation_requires_all_samples_and_vector_speed_before_mean():
    rows=daily_records();result=daily_summary(rows,target='2026-05-02',origin=ORIGIN,hours=list(range(9,34,3)))
    assert result['fields']['u10_ms']['mean']==0 and result['fields']['wind_speed_ms']['mean']==2
    assert result['fields']['temperature_c']['mean']==10 and result['samples']==9 and result['no_model_promotion']
    with pytest.raises(ValueError,match='Missing'):daily_summary(rows[:-1],target='2026-05-02',origin=ORIGIN,hours=list(range(9,34,3)))
    changed=deepcopy(rows);changed[0]['observed']=True
    with pytest.raises(ValueError,match='origins or observations'):daily_summary(changed,target='2026-05-02',origin=ORIGIN,hours=list(range(9,34,3)))


def test_ignored_http_range_is_rejected_before_streaming_a_large_object(tmp_path,monkeypatch):
    import requests
    import scripts.research.collect_gfs_forecast_case as collector
    job=dict(resolution='1p00',hour=18,key='public.grib2',field='temperature_c',offset=0,end=99,object_bytes=543182564,bytes=100,etag='"public-etag"')
    plan=dict(jobs=[job]);monkeypatch.setattr(collector,'BUNDLE',tmp_path);monkeypatch.setattr(collector,'checked_plan',lambda:plan)
    (tmp_path/'plan.json').write_text(json.dumps(plan),encoding='utf-8');streamed=[]
    class IgnoredRange:
        status_code=200
        headers={'Content-Length':'543182564','ETag':'"public-etag"'}
        def __enter__(self):return self
        def __exit__(self,*args):pass
        def iter_content(self,*args):streamed.append(True);raise AssertionError('Must not stream the full object')
    monkeypatch.setattr(requests,'get',lambda *args,**kwargs:IgnoredRange())
    with pytest.raises(ValueError,match='exactly'):collector.ranges()
    assert not streamed
    receipt=json.loads((tmp_path/'raw/1p00/f018/temperature_c.grib2.receipt.json').read_text())
    assert receipt['downloaded_bytes']==0 and not receipt['admitted']


def test_fresh_source_plan_preserves_its_producer_without_manual_snapshot_steps(tmp_path,monkeypatch):
    import scripts.research.collect_gfs_forecast_case as collector
    from pathlib import Path
    (tmp_path/'definitions').mkdir()
    monkeypatch.setattr(collector,'BUNDLE',tmp_path)
    plan=dict(jobs=[],total_grib_bytes=0,full_object_bytes=0,producer_sha256=collector.digest(Path(collector.__file__)))
    monkeypatch.setattr(collector,'planned',lambda:plan)
    collector.plan()
    assert collector.checked_plan()==plan
    assert collector.digest(tmp_path/'definitions/collection-producer-v1.py')==plan['producer_sha256']
    with pytest.raises(FileExistsError):collector.plan()
