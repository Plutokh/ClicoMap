"""Source estimates are not observations; mass/volume and release fractions stay explicit."""
from copy import deepcopy
import csv
import io
import json
from hashlib import sha256

import pytest

from clicomap.data_access.voc import load_voc,BUNDLE,ROOT
from clicomap.planning.voc import assess,example_request
from clicomap.planning.documents import dumps,fingerprint
from clicomap.reporting.voc import summary,html_report,csv_report


@pytest.fixture
def data():return load_voc()


def scenario(**changes):
    r=example_request();r.update(mode='material_scenario',record_id=None,
        context_note='같은 기간·작업품질을 가정한 신규 사용 용제의 설명용 비교. 실제 관측 아님.')
    s=dict(label='설명용 작업',evidence='가정',note='실제 사용·제품함유·재고·잔류·회수·폐기물 자료 없음. 가정 분율로 비교.')
    for prefix,content,air in [('base',300.,50.),('policy',100.,80.)]:
        s.update({prefix+'_'+k:v for k,v in dict(basis='volume',quantity=100.,content=content,airborne_pct=air).items()})
    s.update(changes);r['segments']=[s];return r


def test_source_rows_years_support_and_inventory_units(data):
    d=data['records'];assert len(d['records'])==12 and len(d['cost_references'])==3
    assert len({r['id'] for r in d['records']})==12
    assert {r['year'] for r in d['records']}=={2022,2023,2024}
    assert all(not r['actual_measured_policy_mass_available'] for r in d['records'])
    c={c['id']:c for c in d['cost_references']}
    assert [(c[k]['reported_supported_units'],c[k]['reported_program_support_krw']) for k in
        ['auto-2023-support','laundry-2023-support','laundry-2024-support']]==[(89,276000000),(13,478000000),(23,468000000)]
    assert c['auto-2023-support']['reported_supported_unit']=='개소' and c['laundry-2023-support']['reported_supported_unit']=='대'
    assert all(not c['payment_verified'] and not c['actual_om_available'] for c in c.values())
    f={f['id']:f for f in d['current_inventory_context']}
    assert f['dryclean-vii-2025']['factor']==610.368 and f['dryclean-vii-2025']['unit']=='kg/업소 수·년'
    assert f['offset-vii-2025']['factor']==310.5


def test_reported_auto_values_and_display_input_arithmetic_separate(data):
    doc=assess(data,example_request());x=doc['result']
    assert (x['reported_baseline_kg_per_year'],x['reported_policy_kg_per_year'],x['reported_change_kg_per_year'])==(12503,5557,6946)
    assert x['recalculated_baseline_kg_per_year']==pytest.approx(12567.024855)
    assert x['recalculated_policy_kg_per_year']==pytest.approx(5585.34438)
    assert x['recalculated_change_kg_per_year']==pytest.approx(6981.680475)
    assert x['reported_minus_recalculated_change_kg_per_year']==pytest.approx(-35.680475)
    assert x['reported_program_support_krw']==276000000
    assert x['actual_installation_paid_krw'] is None and x['measured_policy_voc_reduction_kg'] is None
    assert not doc['actual_policy_effect_verified'] and '반올림' in summary(doc)


def test_reported_laundry_delta_and_endpoint_difference_are_not_overwritten(data):
    r=example_request();r['record_id']='laundry-2024';doc=assess(data,r);x=doc['result']
    assert x['reported_change_kg_per_year']==8166
    assert x['difference_of_reported_endpoints_kg_per_year']==8165
    assert x['recalculated_baseline_kg_per_year']==pytest.approx(14038.464)
    assert x['recalculated_policy_kg_per_year']==pytest.approx(5896.15488)
    assert x['recalculated_change_kg_per_year']==pytest.approx(8142.30912)
    assert x['reported_program_support_krw']==468000000
    assert doc['selected_cost_reference']['year']==2024


def test_current_print_factor_not_silently_substituted_and_no_cost_join(data):
    r=example_request();r['record_id']='print-control-1';doc=assess(data,r);x=doc['result']
    assert doc['source_record']['parameters']['factor_kg_employee_year']==248.3
    assert x['recalculated_baseline_kg_per_year']==4966 and x['recalculated_change_kg_per_year']==pytest.approx(1539.46)
    assert x['reported_program_support_krw'] is None and doc['selected_cost_reference'] is None
    assert next(c for c in doc['reference_snapshot']['current_inventory_context'] if c['id']=='offset-vii-2025')['factor']==310.5


