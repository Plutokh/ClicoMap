from copy import deepcopy
from pathlib import Path
from contextlib import nullcontext
from types import SimpleNamespace
import csv,io,json,shutil
import pytest
from clicomap.data_access.operator_finance import FOLDER,REUSED_FOLDER,load_reference,amount,parse_statement
from clicomap.planning.operator_finance import compare,inspect_facts
from clicomap.planning.question_history import assess,checked
from clicomap.planning.documents import fingerprint
from clicomap.reporting.question_history import html_report,csv_report
from planning_support import observations_only_history

ROOT=Path(__file__).resolve().parents[1]


@pytest.fixture(scope='module')
def official():return load_reference('samwha')


def request(**changes):return dict(region='11680',start='2025-01-15',days=15,**changes)


def test_official_cells_years_units_duplicates_and_exact_financial_identity(official):
    out=compare(official,request(),'samwha');review=out['review']
    assert review['source_fact_count']==108 and review['unique_year_metric_count']==72
    assert len(review['overlap_checks'])==36 and all(r['agree'] for r in review['overlap_checks'])
    assert len(review['income_identity_checks'])==6
    assert all(r['operating_identity_difference_krw']==r['net_income_identity_difference_krw']==0 for r in review['income_identity_checks'])
    assert [r['year'] for r in out['records']]==[2022,2023,2024,2025]
    assert [r['operating_expenses_krw'] for r in out['records']]==[27179161063,27743275935,28265587039,28191488901]
    last=out['records'][-1]
    assert last['nominal_expenses_change_krw']==-74098138
    assert last['metrics_krw']['transport_cost']==25834713640
    assert last['metrics_krw']['sga']==2356775261
    assert last['metrics_krw']['asset_vehicle_additions']==2271087000
    assert last['metrics_krw']['asset_vehicle_grant_additions']==-1402680000
    assert last['metrics_krw']['vehicle_acquisition_cashflow_as_printed']==2271086760
    assert out['records'][-2]['metrics_krw']['vehicle_acquisition_cashflow_as_printed']==-2775141790
    assert out['records'][0]['metrics_krw']['asset_vehicle_grant_additions'] is None
    assert last['metrics_krw']['net_income']==7250067605 and last['metrics_krw']['equity_method_income']==5733412150
    assert all(r['actual_paid_vehicle_capex_krw'] is None and r['actual_policy_cost_krw'] is None and r['policy_investment_npv_krw'] is None for r in out['records'])
    assert out['automatic_numeric_policy_input'] is False and out['causal_policy_effect'] is None


def test_source_dates_and_actual_route_joint_gaps(official):
    sources=official['source_version']['verified_sources']
    assert len(sources)==12 and len(official['source_version']['verified_reused_sources'])==6
    by_id={s['id']:s for s in sources}
    assert by_id['samwha-2025-main']['filing_date']=='2026-03-25'
    assert by_id['samwha-2024-main']['filing_date']=='2025-03-26'
    cross=official['route_crosscheck']
    assert cross['authorization_snapshot']=='2026-01'
    assert {r['company'] for r in cross['authorization_rows']}=={'삼화상운','흥안운수'}
    assert cross['settlement_ratio_counts']==[dict(distance_value_per_trip=57.2,days=849)]
    assert cross['authorization_unit_explicitly_stated'] is False and cross['same_period_vehicle_fuel_age_vkt_available'] is False
    stock=next(r for r in cross['fuel_stock_rows'] if r['company']=='삼화상운')
    assert (stock['cng'],stock['electric'],stock['hydrogen'])==(98,18,None)


def test_changed_raw_note_unit_is_rejected():
    text=(ROOT/FOLDER/'raw/samwha-2025-statements.html').read_text('utf-8')
    with pytest.raises(ValueError,match='천원'):parse_statement(text.replace('천원','원'),'synthetic',2025)


def test_year_match_is_descriptive_no_proration_extrapolation_or_zero_fill(official):
    before=deepcopy(official)
    out=compare(official,dict(region='11680',start='2024-01-01',days=366),'samwha')
    r=next(r for r in out['records'] if r['year']==2024)
    assert r['query_is_same_complete_year'] is True and r['overlapping_query_days']==366
    assert r['earliest_bundle_filing_date']=='2025-03-26' and r['earliest_bundle_filing_after_query_end'] is True
    assert r['actual_policy_cost_krw'] is None
    future=compare(official,dict(region='11680',start='2030-01-01',days=30),'samwha')
    assert all(r['overlapping_query_days']==0 for r in future['records']) and future['records']==[
        dict(r,overlapping_query_days=0,query_is_same_complete_year=False,earliest_bundle_filing_after_query_end=False) for r in out['records']]
    assert official==before
    assert amount('-',1000) is None and amount('0',1000)==0 and amount('(1,402,680)',1000)==-1402680000


