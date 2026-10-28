"""A transient Windows sharing lock must not lose a resumable collection state."""
import json
from pathlib import Path
import pytest
from clicomap.pipeline import era5_collect as collect


def windows_denied(code):
    error=PermissionError(13,'synthetic local sharing error');error.winerror=code
    return error


@pytest.mark.parametrize('code',[5,32,33])
def test_atomic_state_retries_a_bounded_windows_rename_without_rewriting_or_resubmitting(tmp_path,monkeypatch,code):
    target=tmp_path/'state.json';target.write_text('{"state":"old"}',encoding='utf-8')
    original=Path.replace;calls=[];delays=[]
    def replace(path,destination):
        calls.append(path)
        if len(calls)<3:
            assert json.loads(target.read_text('utf-8'))=={'state':'old'}
            raise windows_denied(code)
        return original(path,destination)
    monkeypatch.setattr(Path,'replace',replace);monkeypatch.setattr(collect,'sleep',delays.append)
    collect.atomic_json(target,{'state':'complete','completed':['first','second']})
    assert json.loads(target.read_text('utf-8'))=={'state':'complete','completed':['first','second']}
    assert len(calls)==3 and delays==[.05,.1] and not target.with_suffix('.json.part').exists()


def test_permanent_windows_denial_is_not_hidden_and_old_state_and_new_part_are_preserved(tmp_path,monkeypatch):
    target=tmp_path/'state.json';target.write_text('{"state":"old"}',encoding='utf-8');calls=[]
    def denied(path,destination):calls.append(path);raise windows_denied(5)
    monkeypatch.setattr(Path,'replace',denied);monkeypatch.setattr(collect,'sleep',lambda _:None)
    with pytest.raises(PermissionError):collect.atomic_json(target,{'state':'new'})
    assert len(calls)==4 and json.loads(target.read_text('utf-8'))=={'state':'old'}
    assert json.loads(target.with_suffix('.json.part').read_text('utf-8'))=={'state':'new'}


def test_other_permission_errors_fail_immediately(tmp_path,monkeypatch):
    calls=[]
    def denied(path,destination):calls.append(path);raise PermissionError('synthetic non-Windows denial')
    monkeypatch.setattr(Path,'replace',denied);monkeypatch.setattr(collect,'sleep',lambda _:pytest.fail('No retry for unrelated permissions'))
    with pytest.raises(PermissionError):collect.atomic_json(tmp_path/'state.json',{'state':'new'})
    assert len(calls)==1
