"""Minimal reviewed residential inventory facts; raw PDF is not a runtime dependency."""
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
from .paths import REPOSITORY
from clicomap.planning.inventory_fuel_proxy import validate_facts
from clicomap.utils.file_revision import file_revision

FOLDER=Path('data/residential_inventory_proxy/2026-10-29')


def revisions(repository=REPOSITORY):
    return tuple(file_revision(Path(repository)/FOLDER/name) for name in ('facts.json','manifest.json'))


def load_inventory_fuel_proxy(repository=REPOSITORY):
    folder=Path(repository)/FOLDER
    raw=(folder/'facts.json').read_bytes().replace(b'\r\n',b'\n')
    manifest_raw=(folder/'manifest.json').read_bytes().replace(b'\r\n',b'\n');manifest=json.loads(manifest_raw)
    if manifest.get('version')!=1 or manifest.get('hash_basis')!='UTF-8 LF bytes' or sha256(raw).hexdigest()!=manifest.get('facts_sha256'):
        raise ValueError('주거용 LNG 공동 물질의 자료 해시가 다릅니다.')
    facts=validate_facts(json.loads(raw))
    if manifest.get('species_count')!=3 or manifest.get('source_count')!=1:raise ValueError('검수한 물질·출처 범위가 다릅니다.')
    return dict(facts=deepcopy(facts),versions=dict(facts_sha256=sha256(raw).hexdigest(),manifest_sha256=sha256(manifest_raw).hexdigest(),raw_originals_required_for_runtime=False))
