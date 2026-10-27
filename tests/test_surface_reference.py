from copy import deepcopy
from datetime import datetime,timedelta
from hashlib import sha256
import csv,io,json
import pytest

from clicomap.data_access.surface_reference import load_reference,verified_archive
from clicomap.planning.surface_reference import compare,checked_context,decode,from_groups
from clicomap.reporting.question_history import html_report,csv_report,download_artifacts
from clicomap.reporting import surface_reference as report
from surface_reference_support import requested_context,real_case


@pytest.mark.parametrize('raw,field,value,status',[
    ('+0000,1','temperature_c',0.,'accepted'),('-0023,5','temperature_c',-2.3,'accepted'),
    ('+9999,1','temperature_c',None,'sentinel'),('+0100,2','temperature_c',None,'qc_excluded'),
    ('+1000,1','temperature_c',None,'outside_source_range'),
    ('999,9,N,0000,1','wind_speed_ms',0.,'accepted'),
    ('090,1,N,0012,5','wind_speed_ms',1.2,'accepted'),
    ('999,9,9,9999,9','wind_speed_ms',None,'sentinel'),
    ('090,1,N,0020,2','wind_speed_ms',None,'qc_excluded'),
])
def test_report_groups_qc_units_and_valid_zero(raw,field,value,status):
    result=decode(raw,field)
    assert result['value']==value and result['status']==status and result['raw']==raw


@pytest.mark.parametrize('raw,field',[('bad','temperature_c'),('+0000,X','temperature_c'),('0,1,N,0000,1','wind_speed_ms')])
def test_malformed_source_group_is_not_guessed(raw,field):
    with pytest.raises(ValueError):decode(raw,field)


def test_all_archives_and_current_metadata_stay_distinct():
    manifest,validation=verified_archive()
    assert len(manifest['source_files'])==14 and validation['total_raw_records']==84916
    assert sum(s['rows'] for s in validation['profiles'])==84916
    assert all(s['profiles'][-1]['last']=='2025-08-24' for s in manifest['station_sources'].values())
    for source in manifest['station_sources'].values():
        assert not source['station_metadata']['historical_sensor_validity_verified']
        assert not source['station_metadata']['wind_averaging_period_verified']
    assert manifest['station_sources']['47159099999']['station_metadata']['current_parameters']['wind_sensor_height_m']==18.
    assert load_reference('47720') is None


@pytest.mark.parametrize('region,start,end,event_date,strict,common',[
    ('11680','2023-01-30','2023-02-13','2023-02-06',5,14),
    ('26110','2022-12-31','2023-01-14','2023-01-07',15,15),
    ('11680','2025-01-15','2025-01-29','2025-01-22',13,14),
])
def test_real_source_cadence_support(region,start,end,event_date,strict,common):
    _,_,_,context=requested_context(region,start,end,event_date)
    assert [(w['variables']['temperature_c']['valid_days'],w['variables']['wind_speed_ms']['valid_days']) for w in context['windows']]==[(strict,strict),(common,common)]
    assert context['windows'][1]['hours']==[6,9,12,15,18]
    if common<15:assert context['windows'][1]['variables']['temperature_c']['full_value'] is None
    assert not context['automatic_numeric_policy_input'] and not context['policy_effect_validated']


def test_sampling_does_not_fill_earlier_three_hour_gaps():
    _,_,_,context=requested_context('26110','2019-12-31','2020-01-14','2020-01-07')
    assert context['windows'][0]['variables']['temperature_c']['valid_days']==0
    assert context['windows'][1]['variables']['temperature_c']['valid_days']==14
    sample=next(r for r in context['daily'] if r['date']=='2020-01-01' and r['method']=='hourly')
    missing=next(s for s in sample['variables']['temperature_c']['samples'] if s['kst_hour']==7)
    assert missing['utc']=='2019-12-31T22:00:00' and missing['status']=='no_report' and missing['value'] is None


def test_unavailable_year_and_partial_archive_end_are_not_no_observation_claims():
    _,_,_,context=requested_context('11680','2026-01-01','2026-01-01','2026-01-01')
    row=next(r for r in context['daily'] if r['method']=='hourly')['variables']['temperature_c']
    assert row['value'] is None and row['reported_samples']==row['valid_samples']==0
    assert {s['status'] for s in row['samples']}=={'archive_year_missing','outside_archive_file_period'}


