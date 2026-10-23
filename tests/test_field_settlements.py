from copy import deepcopy
from datetime import date
from hashlib import sha256
from io import StringIO
import csv
import json
from pathlib import Path

import pytest

from clicomap.data_access.field_settlements import BUNDLE, ROOT, load_field_settlements
from clicomap.planning.field_settlements import assess, annual_comparison, period_cost
from clicomap.planning.documents import dumps, fingerprint
from clicomap.reporting.field_settlements import html_report, csv_report


@pytest.fixture
def data():
    return load_field_settlements()


def assumptions(**kw):
    a = dict(service_start='2022-05-27', service_end='2023-03-31', reference_year=2024,
        attributed_share=.25, counterfactual_annual_krw=10000000,
        period_confirmed=True, uniform_confirmed=True, allocation_confirmed=True)
    a.update(kw)
    return a


def test_contract_amounts_have_distinct_grain_and_join_is_contextual(data):
    d = assess(data, confirmed=True); c = d['selected_contract']
    assert (c['unit_award_display_krw'],c['contract_amount_krw'],c['completion_amount_krw']) == (1822160,21260632,18774723)
    assert c['contract_start']=='2022-05-27' and c['contract_end']=='2023-03-31'
    assert c['sheet']=='대가지급현황' and c['cell_range']=='A102:I102'
    assert c['notice_no']=='306100-22014' and c['po_no']=='306100-2022-PRS-005'
    assert c['match_keys']==['title','department/site','provider','contract_end']
    assert '공통 계약ID 없음' in c['match_type']
    assert data['audit']['profile']['exact_common_key_matches']==0
    assert c['actual_annual_om_krw'] is None and c['actual_incremental_om_krw'] is None
    assert c['cash_paid_krw'] is None and c['vat_basis'] is None


def test_central_procurement_is_not_site_allocation_or_one_burner(data):
    rows = {r['id']:r for r in data['records']['contracts']}
    main=rows['plb_main']; extra=rows['plb_extra']
    assert main['completion_amount_krw']==6852457824
    assert extra['completion_amount_krw']==3445415586
    assert extra['contract_set_quantity']==1 and extra['quantity_unit']=='식'
    assert extra['burner_count']==24 and '24대' in extra['scope']
    assert main['burner_count'] is None
    assert all(r['yongin_allocated_installation_krw'] is None for r in (main,extra))
    assert len(rows)==6 and not any(r['annual_om_eligible'] for r in rows.values())
    assert rows['dongbaek_measure2020q1']['completion_amount_krw']==5113900
    assert '범위·기간' in rows['dongbaek_measure2020q1']['exclusion']


def test_tsp_and_energy_schema_shift_preserve_missing_and_real_zero(data):
    series = assess(data, confirmed=True)['comparison']['series']
    assert [r['year'] for r in series]==list(range(2018,2025))
    assert [r['nox_t'] for r in series[-2:]]==[8.551,4.989]
    assert [r['energy_display_tj'] for r in series[-2:]]==['720.047','496.441']
    assert series[-1]['energy_tj']==496.441
    assert series[-1]['energy_tj']!=496.44097  # commented-out obsolete input is not the adopted visible field
    assert [r['dust_basis'] for r in series]==['unresolved_PM']*5+['TSP']*2
    assert series[-1]['dust_t']==0 and series[-1]['sox_t']==0
    assert all(r['pm25_t'] is None for r in series)
    assert all(r['total_air_reported_t'] is None for r in series[-2:])
    assert series[-1]['investment_status']=='하이픈·0 아님'
    assert series[-2]['investment_status']=='공란·0 아님'


def test_incompatible_dust_or_missing_total_do_not_become_reported_reduction(data):
    d=assess(data,confirmed=True)
    rows=d['comparison']['differences']
    assert rows[0]['reported_difference_t']==pytest.approx(7.066)
    assert rows[0]['reported_reduction_fraction']==pytest.approx(7.066/12.055)
    assert rows[2]['reported_difference_t'] is None and rows[2]['status']=='입경·집계 경계 불일치'
    assert rows[3]['reported_difference_t'] is None
    newer=annual_comparison(data['records']['annual'],2023,2024)['differences']
    assert newer[0]['reported_difference_t']==pytest.approx(3.562)
    assert newer[2]['reported_difference_t']==0 and newer[2]['reported_reduction_fraction'] is None
    increasing=annual_comparison(data['records']['annual'],2020,2022)['differences'][0]
    assert increasing['reported_difference_t']<0
    assert all(r['causal_reduction_kg'] is None for r in rows)
    for k in ['actual_installation_paid_krw','actual_incremental_annual_om_krw','actual_cost_per_kg_krw',
              'observed_npv_krw','pm25_reduction_kg','health_benefit_krw']:
        assert d[k] is None
    assert not d['causal_effect_verified'] and not d['nonlinear_part_load_calibrated']


