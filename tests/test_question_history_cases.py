import hashlib,json
from pathlib import Path
import pytest
from clicomap.data_access.question_history import load_policy_cases,case_revisions,CASE_FOLDER,CASE_CATALOG


@pytest.fixture
def repository(tmp_path):
    raw=tmp_path/CASE_FOLDER/'raw';raw.mkdir(parents=True)
    body=b'<p>synthetic announcement for test only</p>';(raw/'case.html').write_bytes(body)
    sha=hashlib.sha256(body).hexdigest();url='https://example.test/case'
    event=dict(id='synthetic',title='합성 공고',date='2025-01-02',start_hour=6,end_hour=21,sido_prefixes=['11'],
        vehicle_note='합성 차량 조건',industry_note='합성 산업 조건',scope_note='합성 서울',source_url=url,source_sha256=sha)
    catalog=dict(version=1,reviewed_on='2026-10-24',coverage_note='합성 검수 사례이며 전체이력 아님',events=[event])
    source=dict(id='synthetic',url=url,local_path=str(CASE_FOLDER/'raw/case.html'),sha256=sha,bytes=len(body))
    catalog_path=tmp_path/CASE_CATALOG;catalog_path.parent.mkdir(parents=True)
    catalog_path.write_text(json.dumps(catalog),encoding='utf-8')
    (tmp_path/CASE_FOLDER/'source_manifest.json').write_text(json.dumps(dict(retrieved_on='2026-10-24',sources=[source])),encoding='utf-8')
    return tmp_path


def test_verified_cases_are_region_scoped_and_record_announcement_stage(repository):
    cases=load_policy_cases('11680',repository)
    assert len(cases['events'])==1 and cases['evidence_stage']=='official_announcement_not_verified_execution'
    assert cases['policy_effect_validated'] is False and len(cases['catalog_sha256'])==64
    assert load_policy_cases('26350',repository)['events']==[]
    assert '전체이력 아님' in load_policy_cases('42110',repository)['coverage_note']
    assert len(case_revisions(repository))==3


@pytest.mark.parametrize('fault',['body','manifest_hash','catalog_hash','duplicate','path','url','hours'])
def test_case_source_tampering_duplicates_and_outside_paths_are_rejected(repository,fault):
    cat_path=repository/CASE_CATALOG;man_path=repository/CASE_FOLDER/'source_manifest.json'
    cat=json.loads(cat_path.read_text('utf-8'));man=json.loads(man_path.read_text('utf-8'))
    if fault=='body':(repository/CASE_FOLDER/'raw/case.html').write_bytes(b'changed')
    if fault=='manifest_hash':man['sources'][0]['sha256']='a'*64
    if fault=='catalog_hash':cat['events'][0]['source_sha256']='a'*64
    if fault=='duplicate':cat['events'].append(dict(cat['events'][0]))
    if fault=='path':man['sources'][0]['local_path']='outside.html'
    if fault=='url':cat['events'][0]['source_url']=man['sources'][0]['url']='javascript:alert(1)'
    if fault=='hours':cat['events'][0]['end_hour']=25
    cat_path.write_text(json.dumps(cat),encoding='utf-8');man_path.write_text(json.dumps(man),encoding='utf-8')
    with pytest.raises((ValueError,OSError)):load_policy_cases('11680',repository)
