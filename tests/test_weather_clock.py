from copy import deepcopy
from datetime import datetime
import csv,io,json
import numpy as np
import pandas as pd
import pytest
from scipy.sparse import csr_matrix
from clicomap.planning.weather_clock import clock_times,compare,FIELDS,fingerprint
from weather_clock_support import synthetic,real_inputs


def test_snapshot_and_accumulation_boundaries_cross_utc_month():
    assert clock_times('2025-01-01',6,21,'instant')==[datetime(2024,12,31,21)+pd.Timedelta(hours=n) for n in range(15)]
    assert clock_times('2025-01-01',6,21,'accum')==[datetime(2024,12,31,22)+pd.Timedelta(hours=n) for n in range(15)]
    assert clock_times('2025-01-01',0,24,'accum')[-1]==datetime(2025,1,1,15)


@pytest.mark.parametrize('start,end',[(6,21),(0,24),(0,1),(23,24)])
def test_instant_sample_means_rain_sums_and_event_zero(start,end):
    material,windows,event,parent,source=synthetic('2025-01-01',start,end)
    context=compare(material,windows,event,parent,source);row=context['daily'][0]
    expected=[at.hour for at in clock_times(event['date'],start,end,'instant')]
    assert row['variables']['wind_speed_mean_ms']['value']==sum(expected)/len(expected)
    assert row['variables']['temperature_2m_c']['value']==sum(h-20 for h in expected)/len(expected)
    assert row['variables']['precipitation_mm']['value']==sum(at.hour for at in clock_times(event['date'],start,end,'accum'))
    assert row['relative_day']==0 and row['weather_complete']
    assert context['windows'][0]['variables']['precipitation_mm']['statistic']=='sum_of_daily_clock_accumulations'
    assert context['policy_effect_validated'] is False and context['automatic_numeric_policy_input'] is False


@pytest.mark.parametrize('start,end',[(True,21),(21,6),(-1,4),(0,25),(6.5,21),(0,0)])
def test_invalid_clock_not_inferred(start,end):
    with pytest.raises(ValueError):clock_times('2025-01-22',start,end,'instant')


def test_missing_rain_does_not_suppress_state_or_become_zero():
    material,windows,event,parent,source=synthetic()
    day=next(r for r in material['rows'] if r['utc_date']=='2025-01-22')
    day['values']['precipitation_mm'][1]=None
    material['source_version']['region_day_sha256'][day['utc_date']]=fingerprint(day)
    row=compare(material,windows,event,parent,source)['daily'][0]
    assert row['variables']['precipitation_mm']['value'] is None
    assert row['variables']['precipitation_mm']['valid_samples']==14
    assert row['variables']['wind_speed_mean_ms']['complete'] and not row['weather_complete']


def test_true_published_zero_rain_is_complete_and_joint_pm_is_independent():
    material,windows,event,parent,source=synthetic()
    for row in material['rows']:
        row['values']['precipitation_mm']=[0.]*24
        material['source_version']['region_day_sha256'][row['utc_date']]=fingerprint(row)
    pm=dict(daily=[dict(window='requested',date=event['date'],clock_mean=None)])
    context=compare(material,windows,event,parent,source,pm);w=context['windows'][0]
    assert context['daily'][0]['variables']['precipitation_mm']['value']==0
    assert (w['weather_complete_days'],w['pm_complete_days'],w['joint_complete_days'])==(1,0,0)


def test_prior_event_zero_uses_same_month_day_across_leap_boundary():
    material,_,event,parent,source=synthetic('2024-03-06');prior,*_=synthetic('2023-03-06')
    material['rows']+=prior['rows'];material['source_version']['verified_sources']+=prior['source_version']['verified_sources']
    material['source_version']['region_day_sha256'].update(prior['source_version']['region_day_sha256'])
    windows=[dict(id='requested',start='2024-02-28',end='2024-03-13',expected_days=15),dict(id='prior-2023',start='2023-02-28',end='2023-03-14',expected_days=15)]
    context=compare(material,windows,event,parent,source)
    assert [r['relative_day'] for r in context['daily'] if r['date'] in ('2024-03-06','2023-03-06')]==[0,0]
    assert next(r for r in context['daily'] if r['date']=='2023-02-28')['relative_day']==-6


