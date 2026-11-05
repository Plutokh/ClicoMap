from copy import deepcopy
import json
from pathlib import Path

import pytest

from clicomap.dashboard import verified_export_cache as cache
from clicomap.planning.documents import fingerprint


@pytest.fixture
def result():
    cache._cached.clear()
    path=Path(__file__).parent/'fixtures/forecast_review_v1_2026_05_02.json'
    yield json.loads(path.read_text(encoding='utf-8'))
    cache._cached.clear()


def test_identical_forecast_exports_replay_once_and_return_isolated_buffers(result,monkeypatch):
    from clicomap.assistant import conversation
    original=conversation.exports;calls=[]
    def counted(value):calls.append(value['seal']);return original(value)
    monkeypatch.setattr(conversation,'exports',counted)
    one=cache.forecast_bundle(result);two=cache.forecast_bundle(deepcopy(result))
    assert len(calls)==1 and one==two and json.loads(one['json'])==result
    one['html']='changed returned buffer'
    assert cache.forecast_bundle(result)['html']!=one['html']


def test_resealed_false_metrics_never_reuse_verified_download(result):
    cache.forecast_bundle(result)
    bad=deepcopy(result);bad['document']['scores'][0]['mae']+=1
    bad['seal']=fingerprint({k:v for k,v in bad.items() if k!='seal'})
    with pytest.raises(ValueError):cache.forecast_bundle(bad)
    with pytest.raises(ValueError,match='지문'):
        cache.checked(bad,'forecast_review',cache._forecast_revision(),fingerprint(result))


def test_forecast_source_bytes_are_rechecked_even_when_file_metadata_is_unchanged(result,monkeypatch):
    cache.forecast_bundle(result)
    read=Path.read_bytes
    def tampered(path):
        value=read(path)
        if path.name=='study.json' and path.parent.parent.name=='timestral_adaptation':
            return bytes([value[0]^1])+value[1:]
        return value
    monkeypatch.setattr(Path,'read_bytes',tampered)
    with pytest.raises(ValueError):cache.forecast_bundle(result)


def test_boundary_content_and_reader_code_are_part_of_forecast_export_identity(result,monkeypatch):
    from clicomap.data_access.paths import DataPaths
    before=cache._forecast_revision();read=Path.read_bytes;boundary=DataPaths.from_environment().boundary
    def changed(path):
        value=read(path)
        return value+b' ' if path==boundary else value
    monkeypatch.setattr(Path,'read_bytes',changed)
    assert cache._forecast_revision()!=before


def test_large_forecast_documents_bypass_cache_and_still_validate_exports(result,monkeypatch):
    from clicomap.assistant import conversation
    original=conversation.exports;calls=[]
    def counted(value):calls.append(value['seal']);return original(value)
    monkeypatch.setattr(conversation,'exports',counted)
    monkeypatch.setattr(cache,'MAX_CACHE_BODY_BYTES',0)
    one=cache.forecast_bundle(result);two=cache.forecast_bundle(result)
    assert len(calls)==2 and one==two
