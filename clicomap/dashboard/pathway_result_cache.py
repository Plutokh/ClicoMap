"""Cache fully replay-verified exports by complete content and engine bytes."""
from hashlib import sha256
from pathlib import Path
from clicomap.planning.documents import fingerprint
from .verified_export_cache import checked,_cached


def revision():
    root=Path(__file__).resolve().parents[1]
    files=['planning/documents.py','planning/pathway_service.py','planning/policy_pathways.py',
        'planning/policy_pathways_v2.py','planning/policy_pathways_v3.py','planning/funding_accounts.py',
        'planning/policy_pathways_v4.py','planning/policy_pathways_v5.py','planning/financing_contracts.py','planning/financing_constraints.py',
        'dashboard/verified_export_cache.py','dashboard/pathway_result_cache.py',
        'planning/pathway_comparison.py','scenarios/emission_inventory.py','reporting/policy_pathways.py']
    return tuple((name,sha256((root/name).read_bytes()).hexdigest()) for name in files)


def _verified_bundle(result,engine_revision,content_digest):
    return checked(result,'pathway',engine_revision,content_digest)


_verified_bundle.clear=_cached.clear


def bundle(result):return _verified_bundle(result,revision(),fingerprint(result))
