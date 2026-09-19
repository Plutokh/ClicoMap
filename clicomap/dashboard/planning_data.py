"""Revision-aware cached inputs shared by the planning screens."""
import pandas as pd
import streamlit as st
from clicomap.pipeline.common import DATA, PROCESSED, boundaries
from clicomap.scenarios.response_curve import RegionalResponseCurve
from clicomap.utils.file_revision import file_revision
from .plan_document import fingerprint
from clicomap.scenarios.policy_catalog import CATALOG_VERSION

CURVE_PATH = PROCESSED / 'lassocmaq_pilot_v2' / 'response_bundle.json'
INPUT_COLUMNS = {'capss_sector_yearly.parquet': None, 'spatial_edges.parquet': None,
                 'weather_sgg_daily.parquet': ['sgg_code', 'date', 'u10_ms', 'v10_ms']}


def load_geography():
    return _load_geography(file_revision(DATA / 'static' / 'sgg.geojson'))


@st.cache_data(max_entries=2, show_spinner=False)
def _load_geography(revision):
    return boundaries()


def load_inputs():
    paths = [DATA / 'static' / 'sgg.geojson', *(PROCESSED / name for name in INPUT_COLUMNS)]
    return _load_inputs(tuple(file_revision(path) for path in paths))


@st.cache_data(max_entries=2, show_spinner=False)
def _load_inputs(revisions):
    # Shared across sessions; a changed or newly created file gets a new cache key.
    return (load_geography(), *(pd.read_parquet(revision[0], columns=columns) if revision[1] is not None else None
                               for revision, columns in zip(revisions[1:], INPUT_COLUMNS.values())))


def load_curve():
    return _load_curve(file_revision(CURVE_PATH))


@st.cache_data(show_spinner=False, max_entries=2)
def _load_curve(revision):
    return RegionalResponseCurve.load(revision[0]) if revision[1] is not None else None


def data_versions(workflow, curve):
    if workflow == 'research':
        return {'response_model': curve.bundle['bundle_id'], 'bundle_sha256': fingerprint(curve.bundle),
                'boundary_sha256': curve.bundle['geography']['boundary_sha256'],
                'validation': 'same_emulator_interpolation_only', 'production_enabled': False}
    result = {'response_model': 'uncalibrated_distance_wind_screening', 'ui_calculation_contract': 2,
              'policy_templates': CATALOG_VERSION, 'temporal_profile': 'uniform_calendar_year_v1',
              'calendar': 'explicit_user_dates_no_holiday_inference'}
    # Cached reads and the snapshot use the same file revision, never merely a year label.
    for path in [DATA / 'static' / 'sgg.geojson', *(PROCESSED / p for p in
                 ('capss_sector_yearly.parquet', 'spatial_edges.parquet', 'weather_sgg_daily.parquet'))]:
        result[path.name] = f'{path.stat().st_size}:{path.stat().st_mtime_ns}' if path.exists() else 'missing'
    return result


def observed_context(revision):
    path = PROCESSED / 'pm25_sgg_daily.parquet'
    if not path.exists():
        return pd.DataFrame()
    # Reuse the map's cached observations so reference values follow the same display rule.
    from clicomap.utils.data_loader import load_pm25_historical
    return load_pm25_historical().rename(columns={'valid_days': 'days'})
