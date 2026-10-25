from copy import deepcopy
from datetime import date, timedelta
import json
import shutil
from pathlib import Path
import pytest
from clicomap.data_access.bus_operations import FOLDER, load_routes, load_operations
from clicomap.planning.bus_operations import compare
from clicomap.planning.documents import fingerprint
from clicomap.planning.question_history import assess, checked
from clicomap.reporting.question_history import html_report, csv_report
from planning_support import observations_only_history

ROOT=Path(__file__).resolve().parents[1]


def material():
    first=date(2025,1,15)
    rows=[dict(date=(first+timedelta(days=i)).isoformat(),route='146',trips=10.5 if i==0 else 12.,
               distance_as_published=100.,source_row=i+2) for i in range(15)]
    return dict(version=1,route='146',rows=rows,distance_unit_status='unverified_published_header_m',
                source_version={'version':1,'synthetic':True},supporting_evidence={'synthetic':True})


def windows():
    return [dict(id='requested',start='2025-01-15',end='2025-01-29'),
            dict(id='prior',start='2024-01-15',end='2024-01-29')]


@pytest.fixture(scope='module')
def official():
    return load_operations('11680','146')


def test_real_sources_grain_units_fractional_counts_and_unjoined_fuel(official):
    validation=json.loads((ROOT/FOLDER/'validation.json').read_text('utf-8'))
    assert (validation['row_count'],validation['route_count'],validation['represented_dates'])==(338625,449,849)
    assert validation['fractional_trip_rows']==2085 and validation['duplicate_keys']==0
    assert validation['example']['published_distance_per_trip']==12.2
    assert validation['distance_header']=='운행거리(m)'
    routes=load_routes('11680')
    assert '0017' in {r['route'] for r in routes} and load_routes('26110')==[]
    source=official['source_version']['verified_sources']
    post=next(s for s in source if s['id']=='route-distance')
    assert post['method']=='POST' and post['body']==dict(infId='OA-20921',seqNo='',seq='1',infSeq='3')
    assert post['publication_date'] is None and post['file_modified_on']=='2025-05-14'
    fuel=official['supporting_evidence']['fleet_fuel']
    assert fuel['totals']==dict(cng=5791,hydrogen=58,electric=1534,total=7383)
    assert fuel['missing_cells']==dict(cng=0,hydrogen=57,electric=14)
    assert len(fuel['companies'])==64 and any(r['hydrogen'] is None for r in fuel['companies'])
    cost=official['supporting_evidence']['cost_rules']
    assert cost['tyre_krw_per_km']['cng_lowfloor']==9.967 and cost['actual_total_opex_krw'] is None
    assert cost['automatic_cost_input'] is False
    out=compare(official,[dict(id='requested',start='2025-01-21',end='2025-01-22'),
                          dict(id='prior',start='2024-01-21',end='2024-01-22')],'11680','146')
    assert out['windows'][0]['full_trip_sum']==268 and out['windows'][1]['full_trip_sum']==245
    assert out['windows'][1]['requested_minus_prior_full_trip_mean']==11.5
    assert all(out[k] is None for k in ('actual_vkt_km','fuel_age_vkt_km','actual_operating_cost_krw','causal_policy_effect'))


def test_missing_and_zero_are_distinct_fractional_values_not_rounded():
    m=material();before=deepcopy(m)
    out=compare(m,windows(),'11680','146','2025-01-22')
    assert m==before and out['windows'][0]['fractional_trip_days']==1
    assert out['windows'][0]['full_trip_sum']==178.5 and out['windows'][1]['partial_trip_sum'] is None
    assert out['case_comparison']['event_minus_prior_week_full_trip_mean']==1.5
    m['rows']=[r for r in m['rows'] if r['date']!='2025-01-23']
    m['rows'][0]['trips']=0.
    out=compare(m,windows(),'11680','146','2025-01-22')
    p=out['windows'][0]
    assert p['source_days']==14 and p['full_trip_sum'] is None and p['partial_trip_sum']==156.
    assert p['zero_trip_days']==1 and p['missing_days']==['2025-01-23']
    assert out['case_comparison']['after_minus_before_full_trip_mean'] is None
    from clicomap.reporting.bus_operations import chart_svg
    svg=chart_svg(out)
    assert '공고일=0' in svg
    assert '2025-01-15 → 2025-01-29' in svg and '~' not in svg
    # Fourteen valid points, one missing day: two segments adjacent to the gap are absent.
    assert svg.count('<circle ')==14 and svg.count('<line x1=')==13  # twelve segments + event line


