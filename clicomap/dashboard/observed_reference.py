"""UI cache for explicit observed references, with versioned source metadata."""
from pathlib import Path
import pandas as pd
import streamlit as st
from clicomap.data_access.paths import DataPaths
from clicomap.data_access.observed_reference import annual_reference, apply_reference, file_hash
from clicomap.utils.file_revision import file_revision


@st.cache_data(max_entries=4, show_spinner=False)
def _hash(revision):
    return file_hash(Path(revision[0]))


@st.cache_data(max_entries=16, show_spinner=False)
def _load(revision, region):
    if revision[1] is None:
        return None
    frame = pd.read_parquet(revision[0], filters=[('sgg_code','==',region)])
    return annual_reference(frame, region, _hash(revision))


def with_observed_reference(profile, region):
    try:
        context = _load(file_revision(DataPaths.from_environment().processed/'pm25_sgg_daily.parquet'), region)
        return apply_reference(profile, context)
    except (OSError, ValueError, KeyError):
        return profile
