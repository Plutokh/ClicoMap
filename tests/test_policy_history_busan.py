"""Narrative source integrity and timing; raw fixtures are synthetic bytes."""
import hashlib,json
import pytest
from clicomap.data_access.paths import REPOSITORY
from clicomap.data_access.policy_history_context import load_context,revisions
from clicomap.data_access.policy_history_busan import FOLDER


def write(path,doc):path.write_text(json.dumps(doc,ensure_ascii=False),encoding='utf-8')


@pytest.fixture
def repository(tmp_path):
    root=tmp_path/FOLDER;(root/'raw').mkdir(parents=True)
    for name in ('catalog.json','validation.json','source_manifest.json'):
        (root/name).write_bytes((REPOSITORY/FOLDER/name).read_bytes())
    manifest=json.loads((root/'source_manifest.json').read_text('utf-8'))
    for source in manifest['sources']:
        body=('synthetic '+source['id']).encode();(tmp_path/source['local_path']).write_bytes(body)
        source.update(bytes=len(body),sha256=hashlib.sha256(body).hexdigest())
    write(root/'source_manifest.json',manifest)
    return tmp_path


def test_busan_narrative_separates_prior_inspection_plan_and_no_numeric_dose(repository):
    context=load_context('26350','airkorea_755',repository)
    assert context['prior_action']['date']=='2023-01-06'
    assert context['activity_report'] is context['release'] is None
    assert context['actual_implementation_intensity'] is context['causal_policy_effect'] is None
    assert context['automatic_numeric_policy_input'] is False
    rows=context['narrative_report']['activities']
    assert [(row['date'],row['status']) for row in rows]==[('2023-01-06','reported_field_inspection')]*2+[('2023-01-07','planned')]*2
    assert context['validation']['attachment_content_reviewed'] is False
    assert load_context('26110','airkorea_755',repository)['narrative_report']==context['narrative_report']
    assert load_context('11680','airkorea_755',repository) is None
    assert load_context('26350','airkorea_762',repository) is None
    before=revisions(repository);raw=next((repository/FOLDER/'raw').iterdir());raw.write_bytes(b'changed')
    assert revisions(repository)!=before
    with pytest.raises(ValueError):load_context('26350','airkorea_755',repository)


@pytest.mark.parametrize('fault',['raw_hash','path','host','article','attachment','capture_kind','body_review','publication','plan_as_executed','prior_date','region','numeric','release','catalog_hash'])
def test_unreviewed_or_mis_scoped_narrative_is_rejected(repository,fault):
    root=repository/FOLDER
    catalog=json.loads((root/'catalog.json').read_text('utf-8'));manifest=json.loads((root/'source_manifest.json').read_text('utf-8'))
    source=manifest['sources'][0]
    if fault=='raw_hash':source['sha256']='e'*64
    if fault=='path':source['local_path']='outside.html'
    if fault=='host':source['url']='https://example.test/nbtnewsBU/1552493'
    if fault=='article':source['url']='https://www.busan.go.kr/nbtnewsBU/999'
    if fault=='attachment':manifest['sources'][2]['url']='https://www.busan.go.kr/comm/getFile?upperNo=999'
    if fault=='capture_kind':source['capture_kind']='original_server_response'
    if fault=='body_review':manifest['sources'][2]['content_review_status']='body_reviewed'
    if fault=='publication':source['publication_date']='2023-01-07'
    if fault=='plan_as_executed':catalog['narrative_report']['activities'][2]['status']='reported_field_inspection'
    if fault=='prior_date':catalog['prior_action']['date']='2023-01-05'
    if fault=='region':catalog['application_sido_prefix']='11'
    if fault=='numeric':catalog['actual_implementation_intensity']=0
    if fault=='release':catalog['release']={'reported_end':'2023-01-07T21:00:00+09:00'}
    write(root/'catalog.json',catalog)
    manifest['outputs']['catalog.json']=hashlib.sha256((root/'catalog.json').read_bytes()).hexdigest()
    if fault=='catalog_hash':manifest['outputs']['catalog.json']='a'*64
    write(root/'source_manifest.json',manifest)
    with pytest.raises((OSError,ValueError)):load_context('26350','airkorea_755',repository)
