import hashlib
import io
import json

import pytest

from scripts import fetch_external_data


@pytest.fixture
def dataset(tmp_path, monkeypatch):
    contents = b"frozen research data\n"
    item = {
        "group": "sample",
        "path": "data/old-analysis/result.csv",
        "size_bytes": len(contents),
        "sha256": hashlib.sha256(contents).hexdigest(),
    }
    registry = {"repository": "owner/project", "commit": "a" * 40, "artifacts": [item]}
    (tmp_path / "data").mkdir()
    (tmp_path / "data/external_artifacts.json").write_text(json.dumps(registry), encoding="utf-8")
    monkeypatch.setattr(fetch_external_data, "ROOT", tmp_path)
    monkeypatch.setattr(fetch_external_data.shutil, "which", lambda _name: None)
    return tmp_path / item["path"], contents


def test_restore_checks_contents_and_keeps_existing_local_file(dataset, monkeypatch):
    target, contents = dataset
    requests = []

    def download(url, *, timeout):
        requests.append(url)
        return io.BytesIO(contents)

    monkeypatch.setattr(fetch_external_data, "urlopen", download)
    monkeypatch.setattr("sys.argv", ["fetch_external_data.py", "--check"])
    assert fetch_external_data.main() == 1
    assert not requests

    monkeypatch.setattr("sys.argv", ["fetch_external_data.py", "--group", "sample"])
    assert fetch_external_data.main() == 0
    assert target.read_bytes() == contents
    assert requests == [f"https://raw.githubusercontent.com/owner/project/{'a' * 40}/data/old-analysis/result.csv"]

    target.write_bytes(b"x" * len(contents))
    assert fetch_external_data.main() == 1
    assert target.read_bytes() == b"x" * len(contents)
    assert len(requests) == 1


def test_corrupt_download_leaves_no_file(dataset, monkeypatch):
    target, contents = dataset
    monkeypatch.setattr(fetch_external_data, "urlopen", lambda *_, **__: io.BytesIO(b"x" * len(contents)))
    monkeypatch.setattr("sys.argv", ["fetch_external_data.py"])
    assert fetch_external_data.main() == 1
    assert not target.exists()
    assert not list(target.parent.glob("*.part"))


def test_manifest_cannot_target_code_directory(tmp_path):
    with pytest.raises(ValueError, match="Invalid data path"):
        fetch_external_data.artifact_path(tmp_path, "data/../scripts/fetch_external_data.py")
