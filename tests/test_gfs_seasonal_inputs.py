from copy import deepcopy
import csv
from hashlib import sha256
import json
from pathlib import Path
import shutil
import subprocess

import pytest

from scripts.research import collect_gfs_seasonal_inputs as collect
from clicomap.research_validation import gfs_station_pairs as pairing,gfs_seasonal_inputs as evidence


def message():
    return b'GRIB'+b'\x00'*3+b'\x02'+(20).to_bytes(8,'big')+b'7777'


def job():
    return dict(resolution='1p00',hour=9,field='temperature_c',key='test.grib2',offset=100,end=119,object_bytes=1000,bytes=20,etag='"frozen"')


def test_standalone_case_scope_restores_legacy_root_on_errors(tmp_path):
    previous=collect.legacy.BUNDLE
    with pytest.raises(RuntimeError),collect.scoped_case(tmp_path):
        assert collect.legacy.BUNDLE==tmp_path
        raise RuntimeError('incomplete case')
    assert collect.legacy.BUNDLE==previous


def test_registered_calendar_and_clocks_are_not_outcome_selected(monkeypatch,tmp_path):
    monkeypatch.setattr(collect,'BUNDLE',tmp_path)
    collect.register();p=collect.read(tmp_path/'protocol.json')
    assert p['dates']==[f'2025-{m:02d}-15' for m in range(1,13)]
    assert p['no_model_fit'] and not p['new_blind_holdout']
    jan=collect.read(tmp_path/'cases/2025-01-15/protocol.json')
    assert jan['origin_utc']=='2025-01-14T06:00:00+00:00' and jan['prediction_cutoff_utc']=='2025-01-14T15:00:00+00:00'
    with pytest.raises(FileExistsError):collect.register()


class Response:
    def __init__(self,status,body):
        self.status_code=status;self.body=body;self.read=False
        self.headers={'Content-Range':'bytes 100-119/1000','Content-Length':'20','ETag':'"frozen"'}
    def __enter__(self):return self
    def __exit__(self,*a):pass
    def iter_content(self,*a):self.read=True;yield self.body


def test_full_file_response_is_rejected_before_body_read(monkeypatch,tmp_path):
    import requests
    response=Response(200,message());monkeypatch.setattr(requests,'get',lambda *a,**k:response)
    with pytest.raises(ValueError,match='exactly'):collect.one_range((tmp_path,job()))
    assert not response.read and not list(tmp_path.rglob('*.grib2'))
    receipt=collect.read(next(tmp_path.rglob('*.receipt.json')))
    assert receipt['admitted'] is False and receipt['downloaded_bytes']==0


def test_successful_restore_requires_same_payload_and_preserves_original_receipt(monkeypatch,tmp_path):
    import requests
    body=message();response=Response(206,body);monkeypatch.setattr(requests,'get',lambda *a,**k:response)
    collect.one_range((tmp_path,job()))
    path=next(tmp_path.rglob('*.grib2'));receipt=path.with_suffix('.grib2.receipt.json');original=receipt.read_bytes()
    path.unlink();collect.one_range((tmp_path,job()))
    assert path.read_bytes()==body and receipt.read_bytes()==original
    path.unlink();bad=body[:4]+b'\x01'+body[5:]
    monkeypatch.setattr(requests,'get',lambda *a,**k:Response(206,bad))
    with pytest.raises(ValueError,match='differs'):collect.one_range((tmp_path,job()))
    assert not path.exists() and receipt.read_bytes()==original


def test_failed_receipt_is_not_retried_or_rewritten(monkeypatch,tmp_path):
    import requests
    path=tmp_path/'raw/1p00/f009/temperature_c.grib2.receipt.json';collect.save_new(path,dict(admitted=False))
    original=path.read_bytes()
    def forbidden(*a,**k):raise AssertionError('Do not silently retry an unreviewed response')
    monkeypatch.setattr(requests,'get',forbidden)
    with pytest.raises(ValueError,match='needs review'):collect.one_range((tmp_path,job()))
    assert path.read_bytes()==original


def report(stamp,temperature='10',quality='1'):
    row=dict(STATION='KSI0000RKSL',DATE=stamp,LATITUDE='37.5667',LONGITUDE='126.9667',ELEVATION='87.0')
    for field,value in [('temperature',temperature),('wind_speed','5')]:
        row.update({field:value,field+'_Quality_Code':quality,field+'_Measurement_Code':'' if field=='temperature' else 'N',
            field+'_Source_Code':'223',field+'_Source_Station_ID':'ICAO-RKSL',field+'_Report_Type':'FM12'})
    return row