@pytest.mark.parametrize('change',['scale','value','duplicate','metric','scope','negative_sign'])
def test_invalid_cell_scale_sign_or_scope_rejected(official,change):
    facts=deepcopy(official['facts']);r=next(r for r in facts['observations'] if r['metric']=='asset_vehicle_grant_additions' and r['year']==2025)
    if change=='scale':r['scale']=1
    elif change=='value':r['value_krw']=-1402680
    elif change=='duplicate':facts['observations'].append(deepcopy(r))
    elif change=='metric':r['metric']=None
    elif change=='scope':facts['operator']['scope']='district_policy_cost'
    else:r['value_krw']=1402680000
    with pytest.raises(ValueError):inspect_facts(facts)


def test_conflicting_publications_do_not_select_latest_or_average(official):
    material=deepcopy(official)
    for r in material['facts']['observations']:
        if r['source_id']=='samwha-2024-statements' and r['year']==2024:
            adjustment={'cost_of_sales':1,'operating_profit':-1,'net_income':-1}.get(r['metric'])
            if adjustment:
                r['value_krw']+=adjustment;r['raw']=f"{r['value_krw']:,}"
    material['validation']['review']=inspect_facts(material['facts'])
    out=compare(material,request(),'samwha')
    conflict=next(r for r in out['records'] if r['year']==2024)
    assert 'cost_of_sales' in conflict['conflicting_metrics'] and conflict['operating_expenses_krw'] is None
    assert out['records'][-1]['nominal_expenses_change_krw'] is None
    assert any(not r['agree'] for r in out['review']['overlap_checks'])


def document(official):
    data,r=observations_only_history();data['operator_finance_data']=deepcopy(official)
    data['source']['operator_finance']=deepcopy(official['source_version'])
    r.update(operator_id='samwha',requested_targets=['observations','public_cost','investment'])
    return assess(data,r)