def test_no_multi_year_total_disguised_as_single_year(data):
    r=example_request();r['record_id']='ink-2022';doc=assess(data,r);x=doc['result']
    assert x['year']==2022 and x['reported_baseline_kg_per_year']==677
    assert x['reported_policy_kg_per_year']==649 and x['reported_change_kg_per_year']==28
    assert x['recalculated_baseline_kg_per_year']==pytest.approx(675.982062)
    assert x['recalculated_policy_kg_per_year']==pytest.approx(647.709048)
    assert len(doc['rows'])==1
    r['record_id']='building-2024';x=assess(data,r)['result']
    assert x['reported_baseline_kg_per_year']==46257 and x['reported_policy_kg_per_year']==35457
    assert x['reported_baseline_kg_per_year']!=128437


def test_every_source_row_calculates_without_claiming_actual_effect(data):
    for row in data['records']['records']:
        r=example_request();r['record_id']=row['id'];doc=assess(data,r)
        assert doc['result']['complete'] and len(doc['rows'])==1
        assert doc['result']['causal_voc_reduction_kg'] is None and doc['result']['ambient_pm25_change_ug_m3'] is None


def test_unit_correct_material_and_air_balance(data):
    doc=assess(data,scenario());a=doc['rows'][0]['base'];b=doc['rows'][0]['policy'];x=doc['result']
    assert (a['contained_voc_kg'],a['conditional_air_voc_kg'],a['remaining_voc_kg'])==(30,15,15)
    assert (b['contained_voc_kg'],b['conditional_air_voc_kg'],b['remaining_voc_kg'])==(10,8,2)
    assert x['conditional_contained_voc_change_kg']==20 and x['conditional_air_voc_change_kg']==7
    for p in (a,b):assert p['contained_voc_kg']==p['conditional_air_voc_kg']+p['remaining_voc_kg']
    assert x['ambient_pm25_change_ug_m3'] is None and x['ozone_change_ug_m3'] is None and x['health_benefit_krw'] is None


def test_volume_and_mass_units_are_explicit_not_implicitly_density_equivalent(data):
    x=assess(data,scenario(policy_basis='mass',policy_quantity=100.,policy_content=10.))['result']
    assert x['policy_contained_voc_kg']==10 and x['conditional_air_voc_change_kg']==7
    x=assess(data,scenario(policy_basis='mass',policy_quantity=100.,policy_content=.1))['result']
    assert x['policy_contained_voc_kg']==pytest.approx(.1)
    with pytest.raises(ValueError):assess(data,scenario(policy_basis='mass',policy_content=300.))


def test_rebound_negative_not_hidden_and_cost_positive_only(data):
    r=scenario(policy_quantity=200.,policy_content=300.,policy_airborne_pct=80.)
    r.update(incremental_cost_krw=7000,cost_note='같은 설명용 작업·2026년·세금포함 가정')
    doc=assess(data,r);x=doc['result']
    assert x['conditional_air_voc_change_kg']==-33 and x['conditional_cost_per_positive_air_kg'] is None
    assert '음수' in summary(doc)
    r=scenario();r.update(incremental_cost_krw=7000,cost_note='한 설명용 구간·2026년 가격 가정')
    x=assess(data,r)['result'];assert x['conditional_cost_per_positive_air_kg']==1000 and x['full_net_benefit_krw'] is None


def test_missing_air_fraction_preserves_input_content_without_fabricating_air(data):
    r=scenario(policy_airborne_pct=None);doc=assess(data,r);x=doc['result']
    assert not x['complete'] and x['policy_contained_voc_kg']==10 and x['conditional_contained_voc_change_kg']==20
    assert x['conditional_air_voc_change_kg'] is None and x['known_air_voc_change_subtotal_kg'] is None
    assert '효과0' in summary(doc)
    r['segments'].append(scenario()['segments'][0]);doc=assess(data,r);x=doc['result']
    assert x['known_supported_segments']==1 and x['known_air_voc_change_subtotal_kg']==7
    assert x['conditional_air_voc_change_kg'] is None


def test_explicit_zero_is_valid_and_distinct_from_missing(data):
    x=assess(data,scenario(base_airborne_pct=0.,policy_airborne_pct=0.))['result']
    assert x['complete'] and x['conditional_air_voc_change_kg']==0
    x=assess(data,scenario(base_quantity=0.,policy_quantity=0.))['result']
    assert x['complete'] and x['conditional_contained_voc_change_kg']==0