def test_qualified_station_reports_use_exact_kst_endpoint_utc_and_no_nearest_day_fill(tmp_path):
    path=tmp_path/'station.psv';rows=[report('2025-01-14T15:00:00'),report('2025-01-15T00:00:00',quality='4'),report('2025-01-15T15:00:00')]
    with path.open('w',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=list(rows[0]),delimiter='|');writer.writeheader();writer.writerows(rows)
    parsed=pairing.observations(path,['2025-01-15'])
    assert pairing.sample(parsed,'2025-01-15T00:00:00+09:00','temperature_c')['observed']==10.
    assert pairing.sample(parsed,'2025-01-15T09:00:00+09:00','temperature_c')['observed'] is None
    assert pairing.sample(parsed,'2025-01-15T01:00:00+09:00','temperature_c')['status']=='no_report'
    parsed['2025-01-14T15:00:00']*=2
    assert pairing.sample(parsed,'2025-01-14T15:00:00Z','temperature_c')['status']=='duplicate_qualified_reports'
    with pytest.raises(ValueError,match='offset'):pairing.sample(parsed,'2025-01-14T15:00:00','temperature_c')


def test_daily_reference_requires_all_endpoints_and_uses_trapezoidal_weights():
    pairs=[]
    for field in pairing.FIELDS:
        for i,hour in enumerate(range(9,34,3)):
            pairs.append(dict(date='2025-01-15',field=field,resolution='1p00',hour=hour,forecast=24. if i==8 else 0.,observed=10.,status='accepted'))
    daily=pairing.daily_pairs(pairs)
    assert all(r['forecast']==1.5 and r['observed']==10. and r['difference']==-8.5 for r in daily)
    pairs[4].update(observed=None,status='quality_or_source_excluded')
    partial=pairing.daily_pairs(pairs)[0]
    assert partial['observed'] is None and partial['valid_reference_samples']==8


def test_wind_norm_is_computed_before_pairing_and_requires_same_clock_and_grid():
    base=dict(resolution='1p00',hour=18,valid_utc='2025-01-15T00:00:00+00:00',valid_kst='2025-01-15T09:00:00+09:00',latitude=38.,longitude=127.,metadata=dict(distance_km=48.))
    records=[dict(base,field='u10_ms',value=3.),dict(base,field='v10_ms',value=4.)]
    result=pairing.pair_records(records,{},'2025-01-15')
    assert result[0]['forecast']==5. and result[0]['observed'] is None
    records[1]['latitude']=37.5
    with pytest.raises(ValueError,match='differs'):pairing.pair_records(records,{},'2025-01-15')


def test_real_collection_physical_replay_and_full_decoder_reject_forged_values(tmp_path):
    root=Path(__file__).resolve().parents[1];directory=root/'data/gfs_seasonal_inputs/2026-11-05'
    summary=evidence.audit(directory)
    assert summary['dates']==12 and summary['samples']==720 and not summary['pm_prediction_skill_evaluated']
    copied=tmp_path/'case';shutil.copytree(directory/'cases/2025-01-15',copied)
    original=evidence.read(copied/'decoded.json');changed=deepcopy(original)
    row=next(r for r in changed['records'] if r['resolution']=='1p00' and r['field']=='temperature_c')
    row['value']+=1.
    (copied/'decoded.json').write_text(json.dumps(changed),encoding='utf-8')
    with pytest.raises(ValueError,match='conversion'):evidence.audit_case(copied,evidence.read(directory/'protocol.json'))
    row['metadata']['native_value']+=1.
    (copied/'decoded.json').write_text(json.dumps(changed),encoding='utf-8')
    code='import sys; from pathlib import Path; from scripts.research import collect_gfs_forecast_case as c; c.BUNDLE=Path(sys.argv[1]); c.decode(check=True)'
    replay=subprocess.run([str(root/'tmp/planning/gfs72/env/Scripts/python.exe'),'-c',code,str(copied)],cwd=root,capture_output=True,text=True,timeout=45)
    assert replay.returncode!=0 and 'Full raw GRIB numerical replay differs' in replay.stderr


def test_comparison_payload_and_pair_counts_include_all_registered_dates_without_fabricated_truth():
    from scripts.research.analyze_gfs_seasonal_inputs import build
    result=build()
    assert isinstance(result,dict) and len(result['pairs'])==240 and len(result['daily'])==24
    assert len({p['date'] for p in result['pairs']})==12
    assert all((p['observed'] is not None)==(p['status']=='accepted') for p in result['pairs'])
    assert not result['audit']['pm_prediction_skill_evaluated']


def test_future_known_contract_is_separate_from_observations_and_rejects_unavailable_clock():
    directory=Path(__file__).resolve().parents[1]/'data/gfs_seasonal_inputs/2026-11-05'
    context=evidence.future_context(directory,'2025-01-15')
    assert context['context_kind']=='future_known_numerical_weather' and len(context['features'])==21
    assert context['cutoff_utc']=='2025-01-14T15:00:00+00:00'
    assert context['archive_object_clock_passed'] and not context['operational_delivery_certified']
    assert not context['supported_by_default_pm_model'] and not context['pm_and_gas_publication_times_verified']
    assert all(f['name'].startswith('gfs_future_') and f['source_kind']=='archived_forecast' and f['observed'] is False for f in context['features'])
    with pytest.raises(ValueError,match='not all stored'):evidence.future_context(directory,'2025-01-15','2025-01-14T07:00:00Z')
    with pytest.raises(ValueError,match='target day'):evidence.future_context(directory,'2025-01-15','2025-01-15T00:00:00Z')
    with pytest.raises(ValueError,match='nearby date'):evidence.future_context(directory,'2025-01-16')
