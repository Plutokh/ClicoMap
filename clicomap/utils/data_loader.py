"""데이터 로딩 + 캐싱 유틸리티."""

from pathlib import Path

import geopandas as gpd
import pandas as pd
import streamlit as st
from .file_revision import file_revision as _file_revision
from clicomap.data_access.observations import aggregate_observed_annual

PROJECT_ROOT = Path(__file__).parent.parent
DATA_DIR = PROJECT_ROOT / "data"

_HISTORICAL_PARQUET = DATA_DIR / "historical" / "pm25_sgg_2015_2024.parquet"
_DAILY_OBSERVED = DATA_DIR / "processed" / "pm25_sgg_daily.parquet"
_ANNUAL_METHOD = 'available_observation_days_v1'


def load_sgg_geojson() -> gpd.GeoDataFrame:
    """시군구 GeoJSON 로딩."""
    return _load_sgg_geojson(_file_revision(DATA_DIR / 'static' / 'sgg.geojson'))


@st.cache_data(max_entries=2, show_spinner=False)
def _load_sgg_geojson(revision):
    return gpd.read_file(revision[0])


def load_pm25_historical() -> pd.DataFrame:
    return _load_pm25_historical(_file_revision(_DAILY_OBSERVED), _file_revision(_HISTORICAL_PARQUET),
                                _file_revision(DATA_DIR / 'static' / 'sgg.geojson'), _ANNUAL_METHOD)


@st.cache_data(ttl=24 * 3600, show_spinner=False)
def _load_pm25_historical(daily_revision, legacy_revision, boundary_revision, annual_method) -> pd.DataFrame:
    """
    PM2.5 historical 데이터. 유효 관측일 평균을 사용하며 75% 미만도 표시한다.
    annual_method는 집계 방식 변경 시 기존 캐시를 갱신하는 키다.

    우선순위:
      1. data/processed/pm25_sgg_daily.parquet (관측만, 결측 유지)
      2. data/historical/pm25_sgg_2015_2024.parquet (실측 + 보정 Mock)
      3. Mock 생성 (parquet 없을 때)

    Columns: sgg_code, sgg_name, sido, year, pm25, is_real(optional)
    """
    if _DAILY_OBSERVED.exists():
        daily = pd.read_parquet(_DAILY_OBSERVED, columns=['sgg_code', 'date', 'pm25'])
        return aggregate_observed_annual(daily, load_sgg_geojson())
    if _HISTORICAL_PARQUET.exists():
        return pd.read_parquet(_HISTORICAL_PARQUET)
    from clicomap.mock.variable_values import generate_pm25_historical
    return generate_pm25_historical()