@pytest.mark.parametrize('key,value',[
    ('base_basis','kg/L'),('base_basis',[]),('base_quantity',True),('policy_quantity',float('inf')),
    ('base_content',float('nan')),('policy_content',-1),('base_airborne_pct',101),('policy_airborne_pct','80')])
def test_invalid_material_inputs(data,key,value):
    with pytest.raises(ValueError):assess(data,scenario(**{key:value}))


@pytest.mark.parametrize('key,value',[
    ('confirmed',False),('confirmed',1),('record_id',[]),('record_id','all'),('mode','unknown'),('segments',{}),
    ('incremental_cost_krw',float('nan')),('context_note','')])
def test_invalid_request_or_unconfirmed(data,key,value):
    r=example_request();r[key]=value
    with pytest.raises(ValueError):assess(data,r)


def test_mixed_modes_unknown_fields_cost_notes_and_deep_copy(data):
    r=scenario();r['record_id']='auto-2023'
    with pytest.raises(ValueError):assess(data,r)
    r=example_request();r['segments']=scenario()['segments']
    with pytest.raises(ValueError):assess(data,r)
    r=scenario();r['incremental_cost_krw']=0
    with pytest.raises(ValueError):assess(data,r)
    r=scenario();original=deepcopy(data);before=deepcopy(r);doc=assess(data,r)
    assert data==original and r==before
    doc['reference_snapshot']['records'][0]['parameters']['quantity']=1
    doc['rows'][0]['input_snapshot']['note']='changed';assert data==original and r==before


def test_safe_reports_exact_snapshot_and_cost_boundaries(data):
    r=example_request();r['question']='<script>alert(1)</script> =SUM(1)'
    doc=assess(data,r);doc['source_snapshot']['sources'][0]['url']='javascript:alert(1)'
    h=html_report(doc)
    assert '<script>' not in h and 'href="javascript:' not in h and '&lt;script&gt;' in h
    assert '계수 버전' in h and '전체 설치비' in h
    rows=list(csv.DictReader(io.StringIO(csv_report(doc).lstrip('\ufeff'))))
    assert json.loads(rows[0]['value_json'])==doc
    assert len([x for x in rows if x['section']=='separate_support_reference'])==3
    assert all(x['value_json'].startswith('{') for x in rows)
    replay=assess(data,json.loads(dumps(doc))['request'])
    assert replay['result']==doc['result'] and replay['rows']==doc['rows']
    assert fingerprint(replay)==fingerprint(assess(data,r))


def test_hash_guard_and_default_source_export(data,tmp_path):
    for n in ('records.json','source_manifest.json','audit.json'):(tmp_path/n).write_bytes((BUNDLE/n).read_bytes())
    with (tmp_path/'records.json').open('ab') as out:out.write(b' ')
    with pytest.raises(ValueError,match='해시'):load_voc(tmp_path)
    doc=assess(data,example_request())
    path=BUNDLE/'voc-review.json'
    archived=json.loads(path.read_text('utf-8'))
    replay_data=deepcopy(data)
    for name in ('planning/voc.py','reporting/voc.py'):
        assert doc['data_versions'][name]==sha256((ROOT/'clicomap'/name).read_bytes()).hexdigest()
        replay_data['versions'][name]=archived['data_versions'][name]
    replay=assess(replay_data,example_request())
    assert path.read_text('utf-8')==dumps(replay)+'\n'
    assert (BUNDLE/'voc-review.html').read_text('utf-8')==html_report(replay)
    assert (BUNDLE/'voc-review.csv').read_bytes()==csv_report(replay).encode('utf-8')
    for name,digest in data['audit']['outputs'].items():assert sha256((BUNDLE/name).read_bytes()).hexdigest()==digest


def test_question_routing_keeps_voc_and_ordinary_words_distinct():
    from clicomap.assistant.voc import is_candidate
    assert is_candidate('VOC를 줄이려고 도료를 바꾸면?') and is_candidate('세탁소 회수건조기를 설치하면?')
    assert is_candidate('친환경 잉크 사용과 VOCs 저감')
    assert not is_candidate('avocado toast 레시피') and not is_candidate('강남구 이틀 차량규제')
