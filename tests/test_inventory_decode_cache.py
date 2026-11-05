from dataclasses import replace
import os
from pathlib import Path

import pytest

from clicomap.data_access import integrated_inventory as reader
from clicomap.data_access.paths import DataPaths


def copied_inputs(tmp_path):
    original=DataPaths.from_environment();paths=DataPaths(tmp_path/'inputs',tmp_path/'outputs')
    paths.processed.mkdir(parents=True);paths.boundary.parent.mkdir()
    paths.integrated_inventory.write_bytes(original.integrated_inventory.read_bytes())
    paths.boundary.write_bytes(original.boundary.read_bytes())
    return paths


def test_repeated_decode_is_reused_but_every_returned_object_is_isolated(monkeypatch):
    reader._decoded.cache_clear();calls=[];original=reader.inventory_long
    def counted(frame):calls.append(len(frame));return original(frame)
    monkeypatch.setattr(reader,'inventory_long',counted)
    one=reader.load_integrated_inventory();expected=one['inventory'].iloc[0].nox_tpy
    one['inventory'].iloc[0,one['inventory'].columns.get_loc('nox_tpy')]=-999
    one['source']['source']['rows']=-999;one['version']['year']=-999
    two=reader.load_integrated_inventory()
    assert len(calls)==1
    assert two['inventory'].iloc[0].nox_tpy==expected
    assert two['source']['source']['rows']==46709 and two['version']['year']==2023
    reader._decoded.cache_clear()


@pytest.mark.parametrize('which',['bundle','boundary'])
def test_same_size_same_mtime_tampering_cannot_reuse_decoded_evidence(tmp_path,which):
    paths=copied_inputs(tmp_path);reader.load_integrated_inventory(paths)
    path=paths.integrated_inventory if which=='bundle' else paths.boundary
    before=path.stat();payload=path.read_bytes();path.write_bytes(bytes([payload[0]^1])+payload[1:])
    os.utime(path,ns=(before.st_atime_ns,before.st_mtime_ns))
    assert path.stat().st_size==before.st_size and path.stat().st_mtime_ns==before.st_mtime_ns
    with pytest.raises(ValueError):reader.load_integrated_inventory(paths)


def test_validator_code_bytes_invalidate_decode_cache_without_changing_data(monkeypatch):
    reader._decoded.cache_clear();calls=[];original=reader.inventory_long;read=Path.read_bytes
    def counted(frame):calls.append(len(frame));return original(frame)
    monkeypatch.setattr(reader,'inventory_long',counted)
    reader.load_integrated_inventory()
    def changed(path):
        value=read(path)
        return value+b'\n# simulated validator revision' if path.name=='emission_inventory.py' else value
    monkeypatch.setattr(Path,'read_bytes',changed)
    reader.load_integrated_inventory()
    assert len(calls)==2
    reader._decoded.cache_clear()