def test_default_does_not_annualize_or_invent_zero_baseline():
    p=period_cost(18774723)
    assert p['reported_completion_krw']==18774723
    for k in ['assumed_service_days','assumed_daily_cost_krw','assumed_gross_annual_cost_krw',
              'assumed_attributed_annual_cost_krw','assumed_incremental_annual_cost_krw','actual_annual_om_krw']:
        assert p[k] is None
    assert p['assumed_calendar_allocation']==[]


def test_inclusive_contract_days_calendar_conservation_and_leap_reference():
    p=period_cost(18774723,assumptions())
    assert p['assumed_service_days']==309 and p['reference_year_days']==366
    assert [r['days'] for r in p['assumed_calendar_allocation']]==[219,90]
    assert sum(r['assumed_period_cost_krw'] for r in p['assumed_calendar_allocation'])==pytest.approx(18774723)
    assert sum(r['assumed_attributed_period_cost_krw'] for r in p['assumed_calendar_allocation'])==pytest.approx(18774723*.25)
    assert p['assumed_gross_annual_cost_krw']==pytest.approx(18774723/309*366)
    q=period_cost(18774723,assumptions(reference_year=2023))
    assert p['assumed_gross_annual_cost_krw']/q['assumed_gross_annual_cost_krw']==pytest.approx(366/365)


def test_counterfactual_none_vs_explicit_zero_and_negative_net():
    missing=period_cost(18774723,assumptions(counterfactual_annual_krw=None))
    zero=period_cost(18774723,assumptions(counterfactual_annual_krw=0))
    negative=period_cost(18774723,assumptions())
    assert missing['assumed_incremental_annual_cost_krw'] is None
    assert zero['assumed_incremental_annual_cost_krw']==pytest.approx(18774723/309*366*.25)
    assert negative['assumed_incremental_annual_cost_krw']==pytest.approx(18774723/309*366*.25-10000000)
    assert negative['assumed_incremental_annual_cost_krw']<0
    assert negative['actual_incremental_annual_om_krw'] is None


def test_zero_cost_and_zero_attribution_remain_zero_not_missing():
    one=assumptions(service_start='2024-02-29',service_end='2024-02-29',counterfactual_annual_krw=0)
    zero=period_cost(0,one)
    assert zero['assumed_service_days']==1 and zero['assumed_incremental_annual_cost_krw']==0
    no_share=period_cost(18774723,assumptions(attributed_share=0,counterfactual_annual_krw=0))
    assert no_share['assumed_attributed_annual_cost_krw']==0 and no_share['assumed_incremental_annual_cost_krw']==0


@pytest.mark.parametrize('key',['period_confirmed','uniform_confirmed','allocation_confirmed'])
def test_each_material_assumption_requires_literal_confirmation(key):
    with pytest.raises(ValueError):
        period_cost(18774723,assumptions(**{key:False}))
    with pytest.raises(ValueError):
        period_cost(18774723,assumptions(**{key:1}))


@pytest.mark.parametrize('kw',[
    {'service_start':'2022-05-27','service_end':'2021-12-31'}, {'service_start':'20220527'},
    {'service_start':'bad'}, {'service_end':date(2023,3,31)}, {'reference_year':True},
    {'reference_year':2024.0}, {'reference_year':0}, {'attributed_share':-.1},
    {'attributed_share':1.01}, {'attributed_share':float('nan')}, {'attributed_share':True},
    {'counterfactual_annual_krw':float('inf')}, {'counterfactual_annual_krw':-1},
])
def test_invalid_financial_date_scope_inputs(kw):
    with pytest.raises(ValueError):
        period_cost(18774723,assumptions(**kw))


@pytest.mark.parametrize('years',[(2022,2022),(2024,2022),(2022.0,2024),(True,2024),(2022,2025)])
def test_year_comparison_requires_available_ordered_integer_years(data,years):
    with pytest.raises(ValueError):
        annual_comparison(data['records']['annual'],*years)


def test_confirmation_purity_and_fingerprints(data):
    before=deepcopy(data); a=assumptions()
    with pytest.raises(ValueError): assess(data)
    d=assess(data,confirmed=True,cost_assumptions=a)
    assert data==before and a==assumptions()
    d['selected_contract']['title']='changed'
    assert data==before
    default=assess(data,confirmed=True)
    assert fingerprint(default)!=fingerprint(assess(data,confirmed=True,after_year=2023))
    assert fingerprint(default)!=fingerprint(assess(data,confirmed=True,cost_assumptions=a))


def test_reports_escape_and_typed_csv_roundtrip(data):
    d=assess(data,confirmed=True)
    s=html_report(d)
    assert '18,774,723' in s and '입경·집계 경계 불일치' in s
    rows=list(csv.reader(StringIO(csv_report(d).lstrip('\ufeff'))))
    assert json.loads(rows[1][2])==d
    d['selected_contract']['provider']='<script>alert(1)</script>'
    d['contract_records'][0]['title']='<img src=x onerror=alert(1)>'
    s=html_report(d)
    assert '<script>' not in s and '<img src=x' not in s
    assert '&lt;script&gt;' in s


