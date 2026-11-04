"""Cache fully replay-verified exports by complete content and engine bytes."""
from hashlib import sha256
from pathlib import Path
import streamlit as st
from clicomap.planning.documents import fingerprint


def revision():
    root=Path(__file__).resolve().parents[1]
    files=['planning/documents.py','planning/pathway_service.py','planning/policy_pathways.py',
        'planning/policy_pathways_v2.py','planning/policy_pathways_v3.py','planning/funding_accounts.py',
        'planning/policy_pathways_v4.py','planning/financing_contracts.py','planning/financing_constraints.py',
        'planning/pathway_comparison.py','scenarios/emission_inventory.py','reporting/policy_pathways.py']
    return tuple((name,sha256((root/name).read_bytes()).hexdigest()) for name in files)


@st.cache_data(max_entries=24,show_spinner=False)
def _verified_bundle(result,engine_revision,content_digest):
    from clicomap.reporting.policy_pathways import exports
    if result.get('kind')!='pathway':raise ValueError('기간별 정책 계산 기록이 필요합니다.')
    # This performs the same full numerical replay and report validation as an
    # uncached export. Every byte of result and engine_revision is in the key.
    return exports(result)


def bundle(result):return _verified_bundle(result,revision(),fingerprint(result))