def test_verified_context_is_pure_and_rejects_rehashed_source_or_rows(monkeypatch):
    material,windows,event,context=requested_context()
    from pathlib import Path
    def forbidden(*args,**kwargs):raise AssertionError('unexpected I/O')
    monkeypatch.setattr(Path,'read_bytes',forbidden);monkeypatch.setattr(Path,'read_text',forbidden)
    checked_context(context,windows,event,material['region'],material['source_version'])
    broken=deepcopy(context);broken['source_rows'][next(iter(broken['source_rows']))][0]['tmp']='+0010,1'
    with pytest.raises(ValueError,match='원문'):checked_context(broken,windows,event,material['region'],material['source_version'])
    broken=deepcopy(context);broken['source_version']['station_metadata']['historical_sensor_validity_verified']=True
    with pytest.raises(ValueError,match='출처'):from_groups(broken['source_version'],broken['source_rows'],windows,event,material['region'])
    broken=deepcopy(context);broken['daily'][0]['variables']['temperature_c']['value']=123.
    with pytest.raises(ValueError,match='산술'):checked_context(broken,windows,event,material['region'],material['source_version'])
    broken=deepcopy(context);broken['source_version'].pop('code_sha256')
    with pytest.raises(ValueError,match='코드 지문'):from_groups(broken['source_version'],broken['source_rows'],windows,event,material['region'])


def test_wrong_region_clock_and_archive_digest_are_rejected():
    material,windows,event,context=requested_context()
    wrong=deepcopy(material);wrong['archive']=material['archive'][:-1]+b'X'
    with pytest.raises(ValueError,match='보관'):compare(wrong,windows,event)
    with pytest.raises(ValueError,match='지역'):from_groups(context['source_version'],context['source_rows'],windows,event,'47720')
    with pytest.raises(ValueError,match='지역·공고'):compare(material,windows,event,dict(region='26110'))
    missing=deepcopy(context['source_rows']);missing.pop(next(iter(missing)))
    with pytest.raises(ValueError,match='UTC일'):from_groups(context['source_version'],missing,windows,event,'11680')


def test_real_question_reanalysis_uses_same_selected_times_and_exports_all():
    data,request,doc=real_case();before=deepcopy(doc)
    context=doc['surface_reference_context']
    day=next(r for r in context['daily'] if r['date']=='2023-02-06' and r['method']=='three_hour')
    weather=next(r for r in doc['weather_clock_context']['daily'] if r['window']=='requested' and r['date']==day['date'])
    samples=weather['variables']['temperature_2m_c']['samples']
    expected=[s['value'] for s in samples if int(s['utc'][11:13]) in (21,0,3,6,9)]
    assert len(expected)==5 and day['variables']['temperature_c']['era5_value']==pytest.approx(sum(expected)/5)
    assert '지상 관측보고의 같은 시각 참고' in html_report(doc)
    assert html_report(json.loads(json.dumps(doc,ensure_ascii=False,sort_keys=True)))==html_report(doc)
    rows=list(csv.DictReader(io.StringIO(csv_report(doc).lstrip('\ufeff'))))
    assert any(r['section']=='surface_reference_source_row' for r in rows)
    assert json.loads(''.join(json.loads(r['value_json']) for r in rows if r['section']=='document_chunk'))==doc
    assert all(len(v.encode('utf-16-le'))//2<=32767 for row in rows for v in row.values())
    assert len(download_artifacts(doc)['files'])==3 and doc==before
    assert all(i['status']=='missing' for i in doc['answer_scope']['items'] if i['target'] in ('health','public_cost'))


def test_failed_surface_intake_preserves_existing_history(monkeypatch):
    from clicomap.data_access import surface_reference as loader
    def failed(*args,**kwargs):raise ValueError('bad receipt')
    monkeypatch.setattr(loader,'load_reference',failed)
    _,_,doc=real_case()
    assert 'surface_reference_context' not in doc and '검수 지문' in doc['source_snapshot']['surface_reference_status']
    assert doc.get('weather_clock_context') and doc.get('pm_clock_context')


def test_real_gunwi_never_borrows_other_city_surface_records():
    _,_,doc=real_case('gunwi-jan')
    assert 'surface_reference_context' not in doc
    assert '다른 도시' in doc['source_snapshot']['surface_reference_status']
    assert doc['weather_clock_context']['windows'][0]['weather_complete_days']==15