@pytest.mark.parametrize('change',['omit','duplicate','index','value'])
def test_hourly_lineage_tamper_rejected(change):
    material,windows,event,parent,source=synthetic();row=next(r for r in material['rows'] if r['utc_date']==event['date'])
    if change=='omit':material['rows'].remove(row)
    if change=='duplicate':material['rows'].append(deepcopy(row))
    if change=='index':row['source_time_offset']+=24
    if change=='value':row['values']['pblh_m'][1]=999.
    with pytest.raises(ValueError):compare(material,windows,event,parent,source)


def test_native_scalar_wind_and_independent_masks():
    from clicomap.pipeline.era5_cds import Hourly,VARIABLES
    from scripts.research.build_weather_clock import regional
    arrays={k:np.ones((1,1,2)) for k in VARIABLES}
    arrays.update(t2m=np.array([[[280.,282.]]]),d2m=np.array([[[275.,277.]]]),sp=np.array([[[100000.,100000.]]]),
        tp=np.array([[[np.nan,0.]]]),u10=np.array([[[1.,-1.]]]),v10=np.zeros((1,1,2)))
    hourly=Hourly(pd.date_range('2025-01-01',periods=1),np.array([37.]),np.array([127.,127.25]),arrays)
    values,_=regional(hourly,csr_matrix([[.5,.5]]))
    assert values['wind_speed_mean_ms'][0,0]==1. and values['u10_ms'][0,0]==0.
    assert values['temperature_2m_c'][0,0]==pytest.approx(7.85) and np.isnan(values['precipitation_mm'][0,0])
    arrays['u10'][0,0,0]=np.nan;values,_=regional(hourly,csr_matrix([[.5,.5]]))
    assert np.isnan(values['wind_speed_mean_ms'][0,0]) and np.isfinite(values['temperature_2m_c'][0,0])


def test_archive_profiles_original_retrieval_and_full_daily_reconciliation():
    from clicomap.data_access.weather_clock import verified_archive
    m,v=verified_archive();monthly=[s for s in m['sources'] if 'month' in s]
    assert len(monthly)==14 and sum(p['rows'] for p in m['panels'] if p['id']!='weights')==105750
    assert next(s for s in monthly if s['month']=='2024-01')['retrieved_at'] is None
    assert sum(r['compared_variable_cells'] for r in v['daily_reconciliation'])==834000
    assert all(p['utc_hours'] in (672,696,744) and p['crc_verified'] for p in v['profiles'])
    assert all(q['nonfinite']==q['out_of_range']==0 for p in v['profiles'] for q in p['variables'].values())


@pytest.mark.parametrize('region,event,expected_joint',[('11680','airkorea_762',14),('26110','airkorea_755',15),('47720','airkorea_755',1)])
def test_real_question_coverage_reconciliation_and_scope(region,event,expected_joint):
    from clicomap.planning.question_history import checked
    _,_,doc=real_inputs(region,event);context=doc['weather_clock_context'];w=context['windows'][0]
    assert w['weather_complete_days']==15 and w['joint_complete_days']==expected_joint
    assert context['source_version']==doc['source_snapshot']['weather_clock']
    assert len(context['windows'])==len(doc['windows'])
    assert all(r['legacy_daily_reconciliation'][f]['matches'] is True for r in context['daily'] for f in FIELDS)
    assert next(r for r in context['daily'] if r['window']=='requested' and r['date']==context['reference_announcement']['date'])['relative_day']==0
    assert [r['status'] for r in doc['answer_scope']['items']]==['available' if region!='47720' else 'partial','missing','missing']
    assert checked(doc)==doc


