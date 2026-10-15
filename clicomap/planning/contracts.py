"""Explicit service boundaries; JSON field names and validation remain unchanged.

TypedDict documents the wire shape, not runtime validation. PlanningInputs contains
read-only-by-convention DataFrames; engines must not mutate the caller's tables.
"""
from dataclasses import dataclass
from typing import TYPE_CHECKING, Callable, Literal, NotRequired, TypedDict

if TYPE_CHECKING:
    import pandas as pd
    from clicomap.scenarios.response_curve import RegionalResponseCurve

SCHEMA_VERSION = 5
PLAN_KEYS = ('reference', 'A', 'B')
RESEARCH_PERIOD = 'source_model_representative_four_months'
PlanKey = Literal['reference', 'A', 'B']
ProjectKind = Literal['legacy', 'research', 'long_term', 'short_term']
Progress = Callable[[int, int], None]


class PlanningRequest(TypedDict):
    name: str
    workflow: Literal['research', 'emissions']
    region: str  # SGG code for emissions; source-bundle receptor ID for research.
    project_kind: NotRequired[ProjectKind]  # Absent in original v3/v4 inputs.
    end_year: NotRequired[int]
    decision_support: NotRequired[dict]  # Optional v5 direct costs / observed baseline; no policy forecast.
    assessment: NotRequired[dict]  # Optional v5 scoped impact evidence; no default coefficients.
    acute_health: NotRequired[dict]  # Explicit short-term epidemiology and illustrative PM transfer.
    road_comparison: NotRequired[dict]  # Optional v5 one-region road NOx activity/sensitivity.
    compound_comparison: NotRequired[dict]  # Short-term vehicle + industry NOx fiscal evidence/sensitivity.
    decision_review: NotRequired[dict]  # Declared constraints and nonmonetary notes.
    candidate_explorer: NotRequired[dict]  # Saved finite road candidate search assumptions.
    multi_species: NotRequired[dict]  # Bounded joint species evidence and daily sector ledger.
    reference_mode: Literal['none', 'planned']
    plans: dict[PlanKey, list[dict]]
    reductions: dict[PlanKey, float]
    b_enabled: bool
    year: int
    period_mode: Literal['annual', 'custom', 'multi_year']
    start: str
    end: str
    base_year: int
    pollutant: str
    activity: float
    factor: float
    background: str
    max_km: float
    decay_km: float
    spill: float
    sensitivity: list[float] | None
    input_note: str
    example: bool


class CalculationSnapshot(TypedDict):
    input: PlanningRequest
    input_hash: str
    versions: dict
    calculated_at: str
    records: list[dict]
    conditions: list[str]
    concentration_unit: str
    emission_unit: str
    sign: Literal['alternative_minus_reference']
    policy_effect_validated: bool
    series: NotRequired[list[dict]]
    series_resolution: NotRequired[Literal['annual', 'daily']]
    decision_evidence: NotRequired[dict]  # Frozen reference context, never a model input.
    decision_evidence_hash: NotRequired[str]
    impact: NotRequired[dict]
    impact_hash: NotRequired[str]
    acute_health_result: NotRequired[dict]
    acute_health_hash: NotRequired[str]
    road_analysis: NotRequired[dict]
    road_analysis_hash: NotRequired[str]
    compound_analysis: NotRequired[dict]
    compound_analysis_hash: NotRequired[str]
    decision_review_result: NotRequired[dict]
    decision_review_hash: NotRequired[str]
    emission_analysis: NotRequired[dict]
    emission_analysis_hash: NotRequired[str]


@dataclass(frozen=True)
class PlanningInputs:
    codes: tuple[str, ...]
    versions: dict
    capss: 'pd.DataFrame | None' = None
    edges: 'pd.DataFrame | None' = None
    weather: 'pd.DataFrame | None' = None
    curve: 'RegionalResponseCurve | None' = None
    # Includes source paths as well as revisions; not persisted into old JSON.
    cache_key: tuple = ()
    target_context: dict | None = None


@dataclass(frozen=True)
class ComparisonResult:
    records: list[dict]
    conditions: list[str]
    series: list[dict] | None = None
    road_analysis: dict | None = None
    compound_analysis: dict | None = None
    emission_analysis: dict | None = None
