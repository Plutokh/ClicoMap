"""Source integrity and scope boundaries, using synthetic document bytes only."""
import hashlib,json
import pytest
from clicomap.data_access.paths import REPOSITORY
from clicomap.data_access.policy_history_context import FOLDER,load_context,revisions


def write_json(path,value):
    path.write_text(json.dumps(value,ensure_ascii=False),encoding='utf-8')


def update_outputs(root,manifest):
    for name in ('catalog.json','validation.json'):
        manifest['outputs'][name]=hashlib.sha256((root/name).read_bytes()).hexdigest()
    write_json(root/'source_manifest.json',manifest)


@pytest.fixture
def repository(tmp_path):
    target=tmp_path/FOLDER;(target/'raw').mkdir(parents=True)
    for name in ('catalog.json','validation.json','source_manifest.json'):
        (target/name).write_bytes((REPOSITORY/FOLDER/name).read_bytes())
    manifest=json.loads((target/'source_manifest.json').read_text('utf-8'))
    for source in manifest['sources']:
        # Public facts are the reviewed metadata; byte integrity is tested with fake documents.
        body=('synthetic document '+source['id']).encode('utf-8')
        (tmp_path/source['local_path']).write_bytes(body)
        source.update(bytes=len(body),sha256=hashlib.sha256(body).hexdigest())
    write_json(target/'source_manifest.json',manifest)
    return tmp_path


def test_province_report_is_not_district_activity_or_numeric_model_input(repository):
    doc=load_context('11680','airkorea_1026',repository)
    assert doc['requested_region']=='11680' and doc['region_name']=='서울'
    assert doc['scope_level']=='sido_context_for_sgg_question'
    assert doc['prior_action']['date']=='2025-01-21'
    assert doc['activity_report']['start']=='2025-01-21' and doc['activity_report']['publication_date']=='2025-01-23'
    assert doc['activity_report']['row']['values']['cleaning_km_reported']==14449
    assert doc['activity_report']['row']['values']['construction_other_reported'] is None
    assert doc['automatic_numeric_policy_input'] is False
    assert doc['actual_implementation_intensity'] is None and doc['causal_policy_effect'] is None
    assert len(doc['source_version']['verified_sources'])==4
    assert len(doc['source_version']['loader_sha256'])==64
    other=load_context('11110','airkorea_1026',repository)
    assert other['activity_report']['row']==doc['activity_report']['row']
    doc['activity_report']['row']['values']['cleaning_km_reported']=0
    assert load_context('11680','airkorea_1026',repository)['activity_report']['row']['values']['cleaning_km_reported']==14449


@pytest.mark.parametrize('region,prior',[('11680',True),('28110',True),('41110',True),('44131',True),
    ('36110',False),('43110',False),('29110',False),('45110',False)])
def test_only_four_provinces_have_verified_previous_day_action(repository,region,prior):
    doc=load_context(region,'airkorea_1026',repository)
    assert (doc['prior_action'] is not None)==prior
    if not prior:assert '다른 조치가 없었다는 뜻이 아닙니다' in doc['prior_action_unavailable_note']


def test_source_conflicts_and_missing_cells_remain_distinct(repository):
    doc=load_context('11680','airkorea_1026',repository);quality=doc['validation']
    assert quality['table_checks']['industrial_other_reported']==dict(published_total=622,sum_nonmissing=624,missing_cells=0,sum_minus_published=2)
    assert quality['table_checks']['construction_other_reported']['missing_cells']==2
    assert quality['date_conflict']['distribution_date_raw'].startswith('2023.')
    assert quality['date_conflict']['publication_and_release_header_date']=='2025-01-23'
    assert doc['release']['reported_end']=='2025-01-22T21:00:00+09:00'
    assert '정부' in ' '.join(quality['limitations'])


def test_unmatched_cases_and_unresolved_east_west_boundary_do_not_borrow_report(repository,tmp_path):
    assert load_context('26350','airkorea_762',repository) is None
    # The new Busan case has its own archive; do not silently borrow the 2025 table.
    with pytest.raises(OSError):load_context('26350','airkorea_755',repository)
    assert load_context('11680','airkorea_762',tmp_path/'missing') is None
    assert load_context('42110','airkorea_1026',repository) is None


