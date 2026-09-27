"""Bounded public downloads with immutable, content-addressed source storage."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
from urllib.parse import parse_qsl, urlparse
from urllib.request import Request, urlopen


MAX_BYTES = 32 * 1024 * 1024


def digest(body: bytes) -> str:
    return hashlib.sha256(body).hexdigest()


def public_url(url: str) -> str:
    parsed = urlparse(url)
    if parsed.scheme != 'https' or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError('Only public HTTPS URLs without credentials are allowed')
    forbidden = {'servicekey', 'authkey', 'token', 'apikey', 'key', 'access_token'}
    if any(k.lower() in forbidden for k, _ in parse_qsl(parsed.query)):
        raise ValueError('Credentials must not enter source registries or receipts')
    return url


def download(url: str) -> bytes:
    """Use Windows' certificate store where available; never disable TLS checks."""
    public_url(url)
    if os.name == 'nt':
        with tempfile.TemporaryDirectory(prefix='clicomap-public-') as directory:
            path = Path(directory) / 'response'
            completed = subprocess.run([
                'curl.exe', '--fail', '--silent', '--show-error', '--location',
                '--proto', '=https', '--proto-redir', '=https', '--max-redirs', '3',
                '--connect-timeout', '10', '--max-time', '45', '--max-filesize', str(MAX_BYTES),
                '--output', str(path), url,
            ], capture_output=True, timeout=50)
            if completed.returncode:
                # Do not copy response text/URLs/credentials into an error report.
                raise RuntimeError(f'public_download_failed_exit_{completed.returncode}')
            body = path.read_bytes()
    else:
        with urlopen(Request(url, headers={'User-Agent': 'ClicoMap-validation/1.0'}), timeout=45) as response:
            public_url(response.url)
            body = response.read(MAX_BYTES + 1)
    if not body or len(body) > MAX_BYTES:
        raise ValueError('Empty or oversized source')
    return body


def save_blob(cache: Path, body: bytes) -> Path:
    cache.mkdir(parents=True, exist_ok=True)
    path = cache / (digest(body) + '.blob')
    if path.exists():
        if digest(path.read_bytes()) != path.stem:
            raise ValueError('Corrupt content-addressed cache')
    else:
        with path.open('xb') as stream:
            stream.write(body)
    return path


def resolve_source(spec: dict, root: Path, cache: Path, *, offline=False, refresh=False,
                   fetcher=download) -> tuple[bytes | None, dict]:
    """A changed remote file is quarantined; it cannot silently become training data."""
    expected = spec['sha256']
    if not re.fullmatch('[a-f0-9]{64}', expected):
        raise ValueError('Expected a reviewed SHA-256')
    receipt = {'source_id': spec['id'], 'expected_sha256': expected,
               'source_page': public_url(spec['source_page']), 'status': 'missing',
               'remote_status': 'not_requested'}
    body = None
    cached = cache / (expected + '.blob')
    candidates = [cached]
    if spec.get('local_path'):
        local = (root / spec['local_path']).resolve()
        if not local.is_relative_to(root.resolve()):
            raise ValueError('Local source path must remain within the project')
        candidates.append(local)
    for path in candidates:
        if path.exists():
            candidate = path.read_bytes()
            if digest(candidate) != expected:
                receipt['status'] = 'local_hash_mismatch'
                return None, receipt
            body = candidate
            receipt['status'] = 'verified_local'
            break
    if not offline and (body is None or refresh):
        try:
            incoming = fetcher(public_url(spec['download_url']))
            saved = save_blob(cache, incoming)
            receipt['remote_sha256'] = saved.stem
            if saved.stem != expected:
                receipt['remote_status'] = 'changed_needs_review'
            else:
                body = incoming
                receipt['status'] = 'verified_download'
                receipt['remote_status'] = 'unchanged'
        except (OSError, RuntimeError, ValueError, subprocess.TimeoutExpired) as exc:
            receipt['remote_status'] = f'download_failed:{type(exc).__name__}'
    if body is not None:
        receipt['bytes'] = len(body)
        receipt['sha256'] = digest(body)
    return body, receipt


def read_registry(path: Path, *, body: bytes | None = None) -> dict:
    value = json.loads(body if body is not None else path.read_bytes())
    if value.get('schema_version') != 1 or not value.get('datasets'):
        raise ValueError('Unsupported or empty validation registry')
    sources = value['datasets'] + value.get('activity_datasets', []) + value.get('operation_datasets', [])
    ids = [s['id'] for s in sources]
    if len(set(ids)) != len(ids):
        raise ValueError('Duplicate dataset ID')
    for source in sources:
        public_url(source['source_page'])
        public_url(source['download_url'])
    return value
