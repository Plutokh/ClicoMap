from copy import deepcopy
import csv,io,json
from pathlib import Path
import pytest

from clicomap.planning.ghcnh_reference import decode,from_groups,checked_context
from clicomap.data_access.ghcnh_reference import load_reference,verified_archive
from clicomap.planning.question_history import assess,checked
from clicomap.planning.documents import fingerprint
from clicomap.reporting.question_history import html_report,csv_report,download_artifacts
from clicomap.reporting import ghcnh_reference as report
from ghcnh_reference_support import attributes,real_case


@pytest.mark.parametrize('raw,qc,kind,measurement,status,expected',[
    ('1.5','1','FM12','N','accepted',1.5),('0.0','1','FM12','C','accepted',0.),
    ('3.2','4','FM12','N','calculated_excluded',None),('3.2','5','FM12','N','removed_excluded',None),
    ('3.2','1','FM15','N','report_type_excluded',None),('3.2','1','FM16','N','report_type_excluded',None),
    ('3.2','1a','FM12','N','quality_excluded',None),('','1','FM12','N','value_missing',None),
    ('1.5','1','FM12','C','inconsistent_wind',None),('-1.5','1','FM12','N','inconsistent_wind',None),
])
def test_source223_decimals_quality_and_regular_report_contract(raw,qc,kind,measurement,status,expected):
    result=decode(attributes(raw,qc,kind,measurement),'wind_speed_ms','ICAO-RKTF')
    assert result['value']==expected and result['status']==status and result['raw']==raw
    assert result['source_value']==(float(raw) if raw else None)


def test_temperature_and_unknown_metadata_do_not_borrow_isd_rules():
    assert decode(attributes('-2.3',measurement=''),'temperature_c','ICAO-RKTF')['value']==-2.3
    assert decode(attributes(source='343'),'wind_speed_ms','ICAO-RKTF')['status']=='source_unreviewed'
    assert decode(attributes(station='ICAO-RKSL'),'wind_speed_ms','ICAO-RKTF')['status']=='station_unreviewed'
    with pytest.raises(ValueError,match='원문'):decode(attributes('NaN'),'wind_speed_ms','ICAO-RKTF')
    with pytest.raises(ValueError,match='속성'):decode({'raw':'1.0'},'wind_speed_ms','ICAO-RKTF')


def test_full_archive_grain_and_current_sensor_metadata():
    manifest,validation=verified_archive()
    assert len(manifest['source_files'])==14 and validation['total_raw_records']==127562
    source=manifest['station_sources']['KSI0000RKTF'];meta=source['station_metadata']
    assert meta['kma_current']['wind_sensor_height_m']==23.7
    assert float(meta['ghcnh_inventory']['LATITUDE'])!=meta['kma_current']['latitude']
    assert not meta['historical_sensor_validity_verified'] and not meta['wind_averaging_period_verified']
    assert next(p for p in source['profiles'] if p['year']==2023)['off_clock_rows']==9764
    assert load_reference('47720') is None


@pytest.mark.parametrize('region,stamp,hourly,common',[
    ('30140','2023-01-07',15,15),('11680','2025-01-22',14,15),
])
def test_real_policy_case_clock_support_and_answer_limits(region,stamp,hourly,common):
    _,_,doc=real_case(region,stamp);checked(doc)
    context=doc['ghcnh_reference_context'];windows=[w for w in context['windows'] if w['window']=='requested']
    assert [(w['variables']['temperature_c']['valid_days'],w['variables']['wind_speed_ms']['valid_days']) for w in windows]==[(hourly,hourly),(common,common)]
    assert not context['automatic_numeric_policy_input'] and not context['policy_effect_validated']
    assert all(i['status']=='missing' for i in doc['answer_scope']['items'] if i['target'] in ('health','public_cost'))
    if region=='30140':
        assert context['legacy_source_version'] is None
        assert report.period_rows(context)[0]['ISD대조완비일']=='미연결'
        assert any(r['off_clock_rows_in_period'] for r in context['daily'])
    else:
        row=next(r for r in context['daily'] if r['window']=='requested' and r['method']=='three_hour' and r['date']=='2025-01-22')
        variable=row['variables']['temperature_c']
        if variable['isd_value'] is not None:assert variable['ghcnh_minus_isd']==pytest.approx(variable['value']-variable['isd_value'])


