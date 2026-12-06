"""Revision-aware UI caches over explicit, read-only product data paths."""
import gzip
import json

import pandas as pd
import streamlit as st
from clicomap.data_access.paths import DataPaths
from clicomap.data_access import planning_inputs as inputs
from clicomap.data_access.observations import aggregate_observed_annual
from clicomap.scenarios.response_curve import RegionalResponseCurve
from clicomap.utils.file_revision import file_revision


def input_revision():
    paths = DataPaths.from_environment()
    return (*inputs.input_revisions(paths), file_revision(paths.curve), *target_revisions(paths))


def target_revisions(paths):
    return tuple(file_revision(p) for p in (paths.policy_targets, paths.policy_targets.with_name('manifest.json')))


def load_target_context():
    from clicomap.data_access.policy_targets import read_context
    try:
        return read_context(DataPaths.from_environment().policy_targets)
    except (ValueError, OSError, KeyError) as exc:
        return {'regions': [], 'absence_evidence': [], 'error': str(exc)}


def load_geography():
    return _load_geography(file_revision(DataPaths.from_environment().boundary))


@st.cache_data(max_entries=2, show_spinner=False)
def _load_geography(revision):
    return inputs.read_geography(revision[0])


def display_boundary_revisions():
    reference = DataPaths.from_environment().boundary
    return file_revision(reference), file_revision(reference.with_name('sgg-display-2025.geojson.gz'))


@st.cache_data(max_entries=2,show_spinner=False)
def _read_display_boundaries(revision):
    import geopandas as gpd

    with gzip.open(revision[0],'rt',encoding='utf-8') as stream:
        document = json.load(stream)
    geometry = gpd.GeoDataFrame.from_features(document['features'],crs=4326).set_index('sgg_code')
    if (geometry.empty or not geometry.index.is_unique or geometry.geometry.is_empty.any() or not geometry.geometry.is_valid.all()
            or not geometry.geom_type.isin(('Polygon','MultiPolygon')).all()):
        raise ValueError('Invalid display geometry')
    return geometry,document['source']


def display_geography(geography=None, *, revisions=None):
    """Use fine boundaries with the same regional identifiers and labels as the model."""
    reference, display = revisions or display_boundary_revisions()
    base = _load_geography(reference) if geography is None else geography
    if display[1] is not None:
        try:
            detailed, source = _read_display_boundaries(display)
            if set(detailed.index) == set(base.sgg_code):
                ordered = detailed.loc[base.sgg_code,'geometry'].to_crs(base.crs)
                return base.set_geometry(ordered.set_axis(base.index)), source
        except (OSError,ValueError,KeyError,TypeError):
            pass
    return base, None


def boundary_credit(source):
    return '[경계 · 국가데이터처 SGIS '+source['reference_date']+']('+source['catalog']+')' if source else ''


def load_inputs():
    return _load_inputs(inputs.input_revisions(DataPaths.from_environment()))


def load_capss():
    """Conversation inputs do not need to open transport weather or edges."""
    paths=DataPaths.from_environment()
    return _load_capss((file_revision(paths.processed/'capss_sector_yearly.parquet'),file_revision(paths.capss_correction)))


@st.cache_data(max_entries=2,show_spinner=False)
def _load_capss(revisions):
    from clicomap.data_access.capss_inventory import read_inventory
    return read_inventory(*revisions)


@st.cache_data(max_entries=2, show_spinner=False)
def _load_inputs(revisions):
    return (_load_geography(revisions[0]), *inputs.read_tables(revisions[1:]))


def load_curve():
    return _load_curve(file_revision(DataPaths.from_environment().curve))


@st.cache_data(show_spinner=False, max_entries=2)
def _load_curve(revision):
    return RegionalResponseCurve.load(revision[0]) if revision[1] is not None else None


def data_versions(workflow, curve):
    return inputs.data_versions(workflow, curve, DataPaths.from_environment())


def observed_context(revision=None):
    # Both actual source revisions key the cache; argument kept for old callers.
    paths = DataPaths.from_environment()
    daily = file_revision(paths.processed / 'pm25_sgg_daily.parquet')
    if daily[1] is None:
        return pd.DataFrame()
    return _observed_annual(daily, file_revision(paths.boundary))


@st.cache_data(show_spinner=False, max_entries=2)
def _observed_annual(daily, boundary):
    frame = pd.read_parquet(daily[0], columns=['sgg_code', 'date', 'pm25'])
    return aggregate_observed_annual(frame, _load_geography(boundary)).rename(columns={'valid_days': 'days'})
