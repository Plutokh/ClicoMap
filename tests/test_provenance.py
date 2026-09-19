import hashlib
import json

import pytest

from clicomap.pipeline.provenance import source_digest, verify_fingerprint


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.fixture
def migration(tmp_path):
    source = tmp_path / 'model.py'
    source.write_text('old producing source', encoding='utf-8')
    stamp = {'source_file': 'model.py', 'sha256': digest(source)}
    archive = tmp_path / 'original.txt'
    archive.write_bytes(source.read_bytes())
    source.write_text('new verified implementation', encoding='utf-8')
    shared = tmp_path / 'shared.py'
    shared.write_text('shared arithmetic', encoding='utf-8')
    current = {'model.py': source_digest(source), 'shared.py': source_digest(shared)}
    report = tmp_path / 'replay.json'
    report.write_text(json.dumps({'passed': True, 'saved_model_rows': {'model': 100},
                                  'current_sources': current}), encoding='utf-8')
    manifest = tmp_path / 'manifest.json'
    manifest.write_text(json.dumps({'schema_version': 1, 'current_source_hashing': 'sha256_lf',
        'archived_sources': {'model.py': {stamp['sha256']: 'original.txt'}},
        'current_sources': current,
        'replay_report': {'path': 'replay.json', 'sha256': digest(report)}}), encoding='utf-8')
    return tmp_path, manifest, stamp


def test_exact_files_and_verified_archived_sources(migration):
    root, manifest, stamp = migration
    assert verify_fingerprint(stamp, root=root, migration=manifest) == 'archived_source_with_verified_refactor'
    source = root / 'model.py'
    current = {'source_file': 'model.py', 'sha256': digest(source)}
    assert verify_fingerprint(current, root=root, migration=manifest) == 'exact'


@pytest.mark.parametrize('changed', ['model.py', 'shared.py', 'original.txt', 'replay.json'])
def test_modified_code_archive_or_evidence_is_rejected(migration, changed):
    root, manifest, stamp = migration
    (root / changed).write_text('changed after verification', encoding='utf-8')
    with pytest.raises(ValueError):
        verify_fingerprint(stamp, root=root, migration=manifest)


def test_unknown_source_and_data_never_use_source_migration(migration):
    root, manifest, stamp = migration
    with pytest.raises(ValueError, match='Fingerprint mismatch'):
        verify_fingerprint({**stamp, 'sha256': 'unknown'}, root=root, migration=manifest)
    artifact = root / 'model.joblib'
    artifact.write_bytes(b'original model')
    frozen = {'source_file': 'model.joblib', 'sha256': digest(artifact)}
    artifact.write_bytes(b'changed model')
    with pytest.raises(ValueError, match='Fingerprint mismatch'):
        verify_fingerprint(frozen, root=root, migration=manifest)
    with pytest.raises(ValueError, match='outside'):
        verify_fingerprint({**stamp, 'source_file': '../outside.py'}, root=root, migration=manifest)


def test_current_source_digest_tolerates_checkout_line_endings(migration):
    root, _, _ = migration
    source = root / 'model.py'
    source.write_bytes(b'line one\r\nline two\r\n')
    before = source_digest(source)
    source.write_bytes(b'line one\nline two\n')
    assert source_digest(source) == before