@pytest.mark.parametrize('change',['duplicate','negative','nan','route','row','unit'])
def test_invalid_published_rows_or_inferred_unit_rejected(change):
    m=material()
    if change=='duplicate':m['rows'].append(deepcopy(m['rows'][0]))
    elif change=='negative':m['rows'][0]['trips']=-1.
    elif change=='nan':m['rows'][0]['distance_as_published']=float('nan')
    elif change=='route':m['rows'][0]['route']='00146'
    elif change=='row':m['rows'][0]['source_row']=1
    else:m['distance_unit_status']='km_assumed'
    with pytest.raises(ValueError):compare(m,windows(),'11680','146')


def document(m=None):
    data,request=observations_only_history();m=m or material()
    data['bus_operations_data']=m;data['source']['bus_operations']=deepcopy(m['source_version'])
    request['bus_route_name']='146'
    return assess(data,request)


def test_optional_history_snapshot_exports_and_no_selection(official):
    base,request=observations_only_history()
    plain=assess(base,request)
    doc=document(official)
    assert checked(doc)==doc
    for key in ('windows','daily','availability','limitations'):
        assert doc[key]==plain[key]
    assert 'bus_operations_context' not in plain and '버스 노선의 과거 정산' not in html_report(plain)
    assert '선택한 서울 버스 노선' in html_report(doc) and '거리 단위' in html_report(doc)
    assert 'bus_window' in csv_report(doc) and 'bus_source_row' in csv_report(doc)
    assert doc['bus_operations_context']['supporting_evidence']==official['supporting_evidence']
    wrong=deepcopy(base);wrong['bus_operations_data']=official;wrong['source']['bus_operations']=official['source_version']
    with pytest.raises(ValueError,match='선택하지 않은'):assess(wrong,request)


@pytest.mark.parametrize('field',['mean','flag','unit','remove','route'])
def test_self_rehashed_inconsistent_summary_or_scope_rejected(field):
    doc=document()
    if field=='mean':doc['bus_operations_context']['windows'][0]['full_trip_mean']=999.
    elif field=='flag':doc['bus_operations_context']['automatic_numeric_policy_input']=True
    elif field=='unit':doc['bus_operations_context']['distance_unit_status']='km'
    elif field=='remove':del doc['bus_operations_context']
    else:doc['request']['bus_route_name']='147'
    doc['content_hash']=fingerprint({k:v for k,v in doc.items() if k!='content_hash'})
    with pytest.raises(ValueError):checked(doc)


def test_source_change_is_rejected_in_a_copy(tmp_path):
    shutil.copytree(ROOT/FOLDER,tmp_path/FOLDER)
    path=tmp_path/FOLDER/'raw/fleet-fuel.xlsx'
    path.write_bytes(path.read_bytes()+b'changed')
    with pytest.raises(ValueError,match='해시'):load_routes('11680',tmp_path)


def test_optional_ui_confirmation_route_change_and_region_reset(monkeypatch,official):
    from streamlit.testing.v1 import AppTest
    from clicomap.dashboard import question_history as ui
    from clicomap.dashboard import bus_operations as bus_ui
    m=deepcopy(official)
    monkeypatch.setattr(bus_ui,'_routes',lambda *args:[dict(route='146'),dict(route='147')])
    def load(*args,**kwargs):
        data,_=observations_only_history()
        if kwargs.get('bus_route_name'):
            data['bus_operations_data']=deepcopy(m);data['source']['bus_operations']=deepcopy(m['source_version'])
        return data
    monkeypatch.setattr(ui,'_load',load)
    script="""import streamlit as st
from clicomap.dashboard.question_history import render
st.session_state['tested_bus_history']=render('강남구 과거 비교',{'fields':{'region':'11680','start':'2025-01-15','days':15}},
 [{'code':'11680','name':'서울 강남구'},{'code':'11110','name':'서울 종로구'},{'code':'26110','name':'부산 중구'}],review=True)
"""
    app=AppTest.from_string(script,default_timeout=40).run()
    app.selectbox(key='qh_bus_route').set_value('146').run()
    app.button(key='qh_calculate').click().run()
    assert 'bus_operations_context' not in app.session_state['tested_bus_history']
    app.checkbox(key='qh_bus_scope_confirmed').check().run()
    assert app.session_state['tested_bus_history'] is None and not app.get('download_button')
    app.button(key='qh_calculate').click().run()
    assert not app.exception and app.session_state['tested_bus_history']['bus_operations_context']['route']=='146'
    assert {'qh_html','qh_csv','qh_json'}<={b.key for b in app.get('download_button')}
    app.selectbox(key='qh_bus_route').set_value('147').run()
    assert app.checkbox(key='qh_bus_scope_confirmed').value is False and not app.get('download_button')
    app.selectbox(key='qh_region').set_value('11110').run()
    assert app.selectbox(key='qh_bus_route').value is None
    app.selectbox(key='qh_region').set_value('26110').run()
    assert not app.exception and 'qh_bus_route' not in app.session_state