@pytest.mark.parametrize('fault',['body','path','url','duplicate','catalog_hash','prior_region','prior_date',
    'source_date','report_date','release_date','numeric_input','negative','table_sum','missing_to_zero','validation','region_mapping'])
def test_unverified_source_or_semantic_scope_is_rejected(repository,fault):
    root=repository/FOLDER
    manifest=json.loads((root/'source_manifest.json').read_text('utf-8'))
    catalog=json.loads((root/'catalog.json').read_text('utf-8'))
    validation=json.loads((root/'validation.json').read_text('utf-8'))
    if fault=='body':(repository/manifest['sources'][0]['local_path']).write_bytes(b'changed')
    if fault=='path':manifest['sources'][0]['local_path']='outside-source.html'
    if fault=='url':manifest['sources'][0]['url']='javascript:alert(1)'
    if fault=='duplicate':manifest['sources'][0]['id']=manifest['sources'][1]['id']
    if fault=='prior_region':catalog['prior_action']['application_sido_prefixes'].append('36')
    if fault=='prior_date':catalog['prior_action']['date']='2025-01-20'
    if fault=='source_date':
        next(source for source in manifest['sources'] if source['id']=='me_1721730_pdf')['publication_date']='2023-01-23'
    if fault=='report_date':catalog['activity_report']['publication_date']='2025-01-22'
    if fault=='release_date':catalog['release']['reported_end']='2025-01-23T21:00:00+09:00'
    if fault=='numeric_input':catalog['automatic_numeric_policy_input']=True
    if fault=='negative':catalog['activity_report']['rows'][0]['values']['cleaning_km_reported']=-1
    if fault=='table_sum':catalog['activity_report']['rows'][0]['values']['industrial_other_reported']=50
    if fault=='missing_to_zero':catalog['activity_report']['rows'][0]['values']['construction_other_reported']=0
    if fault=='validation':validation['table_checks']['industrial_other_reported']['sum_nonmissing']=622
    if fault=='region_mapping':
        catalog['activity_report']['rows'][0]['application_sido_prefix']='28'
        catalog['activity_report']['rows'][1]['application_sido_prefix']='11'
    write_json(root/'catalog.json',catalog);write_json(root/'validation.json',validation)
    update_outputs(root,manifest)
    if fault=='catalog_hash':
        manifest['outputs']['catalog.json']='a'*64;write_json(root/'source_manifest.json',manifest)
    with pytest.raises((OSError,ValueError)):load_context('11680','airkorea_1026',repository)


def test_missing_archive_and_cache_revisions_are_observable(repository,tmp_path):
    with pytest.raises(OSError):load_context('11680','airkorea_1026',tmp_path/'absent')
    before=revisions(repository)
    assert len(before)==12  # Includes the second archive's absent metadata and narrative loader.
    raw=next((repository/FOLDER/'raw').glob('*'));raw.write_bytes(raw.read_bytes()+b'changed')
    assert revisions(repository)!=before


@pytest.mark.parametrize('failed',[False,True])
def test_unavailable_context_does_not_remove_base_observation_or_announcement(monkeypatch,tmp_path,failed):
    import pandas as pd
    from clicomap.data_access import question_history as access
    from clicomap.data_access.paths import DataPaths
    observed=pd.DataFrame(columns=['sgg_code','date','pm25'])
    monkeypatch.setattr(access.pd,'read_parquet',lambda *a,**k:observed.copy())
    monkeypatch.setattr(access,'digest',lambda *a:'f'*64)
    monkeypatch.setattr(access,'load_policy_cases',lambda *a:dict(events=[dict(id='airkorea_1026')],coverage_note='합성 공고'))
    def unavailable(*args):
        if failed:raise ValueError('합성 원문 해시 불일치')
        return None
    monkeypatch.setattr(access,'load_context',unavailable)
    result=access.load_history('11680',DataPaths(tmp_path/'input',tmp_path/'output'),event_id='airkorea_1026')
    assert result['selected_case']['id']=='airkorea_1026' and 'policy_context' not in result
    pd.testing.assert_frame_equal(result['observed'],observed)
    assert '미확보' in result['source']['policy_context_status']
    assert ('policy_context_error' in result['source'])==failed
