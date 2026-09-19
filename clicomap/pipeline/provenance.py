"""Strict artifact hashes with an explicit, verified source-refactor migration.

The original fingerprint function always reports actual bytes. Only source files
listed in the migration may use their archived producing code. Models, data and
protocols must still match exactly. A migration also binds the current code and
its local dependency closure to the replay report that approved it.
"""
import hashlib
import json
from pathlib import Path

from .common import ROOT

MIGRATION = ROOT / 'docs/refactors/2026-09-18/manifest.json'


def _digest(path):
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def source_digest(path):
    """Ignore checkout CRLF conversion only for the current Python source map."""
    return hashlib.sha256(path.read_bytes().replace(b'\r\n', b'\n')).hexdigest()


def _inside(root, relative):
    path = (root / relative).resolve()
    if not path.is_relative_to(root.resolve()):
        raise ValueError('Source migration path is outside its repository')
    return path


def verify_fingerprint(stamp, *, root=ROOT, migration=MIGRATION):
    """Return evidence type or raise; never reinterpret current bytes as old bytes."""
    root = Path(root)
    relative = stamp['source_file']
    path = _inside(root, relative)
    expected = stamp['sha256']
    if path.is_file() and _digest(path) == expected:
        return 'exact'
    migration = Path(migration)
    if not migration.is_file():
        raise ValueError(f'Fingerprint mismatch: {relative}')
    record = json.loads(migration.read_text(encoding='utf-8'))
    archive = record.get('archived_sources', {}).get(relative.replace('\\', '/'), {}).get(expected)
    if (path.suffix != '.py' or archive is None or record.get('schema_version') != 1
            or record.get('current_source_hashing') != 'sha256_lf'):
        raise ValueError(f'Fingerprint mismatch: {relative}')
    # Verify the entire recorded dependency closure, not only the changed caller.
    current = record.get('current_sources', {})
    if relative.replace('\\', '/') not in current or not current:
        raise ValueError('Incomplete source migration')
    for name, digest in current.items():
        current_path = _inside(root, name)
        if not current_path.is_file() or source_digest(current_path) != digest:
            raise ValueError(f'Refactored source changed after verification: {name}')
    archived_path = _inside(root, archive)
    if not archived_path.is_file() or _digest(archived_path) != expected:
        raise ValueError(f'Archived producing source changed: {relative}')
    evidence = record.get('replay_report', {})
    report_path = _inside(root, evidence.get('path', ''))
    if not report_path.is_file() or _digest(report_path) != evidence.get('sha256'):
        raise ValueError('Missing or changed refactor replay evidence')
    report = json.loads(report_path.read_text(encoding='utf-8'))
    if (report.get('passed') is not True or not report.get('saved_model_rows')
            or report.get('current_sources') != current):
        raise ValueError('Refactor replay did not pass')
    return 'archived_source_with_verified_refactor'