def test_snapshot_hash_corruption_is_rejected(tmp_path):
    for name in ['audit.json','records.json','source_manifest.json']:
        (tmp_path/name).write_bytes((BUNDLE/name).read_bytes())
    (tmp_path/'records.json').write_bytes(b'{}')
    with pytest.raises(ValueError,match='해시'):
        load_field_settlements(tmp_path)


def test_source_hashes_replay_default_and_executed_audit(data):
    assert len(data['sources'])==20
    for s in data['sources'].values():
        raw=(ROOT/s['path']).read_bytes()
        assert sha256(raw).hexdigest()==s['sha256'] and len(raw)==s['bytes']
    d=assess(data,confirmed=True)
    assert json.loads((BUNDLE/'field-settlements-review.json').read_text(encoding='utf-8'))==d
    assert (BUNDLE/'field-settlements-review.html').read_text(encoding='utf-8')==html_report(d)
    assert (BUNDLE/'field-settlements-review.csv').read_bytes()==csv_report(d).encode('utf-8')
    nb=json.loads((BUNDLE/'review.ipynb').read_text(encoding='utf-8'))
    assert nb['metadata']['execution']['executed_cells']==3
    scope={}
    for cell in nb['cells']:
        if cell['cell_type']=='code':
            assert cell['execution_count']>0 and cell['outputs']
            exec(compile(''.join(cell['source']),'<trusted-authored-settlement-audit>','exec'),scope)


def test_collector_restores_exact_original_metadata_and_refuses_changed_bytes(tmp_path,monkeypatch):
    import importlib.util
    from types import SimpleNamespace
    import requests
    spec=importlib.util.spec_from_file_location('settlements_collector',ROOT/'scripts/research/collect_field_settlements.py')
    collector=importlib.util.module_from_spec(spec); spec.loader.exec_module(collector)
    body=b'official preserved source'
    source=dict(id='example',path='clicomap/data/raw/source.bin',sha256=sha256(body).hexdigest(),
        bytes=len(body),url='https://www.kdhc.co.kr/example',request_method='GET',request_json=None,retrieved_at_utc='2026-10-23T00:00:00Z')
    bundle=tmp_path/'data/field_settlements/2026-10-23';bundle.mkdir(parents=True)
    (bundle/'source_manifest.json').write_text(json.dumps(dict(sources=[source])),encoding='utf-8')
    monkeypatch.setattr(collector,'ROOT',tmp_path)
    response=SimpleNamespace(content=b'changed public source',status_code=200,raise_for_status=lambda:None)
    monkeypatch.setattr(requests,'get',lambda *a,**kw:response)
    with pytest.raises(ValueError,match='변경'):
        collector.main()
    target=tmp_path/source['path']
    assert not target.exists()
    assert len(list((tmp_path/'tmp/planning/field_settlements/collection').glob('*.candidate')))==1
    response.content=body
    collector.main()
    assert target.read_bytes()==body
    receipt=json.loads(Path(str(target)+'.source.json').read_text(encoding='utf-8'))
    assert receipt['method']=='GET' and receipt['retrieved_at_utc']==source['retrieved_at_utc']
    assert receipt['restoration']['frozen_digest_matched']
    assert receipt['restoration']['fetched_at_utc']!=receipt['retrieved_at_utc']


def test_dashboard_source_default_and_conditional_journey():
    from streamlit.testing.v1 import AppTest
    def app():
        from clicomap.dashboard.field_settlements import render
        render()
    at=AppTest.from_function(app,default_timeout=15).run()
    assert not at.exception and not at.get('download_button')
    at.checkbox(key='fs_confirm').check().run()
    assert not at.exception and len(at.get('download_button'))==3
    default=[x.value for x in at.caption if '입력·결과 지문:' in x.value][0]
    at.checkbox(key='fs_scenario').check().run()
    assert not at.exception and not at.get('download_button')
    at.checkbox(key='fs_period').check()
    at.checkbox(key='fs_uniform').check()
    at.checkbox(key='fs_allocation').check().run()
    assert not at.exception and len(at.get('download_button'))==3
    conditional=[x.value for x in at.caption if '입력·결과 지문:' in x.value][0]
    assert default!=conditional
    assert any('미산출' in str(frame.value) for frame in at.dataframe)
    at.checkbox(key='fs_base_enabled').check().run()
    at.number_input(key='fs_base').set_value(30000000.).run()
    assert not at.exception
    assert any('-' in str(frame.value) for frame in at.dataframe)
    at.checkbox(key='fs_confirm').uncheck().run()
    assert not at.get('download_button')
