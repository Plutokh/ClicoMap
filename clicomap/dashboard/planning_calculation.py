"""Streamlit cache adapter; calculation and validation live in planning.service."""
import json
import streamlit as st
from clicomap.planning.contracts import PlanningInputs
from clicomap.planning.documents import dumps
from clicomap.planning import comparison, service
from clicomap.planning.comparison import EMISSION_CONDITIONS, PROJECT_CONDITIONS
from clicomap.scenarios.assessment import simulate_period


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


# Compatibility for existing callers. New code uses evaluate_plan above.
@st.cache_data(show_spinner=False, max_entries=4)
def calculate_project(draft_json, versions_json, _capss, _edges, _weather, codes, _progress=None):
    inputs = PlanningInputs(tuple(codes), json.loads(versions_json), _capss, _edges, _weather)
    return comparison.calculate_project(json.loads(draft_json), inputs, _progress)


@st.cache_data(show_spinner=False, max_entries=8)
def calculate_emissions(draft_json, versions_json, _capss, _edges, _weather, codes):
    inputs = PlanningInputs(tuple(codes), json.loads(versions_json), _capss, _edges, _weather)
    return comparison.calculate_emissions(json.loads(draft_json), inputs)


@st.cache_data(max_entries=2, show_spinner=False)
def period_results(*args):
    return simulate_period(*args)


def clear_calculation_cache():
    for cached in (_compute_cached, calculate_project, calculate_emissions, period_results):
        cached.clear()