def test_without_opt_in_loader_is_not_called_and_parent_numbers_stay_fixed(monkeypatch):
    from clicomap.data_access import ghcnh_reference as loader
    data,request,doc=real_case()
    baseline=deepcopy(data);baseline.pop('ghcnh_reference_data')
    for key in list(baseline['source']):
        if key.startswith('ghcnh_reference'):baseline['source'].pop(key)
    old_request={k:v for k,v in request.items() if k!='ghcnh_reference'}
    parent=assess(baseline,old_request)
    for key,value in parent.items():
        if key not in ('content_hash','request','source_snapshot'):assert doc[key]==value
    assert doc['request']==dict(parent['request'],ghcnh_reference=True)
    def forbidden(*args,**kwargs):raise AssertionError('opt-in loader unexpectedly used')
    monkeypatch.setattr(loader,'load_reference',forbidden)
    _,_,without=real_case(enabled=False)
    assert 'ghcnh_reference_context' not in without and 'ghcnh_reference' not in without['source_snapshot']


def test_pure_context_rejects_rehashed_source_rows_and_means(monkeypatch):
    _,_,doc=real_case();c=doc['ghcnh_reference_context'];event=c['reference_announcement']
    def forbidden(*args,**kwargs):raise AssertionError('unexpected I/O')
    monkeypatch.setattr(Path,'read_text',forbidden);monkeypatch.setattr(Path,'read_bytes',forbidden)
    checked_context(c,doc['windows'],event,'30140',c['source_version'],doc.get('weather_clock_context'))
    broken=deepcopy(c);broken['source_rows'][next(iter(broken['source_rows']))][0]['variables']['temperature_c']['qc']='1'
    # Mutate a source value even if the first original quality already equals1.
    broken['source_rows'][next(iter(broken['source_rows']))][0]['variables']['temperature_c']['raw']='777.7'
    with pytest.raises(ValueError,match='원문'):from_groups(broken['source_version'],broken['source_rows'],doc['windows'],event,'30140')
    broken=deepcopy(c);broken['source_version']['station_metadata']['historical_sensor_validity_verified']=True
    with pytest.raises(ValueError,match='출처'):from_groups(broken['source_version'],broken['source_rows'],doc['windows'],event,'30140')
    broken=deepcopy(doc);broken['ghcnh_reference_context']['daily'][0]['variables']['temperature_c']['value']=999.
    broken['content_hash']=fingerprint({k:v for k,v in broken.items() if k!='content_hash'})
    with pytest.raises(ValueError,match='산술'):checked(broken)


def test_frozen_three_formats_source_rows_and_cell_sizes():
    _,_,doc=real_case('11680','2025-01-22');before=deepcopy(doc)
    html=html_report(doc)
    assert '선택한 후속 지상 보고' in html and 'GHCNh빼기ISD' in html
    assert html_report(json.loads(json.dumps(doc,ensure_ascii=False,sort_keys=True)))==html
    rows=list(csv.DictReader(io.StringIO(csv_report(doc).lstrip('\ufeff'))))
    assert any(r['section']=='ghcnh_reference_source_row' for r in rows)
    assert json.loads(''.join(json.loads(r['value_json']) for r in rows if r['section']=='document_chunk'))==doc
    assert all(len(v.encode('utf-16-le'))//2<=32767 for row in rows for v in row.values())
    assert len(download_artifacts(doc)['files'])==3 and doc==before


def test_unavailable_source_is_explicit_and_never_replaced(monkeypatch):
    from clicomap.data_access import ghcnh_reference as loader
    def failed(*args,**kwargs):raise ValueError('bad archive')
    monkeypatch.setattr(loader,'load_reference',failed)
    _,_,doc=real_case()
    assert 'ghcnh_reference_context' not in doc and '미확보' in doc['source_snapshot']['ghcnh_reference_status']
    assert doc.get('weather_clock_context') and doc.get('pm_clock_context')


def test_unavailable_region_and_missing_explicit_selection():
    _,_,doc=real_case('47720','2023-01-07')
    assert 'ghcnh_reference_context' not in doc and '다른 도시' in doc['source_snapshot']['ghcnh_reference_status']
    data,request,_=real_case()
    with pytest.raises(ValueError,match='선택'):assess(data,{k:v for k,v in request.items() if k!='ghcnh_reference'})
    with pytest.raises(ValueError,match='명시'):assess(data,dict(request,ghcnh_reference='yes'))