def test_optional_history_preserves_measurements_and_policy_missing_outputs(official):
    base,r=observations_only_history();r['requested_targets']=['observations','public_cost','investment']
    plain=assess(base,r);doc=document(official)
    assert checked(doc)==doc
    for key in ('windows','daily','availability','limitations','answer_scope'):assert plain[key]==doc[key]
    assert [r['status'] for r in doc['answer_scope']['items']]==['available','missing','missing']
    assert 'operator_finance_context' not in plain
    html=html_report(doc)
    assert '회사 전체 영업비용' in html and '연간 명목 회계비용' in html and '지분법이익' in html
    rows=list(csv.reader(io.StringIO(csv_report(doc).lstrip('\ufeff'))))
    header=json.loads(next(r[2] for r in rows if r[0]=='document'))
    assert header['format']=='question_history_chunked_snapshot_v1' and header['content_hash']==doc['content_hash']
    chunks=sorted((int(r[1]),json.loads(r[2])) for r in rows if r[0]=='document_chunk')
    assert [i for i,_ in chunks]==list(range(header['parts']))
    reconstructed=''.join(part for _,part in chunks)
    assert len(reconstructed)==header['characters'] and json.loads(reconstructed)==doc
    assert all(len(value.encode('utf-16-le'))//2<=32767 for row in rows for value in row)
    assert sum(r[0]=='company_financial_year' for r in rows)==4
    assert sum(r[0]=='company_financial_source_cell' for r in rows)==108
    assert '회사 전체 영업비용' not in html_report(plain)


def test_csv_unicode_snapshot_reassembly_remains_complete_and_bounded(official):
    doc=document(official);doc['request']['question']='합성 검수🙂'*500
    doc['content_hash']=fingerprint({k:v for k,v in doc.items() if k!='content_hash'})
    rows=list(csv.reader(io.StringIO(csv_report(doc).lstrip('\ufeff'))))
    parts=sorted((int(r[1]),json.loads(r[2])) for r in rows if r[0]=='document_chunk')
    assert json.loads(''.join(v for _,v in parts))==doc
    assert all(len(v.encode('utf-16-le'))//2<=32767 for r in rows for v in r)


@pytest.mark.parametrize('change',['cost','npv','period','remove','source'])
def test_self_rehashed_financial_summary_or_policy_claim_rejected(official,change):
    doc=document(official);context=doc['operator_finance_context']
    if change=='cost':context['records'][-1]['operating_expenses_krw']=1
    elif change=='npv':context['records'][-1]['policy_investment_npv_krw']=0
    elif change=='period':context['records'][-1]['query_is_same_complete_year']=True
    elif change=='remove':del doc['operator_finance_context']
    else:context['source_version']['recorded_on']='1900-01-01'
    doc['content_hash']=fingerprint({k:v for k,v in doc.items() if k!='content_hash'})
    with pytest.raises(ValueError):checked(doc)


def test_original_and_derived_source_changes_rejected(tmp_path):
    shutil.copytree(ROOT/FOLDER,tmp_path/FOLDER)
    p=tmp_path/FOLDER/'raw/samwha-2025-statements.html'
    original=p.read_bytes();p.write_bytes(original+b'changed')
    with pytest.raises(ValueError,match='해시'):load_reference('samwha',tmp_path)
    p.write_bytes(original)
    for source in json.loads((ROOT/FOLDER/'source_manifest.json').read_text('utf-8'))['reused_sources']:
        target=tmp_path/source['path'];target.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(ROOT/source['path'],target)
    facts=tmp_path/FOLDER/'facts.json';data=json.loads(facts.read_text('utf-8'));data['observations'][0]['value_krw']=0
    facts.write_text(json.dumps(data,ensure_ascii=False),'utf-8')
    with pytest.raises(ValueError,match='원문 셀'):load_reference('samwha',tmp_path)


def test_ui_company_selection_clear_and_region_reset(monkeypatch,official):
    from streamlit.testing.v1 import AppTest
    from clicomap.dashboard import question_history as ui
    def load(*args,**kwargs):
        data,_=observations_only_history()
        if kwargs.get('operator_id'):
            data['operator_finance_data']=deepcopy(official);data['source']['operator_finance']=deepcopy(official['source_version'])
        return data
    monkeypatch.setattr(ui,'_load',load)
    script="""import streamlit as st
from clicomap.dashboard.question_history import render
question=st.text_input('검수 질문',value='서울 과거 비용과 관측')
st.session_state['tested_finance_history']=render(question,{'fields':{'region':'11680','start':'2025-01-15','days':15}},
 [{'code':'11680','name':'서울 강남구'},{'code':'11110','name':'서울 종로구'},{'code':'26110','name':'부산 중구'}],review=True,
 requested_targets=['observations','public_cost','investment'])
"""
    app=AppTest.from_string(script,default_timeout=40).run()
    app.button(key='qh_calculate').click().run()
    assert 'operator_finance_context' not in app.session_state['tested_finance_history']
    app.selectbox(key='qh_operator_id').set_value('samwha').run()
    app.text_input[0].set_value('서울 난방의 과거 관측').run()
    assert app.selectbox(key='qh_operator_id').value is None and app.session_state['tested_finance_history'] is None
    app.selectbox(key='qh_operator_id').set_value('samwha').run()
    assert app.session_state['tested_finance_history'] is None and not app.get('download_button')
    app.button(key='qh_calculate').click().run()
    assert not app.exception and app.session_state['tested_finance_history']['operator_finance_context']['operator']['id']=='samwha'
    assert {'qh_html','qh_csv','qh_json'}<={b.key for b in app.get('download_button')}
    expander=next(e for e in app.expander if e.label=='선택 회사의 연간 회계비용·취득·보조금 참고 근거')
    assert expander.proto.expanded is False
    app.selectbox(key='qh_operator_id').set_value(None).run()
    assert not app.get('download_button')
    app.selectbox(key='qh_operator_id').set_value('samwha').run()
    app.selectbox(key='qh_region').set_value('11110').run()
    assert app.selectbox(key='qh_operator_id').value is None
    app.selectbox(key='qh_region').set_value('26110').run()
    assert not app.exception and not any(s.key=='qh_operator_id' for s in app.selectbox)


@pytest.mark.parametrize('initial',[{},dict(qh_finance_region='11110',qh_bus_region='11110',
    qh_operator_id='samwha',qh_bus_route='146',qh_bus_scope_confirmed=True)])
def test_new_context_overrides_resubmitted_browser_widget_values(monkeypatch,initial):
    """Actual browser retained old choices after deletion; registration must receive an explicit reset."""
    from clicomap.dashboard import operator_finance as finance_ui,bus_operations as bus_ui
    state=deepcopy(initial)
    browser_values=dict(qh_operator_id='samwha',qh_bus_route='146',qh_bus_scope_confirmed=True)
    def widget(*args,**kwargs):return state.get(kwargs['key'],browser_values[kwargs['key']])
    fake=SimpleNamespace(session_state=state,expander=lambda *a,**k:nullcontext(),caption=lambda *a,**k:None,
                         info=lambda *a,**k:None,selectbox=widget,checkbox=widget)
    monkeypatch.setattr(finance_ui,'st',fake);monkeypatch.setattr(finance_ui,'revisions',lambda:())
    monkeypatch.setattr(bus_ui,'st',fake);monkeypatch.setattr(bus_ui,'revisions',lambda:())
    monkeypatch.setattr(bus_ui,'_routes',lambda *args:[dict(route='146')])
    assert finance_ui.selector('11680')[0] is None
    assert bus_ui.selector('11680')[0] is None
    assert state['qh_operator_id'] is None and state['qh_bus_route'] is None and state['qh_bus_scope_confirmed'] is False