def test_anchored_region_receipt_rejects_rehashed_hour_values():
    from clicomap.planning.question_history import checked
    from clicomap.planning.documents import fingerprint as doc_fingerprint
    _,_,original=real_inputs();doc=deepcopy(original);context=doc['weather_clock_context'];row=context['source_rows'][0]
    row['values']['pblh_m'][1]+=1
    for source in (context['source_version'],doc['source_snapshot']['weather_clock']):source['region_day_sha256'][row['utc_date']]=fingerprint(row)
    doc['content_hash']=doc_fingerprint({k:v for k,v in doc.items() if k!='content_hash'})
    with pytest.raises(ValueError,match='격자·날짜 지문'):checked(doc)


def test_weather_archive_failure_keeps_actual_pm_and_missing_notice(monkeypatch):
    from clicomap.data_access import weather_clock
    from clicomap.data_access.question_history import load_history
    from clicomap.planning.question_history import assess
    monkeypatch.setattr(weather_clock,'load_clock',lambda *a,**k:(_ for _ in ()).throw(ValueError('합성 검수 실패')))
    material=load_history('47720',event_id='airkorea_755')
    assert 'pm_clock_data' in material and 'weather_clock_data' not in material
    assert '미확보' in material['source']['weather_clock_status'] and 'weather_clock' not in material['source']
    request=dict(question='검수 실패시 관측 보존',region='47720',region_name='군위군',start='2022-12-31',days=15,event_id='airkorea_755')
    doc=assess(material,request)
    assert 'pm_clock_context' in doc and 'weather_clock_context' not in doc


def test_frozen_weather_context_validation_is_pure_without_data_loader_or_files(monkeypatch):
    from pathlib import Path
    from clicomap.data_access import weather_clock as loader
    from clicomap.planning.weather_clock import checked_context
    _,_,doc=real_inputs();context=doc['weather_clock_context']
    def forbidden(*args,**kwargs):raise AssertionError('A frozen calculation must not read files or call a data loader')
    monkeypatch.setattr(loader,'verify_snapshot',forbidden)
    monkeypatch.setattr(Path,'read_bytes',forbidden);monkeypatch.setattr(Path,'read_text',forbidden)
    checked_context(context,doc['windows'],doc['policy_case_comparison']['announcement'],doc['daily'],doc['source_snapshot']['weather'],doc['pm_clock_context'])


def test_pure_reviewed_receipts_cover_the_approved_geographies():
    from clicomap.data_access.weather_clock import verified_archive
    from clicomap.planning.weather_clock import REGIONAL_RECEIPTS
    manifest,_=verified_archive()
    assert len(REGIONAL_RECEIPTS)==250 and REGIONAL_RECEIPTS==manifest['regional_checksums']


def test_pure_source_receipt_rejects_altered_metadata_and_missing_fields():
    from clicomap.planning.weather_clock import verify_source_snapshot
    _,_,doc=real_inputs();original=doc['weather_clock_context']['source_version']
    source=deepcopy(original);source['verified_sources'][0]['bytes']+=1
    with pytest.raises(ValueError,match='검수 원문'):verify_source_snapshot(source)
    source=deepcopy(original);source.pop('verified_sources')
    with pytest.raises(ValueError,match='필수 항목'):verify_source_snapshot(source)


def test_report_exports_keep_all_windows_and_reconstruct_frozen_document():
    from clicomap.reporting.question_history import csv_report,html_report
    from clicomap.planning.documents import dumps
    from clicomap.reporting.weather_clock import chart_svg
    _,_,doc=real_inputs();original=dumps(doc);html=html_report(doc);text=csv_report(doc)
    restored=json.loads(original)
    assert html_report(restored)==html and csv_report(restored)==text
    rows=list(csv.DictReader(io.StringIO(text.removeprefix('\ufeff'))))
    parts=[json.loads(r['value_json']) for r in rows if r['section']=='document_chunk']
    assert ''.join(parts)==original
    assert all(len(value.encode('utf-16-le'))//2<=32767 for row in rows for value in row.values())
    assert len([r for r in rows if r['section']=='weather_clock_window'])==len(doc['windows'])
    assert '공고일=0' in html and '원본 UTC 시각' in html
    chart=chart_svg(doc['weather_clock_context']);assert chart.count('<svg ')==4 and '°C' in chart and '공고일=0' in chart
    assert dumps(doc)==original
