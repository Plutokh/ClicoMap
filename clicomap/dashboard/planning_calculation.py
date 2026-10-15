"""Streamlit cache adapter; calculation and validation live in planning.service."""
import streamlit as st
from clicomap.planning.documents import dumps
from clicomap.planning import service


@st.cache_data(show_spinner=False, max_entries=8)
def _compute_cached(calculation_json, versions_json, codes, revisions, _inputs, _request):
    # Keep this cache pure: replaying a progress callback that closes over an
    # external Streamlit placeholder fails when a later run hits the cache.
    return service.compute_plan(_request, _inputs, None)


def _compute(request, inputs, progress):
    # In-memory callers without file identities must not share file-backed caches.
    if not inputs.cache_key:
        return service.compute_plan(request, inputs, progress)
    # These fields describe the document or costs, not the physical comparison.
    # Validation, stale detection and the fresh snapshot still use the full request.
    calculation = {key: value for key, value in request.items()
                   if key not in ('name', 'input_note', 'example', 'decision_support', 'assessment', 'acute_health')}
    return _compute_cached(dumps(calculation), dumps(inputs.versions), inputs.codes,
                           inputs.cache_key, inputs, request)


def evaluate_plan(request, inputs, *, progress=None, decision_evidence=None):
    return service.evaluate_plan(request, inputs, progress=progress, compute=_compute,
                                 decision_evidence=decision_evidence)


def clear_calculation_cache():
    _compute_cached.clear()
